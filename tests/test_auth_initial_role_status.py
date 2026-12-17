from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.security import VerifiedToken
from app.deps import get_or_create_profile


def _mock_db():
    added = []

    def _add(obj):
        added.append(obj)

    db = SimpleNamespace(
        scalar=AsyncMock(return_value=None),
        add=MagicMock(side_effect=_add),
        flush=AsyncMock(),
        rollback=AsyncMock(),
    )
    return db, added


@pytest.mark.asyncio
async def test_supabase_mode_ignores_jwt_role_and_status_claims(monkeypatch):
    monkeypatch.setattr("app.deps.settings.auth_mode", "supabase")
    monkeypatch.setattr("app.deps.settings.bootstrap_admin_emails", "")

    # Supabase JWTs always include top-level role="authenticated"; attacker claims must also be ignored.
    for raw_claims in (
        {"role": "authenticated", "status": "approved"},
        {"role": "admin", "status": "approved"},
    ):
        db, added = _mock_db()
        token = VerifiedToken(
            uid="supa-user-1",
            email="newuser@test.gov.in",
            name="New User",
            email_verified=True,
            raw_claims=raw_claims,
        )
        profile = await get_or_create_profile(db, token)
        assert profile.role == "trainee"
        assert profile.status == "pending"
        assert len(added) == 1


@pytest.mark.asyncio
async def test_supabase_mode_still_promotes_bootstrap_admin(monkeypatch):
    monkeypatch.setattr("app.deps.settings.auth_mode", "supabase")
    monkeypatch.setattr("app.deps.settings.bootstrap_admin_emails", "admin@test.gov.in")

    db, _ = _mock_db()
    token = VerifiedToken(
        uid="supa-admin-1",
        email="admin@test.gov.in",
        name="Bootstrap Admin",
        email_verified=True,
        raw_claims={"role": "authenticated"},
    )
    profile = await get_or_create_profile(db, token)
    assert profile.role == "admin"
    assert profile.status == "approved"


@pytest.mark.asyncio
async def test_dev_mode_allows_valid_fixture_roles_and_rejects_invalid_role(monkeypatch):
    monkeypatch.setattr("app.deps.settings.auth_mode", "dev")
    monkeypatch.setattr("app.deps.settings.env", "development")
    monkeypatch.setattr("app.deps.settings.bootstrap_admin_emails", "")

    db, _ = _mock_db()
    trainer_token = VerifiedToken(
        uid="dev-trainer-1",
        email="trainer@test.gov.in",
        name="Dev Trainer",
        raw_claims={"role": "trainer", "status": "approved"},
    )
    trainer_profile = await get_or_create_profile(db, trainer_token)
    assert trainer_profile.role == "trainer"
    assert trainer_profile.status == "approved"

    db2, _ = _mock_db()
    bad_role_token = VerifiedToken(
        uid="dev-bad-1",
        email="badrole@test.gov.in",
        name="Bad Role",
        raw_claims={"role": "authenticated"},
    )
    bad_profile = await get_or_create_profile(db2, bad_role_token)
    assert bad_profile.role == "trainee"
    assert bad_profile.status == "pending"


@pytest.mark.asyncio
async def test_dev_mode_ignores_invalid_role_for_existing_profile(monkeypatch):
    monkeypatch.setattr("app.deps.settings.auth_mode", "dev")
    monkeypatch.setattr("app.deps.settings.env", "development")
    monkeypatch.setattr("app.deps.settings.bootstrap_admin_emails", "")

    existing = SimpleNamespace(firebase_uid="dev-bad-1", role="trainee", status="pending")
    db, added = _mock_db()
    db.scalar = AsyncMock(return_value=existing)
    token = VerifiedToken(
        uid="dev-bad-1",
        email="badrole@test.gov.in",
        name="Bad Role",
        raw_claims={"role": "authenticated", "status": "approved"},
    )
    profile = await get_or_create_profile(db, token)
    assert profile is existing
    assert profile.role == "trainee"
    assert profile.status == "pending"
    assert added == []

    trainer_token = VerifiedToken(
        uid="dev-bad-1",
        email="badrole@test.gov.in",
        name="Bad Role",
        raw_claims={"role": "trainer", "status": "approved"},
    )
    profile = await get_or_create_profile(db, trainer_token)
    assert profile.role == "trainer"
    assert profile.status == "approved"
