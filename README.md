# OfflineCash — Offline-First Digital Payment System

OfflineCash is a web-based, offline-first digital payment system designed to support bounded offline peer-to-peer and merchant payments when internet connectivity is unavailable, with authoritative cryptographic verification and double-entry ledger settlement upon reconnection.

---

## Architecture Overview

```text
┌────────────────────────────┐
│        frontend/           │  React 19 + TypeScript + Vite PWA (http://localhost:5173)
│  UI, Auth, QR/SMS Scanner  │
└──────┬──────────────┬──────┘
       │ /api/v1/*    │ /wallet/v1/*
       ▼              ▼
┌──────────────┐   ┌────────────────────────────────────────────────────────┐
│   backend/   │   │          integration/wallet_agent.py (Port 8001)       │
│  FastAPI     │   │  Local Device Boundary (no private keys in browser)    │
│  (Port 8000) │   ├─────────────────────────┬──────────────────────────────┤
│              │   │     offline-wallet/     │      integration/            │
│  Double-     │◄──┤  WalletEngine (SQLite)  │  OfflineSecurityAdapter      │
│  Entry       │   │  Allowances, Queues,    │  (LocalPersistentKeyStore)   │
│  Ledger &    │   │  Sync & Recovery        │  HttpBackendAdapter          │
│  Sync Engine │   └─────────────────────────┴──────────────────────────────┘
└──────┬───────┘                                      │
       │                                              │
       ▼                                              ▼
┌──────────────────────────────────────────────────────────┐
│                        security/                         │
│  offlinecash_security: Ed25519, PBKDF2 + AES-256-GCM,    │
│  ReplayGuard, DoubleSpendDetector, FraudDetector, Audit  │
└──────────────────────────────────────────────────────────┘
```

### Key Architectural Guarantees
- **Authoritative Settlement Boundary**: Local acceptance (`PROVISIONAL` / `OFFLINE_ACCEPTED`) is never final settlement. Only backend verification + double-entry ledger posting transitions transactions to `SETTLED`.
- **Unspendable Provisional Incoming Funds**: Incoming offline payments remain in `total_incoming_provisional` until backend synchronization settles them.
- **Private Key Isolation**: Device Ed25519 private keys are generated and stored encrypted (PBKDF2-HMAC-SHA256 + AES-256-GCM) inside the local device wallet agent's `LocalPersistentKeyStore` (`integration/security_adapter.py`). They are never exposed to the browser frontend (`localStorage` / `sessionStorage`) or transmitted to the backend.
- **Decimal-Safe Monetary Math**: Backend and security modules strictly use integer minor units (`StrictInt` / `BigInteger`); `offline-wallet` uses `Decimal` (`2` decimal places, rejecting `float`); frontend uses integer minor-unit math (`utils/money.ts`).

---

## Module Responsibilities

1. **`frontend/`**: React 19 PWA UI for authentication (`/api/v1/auth/*`), authoritative backend balance & funding, offline allowance reservation, QR code generation & camera/manual scanning (`jsqr` / `qrcode`), `OC1:` SMS voucher export/import, sync status, conflict/rejection inspection, and offline simulation toggle.
2. **`backend/`**: FastAPI server (`/api/v1/*`) with JWT + rotating single-use refresh tokens, immutable double-entry ledger (`journal_entries` / `ledger_lines`), `MockBankProvider` sandbox, idempotent offline sync (`/transactions/offline/sync` and `/transactions/offline/sync-compat`), crash recovery, and PostgreSQL persistence via `SQLAlchemySecurityStore` + `PersistentKeyStore`.
3. **`offline-wallet/`**: Independent SQLite-backed `WalletEngine` managing local wallet balances, offline allowance allocations, 12-state transaction lifecycle, durable delivery/sync/validation retry queues, and crash recovery.
4. **`security/`**: `offlinecash_security` package providing canonical domain-separated SHA-256 hashing, Ed25519 signatures, AES-256-GCM encrypted keystore, device registration & challenge-response attestation, signed offline allowance certificates, replay protection, double-spend hash-chain checks, fraud scoring, and hash-chained audit logging.
5. **`integration/`**: Concrete adapters bridging the four modules without rewriting them:
   - `integration/security_adapter.py`: `OfflineSecurityAdapter` (`SecurityInterface`) & `LocalPersistentKeyStore`
   - `integration/backend_adapter.py`: `HttpBackendAdapter` (`BackendInterface`)
   - `integration/communication_adapter.py`: `WebCommunicationAdapter` (`CommunicationInterface`) for QR & `OC1:` SMS
   - `integration/wallet_agent.py`: Local device FastAPI bridge (`/wallet/v1/*`) connecting `frontend/` to `WalletEngine`

---

## Prerequisites

- **Python 3.11+** (verified on Python **3.13.2**)
- **Node.js 22+** & **npm 10+** (verified on Node `v22.14.0`, npm `10.9.2`)
- **PostgreSQL 18** (or Docker Compose for PostgreSQL; SQLite is supported only in test mode / local wallet storage)

---

## Environment Setup

