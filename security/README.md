# OfflineCash Security Module (Person 4)

Self-contained Python security, cryptography, replay protection, offline allowance validation, double-spending detection, device trust, fraud prevention, and tamper-evident audit logging module for **OfflineCash**.

All implementation, configuration, and tests reside strictly inside `security/`.

---

## Installation & Import

Install as an editable or standard package from `security/` (or add `security/src` to `PYTHONPATH`):

```powershell
cd security
pip install --no-deps -e .
```

All public symbols are exported from `offlinecash_security`:

```python
from offlinecash_security import (
    # Core engine & settings
    SecurityEngine,
    SecuritySettings,
    TX_DOMAIN,
    # Schemas & enums
    AuditLogEntry,
    DeviceAttestationChallenge,
    DeviceAttestationResponse,
    DeviceRecord,
    DeviceStatus,
    DoubleSpendAssessment,
    DoubleSpendVerdict,
    FraudAction,
    FraudAssessment,
    KeyMetadata,
    KeyRole,
    KeyStatus,
    OfflineAllowancePayload,
    OfflineTransactionPayload,
    RiskLevel,
    SignedOfflineAllowance,
    SignedOfflineTransaction,
    VerificationResult,
    # Exceptions
    AllowanceValidationError,
    AuditIntegrityError,
    CanonicalizationError,
    CryptographyError,
    DeviceSecurityError,
    DoubleSpendError,
    FraudBlockedError,
    KeyManagementError,
    ReplayDetectedError,
    SecurityError,
    SignatureVerificationError,
    # FastAPI interfaces
    create_security_app,
    get_security_engine,
    require_active_device,
    require_admin_access,
    require_signed_api_request,
    security_router,
)
```

---

## Capabilities Overview

1. **Canonical Hashing (`crypto/hashing.py`)**: Deterministic canonical JSON (`sort_keys=True`, UTC ISO-8601), rejects `float` values (`CanonicalizationError`), computes domain-separated SHA-256 (`OFFLINECASH:V1:<DOMAIN>:`), and uses `hmac.compare_digest`.
2. **Ed25519 Signatures (`crypto/signatures.py`)**: Ed25519 key generation, signing, and verification via `cryptography`, with strict canonical base64url decoding and domain separation.
3. **Encrypted Keystore (`crypto/keystore.py`)**: Software-encrypted private key storage (`PBKDF2HMAC` SHA-256 + `AESGCM` 256-bit) with key rotation (`ACTIVE` -> `ROTATED`), revocation (`REVOKED`), and expiration enforcement.
4. **Device Security (`trust/device.py`)**: Binds `device_id` and `wallet_id` to an Ed25519 `kid` and SHA-256 fingerprint hash; provides single-use challenge-response attestation, clock-drift checks, quarantine, and revocation. Prevents overwriting existing or revoked devices.
5. **Offline Allowance Validation (`trust/allowance.py`)**: Issues and validates signed `SignedOfflineAllowance` certificates bound to `(allowance_id, wallet_id, device_id, allowance_epoch, currency, max_total_minor, max_tx_minor, expires_at)`.
6. **Replay Protection (`protection/replay.py`)**: Enforces unique `tx_id`, unique per-wallet `nonce`, TTL/clock-skew bounds, and monotonic `spend_seq` per `(wallet_id, allowance_epoch)`.
7. **Double-Spending Detection (`protection/double_spend.py`)**: Checks `allowance_id` consistency per epoch, `spend_seq` collisions, `prev_tx_hash` chain forks (`GENESIS_HASH` at `spend_seq=1`), cumulative allowance overdraws, and sequence gaps (`SUSPECT_HOLD`).
8. **Fraud Detection (`protection/fraud.py`)**: Scores device integrity, velocity bursts, structuring/smurfing, repeated security failures, excessive offline age, and rapid allowance drain (`ALLOW`, `CHALLENGE`, `BLOCK_AND_QUARANTINE`).
9. **Tamper-Evident Audit Logging (`audit/logger.py`)**: Append-only SHA-256 hash-chained log (`prev_entry_hash` + `entry_hash`) with recursive secret redaction and `verify_chain()`.
10. **Atomic SQLite State (`storage/sqlite_store.py`)**: Thread-safe `SQLiteSecurityStore` with `UNIQUE(wallet_id, allowance_epoch, spend_seq)` and atomic commit of nonces, sequences, and transactions.

---

## Exact Public Method Contracts (`SecurityEngine`)

