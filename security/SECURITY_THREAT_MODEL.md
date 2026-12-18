# OfflineCash Security Threat Model (`security/` Module)

**Scope:** Module-level threat model for Person 4’s self-contained `offlinecash_security` package inside `security/`.  
**Status:** Module-level controls verified in isolation (`54` automated unit/adversarial tests). **Cross-module integration with `backend/` (Person 1), `frontend/` (Person 2), and `offline-wallet/` (Person 3) is unverified** because those modules currently contain only `.gitkeep` placeholders. This document is not a full-system or production security certification.

---

## 1. Assets & Security Objectives

| Asset | Confidentiality | Integrity / Authenticity | Availability / Non-Repudiation |
| :--- | :--- | :--- | :--- |
| **Issuer & Device Ed25519 Private Keys** | Encrypted at rest (`EncryptedKeyStore`: PBKDF2-HMAC-SHA256 + AES-256-GCM); redacted `repr()` | AAD-bound (`kid\|owner_id\|role`); rotation & revocation enforced | Key rotation preserves historical verification (`ROTATED`), revokes compromised keys (`REVOKED`) |
| **Offline Allowance Certificates (`SignedOfflineAllowance`)** | Signed public metadata | Ed25519-signed under `OFFLINECASH:V1:OFFLINE_ALLOWANCE:`; bound to `wallet_id`, `device_id`, `allowance_epoch`, `max_total_minor`, `max_tx_minor`, `expires_at` | Non-repudiable issuer authorization |
| **Offline Payment Vouchers (`SignedOfflineTransaction`)** | Signed payload | Canonical JSON (no floats), strict `StrictInt` minor units, domain-separated Ed25519 (`OFFLINECASH:V1:OFFLINE_TX:`), hash-chained via `prev_tx_hash` | Non-repudiable sender commitment for post-sync conflict resolution |
| **Replay, Ledger & Device State (`SQLiteSecurityStore`)** | Hardware fingerprints stored only as SHA-256 hex (`fingerprint_hash`) | Atomic `commit_verified_transaction` + `UNIQUE(wallet_id, allowance_epoch, spend_seq)` | Thread-safe `RLock` + SQLite WAL serialization |
| **Audit Trail (`AuditLogger`)** | Automatic recursive secret redaction (`redacted_fields`) | Append-only SHA-256 hash chain (`GENESIS_HASH` -> `prev_entry_hash` -> `entry_hash`) | Tamper detection via `verify_chain()` |

---

## 2. Trust Boundaries

1. **Client / Offline Wallet (`offline-wallet/`, Untrusted Execution Environment) $\rightarrow$ `SecurityEngine` / `security_router`**:
   - All incoming payloads, headers, timestamps, signatures, and device claims are treated as untrusted.
   - Enforced via Pydantic v2 strict schemas (`extra="forbid"`, `StrictInt`, whitespace/hex checks), Ed25519 signature verification, allowance binding checks, replay guards, and fraud scoring.
2. **Admin Control Plane $\rightarrow$ `security_router` Administrative Endpoints**:
   - Routes `/security/v1/keys*`, `/security/v1/devices/{device_id}/revoke`, `/security/v1/allowances/issue`, and `/security/v1/audit/*` are protected by `require_admin_access` (`X-Admin-Token`, constant-time compared against `SecuritySettings.admin_api_token` when configured).
3. **Process Memory & Local SQLite Store (`EncryptedKeyStore` / `SQLiteSecurityStore`)**:
   - Trusted execution boundary assumed for the backend host running `SecurityEngine`.
   - `EncryptedKeyStore` protects keys in software using `master_passphrase`; compromise of host process memory or `master_passphrase` compromises managed issuer keys.
4. **Cross-Module Boundary (`security/` $\leftrightarrow$ `backend/` Ledger & `offline-wallet/` Sync) — UNVERIFIED**:
   - `SQLiteSecurityStore` atomicity covers only `security/`’s tables (`seen_nonces`, `spend_sequences`, `offline_transactions`, `devices`, `audit_log`). Coordinating `SecurityEngine.verify_and_record_transaction` with Person 1’s separate settlement ledger remains unverified until `backend/` is implemented.

---

## 3. Threat-to-Control Matrix

