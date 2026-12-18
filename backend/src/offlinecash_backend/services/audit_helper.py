"""Backend audit log persistence helper."""

from typing import Any

from sqlalchemy.orm import Session

from offlinecash_backend.db.base import utc_now
from offlinecash_backend.db.models import BackendAuditLogModel


def record_backend_audit(
    db: Session,
    *,
    actor_user_id: str | None,
    action: str,
    resource_type: str,
    resource_id: str,
    outcome: str,
    details: dict[str, Any] | None = None,
) -> BackendAuditLogModel:
    """Append an operational audit log row inside the active DB session."""
    entry = BackendAuditLogModel(
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        details_json=details or {},
        created_at=utc_now(),
    )
    db.add(entry)
    db.flush()
    return entry
