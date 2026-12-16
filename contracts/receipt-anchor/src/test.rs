#![cfg(test)]
use super::*;
use soroban_sdk::{testutils::Address as _, BytesN, Env};

#[test]
fn anchor_get_count_and_duplicate_rejected() {
    let env = Env::default();
    env.mock_all_auths();
    let id = env.register(ReceiptAnchor, ());
    let client = ReceiptAnchorClient::new(&env, &id);
    let reporter = Address::generate(&env);
    let receipt = BytesN::from_array(&env, &[7u8; 32]);
    let tx = BytesN::from_array(&env, &[9u8; 32]);

    assert_eq!(client.count(), 0);
    assert_eq!(client.anchor(&reporter, &receipt, &tx, &2, &6283457), 1);
    let record = client.get(&receipt);
    assert_eq!(record.verdict, 2);
    assert_eq!(record.ledger, 6283457);
    assert_eq!(client.count(), 1);
    // Same receipt hash can never be rewritten.
    assert_eq!(
        client.try_anchor(&reporter, &receipt, &tx, &0, &1),
        Err(Ok(Error::AlreadyAnchored))
    );
}

#[test]
fn bad_verdict_and_missing_receipt_rejected() {
    let env = Env::default();
    env.mock_all_auths();
    let id = env.register(ReceiptAnchor, ());
    let client = ReceiptAnchorClient::new(&env, &id);
    let reporter = Address::generate(&env);
    let receipt = BytesN::from_array(&env, &[3u8; 32]);
    let tx = BytesN::from_array(&env, &[4u8; 32]);
    assert_eq!(
        client.try_anchor(&reporter, &receipt, &tx, &99, &1),
        Err(Ok(Error::BadVerdict))
    );
    assert_eq!(client.try_get(&receipt), Err(Ok(Error::NotFound)));
}
