"""Standalone FastAPI application factory for OfflineCash Security."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from offlinecash_security.api.router import security_router
from offlinecash_security.config import SecuritySettings
from offlinecash_security.engine import SecurityEngine
from offlinecash_security.exceptions import CryptographyError, SecurityError


def create_security_app(
    engine: SecurityEngine | None = None,
    *,
    master_passphrase: str | None = None,
    db_path: str = ":memory:",
    settings: SecuritySettings | None = None,
) -> FastAPI:
    """Create a FastAPI app mounting the security router and structured error handlers."""
    app = FastAPI(
        title="OfflineCash Security Service",
        version="0.1.0",
        description="Person 4: Security, Cryptography, Replay, Double-Spend & Fraud Prevention",
    )
    if engine is None:
        resolved_settings = settings or SecuritySettings()
        resolved_passphrase = master_passphrase or resolved_settings.master_passphrase
        if not resolved_passphrase:
            raise CryptographyError(
                "master_passphrase must be provided explicitly or via OFFLINECASH_SEC_MASTER_PASSPHRASE"
            )
        engine = SecurityEngine(
            master_passphrase=resolved_passphrase,
            db_path=db_path,
            settings=resolved_settings,
        )
    app.state.security_engine = engine

    @app.exception_handler(SecurityError)
    async def security_error_handler(_request: Request, exc: SecurityError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content={"error_code": exc.code, "detail": str(exc)},
        )

    app.include_router(security_router)
    return app