| Threat / Attack Vector | Implemented Control (`security/src/offlinecash_security/`) | Verified Status |
| :--- | :--- | :--- |
| **Signature forgery / payload tampering** | Canonical JSON (`crypto/hashing.py`), Ed25519 (`crypto/signatures.py`), strict canonical base64url decoding | Verified (Unit + Adversarial) |
| **Cross-domain signature replay** | Explicit `OFFLINECASH:V1:<DOMAIN>:` prefix (`OFFLINE_TX`, `OFFLINE_ALLOWANCE`, `DEVICE_ATTESTATION`, `API_REQUEST`, `AUDIT_ENTRY`) | Verified (Adversarial) |
| **Float / bool / whitespace malleability** | `CanonicalizationError` on `float`; `StrictInt` + clean ID/hex validators (`schemas.py`) | Verified (Unit + Regression) |
| **Exact tx replay / nonce reuse / sequence rollback** | `ReplayGuard` + `seen_nonces` + `spend_sequences` + atomic `commit_verified_transaction` | Verified (Unit + Adversarial) |
| **Concurrent race / TOCTOU double-spend** | `SecurityEngine._tx_lock` (`RLock`), `UNIQUE(wallet_id, allowance_epoch, spend_seq)`, atomic `try_record_nonce` | Verified (Threaded Regression) |
| **Offline hash-chain fork / epoch swap / overdraw** | `DoubleSpendDetector` (`spend_seq` collision, `prev_tx_hash` backward/forward check, epoch `allowance_id` check, `max_total_minor` cap) | Verified (Unit + Adversarial) |
| **Out-of-order sync hiding an offline fork** | Missing predecessor gap (`spend_seq > expected_next_seq`) returns `accepted=False` with `DoubleSpendVerdict.SUSPECT_HOLD` | Verified (Unit + Adversarial) |
| **Device cloning / revoked device reuse / rooted device** | `DeviceSecurityManager` blocks overwrite of existing/revoked `device_id` and `kid` reuse; single-use challenge-response attestation; fingerprint mismatch auto-quarantines | Verified (Unit + Adversarial) |
| **Velocity bursts, smurfing, failure probing** | `FraudDetector` scores bursts, near-limit structuring, recent security failures, offline age, rapid drain (`CHALLENGE` / `BLOCK_AND_QUARANTINE`) | Verified (Unit + Adversarial) |
| **Audit log tampering & secret leakage** | `AuditLogger` SHA-256 hash chain (`verify_chain()`), recursive field redaction, redacted key `repr()` | Verified (Unit + Adversarial) |
| **Unauthenticated admin / API tampering / insecure default passphrase** | `create_security_app` requires explicit passphrase; `require_admin_access` enforces `X-Admin-Token` when configured; `require_signed_api_request` binds method, path, query, body SHA-256, timestamp, and atomic nonce | Verified (Unit + Adversarial) |

---

## 4. Known Limitations (Honest Scope Boundaries)

1. **Air-Gapped Pre-Sync Double-Spending**: In a fully offline P2P scenario without a hardware secure element / TEE monotonic counter, software cryptography cannot physically prevent a cloned device from signing two conflicting offline spends before syncing. Exposure is bounded by signed allowance limits and deterministically detected (`CONFIRMED_DOUBLE_SPEND`) upon sync.
2. **Software-Only Keystore**: `EncryptedKeyStore` is software-backed (`PBKDF2HMAC` + `AESGCM`) and keeps key ciphertexts/metadata in memory (`export_encrypted_blob` is provided for external encrypted persistence); no hardware HSM/KMS or mobile TEE is implemented here.
3. **Optional `admin_api_token` in Local Dev**: `SecuritySettings.admin_api_token` defaults to `None` so local/dev test harnesses can run without extra setup; production deployments must set a strong `OFFLINECASH_SEC_ADMIN_API_TOKEN`.
4. **Device Tamper Signal**: `is_rooted_or_tampered` relies on attested device/caller reporting; OS-level attestation (Play Integrity / App Attest) must be integrated by `offline-wallet/` and `backend/`.
5. **Cross-Module Integration Unverified**: `backend/` (Person 1), `frontend/` (Person 2), and `offline-wallet/` (Person 3) are currently empty `.gitkeep` placeholders.
