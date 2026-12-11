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


ADMIN_HEADERS = {
    "Authorization": f"Bearer {_dev_token('comp-admin-1', 'comp-admin@test.gov.in', 'admin', 'Comp Admin')}"
}
TRAINER_HEADERS = {
    "Authorization": f"Bearer {_dev_token('comp-trainer-1', 'comp-trainer@test.gov.in', 'trainer', 'Comp Trainer')}"
}
TRAINEE_HEADERS = {
    "Authorization": f"Bearer {_dev_token('comp-trainee-1', 'comp-trainee@test.gov.in', 'trainee', 'Comp Trainee')}"
}


@pytest.mark.asyncio
async def test_competency_self_declare_and_admin_upsert_insert_and_update(
    client: AsyncClient,
):
    subj_res = await client.post(
        "/api/v1/subjects",
        headers=ADMIN_HEADERS,
        json={"name": "Cloud Architecture", "category": "Infrastructure"},
    )
    assert subj_res.status_code == 201
    subject_id = subj_res.json()["id"]

    # Fetch trainer's profile id via /auth/me.
    me_res = await client.get("/api/v1/auth/me", headers=TRAINER_HEADERS)
    assert me_res.status_code == 200
    trainer_profile_id = me_res.json()["trainer_profile_id"]

    # 1. Trainer self-declares competency (INSERT path).
    self_insert = await client.post(
        "/api/v1/competencies/self",
        headers=TRAINER_HEADERS,
        json={"subjectId": subject_id, "proficiency_score": 7.5},
    )
    assert self_insert.status_code == 201
    body = self_insert.json()
    assert body["subject_id"] == subject_id
    assert body["trainer_profile_id"] == trainer_profile_id
    assert body["proficiency_score"] == 7.5
    assert body["source"] == "self_declared"
    assert body["updated_at"] is not None

    # 2. Trainer updates self-declared competency (UPDATE path).
    self_update = await client.post(
        "/api/v1/competencies/self",
        headers=TRAINER_HEADERS,
        json={"subjectId": subject_id, "proficiency_score": 8.5},
    )
    assert self_update.status_code == 201
    assert self_update.json()["proficiency_score"] == 8.5
    assert self_update.json()["source"] == "self_declared"
    assert self_update.json()["updated_at"] is not None

    # 3. Admin overrides competency (UPDATE path with admin_assigned source).
    admin_upsert = await client.post(
        "/api/v1/competencies",
        headers=ADMIN_HEADERS,
        json={
            "trainerProfileId": trainer_profile_id,
            "subjectId": subject_id,
            "proficiency_score": 9.0,
            "source": "admin_assigned",
        },
    )
    assert admin_upsert.status_code == 201
    assert admin_upsert.json()["proficiency_score"] == 9.0
    assert admin_upsert.json()["source"] == "admin_assigned"
    assert admin_upsert.json()["updated_at"] is not None

    # 4. Non-admin cannot call admin competency upsert endpoint.
    forbidden_res = await client.post(
        "/api/v1/competencies",
        headers=TRAINEE_HEADERS,
        json={
            "trainerProfileId": trainer_profile_id,
            "subjectId": subject_id,
            "proficiency_score": 10.0,
        },
    )
    assert forbidden_res.status_code == 403
