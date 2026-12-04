import base64
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from httpx import AsyncClient

from app.core.security import VerifiedToken
from app.deps import get_or_create_profile


def _dev_token(
    uid: str,
    email: str,
    role: str = "trainee",
    name: str = "Test User",
    status: str = "pending",
) -> str:
    payload = {
        "uid": uid,
        "sub": uid,
        "email": email,
        "name": name,
        "role": role,
        "status": status,
    }
    return base64.b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8")


@pytest.mark.asyncio
async def test_register_profile_allows_omitted_or_matching_email(client: AsyncClient):
    token = _dev_token(
        "reg-ok-1",
        "reg-ok-1@test.gov.in",
        role="trainee",
        name="Initial Name",
        status="pending",
    )
    headers = {"Authorization": f"Bearer {token}"}

    # Omitting email uses the verified token email and trims name.
    res = await client.post(
        "/api/v1/auth/register-profile",
        headers=headers,
        json={"name": "  Updated Name  ", "role": "trainee"},
    )
    assert res.status_code == 201
    body = res.json()
    assert body["email"] == "reg-ok-1@test.gov.in"
    assert body["name"] == "Updated Name"

    # Passing the same email with different casing succeeds idempotently.
    res_same = await client.post(
        "/api/v1/auth/register-profile",
        headers=headers,
        json={"email": "REG-OK-1@Test.Gov.In", "role": "trainee"},
    )
    assert res_same.status_code == 201
    assert res_same.json()["email"] == "reg-ok-1@test.gov.in"


@pytest.mark.asyncio
async def test_register_profile_rejects_mismatched_email(client: AsyncClient):
    attacker_token = _dev_token(
        "reg-attacker-1",
        "attacker@test.gov.in",
        role="trainee",
        name="Attacker",
        status="pending",
    )
    headers = {"Authorization": f"Bearer {attacker_token}"}

    # Attempt to overwrite profile email with another address (e.g., future admin or existing user).
    res = await client.post(
        "/api/v1/auth/register-profile",
        headers=headers,
        json={
            "name": "Spoofed",
            "email": "future-admin@test.gov.in",
            "role": "trainee",
        },
    )
    assert res.status_code == 403
    err = res.json()
    assert err["error"]["code"] == "email_mismatch"

    # Confirm the stored profile email was not modified.
    me_res = await client.get("/api/v1/auth/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "attacker@test.gov.in"


@pytest.mark.asyncio
async def test_get_or_create_profile_blocks_uid_rebind_on_unverified_email():
    existing = SimpleNamespace(
        firebase_uid="original-uid",
        email="victim@test.gov.in",
        role="trainer",
        status="approved",
    )
    db = SimpleNamespace(
        scalar=AsyncMock(return_value=existing),
        flush=AsyncMock(),
    )
    unverified_token = VerifiedToken(
        uid="attacker-uid",
        email="victim@test.gov.in",
        email_verified=False,
        raw_claims={},
    )

    with pytest.raises(HTTPException) as exc_info:
        await get_or_create_profile(db, unverified_token)

    assert exc_info.value.status_code == 409
    assert existing.firebase_uid == "original-uid"
    db.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_or_create_profile_allows_uid_rebind_on_verified_email():
    existing = SimpleNamespace(
        firebase_uid="legacy-uid",
        email="migrated@test.gov.in",
        role="trainee",
        status="approved",
    )
    db = SimpleNamespace(
        scalar=AsyncMock(return_value=existing),
        flush=AsyncMock(),
    )
    verified_token = VerifiedToken(
        uid="new-supabase-uid",
        email="migrated@test.gov.in",
        email_verified=True,
        raw_claims={},
    )

    resolved = await get_or_create_profile(db, verified_token)

    assert resolved.firebase_uid == "new-supabase-uid"
    db.flush.assert_awaited_once()
