"""Regression tests for the default CORS origin trust boundary."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings, settings
from app.main import create_app


@pytest.mark.asyncio
async def test_cors_allows_exact_frontend_and_local_origins_but_rejects_other_vercel_apps(
    monkeypatch,
):
    """Only configured frontend hosts and local development hosts are trusted."""
    monkeypatch.setattr(
        settings,
        "cors_origins",
        "https://capacity-connect-three.vercel.app",
    )
    monkeypatch.setattr(
        settings,
        "cors_origin_regex",
        Settings.model_fields["cors_origin_regex"].default,
    )

    app = create_app()
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        frontend_response = await client.options(
            "/health",
            headers={
                "Origin": "https://capacity-connect-three.vercel.app",
                "Access-Control-Request-Method": "GET",
            },
        )
        localhost_response = await client.options(
            "/health",
            headers={
                "Origin": "http://localhost:4173",
                "Access-Control-Request-Method": "GET",
            },
        )
        untrusted_preview_response = await client.options(
            "/health",
            headers={
                "Origin": "https://untrusted-preview.vercel.app",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert frontend_response.status_code == 200
    assert (
        frontend_response.headers["access-control-allow-origin"]
        == "https://capacity-connect-three.vercel.app"
    )
    assert frontend_response.headers["access-control-allow-credentials"] == "true"

    assert localhost_response.status_code == 200
    assert localhost_response.headers["access-control-allow-origin"] == "http://localhost:4173"

    assert untrusted_preview_response.status_code == 400
    assert "access-control-allow-origin" not in untrusted_preview_response.headers
