"""Adversarial tests: signature forgery, payload tampering, key substitution, domain confusion."""

import base64
from datetime import timedelta

import pytest

from offlinecash_security.crypto.keystore import EncryptedKeyStore
from offlinecash_security.crypto.signatures import generate_keypair, sign_payload, verify_signature
from offlinecash_security.exceptions import (
    AllowanceValidationError,
    CryptographyError,
    DeviceSecurityError,
    SignatureVerificationError,
)
from offlinecash_security.schemas import KeyRole
from helpers import make_signed_tx


def test_tampered_transaction_amount_rejected(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    tx = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-tamper-amt-1",
        spend_seq=1,
        amount_minor=1000,
        nonce="nonce-tamper-amt-001",
        created_at=env["now"],
    )
    tampered = tx.model_copy(
        update={"payload": tx.payload.model_copy(update={"amount_minor": 19_000})}
    )
    with pytest.raises(SignatureVerificationError):
        engine.verify_and_record_transaction(tampered, now=env["now"] + timedelta(seconds=1))


def test_signature_bit_flip_rejected(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    tx = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-bitflip-1",
        spend_seq=1,
        amount_minor=1000,
        nonce="nonce-bitflip-00001",
        created_at=env["now"],
    )
    raw_sig = bytearray(base64.urlsafe_b64decode(tx.signature_b64.encode("ascii")))
    raw_sig[0] ^= 0x01
    flipped_sig = base64.urlsafe_b64encode(bytes(raw_sig)).decode("ascii")
    forged = tx.model_copy(update={"signature_b64": flipped_sig})

    with pytest.raises(SignatureVerificationError):
        engine.verify_and_record_transaction(forged, now=env["now"] + timedelta(seconds=1))


def test_cross_domain_signature_confusion_blocked(provisioned_env: dict) -> None:
    env = provisioned_env
    kp = env["device_keypair"]
    payload = {"device_id": "dev-001", "action": "transfer"}
    sig_tx_domain = sign_payload(kp.private_key_bytes, "OFFLINE_TX", payload)

    # Replaying an OFFLINE_TX signature under DEVICE_ATTESTATION or OFFLINE_ALLOWANCE must fail
    assert not verify_signature(kp.public_key_b64, "DEVICE_ATTESTATION", payload, sig_tx_domain)
    assert not verify_signature(kp.public_key_b64, "OFFLINE_ALLOWANCE", payload, sig_tx_domain)


def test_attacker_key_substitution_blocked(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    attacker_kp = generate_keypair()

    # Attacker signs a transaction claiming to be from dev-001 using attacker's key
    tx = make_signed_tx(
        engine=engine,
        device_keypair=attacker_kp,
        allowance=env["allowance"],
        tx_id="tx-attacker-sub-1",
        spend_seq=1,
        amount_minor=5000,
        nonce="nonce-attacker-0001",
        created_at=env["now"],
    )
    with pytest.raises(DeviceSecurityError):
        engine.verify_and_record_transaction(tx, now=env["now"] + timedelta(seconds=1))


def test_forged_allowance_cap_inflation_rejected(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    allowance = env["allowance"]

    # Attacker inflates max_total_minor from 50,000 to 5,000,000 without issuer signature
    forged_allowance = allowance.model_copy(
        update={"payload": allowance.payload.model_copy(update={"max_total_minor": 5_000_000})}
    )
    tx = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=forged_allowance,
        tx_id="tx-forged-allow-1",
        spend_seq=1,
        amount_minor=5000,
        nonce="nonce-forged-allow-1",
        created_at=env["now"],
    )
    with pytest.raises(AllowanceValidationError):
        engine.verify_and_record_transaction(tx, now=env["now"] + timedelta(seconds=1))


def test_keystore_ciphertext_tampering_detected(fixed_now) -> None:
    ks = EncryptedKeyStore("strong-passphrase-1234", pbkdf2_iterations=100_000)
    meta = ks.create_key("issuer-x", KeyRole.ISSUER, now=fixed_now)
    # Tamper with encrypted ciphertext in-place
    entry = ks._entries[meta.kid]
    bad_ct = bytearray(entry.ciphertext)
    bad_ct[-1] ^= 0xFF
    entry.ciphertext = bytes(bad_ct)

    with pytest.raises(CryptographyError):
        ks.sign(meta.kid, "OFFLINE_ALLOWANCE", {"test": 1}, now=fixed_now)