Construct `SecurityEngine(master_passphrase: str, db_path: str = ":memory:", settings: SecuritySettings | None = None)`:

| Method | Exact Signature | Return Type | Purpose |
| :--- | :--- | :--- | :--- |
| `compute_tx_hash` | `(self, payload: OfflineTransactionPayload) -> str` | `str` (64-char hex SHA-256) | Computes canonical domain-separated hash (`OFFLINE_TX`) for `prev_tx_hash` chaining. |
| `sign_transaction` | `@staticmethod (private_key_bytes: bytes, payload: OfflineTransactionPayload, *, prefix: str = "OFFLINECASH:V1") -> str` | `str` (canonical base64url sig) | Signs an `OfflineTransactionPayload` with a 32-byte raw Ed25519 private key. |
| `validate_offline_transaction` | `(self, signed_tx: SignedOfflineTransaction, *, already_spent_minor: int = 0, expected_prev_tx_hash: str \| None = None, now: datetime \| None = None) -> tuple[str, int]` | `tuple[str, int]` (`(tx_hash, remaining_allowance_minor)`) | **Stateless** pre-sync check: active device & key binding, Ed25519 signature, allowance signature/bindings/caps, and optional `prev_tx_hash` chain head match. Does not mutate store. |
| `verify_and_record_transaction` | `(self, signed_tx: SignedOfflineTransaction, *, now: datetime \| None = None) -> VerificationResult` | `VerificationResult` | **Stateful atomic** verification pipeline under lock: validates, scores fraud, commits replay markers & ledger record on acceptance, and writes hash-chained audit entry. |
| `verify_transaction_chain` | `(self, transactions: list[SignedOfflineTransaction], *, now: datetime \| None = None) -> list[VerificationResult]` | `list[VerificationResult]` | Sequentially runs `verify_and_record_transaction` across a batch under `self._tx_lock`. Stops and raises on the first `SecurityError` (prior accepted transactions remain committed). |

---

## Verification Sequence & Rejection Handling

### 10-Step Verification Pipeline (`verify_and_record_transaction`)
1. **Device & Key Binding**: `devices.get_active_device` verifies `device_id` is `ACTIVE`, not tampered, bound to `wallet_id` and `signer_kid`, and key is unrevoked/unexpired.
2. **Ed25519 Transaction Signature**: Verifies `signature_b64` over `OfflineTransactionPayload` under domain `OFFLINE_TX`.
3. **Allowance Signature, Bindings & Per-Tx Cap**: `allowances.verify_tx_allowance_binding` verifies issuer Ed25519 signature, key validity, expiry, `(allowance_id, allowance_epoch, wallet_id, device_id, currency)`, timestamp bounds, and `amount_minor <= max_tx_minor`.
4. **Freshness & Nonce Replay**: `replay.validate_freshness_and_nonce` checks future skew, offline TTL, `tx_id` uniqueness, and per-wallet `nonce` uniqueness.
5. **Double-Spend & Hash-Chain Check**: `double_spend.evaluate` checks epoch `allowance_id` consistency, `spend_seq` collisions, `prev_tx_hash` continuity, cumulative overdraw, and missing predecessor gaps.
6. **Monotonic Sequence**: `replay.validate_monotonic_sequence` blocks `spend_seq <= last_seq` rollbacks.
7. **Cumulative Allowance Cap**: `allowances.validate_spend_against_allowance` computes `remaining_allowance_minor`.
8. **Fraud Scoring**: `fraud.assess_transaction` computes `score` (`0–100`) and `action`. If `BLOCK_AND_QUARANTINE`, quarantines the device and raises `FraudBlockedError`.
9. **Suspicious / Hold Handling (`accepted=False`)**: If `double_spend.verdict == SUSPECT_HOLD` or `fraud.action == CHALLENGE`, logs `HELD` / `CHALLENGE` in the audit log and returns `VerificationResult(accepted=False, ...)` **without committing** the transaction or advancing `spend_seq`.
10. **Atomic Commit & Audit (`accepted=True`)**: Atomically persists nonce, `spend_seq`, and `StoredTransactionRecord`, logs `ACCEPTED`, and returns `VerificationResult(accepted=True, ...)`.

### Security Exceptions (Raised on Hard Rejections)

Every raised `SecurityError` inside `verify_and_record_transaction` automatically records a security failure (feeding `REPEATED_SECURITY_FAILURES` fraud scoring) and writes a `REJECTED` audit entry before re-raising:

