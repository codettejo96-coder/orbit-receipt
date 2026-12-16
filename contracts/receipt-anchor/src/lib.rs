#![no_std]
//! OrbitReceipt anchor: immutable registry of agent-payment receipt hashes.
//!
//! The off-chain verifier turns a Stellar tx hash into a canonical human
//! receipt (who paid whom, amount, settled/failed, policy verdict) and
//! hashes it. This contract anchors that hash + verdict on Soroban so the
//! receipt cannot be quietly rewritten after a dispute starts.
//! One anchor per receipt hash; duplicates are rejected.

use soroban_sdk::{contract, contracterror, contractimpl, contracttype, Address, BytesN, Env, String};

#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum Error {
    AlreadyAnchored = 1,
    NotFound = 2,
    BadVerdict = 3,
}

#[contracttype]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Anchor {
    pub reporter: Address,
    pub tx_hash: BytesN<32>,
    /// 0 = SETTLED, 1 = FAILED, 2 = POLICY_BREACH, 3 = SETTLED_NO_PAYMENT
    pub verdict: u32,
    pub ledger: u32,
    pub anchored_at: u64,
}

#[contracttype]
pub enum DataKey {
    Anchor(BytesN<32>),
    Count,
}

#[contract]
pub struct ReceiptAnchor;

#[contractimpl]
impl ReceiptAnchor {
    /// Anchor a receipt hash. Reporter must authorize; each hash once.
    pub fn anchor(
        env: Env,
        reporter: Address,
        receipt_hash: BytesN<32>,
        tx_hash: BytesN<32>,
        verdict: u32,
        ledger: u32,
    ) -> Result<u32, Error> {
        reporter.require_auth();
        if verdict > 3 {
            return Err(Error::BadVerdict);
        }
        let key = DataKey::Anchor(receipt_hash.clone());
        if env.storage().persistent().has(&key) {
            return Err(Error::AlreadyAnchored);
        }
        let record = Anchor {
            reporter,
            tx_hash,
            verdict,
            ledger,
            anchored_at: env.ledger().timestamp(),
        };
        env.storage().persistent().set(&key, &record);
        let count: u32 = env.storage().instance().get(&DataKey::Count).unwrap_or(0) + 1;
        env.storage().instance().set(&DataKey::Count, &count);
        env.events().publish(
            (String::from_str(&env, "receipt_anchored"), receipt_hash),
            (verdict, ledger),
        );
        Ok(count)
    }

    pub fn get(env: Env, receipt_hash: BytesN<32>) -> Result<Anchor, Error> {
        env.storage()
            .persistent()
            .get(&DataKey::Anchor(receipt_hash))
            .ok_or(Error::NotFound)
    }

    pub fn count(env: Env) -> u32 {
        env.storage().instance().get(&DataKey::Count).unwrap_or(0)
    }
}

mod test;
