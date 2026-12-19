import base64
import json

import pytest
from httpx import AsyncClient


def _dev_token(uid: str, email: str, role: str, name: str) -> str:
    payload = {
        "uid": uid,
        "sub": uid,
        "email": email,
        "name": name,
        "role": role,
        "status": "approved",
    }
    return base64.b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8")


TRAINER_HEADERS = {
    "Authorization": f"Bearer {_dev_token('link-url-trainer-1', 'link-url-trainer@test.gov.in', 'trainer', 'Link URL Trainer')}"
}


@pytest.mark.asyncio
async def test_create_link_resource_validates_scheme_and_host(client: AsyncClient):
    course_res = await client.post(
        "/api/v1/courses",
        headers=TRAINER_HEADERS,
        json={"title": "Link Validation Course", "status": "draft"},
    )
    assert course_res.status_code == 201
    course_id = course_res.json()["id"]

    mod_res = await client.post(
        f"/api/v1/courses/{course_id}/modules",
        headers=TRAINER_HEADERS,
        json={"title": "Module 1"},
    )
    assert mod_res.status_code == 201
    module_id = mod_res.json()["id"]

    for bad_url in (
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "ftp://example.com/file.pdf",
        "https://",
        "http://",
        "not-a-url",
    ):
        res = await client.post(
            f"/api/v1/modules/{module_id}/resources/link",
            headers=TRAINER_HEADERS,
            json={"title": "Bad Link", "url": bad_url},
        )
        assert res.status_code == 400, f"Expected 400 for {bad_url!r}, got {res.status_code}"
        assert res.json()["error"]["code"] == "invalid_url"

    ok_res = await client.post(
        f"/api/v1/modules/{module_id}/resources/link",
        headers=TRAINER_HEADERS,
        json={"title": "Good Link", "url": "  HTTPS://example.com/guide  "},
    )
    assert ok_res.status_code == 201
    assert ok_res.json()["file_url"] == "HTTPS://example.com/guide"

    blank_res = await client.post(
        f"/api/v1/modules/{module_id}/resources/link",
        headers=TRAINER_HEADERS,
        json={"title": "Blank Link", "url": "   "},
    )
    assert blank_res.status_code == 422
