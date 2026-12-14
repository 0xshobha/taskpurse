use super::*;
use crate::tests::fixture;
use ml_dsa::{Keypair, MlDsa65, Signer as _, SigningKey};
use p256::ecdsa::{signature::Signer as _, Signature, SigningKey as WebKey};
use soroban_sdk::{testutils::Ledger, token, Address};

fn web() -> WebKey {
    WebKey::from_slice(&[9; 32]).unwrap()
}
fn quantum() -> SigningKey<MlDsa65> {
    SigningKey::<MlDsa65>::from_seed(&[3u8; 32].into())
}
fn hash(env: &Env, s: &[u8]) -> BytesN<32> {
    env.crypto().sha256(&Bytes::from_slice(env, s)).to_bytes()
}
fn factors(env: &Env) -> Factors {
    let pass = web().verifying_key().to_encoded_point(false);
    let key = quantum().verifying_key().encode();
    Factors {
        passkey: BytesN::from_array(env, pass.as_bytes().try_into().unwrap()),
        post_quantum: BytesN::from_array(env, key.as_slice().try_into().unwrap()),
        rp_id_hash: hash(env, b"localhost"),
        origin_hash: hash(env, b"http://localhost:3032"),
    }
}

fn setup() -> (Env, Address) {
    let (env, m) = fixture();
    let id = env.register(Treasury, (m.clone(), factors(&env)));
    token::StellarAssetClient::new(&env, &m.asset).mint(&id, &1007);
    (env, id)
}
fn sign(env: &Env, digest: &BytesN<32>, origin: &[u8], flags: u8) -> Approval {
    let mut encoded = [0; 43];
    let d = digest.to_array();
    let encoded = Base64UrlUnpadded::encode(&d, &mut encoded).unwrap();
    let mut client = Bytes::from_slice(env, br#"{"type":"webauthn.get","challenge":""#);
    client.extend_from_slice(encoded.as_bytes());
    client.extend_from_slice(br#"","origin":""#);
    client.extend_from_slice(origin);
    client.extend_from_slice(br#"","crossOrigin":false}"#);
    let mut auth = [0u8; 37];
    auth[..32].copy_from_slice(&hash(env, b"localhost").to_array());
    auth[32] = flags;
    let mut signed = [0u8; 69];
    signed[..37].copy_from_slice(&auth);
    signed[37..].copy_from_slice(&env.crypto().sha256(&client).to_array());
    let pass: Signature = web().sign(&signed);
    let encoded = quantum().sign(&d).encode();
    Approval {
        authenticator: BytesN::from_array(env, &auth),
        client_json: client,
        passkey_sig: BytesN::from_array(env, &pass.normalize_s().unwrap_or(pass).to_bytes().into()),
        pq_sig: BytesN::from_array(env, encoded.as_slice().try_into().unwrap()),
    }
}
const ORIGIN: &[u8] = b"http://localhost:3032";

#[test]
fn require_both_before_spending() {
    let (e, id) = setup();
    let c = TreasuryClient::new(&e, &id);
    let job = BytesN::from_array(&e, &[1; 32]);
    let digest = c.challenge(&600, &90);
    let proof = sign(&e, &digest, ORIGIN, 5);
    assert_eq!(c.ceiling(), 0);
    assert!(c.try_dispatch(&job, &1, &600, &20, &true).is_err());
    let mut only_web = proof.clone();
    only_web.pq_sig = BytesN::from_array(&e, &[0; 3309]);
    let mut only_quantum = proof.clone();
    only_quantum.passkey_sig = BytesN::from_array(&e, &[0; 64]);
    for invalid in [
        only_web,
        only_quantum,
        sign(&e, &digest, ORIGIN, 1),
        sign(&e, &digest, b"http://localhost:9999", 5),
    ] {
        assert!(c.try_raise(&600, &90, &invalid).is_err());
        assert_eq!(c.ceiling(), 0);
        assert_eq!(c.state().version, 1);
    }
    assert!(c.try_raise(&610, &90, &proof).is_err());
    assert!(c.try_raise(&600, &91, &proof).is_err());
    c.raise(&600, &90, &proof);
    assert_eq!(c.ceiling(), 600);
    assert!(c.try_raise(&600, &90, &proof).is_err());
    c.dispatch(&job, &2, &600, &20, &true);
    assert_eq!(c.state().spent, 600);
    let other = BytesN::from_array(&e, &[2; 32]);
    assert_eq!(
        c.try_dispatch(&other, &2, &10, &0, &false),
        Err(Ok(Error::Limit.into()))
    );
}

#[test]
fn preserve_prior_authority_across_controls() {
    let (e, id) = setup();
    let c = TreasuryClient::new(&e, &id);
    let proof = sign(&e, &c.challenge(&600, &90), ORIGIN, 5);
    c.pause(&true);
    c.pause(&false);
    assert!(c.try_raise(&600, &90, &proof).is_err());
    let fresh = sign(&e, &c.challenge(&600, &90), ORIGIN, 5);
    assert!(c
        .try_raise(&1410, &90, &sign(&e, &c.challenge(&1410, &90), ORIGIN, 5))
        .is_err());
    e.ledger().set_timestamp(90);
    assert!(c.try_raise(&600, &90, &fresh).is_err());
    let approved = sign(&e, &c.challenge(&600, &99), ORIGIN, 5);
    c.revoke();
    assert!(c.try_raise(&600, &99, &approved).is_err());
    assert_eq!(c.ceiling(), 0);
}

#[test]
#[ignore = "requires both optimized artifacts from ./build"]
fn compare_compiled_treasuries() {
    extern crate std;
    let (e, mut m) = fixture();
    m.asset = Address::from_str(
        &e,
        "CBIELTK6YBZJU5UP2WWQEUCYKLPU6AUNZ2BQ4WWFEIE3USCIHMXQDAMA",
    );
    m.messenger = Address::from_str(
        &e,
        "CDNG7HXAPBWICI2E3AUBP3YZWZELJLYSB6F5CC7WLDTLTHVM74SLRTHP",
    );
    let fixed = std::fs::read("target/fixed/taskpurse.wasm").unwrap();
    // The same owner authorizes creation and the constructor, as in setup().
    let deploy = |salt| {
        e.deployer()
            .with_address(m.owner.clone(), BytesN::from_array(&e, &[salt; 32]))
    };
    let fixed_hash = e.deployer().upload_contract_wasm(fixed.as_slice());
    let normal = deploy(1).deploy_contract(
        soroban_sdk::ContractExecutable::Wasm(fixed_hash),
        (m.clone(),),
    );
    assert_eq!(TreasuryClient::new(&e, &normal).state().mandate, m);
    let wasm = std::fs::read("target/hybrid/taskpurse.wasm").unwrap();
    let hash = e.deployer().upload_contract_wasm(wasm.as_slice());
    let first = deploy(2).deploy_contract(
        soroban_sdk::ContractExecutable::Wasm(hash.clone()),
        (m.clone(), factors(&e)),
    );
    let second = deploy(3).deploy_contract(
        soroban_sdk::ContractExecutable::Wasm(hash),
        (m.clone(), factors(&e)),
    );
    let c = TreasuryClient::new(&e, &first);
    let other = TreasuryClient::new(&e, &second);
    let digest = c.challenge(&600, &90);
    let proof = sign(&e, &digest, ORIGIN, 5);
    assert!(other.try_raise(&600, &90, &proof).is_err());
    assert_eq!(other.ceiling(), 0);
    c.raise(&600, &90, &proof);
    assert_eq!(c.ceiling(), 600);
    assert_eq!(c.state().version, 2);
}
