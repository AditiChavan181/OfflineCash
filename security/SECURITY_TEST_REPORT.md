# OfflineCash Security Test Report (`security/` Module)

**Scope:** Module-level automated unit, FastAPI endpoint, and adversarial security test verification for `offlinecash_security`.  
**Environment Observed:** Windows, Python `3.14.4`, `pytest 9.2.0`, `cryptography 50.0.2`, `fastapi 0.162.0`, `pydantic 2.14.2`, `pydantic-settings 2.16.2`, `httpx 0.28.1`.  
**Important:** All tests validate `security/` in isolation (with synthetic transactions and FastAPI `TestClient`). **Cross-module integration tests against Person 1 (`backend/`) and Person 3 (`offline-wallet/`) have not been executed** because those directories currently contain no code.

---

## 1. Execution Summary

- **Command:** `Set-Location security; python -m pytest`
- **Result:** **54 passed, 0 failed** (`1` upstream `StarletteDeprecationWarning` on `TestClient` with `httpx`).
- **Package Build & Clean-Target Import Verification:** Built `offlinecash_security-0.1.0-py3-none-any.whl` and imported `offlinecash_security` (`38` exported symbols in `__all__`) from an isolated install target.

---

## 2. Test Suite Breakdown (54 Tests Total)

### A. Unit & FastAPI Endpoint Tests (`25` tests in `security/tests/unit/`)

| Test File | Count | Controls Covered |
| :--- | :---: | :--- |
| `test_hashing.py` | 5 | Key-order canonical JSON, UTC timezone normalization, `float` rejection (`CanonicalizationError`), domain hash separation, `constant_time_equals` |
| `test_signatures.py` | 3 | Ed25519 keygen, `derive_key_id`, `repr()` redaction, sign/verify, invalid key length, invalid signature rejection |
| `test_keystore.py` | 4 | PBKDF2+AES-256-GCM encryption/signing, short passphrase rejection, key rotation (`ROTATED` verifies old, blocks new signing), revocation & expiry |
| `test_device.py` | 3 | Device registration, single-use challenge-response attestation, rooted device auto-quarantine, device revocation |
| `test_allowance.py` | 2 | Exact `max_tx_minor` / `max_total_minor` boundary spend, expired & over-cap rejection |
| `test_replay.py` | 2 | Fresh tx & nonce commit, duplicate replay rejection, future clock-skew & stale TTL rejection |
| `test_double_spend.py` | 2 | Continuous hash-chain `CLEAR`, missing predecessor `SUSPECT_HOLD`, `spend_seq` collision `DoubleSpendError` |
| `test_fraud.py` | 2 | Normal low-risk `ALLOW`, near-limit structuring/smurfing `CHALLENGE` |
| `test_audit_logger.py` | 1 | `GENESIS_HASH` linking, hash-chain verification (`verify_chain()`), recursive secret redaction |
| `test_fastapi_endpoints.py` | 1 | End-to-end `TestClient` workflow: key create, device register & attest, allowance issue, tx verify, `409` replay rejection, `require_signed_api_request`, `/audit/verify` |

*(Note: `test_hashing.py` has 4 tests? Wait—let's recount exact test functions from pytest output: `test_hashing.py` has **5**, `test_device.py` **3**, `test_keystore.py` **4**, `test_signatures.py` **3**, `test_allowance.py` **2**, `test_replay.py` **2**, `test_double_spend.py` **2**, `test_fraud.py` **2**, `test_audit_logger.py` **1**, `test_fastapi_endpoints.py` **1** -> `5+3+4+3+2+2+2+2+1+1 = 25`! Good thing we checked exact counts!)*

### B. Adversarial & Audit Regression Tests (`29` tests in `security/tests/adversarial/`)

| Test File | Count | Attack Simulations & Regression Scenarios |
| :--- | :---: | :--- |
| `test_crypto_tampering.py` | 6 | Amount tampering, signature bit-flip, cross-domain signature confusion, attacker key substitution, forged allowance cap inflation, keystore AES-GCM ciphertext tampering |
| `test_replay_and_rollback.py` | 3 | Exact tx replay, nonce reuse across new `tx_id`, monotonic `spend_seq` rollback, attestation challenge replay |
| `test_double_spend_attacks.py` | 4 | Dual-merchant offline `spend_seq` equivocation, `prev_tx_hash` chain fork, cumulative allowance overdraw across sequential txs, out-of-order sync `SUSPECT_HOLD` |
| `test_device_and_fraud_evasion.py` | 3 | Cloned device fingerprint mismatch auto-quarantine, repeated signature probing triggering `FAILURE_BURST` + `BLOCK_AND_QUARANTINE`, signed API body tampering (`401`) & replay (`409`) |
| `test_audit_tampering.py` | 3 | Direct SQLite audit field mutation detection, middle entry deletion detection, zero private-key/passphrase leakage in exceptions & audit logs |
| `test_audit_findings_regression.py` | 10 | Revoked device overwrite blocked, device key hijack blocked, concurrent duplicate tx thread-race safety, concurrent conflicting `spend_seq` thread-race safety, `create_security_app` fail-closed without passphrase, `X-Admin-Token` enforcement & query-string binding, `StrictInt`/whitespace/non-canonical base64url rejection, `ttl_seconds <= 0` fail-closed, conflicting epoch `allowance_id` detection, Person 1 & Person 3 integration interface contract check |

---

#### 3. Verification Gap Statement

- **Verified:** All 54 module-level unit, FastAPI router/dependency, concurrency, and adversarial tests inside `security/` pass.
- **Unverified:** End-to-end integration with Person 1’s ledger DB (`backend/`), Person 2’s UI (`frontend/`), and Person 3’s offline transport/sync queue (`offline-wallet/`). Full-system and production security certification cannot be claimed until cross-module integration and security testing are completed against all implemented modules.