| Exception Class | `code` | `http_status` | Trigger |
| :--- | :--- | :--- | :--- |
| `CanonicalizationError` | `CANONICALIZATION_ERROR` | `422` | Float or unsupported type in canonical payload |
| `CryptographyError` | `CRYPTOGRAPHY_ERROR` | `400` | Invalid key/base64url encoding, decryption failure, missing passphrase |
| `SignatureVerificationError` | `INVALID_SIGNATURE` | `401` | Invalid Ed25519 signature |
| `KeyManagementError` | `KEY_MANAGEMENT_ERROR` | `403` | Unknown, expired, rotated (for signing), or revoked key |
| `DeviceSecurityError` | `DEVICE_SECURITY_ERROR` | `403` | Unregistered, duplicate, mismatched, quarantined, or revoked device |
| `AllowanceValidationError` | `ALLOWANCE_VIOLATION` | `403` | Forged/expired allowance, binding mismatch, per-tx or total cap exceeded |
| `FraudBlockedError` | `FRAUD_BLOCKED` | `403` | Fraud score >= `fraud_block_score` (auto-quarantines device) |
| `ReplayDetectedError` | `REPLAY_DETECTED` | `409` | Reused `tx_id`/`nonce`, stale TTL, future skew, or `spend_seq` rollback |
| `DoubleSpendError` | `DOUBLE_SPEND_DETECTED` | `409` | `spend_seq` collision, `prev_tx_hash` fork, conflicting epoch `allowance_id`, or overdraw |
| `AuditIntegrityError` | `AUDIT_INTEGRITY_ERROR` | `500` | Audit hash-chain mutation, deletion, or reordering |

---

## Integration Guides

### Person 1: Backend, Ledger & Transaction Verification

1. **Initialize a shared `SecurityEngine` (or mount `security_router` via `create_security_app`)**:
   - Provide a strong `master_passphrase` (>= 12 non-whitespace chars) and `admin_api_token` in `SecuritySettings` (`OFFLINECASH_SEC_MASTER_PASSPHRASE`, `OFFLINECASH_SEC_ADMIN_API_TOKEN`).
2. **Verify and settle incoming transactions**:
   - Call `result = engine.verify_and_record_transaction(signed_tx)`.
   - Only credit/settle the ledger when `result.accepted is True`.
   - If `result.accepted is False`, place the item in pending review (`result.double_spend.verdict == DoubleSpendVerdict.SUSPECT_HOLD` or `result.fraud.action == FraudAction.CHALLENGE`).
   - Catch `SecurityError` to reject the transaction and inspect `exc.code` / `exc.http_status`.
3. **FastAPI Router & Dependencies**:
   - Mount `security_router` (`/security/v1/*`) and register a `SecurityError` exception handler (as shown in `create_security_app`).
   - Admin endpoints (`POST /security/v1/keys`, `POST /security/v1/keys/{kid}/rotate`, `POST /security/v1/keys/{kid}/revoke`, `POST /security/v1/devices/{device_id}/revoke`, `POST /security/v1/allowances/issue`, `GET /security/v1/audit/entries`, `GET /security/v1/audit/verify`) enforce `require_admin_access` via `X-Admin-Token` whenever `settings.admin_api_token` is set (returning `500` if configured as blank, `403` if missing/wrong).
   - Non-admin endpoints: `POST /security/v1/devices/register`, `POST /security/v1/devices/{device_id}/attestation/challenge`, `POST /security/v1/devices/attestation/verify`, `POST /security/v1/transactions/verify`.
   - Protect custom backend endpoints with `Depends(require_active_device)` or `Depends(require_signed_api_request)` (headers: `X-Device-Id`, `X-Wallet-Id`, `X-Device-Key-Id`, `X-Request-Timestamp`, `X-Request-Nonce`, `X-Request-Signature` over `{"method", "path", "device_id", "wallet_id", "timestamp", "nonce", "body_sha256"}` plus `"query"` when `request.url.query` is non-empty).

```python
from offlinecash_security import SecurityEngine, SecurityError, SecuritySettings

settings = SecuritySettings(
    master_passphrase="replace-with-strong-secret-passphrase",
    admin_api_token="replace-with-admin-bearer-token",
)
engine = SecurityEngine(
    master_passphrase=settings.master_passphrase,
    db_path="security_state.db",
    settings=settings,
)

try:
    result = engine.verify_and_record_transaction(signed_tx)
    if result.accepted:
        # Safe to record settlement in Person 1's ledger; remaining = result.remaining_allowance_minor
        pass
    else:
        # SUSPECT_HOLD (missing predecessor) or FraudAction.CHALLENGE -> hold for step-up/sync
        pass
except SecurityError as exc:
    # Hard rejection: return exc.http_status with {"error_code": exc.code, "detail": str(exc)}
    pass
```

