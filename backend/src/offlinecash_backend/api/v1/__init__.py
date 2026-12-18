"""API v1 router aggregator."""

from fastapi import APIRouter

from offlinecash_backend.api.v1.admin import router as admin_router
from offlinecash_backend.api.v1.allowances import router as allowances_router
from offlinecash_backend.api.v1.auth import router as auth_router
from offlinecash_backend.api.v1.banking import router as banking_router
from offlinecash_backend.api.v1.devices import router as devices_router
from offlinecash_backend.api.v1.transactions import router as transactions_router
from offlinecash_backend.api.v1.wallets import router as wallets_router

v1_router = APIRouter(prefix="/api/v1")
v1_router.include_router(auth_router)
v1_router.include_router(wallets_router)
v1_router.include_router(devices_router)
v1_router.include_router(allowances_router)
v1_router.include_router(transactions_router)
v1_router.include_router(banking_router)
v1_router.include_router(admin_router)

__all__ = ["v1_router"]
