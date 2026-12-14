//! Optional treasury variant. Grants start at zero. A larger ceiling requires
//! a verified WebAuthn assertion and an independent ML-DSA-65 signature.
use super::{ensure, initialize, save, Error, Mandate, Treasury, TreasuryArgs, TreasuryClient};
use base64ct::{Base64UrlUnpadded, Encoding};
use soroban_sdk::{contractimpl, contracttype, symbol_short, xdr::ToXdr, Bytes, BytesN, Env};

#[contracttype]
#[derive(Clone)]
pub struct Factors {
    pub passkey: BytesN<65>,
    pub post_quantum: BytesN<1952>,
    pub rp_id_hash: BytesN<32>,
    pub origin_hash: BytesN<32>,
}

#[contracttype]
#[derive(Clone)]
pub struct Approval {
    pub authenticator: BytesN<37>,
    pub client_json: Bytes,
    pub passkey_sig: BytesN<64>,
    pub pq_sig: BytesN<3309>,
}

#[derive(serde::Deserialize)]
#[serde(rename_all = "camelCase")]
struct Assertion<'a> {
    #[serde(rename = "type")]
    kind: &'a str,
    challenge: &'a str,
    origin: &'a str,
    cross_origin: bool,
}

fn verify(env: &Env, keys: &Factors, digest: &BytesN<32>, proof: &Approval) {
    // No extensions or attested credential data in this assertion format.
    let auth = proof.authenticator.to_array();
    let flags = auth[32];
    ensure(
        env,
        auth[..32] == keys.rp_id_hash.to_array()
            && flags & 0xc5 == 0x05
            && (flags & 0x10 == 0 || flags & 0x08 != 0)
            && proof.client_json.len() <= 512,
        Error::InvalidPolicy,
    );
    let client = proof.client_json.to_buffer::<512>();
    let (parsed, consumed) = serde_json_core::from_slice::<Assertion>(client.as_slice()).unwrap();
    let mut encoded = [0; 43];
    let challenge = Base64UrlUnpadded::encode(&digest.to_array(), &mut encoded).unwrap();
    let origin_hash = env
        .crypto()
        .sha256(&Bytes::from_slice(env, parsed.origin.as_bytes()));
    ensure(
        env,
        consumed == client.as_slice().len()
            && parsed.kind == "webauthn.get"
            && !parsed.cross_origin
            && parsed.challenge == challenge
            && origin_hash.to_bytes() == keys.origin_hash,
        Error::InvalidPolicy,
    );
    let mut payload = Bytes::from_array(env, &auth);
    payload.extend_from_slice(&env.crypto().sha256(&proof.client_json).to_array());
    env.crypto().secp256r1_verify(
        &keys.passkey,
        &env.crypto().sha256(&payload),
        &proof.passkey_sig,
    );
    env.crypto().ml_dsa_65_verify(
        &keys.post_quantum,
        digest.as_bytes(),
        &proof.pq_sig,
        &Bytes::new(env),
    );
}

#[contractimpl]
impl Treasury {
    pub fn __constructor(env: Env, mandate: Mandate, keys: Factors) {
        initialize(env.clone(), mandate);
        env.storage()
            .instance()
            .set(&symbol_short!("factors"), &keys);
        env.storage()
            .instance()
            .set(&symbol_short!("ceiling"), &0i128);
    }

    pub fn ceiling(env: Env) -> i128 {
        env.storage()
            .instance()
            .get(&symbol_short!("ceiling"))
            .unwrap()
    }

    // The version is a monotonic nonce. Control actions invalidate old approvals.
    pub fn challenge(env: Env, amount: i128, deadline: u64) -> BytesN<32> {
        let state = Self::state(env.clone());
        let bytes = (
            symbol_short!("tp_raise"),
            env.ledger().network_id(),
            env.current_contract_address(),
            state.version,
            Self::ceiling(env.clone()),
            amount,
            deadline,
        )
            .to_xdr(&env);
        env.crypto().sha256(&bytes).to_bytes()
    }

    pub fn raise(env: Env, amount: i128, deadline: u64, proof: Approval) {
        let mut state = Self::state(env.clone());
        ensure(&env, !state.paused && !state.revoked, Error::Stopped);
        let now = env.ledger().timestamp();
        ensure(
            &env,
            deadline > now && deadline - now <= 300 && deadline <= state.mandate.expires,
            Error::Stale,
        );
        ensure(
            &env,
            amount > Self::ceiling(env.clone())
                && amount <= state.mandate.allowance
                && amount % 10 == 0,
            Error::Limit,
        );
        let keys: Factors = env
            .storage()
            .instance()
            .get(&symbol_short!("factors"))
            .unwrap();
        verify(
            &env,
            &keys,
            &Self::challenge(env.clone(), amount, deadline),
            &proof,
        );
        state.version += 1;
        save(&env, &state);
        env.storage()
            .instance()
            .set(&symbol_short!("ceiling"), &amount);
    }
}

#[cfg(test)]
mod tests;
