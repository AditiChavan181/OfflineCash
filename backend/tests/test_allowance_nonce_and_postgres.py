"""PostgreSQL-compatible tests for allowance reservation, API nonce replay protection, and concurrency."""

from concurrent.futures import ThreadPoolExecutor
import json
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import post_signed_json, register_and_fund_user, sign_api_headers
from offlinecash_backend.db.models import (
    JournalEntryModel,
    OfflineAllowanceModel,
    SecSeenNonceModel,
    WalletModel,
)
from offlinecash_backend.services.ledger_service import LedgerService


def test_requested_two_thousand_allowance_with_five_hundred_transaction_cap(
    app, client: TestClient
) -> None:
    alice = register_and_fund_user(
        client,
        email="alice_requested_allowance@example.com",
        deposit_minor=600_000,
    )
    wallet_id = alice["wallet"]["id"]
    device_id = alice["device"]["device_id"]

    # Main wallet funds are not automatically available offline before an explicit reservation.
    with app.state.session_factory() as db:
        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 600_000
        assert wallet.reserved_minor == 0
        assert wallet.ledger_balance_minor == 600_000
        assert db.execute(
            select(OfflineAllowanceModel).where(OfflineAllowanceModel.wallet_id == wallet_id)
        ).scalars().all() == []

    response = post_signed_json(
        client,
        path="/api/v1/allowances/reserve",
        payload={
            "wallet_id": wallet_id,
            "device_id": device_id,
            "max_total_minor": 200_000,
            "max_tx_minor": 50_000,
            "ttl_seconds": 3600,
            "idempotency_key": f"requested-allowance-{uuid.uuid4().hex}",
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=device_id,
        wallet_id=wallet_id,
    )

    assert response.status_code == 201, response.text
    allowance = response.json()
    assert allowance["max_total_minor"] == 200_000
    assert allowance["max_tx_minor"] == 50_000
    with app.state.session_factory() as db:
        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 400_000
        assert wallet.reserved_minor == 200_000
        assert wallet.ledger_balance_minor == 600_000
        LedgerService.assert_wallet_ledger_consistency(db, wallet_id)


def test_consecutive_allowance_reservations_and_persistence(app, client: TestClient) -> None:
    alice = register_and_fund_user(client, email="alice_alw_ok@example.com", deposit_minor=500_000)
    wallet_id = alice["wallet"]["id"]
    device_id = alice["device"]["device_id"]

    r1 = post_signed_json(
        client,
        path="/api/v1/allowances/reserve",
        payload={
            "wallet_id": wallet_id,
            "device_id": device_id,
            "max_total_minor": 100_000,
            "max_tx_minor": 25_000,
            "ttl_seconds": 3600,
            "idempotency_key": f"alw-1-{uuid.uuid4().hex}",
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=device_id,
        wallet_id=wallet_id,
    )
    assert r1.status_code == 201, r1.text
    a1 = r1.json()
    assert a1["allowance_epoch"] == 1
    assert a1["max_total_minor"] == 100_000
    assert a1["max_tx_minor"] == 25_000

    # Second consecutive reservation must get a distinct fresh nonce and succeed cleanly (epoch=2)
    r2 = post_signed_json(
        client,
        path="/api/v1/allowances/reserve",
        payload={
            "wallet_id": wallet_id,
            "device_id": device_id,
            "max_total_minor": 150_000,
            "max_tx_minor": 50_000,
            "ttl_seconds": 3600,
            "idempotency_key": f"alw-2-{uuid.uuid4().hex}",
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=device_id,
        wallet_id=wallet_id,
    )
    assert r2.status_code == 201, r2.text
    a2 = r2.json()
    assert a2["allowance_epoch"] == 2
    assert a2["allowance_id"] != a1["allowance_id"]

    with app.state.session_factory() as db:
        rows = (
            db.execute(
                select(OfflineAllowanceModel).where(OfflineAllowanceModel.wallet_id == wallet_id)
            )
            .scalars()
            .all()
        )
        assert len(rows) == 2
        nonces = (
            db.execute(
                select(SecSeenNonceModel).where(SecSeenNonceModel.wallet_id == f"api:{device_id}")
            )
            .scalars()
            .all()
        )
        assert len(nonces) == 2

        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 250_000
        assert wallet.reserved_minor == 250_000
        assert wallet.next_allowance_epoch == 3
        LedgerService.assert_wallet_ledger_consistency(db, wallet_id)


def test_repeated_nonce_rejected_while_legitimate_retry_is_idempotent(
    app, client: TestClient
) -> None:
    alice = register_and_fund_user(client, email="alice_alw_rep@example.com", deposit_minor=300_000)
    wallet_id = alice["wallet"]["id"]
    device_id = alice["device"]["device_id"]

    shared_idemp = f"alw-retry-{uuid.uuid4().hex}"
    payload = {
        "wallet_id": wallet_id,
        "device_id": device_id,
        "max_total_minor": 100_000,
        "max_tx_minor": 50_000,
        "ttl_seconds": 3600,
        "idempotency_key": shared_idemp,
    }
    body_bytes = json.dumps(payload).encode("utf-8")
    fixed_nonce = f"req-fixed-{uuid.uuid4().hex}"
    sig_headers = sign_api_headers(
        keypair=alice["keypair"],
        device_id=device_id,
        wallet_id=wallet_id,
        method="POST",
        path="/api/v1/allowances/reserve",
        body_bytes=body_bytes,
        nonce=fixed_nonce,
    )
    first = client.post(
        "/api/v1/allowances/reserve",
        content=body_bytes,
        headers={**alice["headers"], **sig_headers, "Content-Type": "application/json"},
    )
    assert first.status_code == 201, first.text

    # Replaying exact same signed request with identical X-Request-Nonce MUST return 409
    replayed = client.post(
        "/api/v1/allowances/reserve",
        content=body_bytes,
        headers={**alice["headers"], **sig_headers, "Content-Type": "application/json"},
    )
    assert replayed.status_code == 409
    assert "nonce replay" in replayed.json()["detail"].lower()

    # Legitimate retry: brand-new fresh X-Request-Nonce + SAME body idempotency_key -> idempotent 201
    retry = post_signed_json(
        client,
        path="/api/v1/allowances/reserve",
        payload=payload,
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=device_id,
        wallet_id=wallet_id,
    )
    assert retry.status_code == 201, retry.text
    assert retry.json()["allowance_id"] == first.json()["allowance_id"]

    with app.state.session_factory() as db:
        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 200_000
        assert wallet.reserved_minor == 100_000
        LedgerService.assert_wallet_ledger_consistency(db, wallet_id)


def test_invalid_signature_rejected_and_limits_enforced(app, client: TestClient) -> None:
    alice = register_and_fund_user(client, email="alice_alw_sec@example.com", deposit_minor=100_000)
    bob = register_and_fund_user(client, email="bob_alw_sec@example.com", deposit_minor=100_000)
    wallet_id = alice["wallet"]["id"]
    device_id = alice["device"]["device_id"]

    # 1. Invalid signature must be rejected (401/403) without recording nonce or reserving funds
    payload = {
        "wallet_id": wallet_id,
        "device_id": device_id,
        "max_total_minor": 40_000,
        "max_tx_minor": 20_000,
        "ttl_seconds": 3600,
        "idempotency_key": f"alw-badsig-{uuid.uuid4().hex}",
    }
    body_bytes = json.dumps(payload).encode("utf-8")
    tampered_nonce = f"req-tamper-{uuid.uuid4().hex}"
    headers = sign_api_headers(
        keypair=alice["keypair"],
        device_id=device_id,
        wallet_id=wallet_id,
        method="POST",
        path="/api/v1/allowances/reserve",
        body_bytes=body_bytes,
        nonce=tampered_nonce,
    )
    headers["X-Request-Signature"] = "A" * len(headers["X-Request-Signature"])
    bad_sig_res = client.post(
        "/api/v1/allowances/reserve",
        content=body_bytes,
        headers={**alice["headers"], **headers, "Content-Type": "application/json"},
    )
    assert bad_sig_res.status_code in (401, 403)

    # 2. Bob cannot reserve against Alice's wallet
    cross_user = post_signed_json(
        client,
        path="/api/v1/allowances/reserve",
        payload={
            "wallet_id": alice["wallet"]["id"],
            "device_id": bob["device"]["device_id"],
            "max_total_minor": 20_000,
            "max_tx_minor": 10_000,
            "ttl_seconds": 3600,
            "idempotency_key": f"alw-cross-{uuid.uuid4().hex}",
        },
        jwt_headers=bob["headers"],
        keypair=bob["keypair"],
        device_id=bob["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert cross_user.status_code == 403

    # 3. Exceeding available balance fails with 409 InsufficientFundsError
    exceed_bal = post_signed_json(
        client,
        path="/api/v1/allowances/reserve",
        payload={
            "wallet_id": wallet_id,
            "device_id": device_id,
            "max_total_minor": 200_000,
            "max_tx_minor": 50_000,
            "ttl_seconds": 3600,
            "idempotency_key": f"alw-over-{uuid.uuid4().hex}",
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=device_id,
        wallet_id=wallet_id,
    )
    assert exceed_bal.status_code == 409

    # 4. max_tx_minor > max_total_minor rejected with 422
    bad_cap = post_signed_json(
        client,
        path="/api/v1/allowances/reserve",
        payload={
            "wallet_id": wallet_id,
            "device_id": device_id,
            "max_total_minor": 30_000,
            "max_tx_minor": 40_000,
            "ttl_seconds": 3600,
            "idempotency_key": f"alw-cap-{uuid.uuid4().hex}",
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=device_id,
        wallet_id=wallet_id,
    )
    assert bad_cap.status_code == 422

    with app.state.session_factory() as db:
        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 100_000
        assert wallet.reserved_minor == 0


def test_concurrent_same_idempotency_key_allowance_reservation(
    app, client: TestClient
) -> None:
    alice = register_and_fund_user(client, email="alice_alw_conc@example.com", deposit_minor=200_000)
    wallet_id = alice["wallet"]["id"]
    device_id = alice["device"]["device_id"]

    from offlinecash_backend.db.models import UserModel
    from offlinecash_backend.schemas.wallets import ReserveAllowanceRequest
    from offlinecash_backend.services.allowance_service import AllowanceService

    shared_key = f"conc-shared-{uuid.uuid4().hex}"

    def _reserve_shared(_idx: int) -> str:
        with app.state.session_factory() as db:
            user = db.get(UserModel, alice["user"]["id"])
            assert user is not None
            res = AllowanceService(app.state.settings, app.state.security_engine).reserve_and_issue_allowance(
                db,
                user,
                ReserveAllowanceRequest(
                    wallet_id=wallet_id,
                    device_id=device_id,
                    max_total_minor=80_000,
                    max_tx_minor=20_000,
                    idempotency_key=shared_key,
                ),
            )
            return res.allowance_id

    with ThreadPoolExecutor(max_workers=4) as pool:
        allowance_ids = list(pool.map(_reserve_shared, range(4)))

    assert len(set(allowance_ids)) == 1
    with app.state.session_factory() as db:
        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 120_000
        assert wallet.reserved_minor == 80_000
        jes = (
            db.execute(
                select(JournalEntryModel).where(
                    JournalEntryModel.idempotency_key == f"reserve:{shared_key}"
                )
            )
            .scalars()
            .all()
        )
        assert len(jes) == 1
        LedgerService.assert_wallet_ledger_consistency(db, wallet_id)
