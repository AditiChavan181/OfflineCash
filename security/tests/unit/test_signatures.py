"""Unit tests for Ed25519 digital signatures."""

import pytest

from offlinecash_security.crypto.signatures import (
    assert_valid_signature,
    derive_key_id,
    generate_keypair,
    sign_payload,
    verify_signature,
)
from offlinecash_security.exceptions import CryptographyError, SignatureVerificationError


def test_generate_sign_and_verify() -> None:
    pair = generate_keypair()
    assert pair.kid == derive_key_id(pair.public_key_b64)
    assert "<REDACTED>" in repr(pair)

    payload = {"tx_id": "tx-100", "amount_minor": 5000}
    sig = sign_payload(pair.private_key_bytes, "OFFLINE_TX", payload)
    assert verify_signature(pair.public_key_b64, "OFFLINE_TX", payload, sig)
    assert_valid_signature(pair.public_key_b64, "OFFLINE_TX", payload, sig)


def test_invalid_private_key_length_raises() -> None:
    with pytest.raises(CryptographyError):
        sign_payload(b"short", "OFFLINE_TX", {"a": 1})


def test_assert_valid_signature_raises_on_wrong_signature() -> None:
    pair = generate_keypair()
    other = generate_keypair()
    sig = sign_payload(other.private_key_bytes, "OFFLINE_TX", {"a": 1})
    with pytest.raises(SignatureVerificationError):
        assert_valid_signature(pair.public_key_b64, "OFFLINE_TX", {"a": 1}, sig)
