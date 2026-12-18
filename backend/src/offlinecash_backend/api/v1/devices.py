"""Device trust registration and attestation endpoints (/api/v1/devices)."""

from fastapi import APIRouter, Depends, Query, status
from offlinecash_security.schemas import (
    DeviceAttestationChallenge,
    DeviceAttestationResponse,
    DeviceRecord,
)
from sqlalchemy.orm import Session

from offlinecash_backend.api.deps import get_current_user, get_db, get_security_engine
from offlinecash_backend.db.models import UserModel
from offlinecash_backend.schemas.wallets import RegisterWalletDeviceRequest
from offlinecash_backend.security_bridge import BackendSecurityEngine
from offlinecash_backend.services.device_service import DeviceService

router = APIRouter(prefix="/devices", tags=["devices"])


@router.get("", response_model=list[DeviceRecord])
def list_wallet_devices(
    wallet_id: str = Query(..., min_length=3, max_length=128),
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> list[DeviceRecord]:
    return DeviceService(sec).list_devices_for_wallet(db, user, wallet_id)


@router.get("/{device_id}/public-key", response_model=DeviceRecord)
def get_device_public_key(
    device_id: str,
    _user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> DeviceRecord:
    return DeviceService(sec).get_device_public_record(db, device_id)


@router.post("/register", response_model=DeviceRecord, status_code=status.HTTP_201_CREATED)
def register_device(
    body: RegisterWalletDeviceRequest,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> DeviceRecord:
    return DeviceService(sec).register_device(db, user, body)


@router.post("/{device_id}/attestation/challenge", response_model=DeviceAttestationChallenge)
def create_attestation_challenge(
    device_id: str,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> DeviceAttestationChallenge:
    return DeviceService(sec).issue_attestation_challenge(db, user, device_id)


@router.post("/attestation/verify", response_model=DeviceRecord)
def verify_attestation(
    body: DeviceAttestationResponse,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> DeviceRecord:
    return DeviceService(sec).verify_attestation_response(db, user, body)
