import base64
import json

import pytest
from httpx import AsyncClient


def _dev_token(uid: str, email: str, role: str = "trainee", name: str = "Test User") -> str:
    payload = {
        "uid": uid,
        "sub": uid,
        "email": email,
        "name": name,
        "role": role,
        "status": "approved",
    }
    return base64.b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8")


@pytest.mark.asyncio
async def test_patch_me_updates_core_profile_without_missing_greenlet(client: AsyncClient):
    token = _dev_token("prof-upd-1", "prof-upd-1@test.gov.in", "trainee", "Original Name")
    headers = {"Authorization": f"Bearer {token}"}

    res = await client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"name": "  Updated Core Name  ", "mfa_enabled": True},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["name"] == "Updated Core Name"
    assert body["mfa_enabled"] is True
    assert body["updated_at"] is not None

    # Profile prefix alias works identically.
    alias_res = await client.patch(
        "/api/v1/profile/me",
        headers=headers,
        json={"name": "Alias Updated Name"},
    )
    assert alias_res.status_code == 200
    assert alias_res.json()["name"] == "Alias Updated Name"


@pytest.mark.asyncio
async def test_patch_trainee_profile_updates_without_missing_greenlet(client: AsyncClient):
    token = _dev_token("trainee-upd-1", "trainee-upd-1@test.gov.in", "trainee", "Trainee User")
    headers = {"Authorization": f"Bearer {token}"}

    res = await client.patch(
        "/api/v1/profile/trainee",
        headers=headers,
        json={
            "headline": "Backend Engineer",
            "bio": "Learning distributed systems.",
            "profile_photo_url": "https://cdn.example.test/avatar.png",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["headline"] == "Backend Engineer"
    assert body["bio"] == "Learning distributed systems."
    assert body["profile_photo_url"] == "https://cdn.example.test/avatar.png"
    assert body["updated_at"] is not None
    assert body["qualifications"] == []
    assert body["skills"] == []
