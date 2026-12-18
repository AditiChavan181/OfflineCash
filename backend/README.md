# Offline Cash Backend (Person 1)

Financial backend, immutable double-entry ledger, offline synchronization engine, and provider-independent banking integration for **Offline Cash**.

Integrates directly with Person 4's `offlinecash_security` package (`security/`) via a PostgreSQL-backed `SecurityStore` adapter (`SQLAlchemySecurityStore`) and persistent encrypted keystore (`PersistentKeyStore`), keeping cryptographic verification and double-entry financial settlement inside the same PostgreSQL ACID transaction.

---

## Architecture Overview

- **API Layer (`src/offlinecash_backend/api/v1/`)**: Versioned REST endpoints (`/api/v1/*`) with Pydantic v2 validation (`StrictInt` minor units, zero floats), JWT bearer access tokens + single-use refresh token rotation (`refresh_tokens`), RBAC (`USER`, `MERCHANT`, `ADMIN` — public `/auth/register` strictly disallows `ADMIN`), and Person 4 `require_signed_api_request` / `require_admin_access` enforcement.
- **Double-Entry Ledger (`services/ledger_service.py`)**: Immutable `journal_entries` and `ledger_lines` (`SUM(DEBIT) == SUM(CREDIT)` enforced per entry + PostgreSQL `prevent_ledger_mutation` trigger in migration `0001_initial_schema`). Corrections use offsetting `REVERSAL` entries rather than deleting or overwriting posted records. Deterministic wallet locking (`ORDER BY id FOR UPDATE`) prevents concurrent deadlocks and overdraws.
- **Security Bridge (`security_bridge/`)**:
  - `SQLAlchemySecurityStore`: Implements `offlinecash_security.storage.base.SecurityStore` over PostgreSQL tables (`sec_devices`, `sec_attestation_challenges`, `sec_seen_nonces`, `sec_spend_sequences`, `sec_offline_transactions`, `sec_security_failures`, `sec_audit_log`) using `pg_advisory_xact_lock` for linearizable hash-chained audit logging and epoch serialization.
  - `PersistentKeyStore`: Extends `EncryptedKeyStore` to persist encrypted issuer key blobs (`salt_hex`, `nonce_hex`, `ciphertext_hex`) and device public key metadata in `security_key_blobs` across process restarts, clearing uncommitted in-memory state if a DB transaction rolls back.
  - `BackendSecurityEngine`: Subclasses `SecurityEngine` so all Person 4 verification pipelines (`verify_and_record_transaction`, `verify_transaction_chain`, `DeviceSecurityManager`, `AllowanceManager`, `FraudDetector`, `AuditLogger`) run against PostgreSQL without modifying `security/`.
- **Offline Sync & Crash Recovery (`services/sync_service.py`)**:
  - Idempotent `SyncBatchModel` tracking and `tx_id` deduplication, with `OfflineAllowanceModel` `FOR UPDATE` locking and concurrency-safe idempotent retry handling.
  - Rejects unknown or inactive recipient wallets (`UNKNOWN_OR_INACTIVE_RECIPIENT`) before crediting funds or committing security markers.
  - Preserves `HELD_FOR_REVIEW` (`SUSPECT_HOLD`) and `CHALLENGED` (`FraudAction.CHALLENGE`) separately from `REJECTED` without settling funds.
  - Supports crash recovery (`POST /api/v1/admin/sync/recover`) and admin review/reversal endpoints.
- **Banking Integration & Reconciliation (`banking/`, `services/bank_service.py`, `services/reconciliation_service.py`)**:
  - Provider-independent `BankProvider` ABC with `MockBankProvider` sandbox (no real bank credentials or fake bank API claims).
  - Separate `wallet_transactions` history (`/api/v1/wallets/{wallet_id}/history`) and external `bank_transactions` history (`/api/v1/bank/history`).
  - Reconciliation engine detecting `MATCHED`, `MISMATCH_AMOUNT`, `MISMATCH_STATE`, `ORPHAN_BANK`, and `ORPHAN_WALLET`.

---

## Setup Instructions (Windows)

Run from the repository root (`OfflineCash/`):

```powershell
# 1. Install Person 4 security module (editable, without modifying security/)
python -m pip install --no-deps -e security

# 2. Install Person 1 backend and dev/test dependencies
python -m pip install -e backend[dev]
```

