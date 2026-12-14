#![no_std]
#[cfg(feature = "hybrid")]
mod hybrid;
mod messenger;

use messenger::Messenger;
use soroban_sdk::{
    bytesn, contract, contracterror, contractevent, contractimpl, contracttype, panic_with_error,
    token, Address, Bytes, BytesN, Env,
};

const BASE: u32 = 6;
const FINALITY: u32 = 2000;

#[contracttype]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Mandate {
    pub owner: Address,
    pub agent: Address,
    pub asset: Address,
    pub messenger: Address,
    pub recipient: BytesN<32>,
    pub floor: i128,
    pub per_job: i128,
    pub allowance: i128,
    pub fee_cap: i128,
    pub fee_bps: u32,
    pub expires: u64,
}

#[contracttype]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct State {
    pub mandate: Mandate,
    pub spent: i128,
    pub paused: bool,
    pub revoked: bool,
    pub version: u32,
}

#[contracttype]
#[derive(Clone)]
enum Key {
    Policy,
    Used(BytesN<32>),
}

#[contracterror]
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
#[repr(u32)]
pub enum Error {
    InvalidPolicy = 1,
    Stopped = 2,
    Stale = 3,
    Duplicate = 4,
    InvalidAmount = 5,
    Fee = 6,
    Limit = 7,
    Reserve = 8,
    Unreconciled = 9,
    WrongNetwork = 10,
}

#[contractevent]
pub struct Dispatched {
    #[topic]
    pub job: BytesN<32>,
    pub gross: i128,
    pub max_fee: i128,
    pub remaining: i128,
    pub version: u32,
}

#[contract]
pub struct Treasury;

fn ensure(env: &Env, condition: bool, err: Error) {
    if !condition {
        panic_with_error!(env, err)
    }
}

fn save(env: &Env, s: &State) {
    env.storage().instance().set(&Key::Policy, s);
}

#[cfg(not(feature = "hybrid"))]
#[contractimpl]
impl Treasury {
    pub fn __constructor(env: Env, mandate: Mandate) {
        initialize(env, mandate);
    }
}

fn initialize(env: Env, mandate: Mandate) {
    mandate.owner.require_auth();
    require_network(&env, &mandate);
    let recipient = mandate.recipient.to_array();
    ensure(
        &env,
        mandate.owner != mandate.agent
            && mandate.asset != mandate.messenger
            && recipient[..12] == [0u8; 12]
            && recipient[12..] != [0u8; 20]
            && mandate.floor >= 0
            && mandate.per_job > 0
            && mandate.allowance >= mandate.per_job
            && mandate.fee_cap >= 0
            && mandate.fee_cap < mandate.per_job
            && mandate.fee_bps <= 10000
            && mandate.expires > env.ledger().timestamp(),
        Error::InvalidPolicy,
    );
    save(
        &env,
        &State {
            mandate,
            spent: 0,
            paused: false,
            revoked: false,
            version: 1,
        },
    );
}

#[contractimpl]
impl Treasury {
    pub fn state(env: Env) -> State {
        env.storage().instance().get(&Key::Policy).unwrap()
    }

    pub fn used(env: Env, job: BytesN<32>) -> bool {
        env.storage().persistent().has(&Key::Used(job))
    }

    pub fn pause(env: Env, paused: bool) {
        let mut state = Self::state(env.clone());
        state.mandate.owner.require_auth();
        ensure(&env, !state.revoked, Error::Stopped);
        if state.paused == paused {
            return;
        }
        state.paused = paused;
        state.version += 1;
        save(&env, &state);
    }

    pub fn revoke(env: Env) {
        let mut state = Self::state(env.clone());
        state.mandate.owner.require_auth();
        if state.revoked {
            return;
        }
        state.revoked = true;
        state.version += 1;
        save(&env, &state);
    }

    // Only the original owner can reclaim funds, ending this mandate permanently.
    pub fn reclaim(env: Env) {
        Self::revoke(env.clone());
        let m = Self::state(env.clone()).mandate;
        let asset = token::Client::new(&env, &m.asset);
        let me = env.current_contract_address();
        let remaining = asset.balance(&me);
        if remaining > 0 {
            asset.transfer(&me, &m.owner, &remaining);
        }
    }

