#![allow(clippy::too_many_arguments)] // Match the published Circle interface.
use super::*;
use soroban_sdk::testutils::{Address as _, Ledger};

// This double consumes the exact SAC allowance locally. It cannot issue a Circle message.
#[contract]
struct Pull;
#[contractimpl]
impl Pull {
    pub fn get_min_fee_amount(_env: Env, _burn_token: Address, _amount: i128) -> i128 {
        0
    }
    pub fn deposit_for_burn(
        env: Env,
        caller: Address,
        amount: i128,
        domain: u32,
        to: BytesN<32>,
        asset: Address,
        dest: BytesN<32>,
        fee: i128,
        finality: u32,
    ) {
        assert_eq!(domain, 6);
        assert_eq!(to.to_array()[31], 7);
        assert_eq!(dest.to_array(), [0; 32]);
        assert_eq!(finality, 2000);
        let me = env.current_contract_address();
        caller.require_auth();
        let client = token::Client::new(&env, &asset);
        assert_eq!(client.allowance(&caller, &me), amount);
        if fee == 30 {
            return;
        }
        client.transfer_from(&me, &caller, &me, &amount);
    }
    pub fn deposit_for_burn_with_hook(
        env: Env,
        caller: Address,
        amount: i128,
        domain: u32,
        to: BytesN<32>,
        asset: Address,
        dest: BytesN<32>,
        fee: i128,
        finality: u32,
        hook: Bytes,
    ) {
        assert_eq!(hook.len(), 32);
        assert_eq!(hook.slice(0..12), Bytes::from_slice(&env, b"cctp-forward"));
        Self::deposit_for_burn(env, caller, amount, domain, to, asset, dest, fee, finality);
    }
}

pub(super) fn fixture() -> (Env, Mandate) {
    let env = Env::default();
    env.mock_all_auths();
    env.ledger().set_network_id(
        bytesn!(
            &env,
            0xcee0302d59844d32bdca915c8203dd44b33fbb7edc19051ea37abedf28ecd472
        )
        .to_array(),
    );
    let owner = Address::generate(&env);
    let asset = env
        .register_stellar_asset_contract_v2(owner.clone())
        .address();
    let messenger = env.register(Pull, ());
    let mut address = [0; 32];
    address[31] = 7;
    let m = Mandate {
        owner,
        agent: Address::generate(&env),
        asset,
        messenger,
        recipient: BytesN::from_array(&env, &address),
        floor: 400,
        per_job: 600,
        allowance: 1400,
        fee_cap: 50,
        fee_bps: 1000,
        expires: 100,
    };
    (env, m)
}

#[cfg(not(feature = "hybrid"))]
mod fixed {
    use super::*;
    use soroban_sdk::{
        testutils::{MockAuth, MockAuthInvoke},
        IntoVal,
    };
    fn setup() -> (Env, Address, Mandate) {
        let (env, m) = fixture();
        let id = env.register(Treasury, (m.clone(),));
        token::StellarAssetClient::new(&env, &m.asset).mint(&id, &1207);
        (env, id, m)
    }

    #[test]
    fn two_jobs_one_reserve_agent_alone() {
        let (env, id, m) = setup();
        let c = TreasuryClient::new(&env, &id);
        let one = BytesN::from_array(&env, &[1; 32]);
        let two = BytesN::from_array(&env, &[2; 32]);
        c.mock_auths(&[MockAuth {
            address: &m.agent,
            invoke: &MockAuthInvoke {
                contract: &id,
                fn_name: "dispatch",
                args: (one.clone(), 1u32, 600i128, 20i128, true).into_val(&env),
                sub_invokes: &[],
            },
        }])
        .dispatch(&one, &1, &600, &20, &true);
        env.mock_all_auths();
        assert_eq!(
            c.try_dispatch(&one, &1, &600, &20, &true),
            Err(Ok(Error::Duplicate.into()))
        );
        // Cash (607) and remaining allowance (800) cover 500. Only the floor prevents it.
        assert_eq!(c.state().mandate.allowance - c.state().spent, 800);
        assert_eq!(
            c.try_dispatch(&two, &1, &500, &0, &false),
            Err(Ok(Error::Reserve.into()))
        );
        assert_eq!(c.state().spent, 600);
        assert!(!c.used(&two));
        let asset = token::Client::new(&env, &m.asset);
        assert_eq!(asset.balance(&id), 607);
        assert_eq!(asset.allowance(&id, &m.messenger), 0);
    }

    #[test]
    fn enforce_caps_precision_and_rollback() {
        let (env, id, m) = setup();
        let c = TreasuryClient::new(&env, &id);
        let k = BytesN::from_array(&env, &[1; 32]);
        for (gross, fee, err) in [
            (610, 0, Error::Limit),
            (599, 0, Error::InvalidAmount),
            (500, 11, Error::InvalidAmount),
            (600, 60, Error::Fee),
            (100, 10, Error::Fee),
            (600, 30, Error::Unreconciled),
        ] {
            assert_eq!(
                c.try_dispatch(&k, &1, &gross, &fee, &false),
                Err(Ok(err.into()))
            );
            assert!(!c.used(&k));
            assert_eq!(
                token::Client::new(&env, &m.asset).allowance(&id, &m.messenger),
                0
            );
        }
        c.dispatch(&k, &1, &500, &0, &false);
        assert_eq!(c.state().spent, 500);
    }

    #[test]
    fn revoke_cannot_resume_and_stale_work_cannot_run() {
        let (env, id, m) = setup();
        let c = TreasuryClient::new(&env, &id);
        let k = BytesN::from_array(&env, &[3; 32]);
        c.pause(&true);
        c.pause(&true);
        assert_eq!(c.state().version, 2);
        assert_eq!(
            c.try_dispatch(&k, &2, &500, &0, &false),
            Err(Ok(Error::Stopped.into()))
        );
        c.pause(&false);
        assert_eq!(
            c.try_dispatch(&k, &1, &500, &0, &false),
            Err(Ok(Error::Stale.into()))
        );
        env.ledger().set_timestamp(100);
        assert_eq!(
            c.try_dispatch(&k, &3, &500, &0, &false),
            Err(Ok(Error::Stale.into()))
        );
        c.revoke();
        c.revoke();
        assert_eq!(c.state().version, 4);
        assert_eq!(c.try_pause(&false), Err(Ok(Error::Stopped.into())));
        c.reclaim();
        assert_eq!(token::Client::new(&env, &m.asset).balance(&m.owner), 1207);
    }

    #[test]
    fn require_agent_authorization() {
        let (env, id, _) = setup();
        env.mock_auths(&[]);
        let c = TreasuryClient::new(&env, &id);
        let k = BytesN::from_array(&env, &[4; 32]);
        assert!(c.try_dispatch(&k, &1, &500, &0, &false).is_err());
        assert!(!c.used(&k));
    }
}