---

## PostgreSQL 18 Configuration

### Option A: Local PostgreSQL 18 (Windows Service `postgresql-x64-18`)
1. Confirm PostgreSQL 18 is running:
   ```powershell
   & "C:\Program Files\PostgreSQL\18\bin\pg_isready.exe" -h localhost -p 5432
   ```
2. Create an isolated role and databases (e.g., `offlinecash` and `offlinecash_test`) using `psql`:
   ```sql
   CREATE USER offlinecash WITH PASSWORD 'replace_with_strong_password';
   CREATE DATABASE offlinecash OWNER offlinecash;
   CREATE DATABASE offlinecash_test OWNER offlinecash;
   ```

### Option B: Docker Compose (if Docker Desktop is available)
From `backend/`:
```powershell
docker compose up -d postgres
```

---

## Environment Variables

Copy `backend\.env.example` to `backend\.env` (never commit `.env` or real secrets):

| Variable | Description |
| :--- | :--- |
| `OFFLINECASH_DATABASE_URL` | PostgreSQL DSN (`postgresql+psycopg://user:password@localhost:5432/offlinecash`). Non-PostgreSQL URLs are rejected outside tests. |
| `OFFLINECASH_JWT_SECRET_KEY` | Random secret (`>= 32` chars) used to sign JWT access and refresh tokens. |
| `OFFLINECASH_SEC_MASTER_PASSPHRASE` | Random passphrase (`>= 12` chars) used by `EncryptedKeyStore` (PBKDF2 + AES-256-GCM). |
| `OFFLINECASH_SEC_ADMIN_API_TOKEN` | Secret token enforced via `X-Admin-Token` on `/api/v1/admin/*` endpoints. |
| `OFFLINECASH_BANK_PROVIDER` | Banking adapter selector (`mock` sandbox default). |
| `OFFLINECASH_DEFAULT_CURRENCY` | Default ISO-4217 currency code (`INR`). |

---

## Migrations (Alembic)

From `backend/`:

```powershell
# Apply schema + PostgreSQL immutability triggers to configured database
python -m alembic upgrade head

# Inspect generated PostgreSQL DDL without connecting to a DB server
python -m alembic upgrade head --sql
```

---

## Application Startup

From `backend/` (with `.env` or environment variables loaded):

```powershell
python -m uvicorn offlinecash_backend.main:get_app --factory --host 0.0.0.0 --port 8000
```

- Health check: `GET http://localhost:8000/health`
- OpenAPI docs: `http://localhost:8000/docs`

> **Admin Bootstrap Note:** Public `POST /api/v1/auth/register` only allows `USER` and `MERCHANT` roles. Initial `ADMIN` accounts must be provisioned internally via `AuthService(settings).create_internal_user(..., role="ADMIN")`.

---

## API Endpoints (`/api/v1`)

- **Auth (`/api/v1/auth`)**:
  - `POST /register` — Register `USER` or `MERCHANT` account (returns access + refresh tokens)
  - `POST /login` — Authenticate and issue tokens
  - `POST /refresh` — Single-use refresh token rotation (replaying a rotated token revokes all active user refresh tokens)
  - `POST /logout` — Revoke a refresh token (`204 No Content`)
  - `GET /me` — Current authenticated user profile
- **Wallets (`/api/v1/wallets`)**:
  - `POST ""` — Create wallet
  - `GET /{wallet_id}` — Wallet details
  - `GET /{wallet_id}/balance` — `available_minor`, `reserved_minor`, `ledger_balance_minor`
  - `GET /{wallet_id}/history` — Wallet transaction history (separate from bank history)
- **Devices (`/api/v1/devices`)**:
  - `POST /register` — Register device Ed25519 key & hardware fingerprint hash (owner-checked)
  - `POST /{device_id}/attestation/challenge` — Issue single-use attestation challenge
  - `POST /attestation/verify` — Verify signed attestation response
- **Allowances (`/api/v1/allowances`)**:
  - `POST /reserve` *(JWT + `require_signed_api_request`)* — Atomically move `available_minor -> reserved_minor` and issue `SignedOfflineAllowance`
  - `GET /active?wallet_id=...` — List active offline allowances
  - `POST /{allowance_id}/release?force=false` — Release unused reserved funds back to `available_minor`
