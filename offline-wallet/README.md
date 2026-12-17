# Offline Cash — Offline Wallet Engine

Core offline-first wallet engine for **Offline Cash**. Manages local wallet state, authorised offline spending allowances, outgoing and incoming offline transactions, persistent queuing, duplicate and conflict handling, synchronization preparation/reconciliation, and crash recovery using Python 3, SQLite, and Pydantic.

> **Scope Boundary:** This module implements **only** the offline wallet engine. UI components, REST APIs/backend services, cryptographic algorithms/key generation, and QR/Bluetooth/NFC/SMS transport protocols are intentionally excluded and represented as explicit integration contracts.

---

## Table of Contents

1. [Installation & Execution](#installation--execution)
2. [Module Structure](#module-structure)
3. [Public `WalletEngine` API Reference](#public-walletengine-api-reference)
4. [Integration Contracts](#integration-contracts)
5. [Transaction Payload Structures & Canonical Hash](#transaction-payload-structures--canonical-hash)
6. [Transaction Lifecycle & Financial Invariants](#transaction-lifecycle--financial-invariants)
7. [SQLite Schema](#sqlite-schema)
8. [Running Tests](#running-tests)

---

## Installation & Execution

### Prerequisites
- Python **3.10+** (verified on Python **3.13.2**)
- SQLite 3 (bundled with Python standard library)

### Setup

From the `offline-wallet/` directory:

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

Runtime dependency in [`requirements.txt`](requirements.txt):
- `pydantic>=2.0.0,<3.0.0` (data validation)
- `pytest>=8.0.0` (test execution)

### Basic Initialization & Usage

```python
from decimal import Decimal
from offline_wallet import WalletEngine
from offline_wallet.models import TransportChannel

# Inject concrete implementations provided by the Security, Backend, and Communication modules
engine = WalletEngine(
    db_path="local_wallet.db",
    security=security_impl,          # implements SecurityInterface (required)
    backend=backend_impl,            # implements BackendInterface (optional while offline)
    communication=comm_impl,         # implements CommunicationInterface (optional)
    allow_simulated_allowances=True, # set False in production
)

with engine:
    wallet = engine.create_wallet("WALLET_ADITI", currency="INR", owner_id="aditi", device_id="DEV_ADITI")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("800.00"))

    result = engine.create_outgoing_transaction(
        sender_wallet_id="WALLET_ADITI",
        receiver_wallet_id="WALLET_RAHUL",
        amount=Decimal("300.00"),
        currency="INR",
        description="Coffee",
        transport_channel=TransportChannel.QR,
    )
    envelope = engine.prepare_outgoing_envelope(result.transaction.transaction_id)
```

---

## Module Structure

```text
offline-wallet/
├── offline_wallet/
│   ├── __init__.py
│   ├── exceptions.py
│   ├── core/
│   │   ├── wallet_engine.py          # Primary facade & frontend-callable service API
│   │   ├── balance_manager.py        # Atomic balance reservation, settlement & invariant checks
│   │   ├── transaction_manager.py    # 12-state lifecycle state machine & audit history
│   │   └── allowance_manager.py      # Authorised offline allowance tracking & allocation
│   ├── models/
│   │   ├── _money.py                 # Exact Decimal monetary validation & UTC helpers
│   │   ├── wallet.py                 # WalletState, CreateWalletRequest, WalletStatus
│   │   ├── transaction.py            # TransactionRecord, TransactionStatus, audit models
│   │   ├── allowance.py              # OfflineAllowance, GrantAllowanceRequest
│   │   └── sync.py                   # SyncQueueItem, SyncStatusSummary, RecoveryReport
│   ├── database/
│   │   ├── connection.py             # SQLite WAL + FULL sync + BEGIN IMMEDIATE transactions
│   │   ├── schema.py                 # DDL for all 5 core tables & indexes
│   │   └── repositories/
│   │       ├── wallet_repository.py
│   │       ├── allowance_repository.py
│   │       ├── transaction_repository.py
│   │       └── sync_queue_repository.py
│   ├── services/
│   │   ├── outgoing_processor.py     # Validation, atomic reserve, signing, rollback, delivery
│   │   ├── incoming_processor.py     # Deduplication, verification, provisional storage
│   │   ├── transaction_queue.py      # Durable delivery/sync/validation queue with retries
│   │   ├── sync_manager.py           # Idempotent sync batch preparation & reconciliation
│   │   └── recovery_manager.py       # Startup crash recovery & consistency checks
│   └── integrations/
│       ├── security_interface.py     # SecurityInterface ABC & security DTOs
│       ├── backend_interface.py      # BackendInterface ABC & sync/reconciliation DTOs
│       └── communication_interface.py# CommunicationInterface ABC & transport DTOs
├── tests/
│   ├── conftest.py                   # Test doubles for unavailable external modules
│   ├── test_allowance_and_outgoing.py
│   ├── test_incoming_and_lifecycle.py
│   └── test_sync_and_recovery.py
├── .gitignore
├── pytest.ini
├── requirements.txt
└── README.md
```

---

## Public `WalletEngine` API Reference

Defined in [`offline_wallet/core/wallet_engine.py`](offline_wallet/core/wallet_engine.py). All monetary inputs must be `Decimal`, `int`, or numeric `str` (up to 2 decimal places; `float` is rejected).

### Lifecycle & Initialization

| Method / Property | Signature & Return Type | Description |
|---|---|---|
| `__init__` | `(*, db_path: str \| Path = "offline_wallet.db", security: SecurityInterface, backend: Optional[BackendInterface] = None, communication: Optional[CommunicationInterface] = None, allow_simulated_allowances: bool = True, max_single_incoming_amount: Optional[Decimal] = None)` | Initializes SQLite schema, repositories, managers, and service processors. |
| `db` (property) | `-> DatabaseConnectionManager` | Exposes the underlying SQLite connection manager. |
| `close` | `() -> None` | Closes all managed SQLite connections (also invoked automatically via `with WalletEngine(...) as engine:`). |

### Wallet & Allowance Management

| Method | Signature & Return Type | Description |
|---|---|---|
| `create_wallet` | `(wallet_id: str, *, currency: str = "INR", owner_id: Optional[str] = None, device_id: Optional[str] = None) -> WalletState` | Creates and persists a new local wallet (`WalletAlreadyExistsError` on duplicate ID). |
| `get_wallet_state` | `(wallet_id: str) -> WalletState` | Returns full balance breakdown (`authorised_offline_allowance`, `available_offline_balance`, `total_offline_spending`, `total_incoming_provisional`, `total_outgoing_pending`, settled totals, `last_sync_at`). |
| `get_available_allowance` | `(wallet_id: str, *, now: Optional[datetime] = None) -> Decimal` | Returns remaining spendable offline allowance, excluding expired allowances. |
| `list_allowances` | `(wallet_id: str) -> list[OfflineAllowance]` | Lists all offline allowances registered for the wallet. |
| `grant_offline_allowance` | `(payload: GrantAllowanceRequest \| AuthorisedAllowancePayload, *, now: Optional[datetime] = None) -> OfflineAllowance` | Verifies authenticity via `SecurityInterface.verify_allowance_authenticity` (unless `is_simulated=True` when enabled), registers idempotently by `allowance_id`, and credits `available_offline_balance`. |
| `grant_simulated_allowance` | `(wallet_id: str, amount: Decimal \| int \| str, *, currency: str = "INR", allowance_id: Optional[str] = None, expires_at: Optional[datetime] = None, issuer_reference: str = "SIMULATED_BACKEND", now: Optional[datetime] = None) -> OfflineAllowance` | Convenience helper for prototype/testing to register a simulated authorised offline allowance. |

### Outgoing Transactions & Delivery

| Method | Signature & Return Type | Description |
|---|---|---|
| `create_outgoing_transaction` | `(sender_wallet_id: str, receiver_wallet_id: str, amount: Decimal \| int \| str, *, currency: str = "INR", description: Optional[str] = None, expires_at: Optional[datetime] = None, ttl_seconds: Optional[int] = None, transport_channel: TransportChannel = TransportChannel.UNKNOWN, idempotency_key: Optional[str] = None, metadata: Optional[dict[str, Any]] = None, now: Optional[datetime] = None) -> OutgoingTransactionResult` | Atomically reserves allowance (`CREATED`), invokes `SecurityInterface.sign_transaction`, transitions to `SIGNED` and queues for delivery/sync. Rolls back allowance and records `REJECTED` if signing fails. Default TTL is 24 hours if neither `expires_at` nor `ttl_seconds` is provided. |
| `prepare_outgoing_envelope` | `(transaction_id: str, *, channel: Optional[TransportChannel] = None, now: Optional[datetime] = None) -> OutgoingTransportEnvelope` | Exports a signed, non-expired outgoing transaction into a transport-ready envelope. |
| `deliver_outgoing_transaction` | `(transaction_id: str, *, channel: Optional[TransportChannel] = None, now: Optional[datetime] = None) -> TransactionRecord` | Prepares the envelope, calls `CommunicationInterface.send_transaction`, and records the resulting `DeliveryReceipt`. |
| `record_delivery_receipt` | `(receipt: DeliveryReceipt, *, now: Optional[datetime] = None) -> TransactionRecord` | Transitions `SIGNED -> DELIVERED` on success or records delivery failure/retry backoff in the queue. |

### Incoming Transactions

| Method | Signature & Return Type | Description |
|---|---|---|
| `process_incoming_transaction` | `(wallet_id: str, payload: IncomingTransportPayload \| dict[str, Any], *, now: Optional[datetime] = None) -> IncomingTransactionResult` | Deduplicates by `transaction_id`, validates fields/currency/hash/expiry, verifies signature via `SecurityInterface.verify_transaction_signature`, and stores verified transactions as `PROVISIONAL` (never spendable). |
| `confirm_incoming_transaction` | `(wallet_id: str, transaction_id: str, *, now: Optional[datetime] = None) -> TransactionRecord` | Locally confirms a `PROVISIONAL` incoming transaction as `OFFLINE_ACCEPTED` (or marks `EXPIRED` if past expiry). |
| `reject_incoming_transaction` | `(wallet_id: str, transaction_id: str, *, reason: str = "Rejected locally by receiver") -> TransactionRecord` | Rejects a provisional incoming transaction locally and clears its provisional balance. |

### Queries & Lifecycle Inspection

| Method | Signature & Return Type | Description |
|---|---|---|
| `get_transaction_history` | `(wallet_id: str, *, statuses: Optional[set[TransactionStatus]] = None, direction: Optional[TransactionDirection] = None, limit: Optional[int] = None) -> list[TransactionRecord]` | Lists transactions for a wallet ordered newest-first, with optional filters. |
| `get_pending_transactions` | `(wallet_id: str) -> list[TransactionRecord]` | Lists all non-terminal (`CREATED`, `SIGNED`, `DELIVERED`, `PROVISIONAL`, `OFFLINE_ACCEPTED`, `SYNC_PENDING`, `VALIDATED`, `SETTLEMENT_PENDING`, `DISPUTED`) transactions. |
| `get_transaction_details` | `(transaction_id: str) -> TransactionDetail` | Returns the `TransactionRecord` alongside its ordered `status_history` audit trail. |
| `get_queue_items` | `(wallet_id: str) -> list[SyncQueueItem]` | Lists persistent `DELIVERY`, `SYNC`, and `BACKEND_VALIDATION` queue items for a wallet. |
| `transition_transaction_status` | `(transaction_id: str, target_status: TransactionStatus, *, reason: Optional[str] = None, actor: str = "WALLET_ENGINE") -> TransactionRecord` | Applies an explicit status transition subject to `VALID_TRANSITIONS` state machine rules. |

### Synchronization & Reconciliation

| Method | Signature & Return Type | Description |
|---|---|---|
| `get_sync_status` | `(wallet_id: str) -> SyncStatusSummary` | Summarizes `last_sync_at` and counts for pending delivery, pending sync, submitted, failed sync, awaiting validation, incoming provisional, and disputed transactions. |
| `prepare_sync_batch` | `(wallet_id: str, *, batch_id: Optional[str] = None, max_items: int = 100, ignore_backoff: bool = False, now: Optional[datetime] = None) -> Optional[SyncBatchRequest]` | Marks eligible items `SYNC_PENDING` and exports an idempotent `SyncBatchRequest`. Returns `None` when nothing is due. |
| `synchronize` | `(wallet_id: str, *, ignore_backoff: bool = True, max_items: int = 100, now: Optional[datetime] = None) -> Optional[SyncBatchResponse]` | Recovers any previously `SUBMITTED`/`FAILED` batches via `fetch_sync_status`, prepares and submits due transactions via `submit_sync_batch`, and reconciles the response. |
| `reconcile_sync_response` | `(response: SyncBatchResponse, *, now: Optional[datetime] = None) -> list[TransactionRecord]` | Atomically applies authoritative backend decisions (`VALIDATED`, `SETTLEMENT_PENDING`, `SETTLED`, `REJECTED`, `DISPUTED`, `EXPIRED`) and any `new_allowances`. |
| `sync_allowances_from_backend` | `(wallet_id: str, *, now: Optional[datetime] = None) -> list[OfflineAllowance]` | Pulls new allowances from `BackendInterface.fetch_authorised_allowances` and registers them. |

### Recovery & Consistency

| Method | Signature & Return Type | Description |
|---|---|---|
| `recover_wallet` | `(wallet_id: str, *, now: Optional[datetime] = None) -> RecoveryReport` | Expires due allowances and expired `PROVISIONAL` incoming transactions, rolls back unsigned `CREATED` outgoing transactions, resets stuck `IN_PROGRESS` queue items to `PENDING`, and verifies wallet invariants. |
| `verify_wallet_consistency` | `(wallet_id: str) -> list[str]` | Verifies wallet balance counters against allowance and transaction ledger sums (empty list indicates zero discrepancies). |

---

## Integration Contracts

All contracts reside in `offline_wallet/integrations/` and are exported from [`offline_wallet/integrations/__init__.py`](offline_wallet/integrations/__init__.py).

### 1. Security Developer — `SecurityInterface`
File: [`offline_wallet/integrations/security_interface.py`](offline_wallet/integrations/security_interface.py)

| Method | Input | Return | Contract Expectations |
|---|---|---|---|
| `sign_transaction` | `SignatureRequest` | `SignedTransactionPayload` | Sign `payload_hash` (and/or canonical fields) with the device key. Raise an exception on failure; returning empty `signature` or mismatched `transaction_id` also triggers `SigningError` and atomic rollback. |
| `verify_transaction_signature` | `VerificationRequest` | `VerificationResult` | Verify incoming `signature` against `payload_hash` and sender identity. Return `VerificationResult(is_valid=True, verified_device_id=...)` or `VerificationResult(is_valid=False, reason=...)`. |
| `verify_device_identity` | `wallet_id: str, device_id: str` | `bool` | Confirm whether `device_id` is authorised for `wallet_id`. |
| `verify_allowance_authenticity` | `allowance_id: str, wallet_id: str, amount: Decimal, currency: str, security_proof: Optional[str]` | `AllowanceVerificationResult` | Verify backend-signed proof on `AuthorisedAllowancePayload` before non-simulated allowance registration. |

### 2. Backend Developer — `BackendInterface`
File: [`offline_wallet/integrations/backend_interface.py`](offline_wallet/integrations/backend_interface.py)

| Method | Input | Return | Contract Expectations |
|---|---|---|---|
| `submit_sync_batch` | `SyncBatchRequest` | `SyncBatchResponse` | Must treat `batch.batch_id` / `batch.idempotency_key` and each `SyncTransactionItem.transaction_id` as idempotency keys. Return authoritative per-transaction `ReconciliationItem` outcomes and optional `new_allowances`. |
| `fetch_sync_status` | `wallet_id: str, batch_id: str` | `Optional[SyncBatchResponse]` | Used during retry/recovery when a network drop occurs after sending a batch. Return the previously computed `SyncBatchResponse` if processed, or `None` if never received. |
| `fetch_authorised_allowances` | `wallet_id: str` | `list[AuthorisedAllowancePayload]` | Return authorised offline spending allowances issued for `wallet_id`. |

**`ReconciliationStatus` values:** `VALIDATED`, `SETTLEMENT_PENDING`, `SETTLED`, `REJECTED`, `DISPUTED`, `EXPIRED`.  
When `status == REJECTED` on an outgoing transaction, set `ReconciliationItem.release_allowance` (`True` by default) to indicate whether the wallet may restore the local unspent allowance reservation.

### 3. Communication Developer — `CommunicationInterface`
File: [`offline_wallet/integrations/communication_interface.py`](offline_wallet/integrations/communication_interface.py)

| Direction | Flow | Contract Types |
|---|---|---|
| **Outgoing** | Call `engine.prepare_outgoing_envelope(transaction_id)` or implement `CommunicationInterface.send_transaction(envelope)` | Receives `OutgoingTransportEnvelope` (`channel`: `QR`, `BLUETOOTH`, `NFC`, `SMS`, `UNKNOWN`) and returns `DeliveryReceipt(transaction_id, channel, delivered, delivered_at, failure_reason)`. Pass asynchronous receipts to `engine.record_delivery_receipt(receipt)`. |
| **Incoming** | Transport parses QR/BLE/NFC/SMS payload and calls `engine.process_incoming_transaction(wallet_id, payload)` | Accepts `IncomingTransportPayload` or raw `dict` matching its fields; returns `IncomingTransactionResult`. |

---

## Transaction Payload Structures & Canonical Hash

### Canonical `payload_hash` Computation
Computed by [`compute_payload_hash`](offline_wallet/core/transaction_manager.py) as the lowercase hexadecimal **SHA-256** digest of compact sorted JSON (`sort_keys=True, separators=(",", ":")`) with UTF-8 encoding over:

```json
{
  "amount": "300.00",
  "created_at": "2026-12-17T16:00:00+00:00",
  "currency": "INR",
  "expires_at": "2026-12-18T16:00:00+00:00",
  "receiver_wallet_id": "WALLET_RAHUL",
  "sender_wallet_id": "WALLET_ADITI",
  "transaction_id": "TXN-..."
}
```

- Monetary amounts are formatted as 2-decimal strings (`"300.00"`).
- `currency` is uppercased.
- `created_at` and `expires_at` are ISO-8601 UTC strings (or `null` when `expires_at` is `None`).

### Outgoing / Incoming Transport Envelope (`OutgoingTransportEnvelope` & `IncomingTransportPayload`)

```json
{
  "transaction_id": "TXN-9F2C...",
  "sender_wallet_id": "WALLET_ADITI",
  "receiver_wallet_id": "WALLET_RAHUL",
  "amount": "300.00",
  "currency": "INR",
  "description": "Lunch split",
  "signature": "<security-module-signature>",
  "signer_device_id": "DEV_ADITI",
  "payload_hash": "<sha256-hex-digest>",
  "created_at": "2026-12-17T16:00:00+00:00",
  "signed_at": "2026-12-17T16:00:01+00:00",
  "expires_at": "2026-12-18T16:00:00+00:00",
  "channel": "QR",
  "metadata": {}
}
```

- In `IncomingTransportPayload`, `description`, `signer_device_id`, `payload_hash`, `signed_at`, `expires_at` are optional; `channel` defaults to `"UNKNOWN"` and `metadata` defaults to `{}`. If `payload_hash` is provided, the engine validates it against `compute_payload_hash(...)`.

### Backend Synchronization Batch (`SyncBatchRequest` & `SyncBatchResponse`)

`SyncBatchRequest`:
- `batch_id: str`
- `wallet_id: str`
- `idempotency_key: str`
- `submitted_at: datetime` (UTC)
- `transactions: list[SyncTransactionItem]` (`transaction_id`, `idempotency_key`, `direction`, `sender_wallet_id`, `receiver_wallet_id`, `amount`, `currency`, `status`, `signature`, `signer_device_id`, `payload_hash`, `created_at`, `signed_at`, `delivered_at`, `expires_at`, `metadata`)

`SyncBatchResponse`:
- `batch_id: str`
- `wallet_id: str`
- `processed_at: datetime` (UTC)
- `results: list[ReconciliationItem]` (`transaction_id`, `status`, `backend_reference`, `reason`, `release_allowance`, `settled_at`)
- `new_allowances: list[AuthorisedAllowancePayload]`

---

## Transaction Lifecycle & Financial Invariants

Shared statuses (`TransactionStatus`):
`CREATED`, `SIGNED`, `DELIVERED`, `PROVISIONAL`, `OFFLINE_ACCEPTED`, `SYNC_PENDING`, `VALIDATED`, `SETTLEMENT_PENDING`, `SETTLED`, `REJECTED`, `EXPIRED`, `DISPUTED`.

Key invariants:
- Outgoing transactions start in `CREATED` (allowance reserved atomically via `BEGIN IMMEDIATE`), move to `SIGNED` only after `SecurityInterface.sign_transaction` succeeds, or roll back to `REJECTED` (preserving the record and releasing the reserved allowance) on signing failure.
- Incoming transactions require structural, expiry, and `SecurityInterface.verify_transaction_signature` validation before entering `PROVISIONAL`, then `OFFLINE_ACCEPTED` on local confirmation. Provisional funds are never spendable offline.
- Only authoritative backend reconciliation (`ReconciliationItem`) can transition a transaction to `SETTLED`.
- `SETTLED`, `REJECTED`, and `EXPIRED` are terminal states (`SETTLED -> CREATED` and `REJECTED -> SETTLED` raise `InvalidStatusTransitionError`).
- Every status transition appends an immutable row to `transaction_status_history`.
- **Scope Note on Double-Spend Prevention:** SQLite `BEGIN IMMEDIATE` serializes concurrent local spending on the same device, but SQLite alone cannot prevent cross-device cloning or out-of-band double-spending; authoritative allowance issuance and ledger settlement remain the responsibility of the Backend and Security modules.

---

## SQLite Schema

Defined in [`offline_wallet/database/schema.py`](offline_wallet/database/schema.py):

1. **`wallets`**: Local wallet metadata, separated balance counters, `status` (`ACTIVE`/`SUSPENDED`/`LOCKED`), `last_sync_at`, optimistic `version`, `created_at`, `updated_at`.
2. **`offline_allowances`**: Authorised offline allowances (`allowance_id` PK, `wallet_id` FK, `currency`, `authorised_amount`, `remaining_amount`, `status`, `issuer_reference`, `security_proof`, `is_simulated`, `issued_at`, `expires_at`).
3. **`transactions`**: Financial ledger (`transaction_id` PK, `idempotency_key` UNIQUE, `wallet_id` FK, `direction`, `sender_wallet_id`, `receiver_wallet_id`, `amount`, `currency`, `status`, `allowance_id` FK, `allowance_allocations_json`, `transport_channel`, `payload_hash`, `signature`, `signer_device_id`, timestamps). Records are never deleted on failure.
4. **`transaction_status_history`**: Immutable append-only audit trail (`history_id` PK, `transaction_id` FK, `from_status`, `to_status`, `reason`, `actor`, `metadata_json`, `created_at`).
5. **`synchronization_queue`**: Persistent work queue (`UNIQUE(transaction_id, queue_type)` for `DELIVERY`, `SYNC`, `BACKEND_VALIDATION`), `queue_status`, `priority`, `retry_count`, `max_retries`, `next_retry_at`, `last_attempt_at`, `last_error`, `submission_batch_id`.

---

## Running Tests

The test suite uses test doubles in [`tests/conftest.py`](tests/conftest.py) (`FakeSecurityModule`, `FakeBackendModule`, `FakeCommunicationModule`) for unavailable external modules:

```bash
pytest -v --basetemp=.pytest_tmp
```
