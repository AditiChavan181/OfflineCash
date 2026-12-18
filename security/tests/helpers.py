"""Helper functions for OfflineCash Security unit and adversarial tests."""

from datetime import datetime

from offlinecash_security import (
    OfflineTransactionPayload,
    SecurityEngine,
    SignedOfflineAllowance,
    SignedOfflineTransaction,
)
from offlinecash_security.crypto.hashing import GENESIS_HASH
from offlinecash_security.crypto.signatures import Ed25519KeyPair


def make_signed_tx(
    *,
    engine: SecurityEngine,
    device_keypair: Ed25519KeyPair,
    allowance: SignedOfflineAllowance,
    tx_id: str,
    spend_seq: int,
    amount_minor: int,
    nonce: str,
    prev_tx_hash: str = GENESIS_HASH,
    recipient_id: str = "merchant-001",
    created_at: datetime,
) -> SignedOfflineTransaction:
    """Build and sign a valid offline transaction for tests."""
    payload = OfflineTransactionPayload(
        tx_id=tx_id,
        wallet_id=allowance.payload.wallet_id,
        device_id=allowance.payload.device_id,
        recipient_id=recipient_id,
        allowance_id=allowance.payload.allowance_id,
        allowance_epoch=allowance.payload.allowance_epoch,
        spend_seq=spend_seq,
        amount_minor=amount_minor,
        currency=allowance.payload.currency,
        nonce=nonce,
        prev_tx_hash=prev_tx_hash,
        created_at=created_at,
        signer_kid=device_keypair.kid,
    )
    sig = engine.sign_transaction(
        device_keypair.private_key_bytes,
        payload,
        prefix=engine.settings.domain_prefix,
    )
    return SignedOfflineTransaction(payload=payload, signature_b64=sig, allowance=allowance)