- **Transactions (`/api/v1/transactions`)**:
  - `POST /online` — Idempotent online wallet-to-wallet transfer
  - `POST /offline/sync` *(JWT + `require_signed_api_request`)* — Idempotent offline sync batch (`SignedOfflineTransaction` list)
  - `POST /offline/sync-compat` *(JWT + `require_signed_api_request`)* — Person 3 compatibility sync endpoint
  - `GET /{tx_id}` — Authoritative transaction status
- **Banking (`/api/v1/bank`)**:
  - `POST /accounts/link`, `GET /accounts`, `POST /deposit`, `POST /withdraw`, `POST /accounts/{id}/sync`
  - `GET /history` — External bank transaction history (separate from wallet history)
  - `POST /reconcile` *(Admin)*, `GET /reconciliation/exceptions` *(Admin)*
- **Admin (`/api/v1/admin`)** *(Admin JWT + `X-Admin-Token`)*:
  - `POST /devices/{device_id}/revoke`, `POST /keys/{kid}/rotate`, `POST /transactions/{tx_id}/resolve-review`, `POST /transactions/{tx_id}/reverse`, `POST /sync/recover`, `GET /audit/security/verify`, `GET /audit/security/entries`, `GET /audit/backend/entries`

---

## Person 3 (`offline-wallet/`) Integration Contract

- **Native sync (`POST /api/v1/transactions/offline/sync`)** accepts `OfflineSyncBatchRequest` (`batch_id`, `wallet_id`, `idempotency_key`, `transactions: list[SignedOfflineTransaction]`).
- **Compatibility sync (`POST /api/v1/transactions/offline/sync-compat`)** accepts Person 3's `SyncBatchRequest` shape (`batch_id`, `wallet_id`, `idempotency_key`, `transactions`), **requiring** each item's `metadata["signed_tx"]` to contain a valid serialized Person 4 `SignedOfflineTransaction`. Items missing cryptographic proof are rejected (`REJECTED`) and never settled.
- **Signed Device HTTP Headers (`require_signed_api_request`)**: `X-Device-Id`, `X-Wallet-Id`, `X-Device-Key-Id`, `X-Request-Timestamp` (UTC ISO-8601), `X-Request-Nonce` (`>= 8` chars), and `X-Request-Signature` (Ed25519 over domain `API_REQUEST` canonical JSON `{"method", "path", "device_id", "wallet_id", "timestamp", "nonce", "body_sha256"}` plus `"query"` when non-empty).
- **Authoritative Status Semantics**: `SETTLED` (double-entry ledger posted), `HELD_FOR_REVIEW` (`SUSPECT_HOLD` — missing predecessor `spend_seq`; sync earlier items first), `CHALLENGED` (fraud score threshold), `REJECTED` (crypto/replay/double-spend/unknown recipient failure), `REVERSED`.

---

## Test Commands

Run against the isolated test harness (from `backend/`):

```powershell
python -m pytest
```

Run against a live PostgreSQL 18 test database:

```powershell
$env:OFFLINECASH_TEST_DATABASE_URL = "postgresql+psycopg://offlinecash:password@localhost:5432/offlinecash_test"
python -m pytest
```

Verify Person 4's security module suite (from `security/`):

```powershell
python -m pytest
```

---

## Known Limitations & Remaining Integration Work

1. **Live PostgreSQL Execution Pending Credentials:** Migrations and tests have been verified via Alembic PostgreSQL DDL generation and the isolated SQLAlchemy test harness; running `alembic upgrade head` and `pytest` against a live PostgreSQL 18 database (`OFFLINECASH_TEST_DATABASE_URL`) is pending database credentials.
2. **Mock Banking Sandbox Only:** Only `MockBankProvider` is implemented; production banking requires an authorized banking partner adapter and webhook signature verification.
3. **No Background Expiry Worker:** Expired offline allowances are released via `POST /api/v1/allowances/{id}/release` rather than an automatic background scheduler.
4. **Cross-Team E2E Testing Pending:** Live integration testing against Person 2 (`frontend/`) and Person 3 (`offline-wallet/`) remains to be executed.