1. Review `.env.example` at the repository root, `backend/.env.example`, and `frontend/.env.example`.
2. Create `backend/.env` from `backend/.env.example` and replace placeholder secrets:
   - `OFFLINECASH_DATABASE_URL`
   - `OFFLINECASH_JWT_SECRET_KEY` (>= 32 chars)
   - `OFFLINECASH_SEC_MASTER_PASSPHRASE` (>= 12 chars)
   - `OFFLINECASH_SEC_ADMIN_API_TOKEN`
3. Create `frontend/.env` from `frontend/.env.example` (defaults to `VITE_API_MODE=http`, `VITE_API_BASE_URL=http://127.0.0.1:8000`, `VITE_WALLET_BASE_URL=http://127.0.0.1:8001`).

Never commit `.env` files or real secrets.

---

## Database Setup

### PostgreSQL (Backend Ledger)

Using local PostgreSQL 18 or `docker compose up -d postgres` in `backend/`:

```sql
CREATE USER offlinecash WITH PASSWORD 'replace_with_strong_password';
CREATE DATABASE offlinecash OWNER offlinecash;
CREATE DATABASE offlinecash_test OWNER offlinecash;
```

Run Alembic migrations from `backend/`:

```powershell
cd backend
python -m alembic upgrade head
```

### Local Wallet SQLite Databases

`offline-wallet` and the local device keystore automatically initialize their SQLite schemas (`wallet.db` and `wallet_security.db`) in `.local_wallet_data/` on startup.

---

## Installation Commands

From the repository root (`OfflineCash/`):

```powershell
# 1. Install security module
python -m pip install --no-deps -e security

# 2. Install backend module and dev dependencies
python -m pip install -e backend[dev]

# 3. Install offline-wallet dependencies
python -m pip install -r offline-wallet/requirements.txt

# 4. Install frontend dependencies
cd frontend
npm install
cd ..
```

---

## Running the Application Locally

Start three terminals from the repository root (`OfflineCash/`):

### Terminal 1 — Backend API (Port 8000)

```powershell
cd backend
$env:PYTHONPATH = "src;..\security\src"
python -m uvicorn offlinecash_backend.main:get_app --factory --host 127.0.0.1 --port 8000
```

### Terminal 2 — Local Device Wallet Agent (Port 8001)

```powershell
$env:PYTHONPATH = ".;backend\src;offline-wallet;security\src"
python -m uvicorn integration.wallet_agent:get_app --factory --host 127.0.0.1 --port 8001
```

### Terminal 3 — Frontend PWA (Port 5173)

```powershell
cd frontend
npm run dev
```

Open `http://127.0.0.1:5173` in your browser.

---

## Running Tests

### 1. Offline Wallet (29 unit/validation tests — uses module test doubles)

```powershell
cd offline-wallet
python -m pytest -v --basetemp=.pytest_tmp
```

### 2. Security Module (54 unit & adversarial tests — real cryptography)

```powershell
cd security
$env:PYTHONPATH = "src;tests"
python -m pytest -v --basetemp=.pytest_tmp
```

### 3. Backend Module (12 integration tests — uses real SecurityEngine against SQLite or PostgreSQL)

```powershell
cd backend
$env:PYTHONPATH = "src;tests;..\security\src"
python -m pytest -v --basetemp=.pytest_tmp
```

### 4. Full-Stack E2E Integration Tests (real Backend + WalletEngine + SecurityEngine + CommunicationAdapter)

```powershell
$env:PYTHONPATH = ".;backend\src;offline-wallet;security\src"
python -m pytest integration/tests/test_e2e_integration.py -v --basetemp=.pytest_tmp
```

### 5. Frontend Tests, Typecheck & Production Build (Mocked/stubbed service boundary in Vitest)

```powershell
cd frontend
npm test
npm run typecheck
npm run build
```

---

## Current Limitations

- **Web Browser Transport Limits**: Standard web browsers cannot act as Bluetooth GATT servers or host NFC card emulation; `BLUETOOTH` and `NFC` channels display an explicit browser-limitation notice and export the signed envelope JSON for manual relay. `QR` and `OC1:` `SMS` payloads are supported in web browsers.
- **Sandbox Banking Only**: Backend banking uses `MockBankProvider`; real bank rails require a production `BankProvider` adapter.
- **Single-Device Local Wallet Agent**: In local web development, the wallet agent (`port 8001`) stores one local SQLite wallet database per agent instance. Multi-user testing in one browser requires either separate wallet agent instances/DB paths or using the E2E integration harness.
- **Software-Only Key Encryption**: `EncryptedKeyStore` uses PBKDF2-HMAC-SHA256 + AES-256-GCM in software rather than hardware HSM / StrongBox / Secure Enclave.
- **Air-Gapped Cross-Device Double-Spend**: Without hardware monotonic counters, software cryptography cannot prevent an attacker from cloning a local device state before syncing, though the backend guarantees deterministic detection and rejection upon sync.
- **PostgreSQL Runtime Verification**: PostgreSQL DDL/migrations are validated, while local runs without a running PostgreSQL server default to SQLite in test mode (`allow_non_postgres_for_tests=True`). Production deployments must run against PostgreSQL 18.
