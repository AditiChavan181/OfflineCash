"""Local Device Wallet Agent FastAPI service bridging frontend (/wallet/v1/*) to WalletEngine.

This process represents the user's local device boundary:
- Holds the local SQLite wallet database (`offline-wallet`)
- Holds the device's AES-256-GCM encrypted Ed25519 private key (`LocalPersistentKeyStore`)
- Never exposes private keys to either the browser frontend or the backend ledger server
- Syncs with the authoritative backend (`/api/v1/*`) via `HttpBackendAdapter`
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
import os
from pathlib import Path
import secrets
import sys
from typing import Any, Optional
import uuid

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
for extra in (ROOT_DIR / "offline-wallet", ROOT_DIR / "security" / "src"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from offline_wallet import WalletEngine  # noqa: E402
from offline_wallet.exceptions import (  # noqa: E402
    ConflictError,
    InsufficientAllowanceError,
    OfflineWalletError,
    SyncError,
    ValidationError,
    WalletNotFoundError,
)
from offline_wallet.integrations.communication_interface import (  # noqa: E402
    DeliveryReceipt,
    IncomingTransportPayload,
)
from offline_wallet.models.transaction import (  # noqa: E402
    TransactionDirection,
    TransactionStatus,
    TransportChannel,
)
from offlinecash_security.config import SecuritySettings  # noqa: E402
from offlinecash_security.exceptions import SecurityError  # noqa: E402

from integration.backend_adapter import BackendHttpError, HttpBackendAdapter  # noqa: E402
from integration.communication_adapter import WebCommunicationAdapter  # noqa: E402
from integration.security_adapter import OfflineSecurityAdapter  # noqa: E402


class SessionBindRequest(BaseModel):
    access_token: str = Field(min_length=10)
    refresh_token: Optional[str] = None
    backend_url: Optional[str] = None


class CreateLocalWalletBody(BaseModel):
    wallet_id: str = Field(min_length=3, max_length=128)
    currency: str = Field(default="INR", min_length=3, max_length=10)
    owner_id: Optional[str] = None
    device_id: Optional[str] = None


class ProvisionDeviceBody(BaseModel):
    wallet_id: str = Field(min_length=3, max_length=128)
    device_id: Optional[str] = None
    device_fingerprint: str = Field(default="offlinecash-web-local-device", min_length=4, max_length=512)
    is_rooted_or_tampered: bool = False


class ReserveLocalAllowanceBody(BaseModel):
    max_total_minor: int = Field(gt=0)
    max_tx_minor: int = Field(gt=0)
    ttl_seconds: int = Field(default=86400, gt=0)
    idempotency_key: Optional[str] = None


class CreateOutgoingBody(BaseModel):
    sender_wallet_id: str
    receiver_wallet_id: str
    amount: str
    currency: str = "INR"
    description: Optional[str] = None
    ttl_seconds: Optional[int] = None
    transport_channel: TransportChannel = TransportChannel.QR
    idempotency_key: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RejectIncomingBody(BaseModel):
    reason: str = "Rejected locally by receiver"


class ParseSmsBody(BaseModel):
    sms_text: str


class ParseBluetoothBody(BaseModel):
    bluetooth_payload: str


class SimulatedAllowanceBody(BaseModel):
    amount: str
    currency: str = "INR"


def _json(data: Any, status_code: int = 200) -> JSONResponse:
    if isinstance(data, list):
        payload = [item.model_dump(mode="json") if hasattr(item, "model_dump") else item for item in data]
    elif hasattr(data, "model_dump"):
        payload = data.model_dump(mode="json")
    else:
        payload = data
    return JSONResponse(status_code=status_code, content=payload)


def create_wallet_agent_app(
    *,
    wallet_db_path: str | Path | None = None,
    security_db_path: str | Path | None = None,
    master_passphrase: str | None = None,
    backend_url: str | None = None,
    allow_simulated_allowances: bool = False,
    backend_client: Any | None = None,
    cors_origins: list[str] | None = None,
) -> FastAPI:
    data_dir = ROOT_DIR / ".local_wallet_data"
    if wallet_db_path is None or security_db_path is None:
        data_dir.mkdir(parents=True, exist_ok=True)

    resolved_wallet_db = Path(wallet_db_path or os.getenv("OFFLINECASH_WALLET_DB_PATH") or (data_dir / "wallet.db"))
    resolved_sec_db = Path(security_db_path or os.getenv("OFFLINECASH_WALLET_SEC_DB_PATH") or (data_dir / "wallet_security.db"))
    resolved_passphrase = (
        master_passphrase
        or os.getenv("OFFLINECASH_WALLET_MASTER_PASSPHRASE")
        or "local-wallet-dev-passphrase-change-me"
    )
    resolved_backend_url = backend_url or os.getenv("OFFLINECASH_BACKEND_URL") or "http://127.0.0.1:8000"

    sec_settings = SecuritySettings(
        master_passphrase=resolved_passphrase,
        pbkdf2_iterations=int(os.getenv("OFFLINECASH_SEC_PBKDF2_ITERATIONS", "100000")),
    )
    security_adapter = OfflineSecurityAdapter(
        db_path=resolved_sec_db,
        master_passphrase=resolved_passphrase,
        settings=sec_settings,
    )
    backend_adapter = HttpBackendAdapter(
        base_url=resolved_backend_url,
        security=security_adapter,
        client=backend_client,
    )
    comm_adapter = WebCommunicationAdapter()
    engine = WalletEngine(
        db_path=resolved_wallet_db,
        security=security_adapter,
        backend=backend_adapter,
        communication=comm_adapter,
        allow_simulated_allowances=allow_simulated_allowances,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        engine.close()
        backend_adapter.close()
        security_adapter.close()

    app = FastAPI(
        title="OfflineCash Local Wallet Agent",
        version="0.1.0",
        description="Local device runtime wrapping offline-wallet WalletEngine and security keystore.",
        lifespan=lifespan,
    )
    origins = cors_origins or [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.wallet_engine = engine
    app.state.security_adapter = security_adapter
    app.state.backend_adapter = backend_adapter
    app.state.comm_adapter = comm_adapter

    @app.exception_handler(WalletNotFoundError)
    async def _not_found(_req: Request, exc: WalletNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"error_code": "NOT_FOUND", "detail": str(exc)})

    @app.exception_handler(ConflictError)
    async def _conflict(_req: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"error_code": "CONFLICT", "detail": str(exc)})

    @app.exception_handler(InsufficientAllowanceError)
    async def _insufficient(_req: Request, exc: InsufficientAllowanceError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error_code": "INSUFFICIENT_ALLOWANCE", "detail": str(exc)})

    @app.exception_handler(ValidationError)
    async def _validation(_req: Request, exc: ValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"error_code": "VALIDATION_ERROR", "detail": str(exc)})

    @app.exception_handler(SyncError)
    async def _sync_err(_req: Request, exc: SyncError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"error_code": "SYNC_ERROR", "detail": str(exc)})

    @app.exception_handler(OfflineWalletError)
    async def _wallet_err(_req: Request, exc: OfflineWalletError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error_code": "WALLET_ERROR", "detail": str(exc)})

    @app.exception_handler(SecurityError)
    async def _sec_err(_req: Request, exc: SecurityError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content={"error_code": exc.code, "detail": str(exc)})

    @app.get("/wallet/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "offlinecash-wallet-agent"}

    @app.post("/wallet/v1/session")
    def bind_session(body: SessionBindRequest) -> dict[str, Any]:
        backend_adapter.set_tokens(
            access_token=body.access_token,
            refresh_token=body.refresh_token,
        )
        synced_keys = 0
        try:
            synced_keys = len(backend_adapter.sync_issuer_keys())
        except Exception:
            pass
        return {"authenticated": True, "issuer_keys_cached": synced_keys}

    @app.post("/wallet/v1/session/clear")
    def clear_session() -> dict[str, bool]:
        backend_adapter.clear_tokens()
        return {"authenticated": False}

    @app.post("/wallet/v1/wallets", status_code=201)
    def create_local_wallet(body: CreateLocalWalletBody) -> JSONResponse:
        try:
            existing = engine.get_wallet_state(body.wallet_id)
            return _json(existing, status_code=200)
        except WalletNotFoundError:
            pass
        created = engine.create_wallet(
            body.wallet_id,
            currency=body.currency,
            owner_id=body.owner_id,
            device_id=body.device_id,
        )
        return _json(created, status_code=201)

    @app.get("/wallet/v1/wallets/{wallet_id}")
    def get_wallet_state(wallet_id: str) -> JSONResponse:
        return _json(engine.get_wallet_state(wallet_id))

    @app.get("/wallet/v1/wallets/{wallet_id}/device")
    def get_local_device(wallet_id: str) -> JSONResponse:
        binding = security_adapter.get_local_device_binding(wallet_id)
        if binding is None:
            raise HTTPException(status_code=404, detail=f"No local device provisioned for {wallet_id}")
        return _json(binding)

    @app.post("/wallet/v1/devices/provision", status_code=201)
    def provision_device(body: ProvisionDeviceBody) -> JSONResponse:
        dev_id = body.device_id or f"dev-{uuid.uuid4().hex[:12]}"
        try:
            record = backend_adapter.provision_and_attest_device(
                wallet_id=body.wallet_id,
                device_id=dev_id,
                device_fingerprint=body.device_fingerprint,
                is_rooted_or_tampered=body.is_rooted_or_tampered,
            )
            backend_adapter.sync_issuer_keys()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # Update local wallet's device_id if it exists locally
        try:
            with engine.db.atomic_transaction() as conn:
                w = engine._wallet_repo.get_required(conn, body.wallet_id)
                if w.device_id != record.device_id:
                    engine._wallet_repo.update(conn, w.model_copy(update={"device_id": record.device_id}))
        except WalletNotFoundError:
            pass
        return _json(record, status_code=201)

    @app.post("/wallet/v1/devices/{device_id}/cache-public-key")
    def cache_peer_public_key(device_id: str) -> JSONResponse:
        try:
            record = backend_adapter.cache_peer_device_public_key(device_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _json(record)

    @app.get("/wallet/v1/wallets/{wallet_id}/allowances")
    def list_allowances(wallet_id: str) -> JSONResponse:
        return _json(engine.list_allowances(wallet_id))

    @app.post("/wallet/v1/wallets/{wallet_id}/allowances/reserve", status_code=201)
    def reserve_allowance(wallet_id: str, body: ReserveLocalAllowanceBody) -> JSONResponse:
        idemp = body.idempotency_key or f"allow-{secrets.token_hex(12)}"
        try:
            backend_adapter.sync_issuer_keys()
            payload = backend_adapter.reserve_allowance(
                wallet_id=wallet_id,
                max_total_minor=body.max_total_minor,
                max_tx_minor=body.max_tx_minor,
                ttl_seconds=body.ttl_seconds,
                idempotency_key=idemp,
            )
        except BackendHttpError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        allowance = engine.grant_offline_allowance(payload)
        return _json(allowance, status_code=201)

    @app.post("/wallet/v1/wallets/{wallet_id}/allowances/sync")
    def sync_allowances(wallet_id: str) -> JSONResponse:
        return _json(engine.sync_allowances_from_backend(wallet_id))

    @app.post("/wallet/v1/wallets/{wallet_id}/allowances/simulated", status_code=201)
    def grant_simulated(wallet_id: str, body: SimulatedAllowanceBody) -> JSONResponse:
        allowance = engine.grant_simulated_allowance(
            wallet_id, Decimal(body.amount), currency=body.currency
        )
        return _json(allowance, status_code=201)

    @app.post("/wallet/v1/transactions/outgoing", status_code=201)
    def create_outgoing(body: CreateOutgoingBody) -> JSONResponse:
        res = engine.create_outgoing_transaction(
            sender_wallet_id=body.sender_wallet_id,
            receiver_wallet_id=body.receiver_wallet_id,
            amount=body.amount,
            currency=body.currency,
            description=body.description,
            ttl_seconds=body.ttl_seconds,
            transport_channel=body.transport_channel,
            idempotency_key=body.idempotency_key,
            metadata=body.metadata,
        )
        return _json(res, status_code=201)

    @app.get("/wallet/v1/transactions/{transaction_id}/envelope")
    def get_outgoing_envelope(
        transaction_id: str,
        channel: Optional[TransportChannel] = Query(default=None),
    ) -> JSONResponse:
        env = engine.prepare_outgoing_envelope(transaction_id, channel=channel)
        return _json(env)

    @app.get("/wallet/v1/transactions/{transaction_id}/sms")
    def get_outgoing_sms(transaction_id: str) -> dict[str, str]:
        env = engine.prepare_outgoing_envelope(transaction_id, channel=TransportChannel.SMS)
        return {"transaction_id": transaction_id, "sms_payload": comm_adapter.encode_sms_payload(env)}

    @app.post("/wallet/v1/communication/sms/parse")
    def parse_sms_payload(body: ParseSmsBody) -> JSONResponse:
        parsed = comm_adapter.parse_sms_payload(body.sms_text)
        return _json(parsed)

    @app.get("/wallet/v1/transactions/{transaction_id}/bluetooth")
    def get_outgoing_bluetooth(transaction_id: str) -> dict[str, Any]:
        env = engine.prepare_outgoing_envelope(transaction_id, channel=TransportChannel.BLUETOOTH)
        return {
            "transaction_id": transaction_id,
            "bluetooth_payload": comm_adapter.encode_bluetooth_payload(env),
            "envelope": env.model_dump(mode="json"),
        }

    @app.post("/wallet/v1/communication/bluetooth/parse")
    def parse_bluetooth_payload(body: ParseBluetoothBody) -> JSONResponse:
        parsed = comm_adapter.parse_bluetooth_payload(body.bluetooth_payload)
        return _json(parsed)

    @app.post("/wallet/v1/transactions/{transaction_id}/delivery-receipt")
    def record_delivery_receipt(transaction_id: str, body: DeliveryReceipt) -> JSONResponse:
        if body.transaction_id != transaction_id:
            raise HTTPException(status_code=422, detail="transaction_id mismatch in delivery receipt")
        return _json(engine.record_delivery_receipt(body))

    @app.post("/wallet/v1/wallets/{wallet_id}/transactions/incoming")
    def process_incoming(
        wallet_id: str,
        body: IncomingTransportPayload,
        fetch_peer_key: bool = Query(default=True),
    ) -> JSONResponse:
        if fetch_peer_key and body.signer_device_id:
            try:
                if not security_adapter.verify_device_identity(body.sender_wallet_id, body.signer_device_id):
                    backend_adapter.cache_peer_device_public_key(body.signer_device_id)
            except Exception:
                # Offline or unknown peer: WalletEngine + SecurityInterface will reject fail-closed if untrusted.
                pass
        res = engine.process_incoming_transaction(wallet_id, body)
        return _json(res)

    @app.post("/wallet/v1/wallets/{wallet_id}/transactions/{transaction_id}/confirm")
    def confirm_incoming(wallet_id: str, transaction_id: str) -> JSONResponse:
        return _json(engine.confirm_incoming_transaction(wallet_id, transaction_id))

    @app.post("/wallet/v1/wallets/{wallet_id}/transactions/{transaction_id}/reject")
    def reject_incoming(
        wallet_id: str,
        transaction_id: str,
        body: Optional[RejectIncomingBody] = None,
    ) -> JSONResponse:
        reason = body.reason if body else "Rejected locally by receiver"
        return _json(engine.reject_incoming_transaction(wallet_id, transaction_id, reason=reason))

    @app.get("/wallet/v1/wallets/{wallet_id}/transactions")
    def get_history(
        wallet_id: str,
        statuses: Optional[str] = Query(default=None),
        direction: Optional[TransactionDirection] = Query(default=None),
        limit: Optional[int] = Query(default=None, ge=1, le=500),
    ) -> JSONResponse:
        status_set = (
            {TransactionStatus(s.strip()) for s in statuses.split(",") if s.strip()}
            if statuses
            else None
        )
        return _json(
            engine.get_transaction_history(
                wallet_id,
                statuses=status_set,
                direction=direction,
                limit=limit,
            )
        )

    @app.get("/wallet/v1/wallets/{wallet_id}/transactions/pending")
    def get_pending(wallet_id: str) -> JSONResponse:
        return _json(engine.get_pending_transactions(wallet_id))

    @app.get("/wallet/v1/transactions/{transaction_id}")
    def get_detail(transaction_id: str) -> JSONResponse:
        return _json(engine.get_transaction_details(transaction_id))

    @app.get("/wallet/v1/wallets/{wallet_id}/sync/queue")
    def get_sync_queue(wallet_id: str) -> JSONResponse:
        return _json(engine.get_queue_items(wallet_id))

    @app.get("/wallet/v1/wallets/{wallet_id}/sync/status")
    def get_sync_status(wallet_id: str) -> JSONResponse:
        return _json(engine.get_sync_status(wallet_id))

    @app.post("/wallet/v1/wallets/{wallet_id}/sync")
    def synchronize(wallet_id: str) -> JSONResponse:
        res = engine.synchronize(wallet_id)
        return _json(res)

    @app.post("/wallet/v1/wallets/{wallet_id}/recover")
    def recover(wallet_id: str) -> JSONResponse:
        return _json(engine.recover_wallet(wallet_id))

    return app


def get_app() -> FastAPI:
    """ASGI factory entrypoint: `uvicorn integration.wallet_agent:get_app --factory --port 8001`."""
    return create_wallet_agent_app()
