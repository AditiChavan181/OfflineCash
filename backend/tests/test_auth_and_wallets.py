"""Tests for authentication, authorization, strict minor units, and wallet invariants."""

from fastapi.testclient import TestClient

from conftest import register_and_fund_user


def test_auth_lifecycle_and_rbac(client: TestClient) -> None:
    # Public registration must block ADMIN privilege escalation
    esc_res = client.post(
        "/api/v1/auth/register",
        json={
            "email": "attacker_admin@example.com",
            "full_name": "Attacker",
            "password": "StrongPassword123!",
            "role": "ADMIN",
        },
    )
    assert esc_res.status_code == 422

    alice = register_and_fund_user(client, email="alice@example.com", deposit_minor=0, with_device=False)

    # Duplicate email fails
    dup = client.post(
        "/api/v1/auth/register",
        json={
            "email": "alice@example.com",
            "full_name": "Alice Dup",
            "password": "StrongPassword123!",
        },
    )
    assert dup.status_code == 409

    # Login & single-use refresh token rotation
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "StrongPassword123!"},
    )
    assert login.status_code == 200
    assert login.json()["user"]["email"] == "alice@example.com"
    old_refresh = alice["refresh_token"]

    ref = client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert ref.status_code == 200
    rotated_refresh = ref.json()["refresh_token"]
    assert rotated_refresh != old_refresh

    # Replaying old_refresh fails AND revokes rotated_refresh as theft mitigation
    replay_ref = client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert replay_ref.status_code == 401
    after_replay = client.post("/api/v1/auth/refresh", json={"refresh_token": rotated_refresh})
    assert after_replay.status_code == 401

    # Logout invalidates active refresh token
    login2 = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "StrongPassword123!"},
    )
    assert login2.status_code == 200
    fresh_refresh = login2.json()["refresh_token"]
    out_res = client.post("/api/v1/auth/logout", json={"refresh_token": fresh_refresh})
    assert out_res.status_code == 204
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": fresh_refresh}).status_code == 401

    # Wrong password rejected
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401

    # Non-admin blocked from admin endpoints
    admin_res = client.post("/api/v1/bank/reconcile", headers=alice["headers"])
    assert admin_res.status_code == 403


def test_wallet_ownership_and_no_float_money(client: TestClient) -> None:
    alice = register_and_fund_user(client, email="alice_own@example.com", deposit_minor=50_000, with_device=False)
    bob = register_and_fund_user(client, email="bob_own@example.com", deposit_minor=0, with_device=False)

    # Bob cannot inspect Alice's wallet balance
    res = client.get(f"/api/v1/wallets/{alice['wallet']['id']}/balance", headers=bob["headers"])
    assert res.status_code == 403

    # Float amount rejected strictly by Pydantic StrictInt
    bad_transfer = client.post(
        "/api/v1/transactions/online",
        json={
            "sender_wallet_id": alice["wallet"]["id"],
            "recipient_wallet_id": bob["wallet"]["id"],
            "amount_minor": 100.5,
            "currency": "INR",
            "idempotency_key": "idemp-float-001",
        },
        headers=alice["headers"],
    )
    assert bad_transfer.status_code == 422

    # Valid online transfer preserves total balance invariant
    ok_transfer = client.post(
        "/api/v1/transactions/online",
        json={
            "sender_wallet_id": alice["wallet"]["id"],
            "recipient_wallet_id": bob["wallet"]["id"],
            "amount_minor": 12_500,
            "currency": "INR",
            "idempotency_key": "idemp-p2p-001",
        },
        headers=alice["headers"],
    )
    assert ok_transfer.status_code == 201
    assert ok_transfer.json()["status"] == "SETTLED"

    # Idempotent retry returns same transaction without double-debit
    retry = client.post(
        "/api/v1/transactions/online",
        json={
            "sender_wallet_id": alice["wallet"]["id"],
            "recipient_wallet_id": bob["wallet"]["id"],
            "amount_minor": 12_500,
            "currency": "INR",
            "idempotency_key": "idemp-p2p-001",
        },
        headers=alice["headers"],
    )
    assert retry.status_code == 201
    assert retry.json()["tx_id"] == ok_transfer.json()["tx_id"]

    a_bal = client.get(f"/api/v1/wallets/{alice['wallet']['id']}/balance", headers=alice["headers"]).json()
    b_bal = client.get(f"/api/v1/wallets/{bob['wallet']['id']}/balance", headers=bob["headers"]).json()
    assert a_bal["available_minor"] == 37_500
    assert b_bal["available_minor"] == 12_500
    assert a_bal["ledger_balance_minor"] == 37_500
