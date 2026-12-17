"""Ed25519 digital signature primitives backed by `cryptography`."""

import base64
import binascii
import re
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from offlinecash_security.crypto.hashing import domain_message, sha256_hex
from offlinecash_security.exceptions import CryptographyError, SignatureVerificationError

_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")


def _b64_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _b64_decode(encoded: str, expected_len: int) -> bytes:
    if not isinstance(encoded, str) or not _B64URL_RE.fullmatch(encoded):
        raise CryptographyError("Malformed base64url cryptographic material")
    try:
        raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
    except (binascii.Error, ValueError) as exc:
        raise CryptographyError("Malformed base64url cryptographic material") from exc
    if len(raw) != expected_len or _b64_encode(raw) != encoded:
        raise CryptographyError(f"Invalid key/signature length or non-canonical encoding: expected {expected_len}")
    return raw


@dataclass(frozen=True, slots=True)
class Ed25519KeyPair:
    """In-memory Ed25519 keypair with redacted repr to prevent private key leaks."""

    kid: str
    public_key_b64: str
    private_key_bytes: bytes

    def __repr__(self) -> str:
        return f"Ed25519KeyPair(kid={self.kid!r}, public_key_b64={self.public_key_b64!r}, private_key_bytes=<REDACTED>)"


def derive_key_id(public_key_b64: str) -> str:
    """Derive a deterministic key identifier from a base64url Ed25519 public key."""
    pub_raw = _b64_decode(public_key_b64, 32)
    return f"ed25519_{sha256_hex(pub_raw)[:16]}"


def generate_keypair() -> Ed25519KeyPair:
    """Generate a fresh Ed25519 keypair using OS CSPRNG."""
    priv = Ed25519PrivateKey.generate()
    priv_raw = priv.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_raw = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    pub_b64 = _b64_encode(pub_raw)
    return Ed25519KeyPair(
        kid=derive_key_id(pub_b64),
        public_key_b64=pub_b64,
        private_key_bytes=priv_raw,
    )


def sign_payload(
    private_key_bytes: bytes,
    domain: str,
    payload: Any,
    *,
    prefix: str = "OFFLINECASH:V1",
) -> str:
    """Sign a canonical, domain-separated payload with an Ed25519 private key."""
    if len(private_key_bytes) != 32:
        raise CryptographyError("Ed25519 private key must be exactly 32 raw bytes")
    priv = Ed25519PrivateKey.from_private_bytes(private_key_bytes)
    msg = domain_message(domain, payload, prefix=prefix)
    signature = priv.sign(msg)
    return _b64_encode(signature)


def verify_signature(
    public_key_b64: str,
    domain: str,
    payload: Any,
    signature_b64: str,
    *,
    prefix: str = "OFFLINECASH:V1",
) -> bool:
    """Verify an Ed25519 signature over a domain-separated canonical payload."""
    try:
        pub_raw = _b64_decode(public_key_b64, 32)
        sig_raw = _b64_decode(signature_b64, 64)
        pub = Ed25519PublicKey.from_public_bytes(pub_raw)
        msg = domain_message(domain, payload, prefix=prefix)
        pub.verify(sig_raw, msg)
        return True
    except (InvalidSignature, CryptographyError):
        return False


def assert_valid_signature(
    public_key_b64: str,
    domain: str,
    payload: Any,
    signature_b64: str,
    *,
    prefix: str = "OFFLINECASH:V1",
    context: str = "signature",
) -> None:
    """Verify an Ed25519 signature or raise SignatureVerificationError."""
    if not verify_signature(public_key_b64, domain, payload, signature_b64, prefix=prefix):
        raise SignatureVerificationError(f"Invalid Ed25519 {context} for domain '{domain}'")
