"""Concrete BackendInterface implementation communicating with FastAPI /api/v1/*."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import json
from typing import Any, Optional

import httpx
from offline_wallet.integrations.backend_interface import (
    AuthorisedAllowancePayload,
    BackendInterface,
    SyncBatchRequest,
    SyncBatchResponse,
)
from offlinecash_security.schemas import DeviceRecord, KeyMetadata

from integration.security_adapter import OfflineSecurityAdapter


class BackendHttpError(RuntimeError):
    """Structured error carrying the upstream HTTP status code from the Backend API."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


class HttpBackendAdapter(BackendInterface):
    """HTTP client implementing offline-wallet's BackendInterface against OfflineCash Backend."""

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:8000",
        security: OfflineSecurityAdapter,
        client: httpx.Client | Any | None = None,
        access_token: str | None = None,
        refresh_token: str | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._security = security
        self._client = client or httpx.Client(base_url=self._base_url, timeout=15.0)
        self._owns_client = client is None
        self._access_token = access_token
        self._refresh_token = refresh_token

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def set_tokens(self, *, access_token: str, refresh_token: str | None = None) -> None:
        self._access_token = access_token
        if refresh_token is not None:
            self._refresh_token = refresh_token

    def clear_tokens(self) -> None:
        self._access_token = None
        self._refresh_token = None

    def _auth_headers(self) -> dict[str, str]:
        if not self._access_token:
            raise ConnectionError("Not authenticated with backend; access token is missing")
        return {"Authorization": f"Bearer {self._access_token}"}

    def _refresh_access_token(self) -> bool:
        if not self._refresh_token:
            return False
        resp = self._client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": self._refresh_token},
        )
        if resp.status_code != 200:
            return False
        data = resp.json()
        self._access_token = data["access_token"]
        self._refresh_token = data["refresh_token"]
        return True

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any | None = None,
        params: dict[str, str] | None = None,
        sign_for_wallet_id: str | None = None,
    ) -> httpx.Response:
        body_bytes = (
            json.dumps(json_body, separators=(",", ":")).encode("utf-8")
            if json_body is not None
            else b""
        )
        query_str = ""
        if params:
            from urllib.parse import urlencode

            query_str = urlencode(params)

        def _build_headers() -> dict[str, str]:
            headers = self._auth_headers()
            if json_body is not None:
                headers["Content-Type"] = "application/json"
            if sign_for_wallet_id:
                signed = self._security.sign_api_headers(
                    wallet_id=sign_for_wallet_id,
                    method=method,
                    path=path,
                    body_bytes=body_bytes,
                    query=query_str,
                )
                headers.update(signed)
            return headers

        url = f"{path}?{query_str}" if query_str else path
        resp = self._client.request(
            method,
            url,
            content=body_bytes if json_body is not None else None,
            headers=_build_headers(),
        )
        if resp.status_code == 401 and self._refresh_access_token():
            resp = self._client.request(
                method,
                url,
                content=body_bytes if json_body is not None else None,
                headers=_build_headers(),
            )
        return resp

    # --- Trust & Provisioning helpers ---

    def sync_issuer_keys(self) -> list[KeyMetadata]:
        resp = self._request("GET", "/api/v1/allowances/issuer-keys")
        if resp.status_code != 200:
            raise RuntimeError(f"Failed to fetch issuer keys ({resp.status_code}): {resp.text}")
        keys = [KeyMetadata.model_validate(item) for item in resp.json()]
        self._security.register_issuer_public_keys(keys)
        return keys

    def provision_and_attest_device(
        self,
        *,
        wallet_id: str,
        device_id: str,
        device_fingerprint: str = "offlinecash-web-local-device",
        is_rooted_or_tampered: bool = False,
    ) -> DeviceRecord:
        local = self._security.provision_local_device(
            wallet_id=wallet_id,
            device_id=device_id,
            device_fingerprint=device_fingerprint,
        )
        reg_resp = self._request(
            "POST",
            "/api/v1/devices/register",
            json_body={
                "device_id": local["device_id"],
                "wallet_id": wallet_id,
                "public_key_b64": local["public_key_b64"],
                "device_fingerprint": device_fingerprint,
                "is_rooted_or_tampered": is_rooted_or_tampered,
            },
        )
        if reg_resp.status_code not in (200, 201):
            raise RuntimeError(f"Device registration failed ({reg_resp.status_code}): {reg_resp.text}")

        chal_resp = self._request(
            "POST",
            f"/api/v1/devices/{local['device_id']}/attestation/challenge",
        )
        if chal_resp.status_code != 200:
            raise RuntimeError(
                f"Attestation challenge failed ({chal_resp.status_code}): {chal_resp.text}"
            )
        from offlinecash_security.schemas import DeviceAttestationChallenge

        challenge = DeviceAttestationChallenge.model_validate(chal_resp.json())
        attest_req = self._security.sign_attestation_challenge(
            wallet_id=wallet_id,
            challenge=challenge,
            is_rooted_or_tampered=is_rooted_or_tampered,
        )
        ver_resp = self._request(
            "POST",
            "/api/v1/devices/attestation/verify",
            json_body=attest_req.model_dump(mode="json"),
        )
        if ver_resp.status_code != 200:
            raise RuntimeError(f"Attestation verification failed ({ver_resp.status_code}): {ver_resp.text}")
        record = DeviceRecord.model_validate(ver_resp.json())
        self._security.register_peer_device(record)
        return record

    def cache_peer_device_public_key(self, device_id: str) -> DeviceRecord:
        resp = self._request("GET", f"/api/v1/devices/{device_id}/public-key")
        if resp.status_code != 200:
            raise RuntimeError(
                f"Failed to fetch peer device public key ({resp.status_code}): {resp.text}"
            )
        record = DeviceRecord.model_validate(resp.json())
        self._security.register_peer_device(record)
        return record

    def reserve_allowance(
        self,
        *,
        wallet_id: str,
        max_total_minor: int,
        max_tx_minor: int,
        ttl_seconds: int = 86400,
        idempotency_key: str,
    ) -> AuthorisedAllowancePayload:
        binding = self._security.get_local_device_binding(wallet_id)
        if binding is None:
            raise RuntimeError(f"Device not provisioned for wallet {wallet_id}")

        resp = self._request(
            "POST",
            "/api/v1/allowances/reserve",
            json_body={
                "wallet_id": wallet_id,
                "device_id": binding["device_id"],
                "max_total_minor": max_total_minor,
                "max_tx_minor": max_tx_minor,
                "ttl_seconds": ttl_seconds,
                "idempotency_key": idempotency_key,
            },
            sign_for_wallet_id=wallet_id,
        )
        if resp.status_code not in (200, 201):
            raise BackendHttpError(
                resp.status_code,
                f"Allowance reservation failed ({resp.status_code}): {resp.text}",
            )
        return self._allowance_to_payload(resp.json())

    @staticmethod
    def _allowance_to_payload(item: dict[str, Any]) -> AuthorisedAllowancePayload:
        signed_allow = item["signed_allowance"]
        amount = Decimal(item["max_total_minor"]) / Decimal("100")
        return AuthorisedAllowancePayload(
            allowance_id=item["allowance_id"],
            wallet_id=item["wallet_id"],
            currency=item["currency"],
            authorised_amount=amount,
            issued_at=datetime.fromisoformat(item["issued_at"]),
            expires_at=datetime.fromisoformat(item["expires_at"]),
            issuer_reference=signed_allow["payload"]["issuer_kid"],
            security_proof=json.dumps(signed_allow, separators=(",", ":")),
            is_simulated=False,
        )

    # --- BackendInterface contract ---

    def submit_sync_batch(self, batch: SyncBatchRequest) -> SyncBatchResponse:
        resp = self._request(
            "POST",
            "/api/v1/transactions/offline/sync-compat",
            json_body=batch.model_dump(mode="json"),
            sign_for_wallet_id=batch.wallet_id,
        )
        if resp.status_code != 200:
            raise ConnectionError(f"Backend sync failed ({resp.status_code}): {resp.text}")
        return SyncBatchResponse.model_validate(resp.json())

    def fetch_sync_status(self, wallet_id: str, batch_id: str) -> Optional[SyncBatchResponse]:
        resp = self._request(
            "GET",
            f"/api/v1/transactions/offline/sync-compat/{batch_id}",
            params={"wallet_id": wallet_id},
        )
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise ConnectionError(f"Failed to query sync status ({resp.status_code}): {resp.text}")
        return SyncBatchResponse.model_validate(resp.json())

    def fetch_authorised_allowances(self, wallet_id: str) -> list[AuthorisedAllowancePayload]:
        self.sync_issuer_keys()
        resp = self._request(
            "GET",
            "/api/v1/allowances/active",
            params={"wallet_id": wallet_id},
        )
        if resp.status_code != 200:
            raise ConnectionError(f"Failed to fetch allowances ({resp.status_code}): {resp.text}")
        return [self._allowance_to_payload(item) for item in resp.json()]
