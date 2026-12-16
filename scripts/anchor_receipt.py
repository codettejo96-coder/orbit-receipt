#!/usr/bin/env python3
"""Anchor an OrbitReceipt hash on Soroban testnet (needs stellar-sdk + funded testnet key).
Usage: STELLAR_SECRET=S... python3 scripts/anchor_receipt.py <receipt_sha256> <tx_hash> <verdict_code> <ledger>
Verdict codes: 0 SETTLED, 1 FAILED, 2 POLICY_BREACH, 3 SETTLED_NO_PAYMENT
Contract: CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC
"""
import os, sys, time
from stellar_sdk import Keypair, Network, SorobanServer, TransactionBuilder, scval
from stellar_sdk.soroban_rpc import GetTransactionStatus
CONTRACT = "CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC"
def main():
    receipt, txh, verdict, ledger = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    kp = Keypair.from_secret(os.environ["STELLAR_SECRET"])
    server = SorobanServer("https://soroban-testnet.stellar.org")
    src = server.load_account(kp.public_key)
    tx = (TransactionBuilder(src, Network.TESTNET_NETWORK_PASSPHRASE, base_fee=100000)
          .append_invoke_contract_function_op(CONTRACT, "anchor", [
              scval.to_address(kp.public_key), scval.to_bytes(bytes.fromhex(receipt)),
              scval.to_bytes(bytes.fromhex(txh)), scval.to_uint32(verdict), scval.to_uint32(ledger),
          ]).set_timeout(300).build())
    prepared = server.prepare_transaction(tx); prepared.sign(kp)
    sent = server.send_transaction(prepared); print("sent", sent.hash, sent.status)
    for _ in range(30):
        time.sleep(2); got = server.get_transaction(sent.hash)
        if got.status == GetTransactionStatus.SUCCESS:
            print("anchored ledger", got.ledger); return 0
        if got.status == GetTransactionStatus.FAILED:
            print("failed", got.result_xdr); return 1
    return 2
if __name__ == "__main__":
    sys.exit(main())