    // Both quantities use Stellar units. The budget period is the mandate lifetime.
    pub fn dispatch(
        env: Env,
        job: BytesN<32>,
        version: u32,
        gross: i128,
        max_fee: i128,
        forward: bool,
    ) {
        let mut state = Self::state(env.clone());
        let m = &state.mandate;
        m.agent.require_auth();
        ensure(&env, !state.revoked && !state.paused, Error::Stopped);
        ensure(
            &env,
            state.version == version && env.ledger().timestamp() < m.expires,
            Error::Stale,
        );
        let id = Key::Used(job.clone());
        ensure(&env, !env.storage().persistent().has(&id), Error::Duplicate);
        ensure(
            &env,
            gross > 0 && gross % 10 == 0 && max_fee >= 0 && max_fee % 10 == 0 && max_fee < gross,
            Error::InvalidAmount,
        );
        ensure(
            &env,
            gross <= m.per_job && gross <= m.allowance - state.spent,
            Error::Limit,
        );
        #[cfg(feature = "hybrid")]
        ensure(
            &env,
            gross <= Self::ceiling(env.clone()) - state.spent,
            Error::Limit,
        );
        let net = gross - max_fee;
        let rate_ok = max_fee
            .checked_mul(10000)
            .zip(net.checked_mul(i128::from(m.fee_bps)))
            .is_some_and(|(fee, limit)| fee <= limit);
        ensure(&env, max_fee <= m.fee_cap && rate_ok, Error::Fee);
        let asset = token::Client::new(&env, &m.asset);
        let me = env.current_contract_address();
        let balance = asset.balance(&me);
        ensure(
            &env,
            balance >= gross && balance - gross >= m.floor,
            Error::Reserve,
        );
        let client = Messenger::new(&env, &m.messenger);
        let minimum = client.get_min_fee_amount(&m.asset, &gross);
        ensure(&env, minimum >= 0 && max_fee >= minimum, Error::Fee);
        state.spent += gross;
        save(&env, &state);
        env.storage().persistent().set(&id, &true);
        asset.approve(&me, &m.messenger, &gross, &(env.ledger().sequence() + 1));
        let any = BytesN::from_array(&env, &[0; 32]);
        if forward {
            let mut hook = [0u8; 32];
            hook[..12].copy_from_slice(b"cctp-forward");
            client.deposit_for_burn_with_hook(
                &me,
                &gross,
                &BASE,
                &m.recipient,
                &m.asset,
                &any,
                &max_fee,
                &FINALITY,
                &Bytes::from_slice(&env, &hook),
            );
        } else {
            client.deposit_for_burn(
                &me,
                &gross,
                &BASE,
                &m.recipient,
                &m.asset,
                &any,
                &max_fee,
                &FINALITY,
            );
        }
        let remaining = asset.balance(&me);
        ensure(
            &env,
            remaining == balance - gross && asset.allowance(&me, &m.messenger) == 0,
            Error::Unreconciled,
        );
        Dispatched {
            job,
            gross,
            max_fee,
            remaining,
            version,
        }
        .publish(&env);
    }
}

fn require_network(env: &Env, m: &Mandate) {
    let testnet = bytesn!(
        env,
        0xcee0302d59844d32bdca915c8203dd44b33fbb7edc19051ea37abedf28ecd472
    );
    ensure(
        env,
        env.ledger().network_id() == testnet,
        Error::WrongNetwork,
    );
    #[cfg(not(test))]
    ensure(
        env,
        m.asset
            == Address::from_str(
                env,
                "CBIELTK6YBZJU5UP2WWQEUCYKLPU6AUNZ2BQ4WWFEIE3USCIHMXQDAMA",
            )
            && m.messenger
                == Address::from_str(
                    env,
                    "CDNG7HXAPBWICI2E3AUBP3YZWZELJLYSB6F5CC7WLDTLTHVM74SLRTHP",
                ),
        Error::WrongNetwork,
    );
    #[cfg(test)]
    let _ = m;
}

#[cfg(test)]
mod tests;
