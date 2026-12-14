#![allow(clippy::too_many_arguments)] // Match the published Circle interface.
use soroban_sdk::{contractclient, Address, Bytes, BytesN, Env};

// Public Stellar Testnet TokenMessengerMinter interface. Amounts are 7-decimal units.
#[allow(dead_code)]
#[contractclient(name = "Messenger")]
pub trait Interface {
    fn get_min_fee_amount(env: Env, burn_token: Address, amount: i128) -> i128;
    fn deposit_for_burn(
        env: Env,
        caller: Address,
        amount: i128,
        destination_domain: u32,
        mint_recipient: BytesN<32>,
        burn_token: Address,
        destination_caller: BytesN<32>,
        max_fee: i128,
        min_finality_threshold: u32,
    );
    fn deposit_for_burn_with_hook(
        env: Env,
        caller: Address,
        amount: i128,
        destination_domain: u32,
        mint_recipient: BytesN<32>,
        burn_token: Address,
        destination_caller: BytesN<32>,
        max_fee: i128,
        min_finality_threshold: u32,
        hook_data: Bytes,
    );
}
