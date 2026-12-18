"""Web-compatible QR, SMS, and Bluetooth communication adapter for OfflineCash."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
from typing import Any, Callable, Optional

from offline_wallet.exceptions import ValidationError
from offline_wallet.integrations.communication_interface import (
    CommunicationInterface,
    DeliveryReceipt,
    IncomingTransportPayload,
    OutgoingTransportEnvelope,
)
from offline_wallet.models.transaction import TransportChannel

SMS_PREFIX = "OC1:"


class WebCommunicationAdapter(CommunicationInterface):
    """Handles QR and SMS payload serialization/validation and documents Web Bluetooth limits.

    In a web browser environment:
    - QR codes are fully supported (generated as JSON and scanned via Camera/jsQR or manual JSON).
    - Offline SMS uses structured text payloads (`OC1:<base64url(json)>`) that can be copied/sent
      via SMS apps and validated before import; browsers cannot send raw SMS silently without user action.
    - Bluetooth GATT server mode is not supported by standard Web Bluetooth APIs in browsers, so
      direct peer-to-peer BLE requires a native bridge or an explicit peer-relay callback in tests.
    """

    def __init__(
        self,
        *,
        bluetooth_sender: Optional[Callable[[OutgoingTransportEnvelope], bool]] = None,
    ) -> None:
        self._bluetooth_sender = bluetooth_sender
        self.last_encoded_payloads: dict[str, str] = {}

    @staticmethod
    def encode_qr_payload(envelope: OutgoingTransportEnvelope) -> str:
        """Serialize a signed outgoing envelope into canonical QR JSON text."""
        return json.dumps(envelope.model_dump(mode="json"), separators=(",", ":"))

    @staticmethod
    def parse_qr_payload(raw_qr: str) -> IncomingTransportPayload:
        """Parse and structurally validate a QR JSON payload before wallet import."""
        cleaned = raw_qr.strip()
        if not cleaned:
            raise ValidationError("QR payload is empty")
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise ValidationError(f"Invalid QR JSON payload: {exc}") from exc
        if not isinstance(data, dict):
            raise ValidationError("QR payload must be a JSON object")
        if "channel" not in data:
            data["channel"] = TransportChannel.QR.value
        return IncomingTransportPayload.model_validate(data)

    @staticmethod
    def encode_sms_payload(envelope: OutgoingTransportEnvelope) -> str:
        """Encode a signed outgoing envelope into an SMS-transportable OC1:<base64url> string."""
        raw_json = json.dumps(
            envelope.model_dump(mode="json"),
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        encoded = base64.urlsafe_b64encode(raw_json).decode("ascii").rstrip("=")
        return f"{SMS_PREFIX}{encoded}"

    @staticmethod
    def parse_sms_payload(sms_text: str) -> IncomingTransportPayload:
        """Validate and decode an OfflineCash SMS payload (`OC1:<base64url>` or raw JSON)."""
        cleaned = sms_text.strip()
        if not cleaned:
            raise ValidationError("SMS payload is empty")
        if cleaned.startswith(SMS_PREFIX):
            body = cleaned[len(SMS_PREFIX) :].strip()
            if not body:
                raise ValidationError("Empty OC1 SMS payload")
            pad = "=" * ((4 - len(body) % 4) % 4)
            try:
                decoded = base64.urlsafe_b64decode((body + pad).encode("ascii")).decode("utf-8")
                data: Any = json.loads(decoded)
            except Exception as exc:
                raise ValidationError(f"Corrupted or tampered OC1 SMS payload: {exc}") from exc
        else:
            try:
                data = json.loads(cleaned)
            except json.JSONDecodeError as exc:
                raise ValidationError(
                    "Invalid SMS payload format; expected OC1:<base64url> or JSON voucher"
                ) from exc
        if not isinstance(data, dict):
            raise ValidationError("SMS voucher payload must decode to a JSON object")
        data["channel"] = TransportChannel.SMS.value
        return IncomingTransportPayload.model_validate(data)

    def send_transaction(self, envelope: OutgoingTransportEnvelope) -> DeliveryReceipt:
        now = datetime.now(timezone.utc)
        if envelope.channel == TransportChannel.QR:
            self.last_encoded_payloads[envelope.transaction_id] = self.encode_qr_payload(envelope)
            return DeliveryReceipt(
                transaction_id=envelope.transaction_id,
                channel=TransportChannel.QR,
                delivered=True,
                delivered_at=now,
            )

        if envelope.channel == TransportChannel.SMS:
            self.last_encoded_payloads[envelope.transaction_id] = self.encode_sms_payload(envelope)
            return DeliveryReceipt(
                transaction_id=envelope.transaction_id,
                channel=TransportChannel.SMS,
                delivered=True,
                delivered_at=now,
            )

        if envelope.channel == TransportChannel.BLUETOOTH:
            if self._bluetooth_sender is not None:
                ok = self._bluetooth_sender(envelope)
                return DeliveryReceipt(
                    transaction_id=envelope.transaction_id,
                    channel=TransportChannel.BLUETOOTH,
                    delivered=ok,
                    delivered_at=now if ok else None,
                    failure_reason=None if ok else "Bluetooth peer transfer failed",
                )
            return DeliveryReceipt(
                transaction_id=envelope.transaction_id,
                channel=TransportChannel.BLUETOOTH,
                delivered=False,
                failure_reason=(
                    "Web browsers do not support Bluetooth GATT server mode for P2P transfer; "
                    "export via QR or SMS instead."
                ),
            )

        return DeliveryReceipt(
            transaction_id=envelope.transaction_id,
            channel=envelope.channel,
            delivered=False,
            failure_reason=f"Unsupported transport channel in web runtime: {envelope.channel.value}",
        )
