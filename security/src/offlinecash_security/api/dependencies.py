"""FastAPI Depends() guards for device binding and Ed25519 request authentication."""

from datetime import datetime, timezone

from fastapi import Depends, Header, HTTPException, Request

from offlinecash_security.crypto.hashing import constant_time_equals, sha256_hex
from offlinecash_security.crypto.signatures import assert_valid_signature
from offlinecash_security.engine import SecurityEngine
from offlinecash_security.exceptions import SecurityError
from offlinecash_security.schemas import DeviceRecord

API_REQUEST_DOMAIN = "API_REQUEST"


def get_security_engine(request: Request) -> SecurityEngine:
    """Retrieve the SecurityEngine instance attached to FastAPI app.state."""
    engine = getattr(request.app.state, "security_engine", None)
    if engine is None:
        raise HTTPException(status_code=500, detail="SecurityEngine is not configured on app.state")
    return engine


def require_admin_access(
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
    engine: SecurityEngine = Depends(get_security_engine),
) -> None:
    """Enforce constant-time admin token verification when admin_api_token is configured."""
    configured = engine.settings.admin_api_token
    if configured is None:
        return
    if not configured.strip():
        raise HTTPException(status_code=500, detail="Admin token configuration is invalid")
    if not x_admin_token or not constant_time_equals(x_admin_token, configured):
        raise HTTPException(status_code=403, detail="Invalid or missing X-Admin-Token")


def require_active_device(
    x_device_id: str = Header(..., alias="X-Device-Id"),
    x_wallet_id: str = Header(..., alias="X-Wallet-Id"),
    x_device_kid: str = Header(..., alias="X-Device-Key-Id"),
    engine: SecurityEngine = Depends(get_security_engine),
) -> DeviceRecord:
    """FastAPI guard ensuring the caller's device is registered, active, and key-bound."""
    try:
        return engine.devices.get_active_device(
            x_device_id,
            expected_wallet_id=x_wallet_id,
            expected_kid=x_device_kid,
        )
    except SecurityError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc


async def require_signed_api_request(
    request: Request,
    x_device_id: str = Header(..., alias="X-Device-Id"),
    x_wallet_id: str = Header(..., alias="X-Wallet-Id"),
    x_device_kid: str = Header(..., alias="X-Device-Key-Id"),
    x_timestamp: str = Header(..., alias="X-Request-Timestamp"),
    x_nonce: str = Header(..., alias="X-Request-Nonce", min_length=8, max_length=128),
    x_signature: str = Header(..., alias="X-Request-Signature"),
    engine: SecurityEngine = Depends(get_security_engine),
) -> DeviceRecord:
    """FastAPI guard verifying an Ed25519-signed HTTP request with atomic replay & skew checks."""
    now = datetime.now(timezone.utc)
    try:
        if x_nonce != x_nonce.strip():
            raise HTTPException(status_code=400, detail="Malformed X-Request-Nonce header")

        device = engine.devices.get_active_device(
            x_device_id,
            expected_wallet_id=x_wallet_id,
            expected_kid=x_device_kid,
            now=now,
        )
        req_ts = datetime.fromisoformat(x_timestamp.replace("Z", "+00:00")).astimezone(timezone.utc)
        skew = (now - req_ts).total_seconds()
        if (
            skew < -engine.settings.max_future_skew_seconds
            or skew > engine.settings.max_past_skew_seconds
        ):
            raise HTTPException(status_code=401, detail="Request timestamp outside allowed skew window")

        body_bytes = await request.body()
        canonical_req = {
            "method": request.method.upper(),
            "path": request.url.path,
            "device_id": x_device_id,
            "wallet_id": x_wallet_id,
            "timestamp": req_ts,
            "nonce": x_nonce,
            "body_sha256": sha256_hex(body_bytes),
        }
        if request.url.query:
            canonical_req["query"] = request.url.query
        assert_valid_signature(
            device.public_key_b64,
            API_REQUEST_DOMAIN,
            canonical_req,
            x_signature,
            prefix=engine.settings.domain_prefix,
            context="API request signature",
        )
        if not engine.store.try_record_nonce(f"api:{x_device_id}", x_nonce, f"api:{req_ts.isoformat()}", now):
            raise HTTPException(status_code=409, detail="API request nonce replay detected")
        return device
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Malformed X-Request-Timestamp header") from exc
    except SecurityError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