### Person 3: Offline Communication, Delivery & Synchronization

1. **Creating & Chaining Offline Transactions on Sender Device**:
   - Start each `allowance_epoch` with `prev_tx_hash = "0" * 64` (`GENESIS_HASH`) and `spend_seq = 1`.
   - Construct `OfflineTransactionPayload` with integer `amount_minor` (no floats), unique `nonce` (`>= 16` chars), and `signer_kid = device_keypair.kid`.
   - Sign using `SecurityEngine.sign_transaction(private_key_bytes, payload, prefix=settings.domain_prefix)` and compute the next chain head via `engine.compute_tx_hash(payload)`.
2. **Pre-Sync Validation on Recipient / Relay**:
   - Call `tx_hash, remaining = engine.validate_offline_transaction(signed_tx, already_spent_minor=known_spent, expected_prev_tx_hash=last_known_hash)`.
   - Validates device status/binding, Ed25519 signature, allowance signature/caps, and chain linkage without requiring backend database state.
3. **Batch Synchronization to Backend**:
   - Submit ordered offline transactions to `engine.verify_transaction_chain(tx_list)` (or `POST /security/v1/transactions/verify` per item).
   - If a transaction raises `ReplayDetectedError` (duplicate sync) or `DoubleSpendError` (fork/overdraw), handle per item or catch the exception; if an item returns `accepted=False` with `SUSPECT_HOLD`, sync missing earlier `spend_seq` items first and retry.

```python
from offlinecash_security import SecurityEngine, SecurityError

# Pre-sync local validation (Person 3 recipient/offline check)
tx_hash, remaining_minor = engine.validate_offline_transaction(
    signed_tx,
    already_spent_minor=0,
    expected_prev_tx_hash="0" * 64,
)

# Syncing a batch of offline transactions in sequence order
try:
    results = engine.verify_transaction_chain([signed_tx_1, signed_tx_2])
except SecurityError as exc:
    # Inspect exc.code (e.g. REPLAY_DETECTED, DOUBLE_SPEND_DETECTED) and quarantine/report
    pass
```

### Mounting in FastAPI (`backend/`)

```python
from fastapi import FastAPI, Depends
from offlinecash_security import (
    SecurityEngine,
    SecuritySettings,
    security_router,
    require_signed_api_request,
)

app = FastAPI()
app.state.security_engine = SecurityEngine(
    master_passphrase="strong-secret-passphrase",
    settings=SecuritySettings(admin_api_token="strong-admin-token"),
)
app.include_router(security_router)

@app.post("/wallet/protected-action")
def protected_action(device = Depends(require_signed_api_request)):
    return {"verified_device": device.device_id}
```

---

## Known Security Limitations

1. **Air-Gapped Offline Double-Spending Prior to Sync**: In a purely air-gapped offline P2P payment with no network access and no hardware secure element enforcing monotonic state, software-only cryptography cannot physically stop a cloned device from spending the same offline balance to two disconnected merchants before either syncs. This module bounds worst-case exposure via signed `OfflineAllowancePayload` caps and guarantees deterministic detection (`CONFIRMED_DOUBLE_SPEND`) + cryptographic non-repudiation upon sync.
2. **Software-Only Key Storage**: `EncryptedKeyStore` encrypts private keys in software (`PBKDF2HMAC` + `AESGCM`) and holds the master passphrase in process memory; hardware-backed HSM/KMS or StrongBox/Secure Enclave key storage is not implemented in this package.
3. **In-Memory Keystore Persistence**: `EncryptedKeyStore` maintains key metadata/ciphertexts in memory (`export_encrypted_blob` is provided for external encrypted backup); `admin_api_token` defaults to `None` unless configured via `SecuritySettings` / `OFFLINECASH_SEC_ADMIN_API_TOKEN` (must be set in production).
4. **Device Integrity Flag**: `is_rooted_or_tampered` is checked as an attested claim; platform attestation verification (e.g., Play Integrity / App Attest) must be supplied by the caller.

---

## Running Tests

From inside `security/`:

```powershell
python -m pytest
```
