"""FastAPI application factory for Offline Cash Backend (Person 1)."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from offlinecash_security.config import SecuritySettings
from offlinecash_security.exceptions import SecurityError

from offlinecash_backend.api.v1 import v1_router
from offlinecash_backend.banking.base import BankProvider
from offlinecash_backend.banking.mock_provider import MockBankProvider
from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.session import create_db_engine, create_session_factory
from offlinecash_backend.exceptions import BackendError
from offlinecash_backend.security_bridge import BackendSecurityEngine


def create_app(
    *,
    settings: BackendSettings | None = None,
    security_settings: SecuritySettings | None = None,
    bank_provider: BankProvider | None = None,
    rehydrate_keys: bool = True,
) -> FastAPI:
    """Construct the Offline Cash Backend FastAPI app with structured error handlers."""
    resolved_settings = settings or BackendSettings()
    resolved_settings.validate_runtime()

    engine = create_db_engine(resolved_settings)
    session_factory = create_session_factory(engine)
    sec_settings = security_settings or SecuritySettings()
    sec_engine = BackendSecurityEngine(
        session_factory=session_factory,
        settings=sec_settings,
    )
    resolved_bank = bank_provider or MockBankProvider()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if rehydrate_keys:
            sec_engine.keystore.rehydrate_all()
        yield
        engine.dispose()

    app = FastAPI(
        title=resolved_settings.app_name,
        version="0.1.0",
        description="Person 1: Ledger, Wallets, Offline Sync, Banking Integration & Person 4 Security Bridge",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.db_engine = engine
    app.state.session_factory = session_factory
    app.state.security_engine = sec_engine
    app.state.bank_provider = resolved_bank

    @app.exception_handler(BackendError)
    async def backend_error_handler(_request: Request, exc: BackendError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content={"error_code": exc.code, "detail": str(exc), "details": exc.details},
        )

    @app.exception_handler(SecurityError)
    async def security_error_handler(_request: Request, exc: SecurityError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content={"error_code": exc.code, "detail": str(exc)},
        )

    @app.get("/health", tags=["system"])
    def healthcheck() -> dict[str, str]:
        return {"status": "ok", "service": "offlinecash-backend"}

    app.include_router(v1_router)
    return app


def get_app() -> FastAPI:
    """Lazy ASGI factory entrypoint for `uvicorn offlinecash_backend.main:get_app --factory`."""
    return create_app()
