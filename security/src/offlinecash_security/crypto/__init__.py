"""Cryptographic primitives: canonical hashing, Ed25519 signatures, and encrypted keystore."""

from offlinecash_security.crypto.hashing import (
    GENESIS_HASH,
    canonical_json_bytes,
    constant_time_equals,
    domain_hash,
    domain_message,
    sha256_hex,
)
from offlinecash_security.crypto.keystore import EncryptedKeyStore
from offlinecash_security.crypto.signatures import (
    Ed25519KeyPair,
    assert_valid_signature,
    derive_key_id,
    generate_keypair,
    sign_payload,
    verify_signature,
)

__all__ = [
    "Ed25519KeyPair",
    "EncryptedKeyStore",
    "GENESIS_HASH",
    "assert_valid_signature",
    "canonical_json_bytes",
    "constant_time_equals",
    "derive_key_id",
    "domain_hash",
    "domain_message",
    "generate_keypair",
    "sha256_hex",
    "sign_payload",
    "verify_signature",
]
