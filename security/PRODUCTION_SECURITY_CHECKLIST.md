# Production Security Checklist (`security/` Module)

**Scope:** Deployment and integration readiness checklist for integrating `offlinecash_security` (`security/`) into `backend/` (Person 1) and `offline-wallet/` (Person 3).  
**Important:** Completing this checklist does **not** constitute full-system or production security certification; cross-module security testing must still be executed once `backend/`, `frontend/`, and `offline-wallet/` are implemented.

---

## 1. Secrets, Keys & Configuration (Mandatory Before Production)

- [ ] **Strong Master Passphrase**: Supply `master_passphrase` (>= 12 non-whitespace characters, high-entropy CSPRNG secret from KMS/vault) via `OFFLINECASH_SEC_MASTER_PASSPHRASE` or explicit `SecurityEngine(master_passphrase=...)`. (`create_security_app()` fails closed without it.)
- [ ] **Admin API Token Enabled**: Set `OFFLINECASH_SEC_ADMIN_API_TOKEN` (`SecuritySettings.admin_api_token`) to a high-entropy secret so `/security/v1/keys*`, `/security/v1/devices/{device_id}/revoke`, `/security/v1/allowances/issue`, and `/security/v1/audit/*` enforce `X-Admin-Token`. Do **not** set it to an empty/whitespace string.
- [ ] **Hardware-Backed Key Protection**: Replace or wrap software-only `EncryptedKeyStore` issuer signing keys with HSM/cloud KMS signing in production, and back `offline-wallet/` device keys with Android StrongBox / iOS Secure Enclave.
- [ ] **Key Persistence & Rotation Policy**: Persist encrypted issuer key blobs (`export_encrypted_blob`) securely outside ephemeral memory, set `ttl_seconds` on issuer keys, and establish periodic `rotate_key()` and emergency `revoke_key()` runbooks.

---

## 2. Person 1 (`backend/`) Integration Requirements

- [ ] **Settle Only on `result.accepted is True`**: Never credit or finalize settlement when `verify_and_record_transaction()` returns `accepted=False` (`SUSPECT_HOLD` or `FraudAction.CHALLENGE`) or raises `SecurityError`.
- [ ] **Cross-DB Atomicity / Idempotency**: Coordinate Person 1’s ledger database writes with `SecurityEngine.verify_and_record_transaction()` using idempotent settlement keys (`tx_id`) and recovery handling for interrupted commits (remember `SQLiteSecurityStore` only wraps `security/`’s own SQLite tables).
- [ ] **Mount Exception Handler**: Ensure `SecurityError` is mapped to `exc.http_status` with `{"error_code": exc.code, "detail": ...}` (automatically wired if using `create_security_app`).
- [ ] **Protect Wallet Endpoints**: Apply `Depends(require_signed_api_request)` on authenticated device HTTP routes and `Depends(require_active_device)` where device/wallet binding headers are required.
- [ ] **Persistent SQLite / External Store**: Pass a durable file path `db_path` (not `:memory:`) or implement the `SecurityStore` protocol against your production ACID database.

---

## 3. Person 3 (`offline-wallet/`) Integration Requirements

- [ ] **Integer Minor Units Only**: Represent all amounts (`amount_minor`, `max_total_minor`, `max_tx_minor`) as strict integers; never pass `float` or `bool`.
- [ ] **Hash-Chain Continuity**: Start each `allowance_epoch` with `prev_tx_hash = "0" * 64` (`GENESIS_HASH`), increment `spend_seq` strictly (`1, 2, ...`), generate unique CSPRNG `nonce` (`>= 16` chars), and set `prev_tx_hash = engine.compute_tx_hash(prev_payload)`.
- [ ] **Pre-Sync Validation**: Run `validate_offline_transaction()` locally before accepting/relaying offline transactions, and synchronize ordered chains using `verify_transaction_chain()`.
- [ ] **Platform Attestation**: Wire real OS integrity signals (Play Integrity / App Attest) into device registration and challenge-response attestation rather than trusting self-reported `is_rooted_or_tampered`.

---

## 4. Operational Monitoring & Verification

- [ ] **Audit Log Integrity Checks**: Schedule periodic `engine.audit.verify_chain()` (or `GET /security/v1/audit/verify`) and alert on `AuditIntegrityError`.
- [ ] **Quarantine & Double-Spend Alerting**: Monitor `CONFIRMED_DOUBLE_SPEND`, `SUSPECT_HOLD`, `REPLAY_DETECTED`, and `FRAUD_BLOCKED` events in `AuditLogger` for immediate incident response and device revocation.
- [ ] **TLS & Transport Security**: Terminate HTTPS/TLS 1.2+ in front of FastAPI endpoints to protect bearer admin tokens, challenge payloads, and transaction metadata in transit.
- [ ] **Cross-Module Security Sign-Off**: Re-run full attack simulations (interrupted DB commits, sync retries, concurrent double-spend, malformed auth, revoked device sync) once `backend/` and `offline-wallet/` are implemented.
