import base64
import json

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.schemas.auth import CertificateCreate, TraineeProfileUpdate, TrainerProfileUpdate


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


TRAINEE_HEADERS = {
    "Authorization": f"Bearer {_dev_token('url-val-trainee-1', 'url-val-trainee@test.gov.in', 'trainee', 'URL Trainee')}"
}
TRAINER_HEADERS = {
    "Authorization": f"Bearer {_dev_token('url-val-trainer-1', 'url-val-trainer@test.gov.in', 'trainer', 'URL Trainer')}"
}

DANGEROUS_URLS = [
    "javascript:alert(1)",
    "  javascript:alert(1) ",
    "data:text/html,<script>alert(1)</script>",
    "vbscript:msgbox(1)",
    "file:///etc/passwd",
    "https://",
    "not-a-url",
]


@pytest.mark.parametrize("bad_url", DANGEROUS_URLS)
def test_schema_rejects_unsafe_url_schemes(bad_url: str):
    with pytest.raises(ValidationError):
        CertificateCreate(title="Cert", file_url=bad_url)
    with pytest.raises(ValidationError):
        TraineeProfileUpdate(profile_photo_url=bad_url)
    with pytest.raises(ValidationError):
        TrainerProfileUpdate(profile_photo_url=bad_url)


def test_schema_accepts_http_https_and_normalizes_blank():
    cert = CertificateCreate(title="Cert", file_url="  https://example.com/cert.pdf  ")
    assert cert.file_url == "https://example.com/cert.pdf"

    trainee = TraineeProfileUpdate(profile_photo_url="https://cdn.example.com/avatar.png")
    assert trainee.profile_photo_url == "https://cdn.example.com/avatar.png"

    cleared = TraineeProfileUpdate(profile_photo_url="   ")
    assert cleared.profile_photo_url is None

    trainer = TrainerProfileUpdate(profile_photo_url="http://example.com/trainer.jpg")
    assert trainer.profile_photo_url == "http://example.com/trainer.jpg"


@pytest.mark.asyncio
async def test_certificate_and_trainer_endpoints_enforce_url_validation(
    client: AsyncClient,
):
    bad_cert = await client.post(
        "/api/v1/profile/trainee/certificates",
        headers=TRAINEE_HEADERS,
        json={"title": "Bad Cert", "file_url": "javascript:alert(1)"},
    )
    assert bad_cert.status_code == 422

    ok_cert = await client.post(
        "/api/v1/profile/trainee/certificates",
        headers=TRAINEE_HEADERS,
        json={"title": "Verified Cert", "file_url": "  https://example.com/cert.pdf  "},
    )
    assert ok_cert.status_code == 201
    assert ok_cert.json()["file_url"] == "https://example.com/cert.pdf"

    bad_trainer = await client.patch(
        "/api/v1/profile/trainer",
        headers=TRAINER_HEADERS,
        json={"profile_photo_url": "data:text/html,<script>alert(1)</script>"},
    )
    assert bad_trainer.status_code == 422

    ok_trainer = await client.patch(
        "/api/v1/profile/trainer",
        headers=TRAINER_HEADERS,
        json={"profile_photo_url": "http://example.com/trainer.jpg"},
    )
    assert ok_trainer.status_code == 200
    assert ok_trainer.json()["profile_photo_url"] == "http://example.com/trainer.jpg"
