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
    "Authorization": f"Bearer {_dev_token('enr-prog-trainer-1', 'enr-prog-trainer@test.gov.in', 'trainer', 'Progress Trainer')}"
}
TRAINEE_HEADERS = {
    "Authorization": f"Bearer {_dev_token('enr-prog-trainee-1', 'enr-prog-trainee@test.gov.in', 'trainee', 'Progress Trainee')}"
}


@pytest.mark.asyncio
async def test_progress_update_rejects_dropped_and_contradictory_statuses(
    client: AsyncClient,
):
    course_res = await client.post(
        "/api/v1/courses",
        headers=TRAINER_HEADERS,
        json={"title": "Enrollment Integrity Course", "status": "published"},
    )
    assert course_res.status_code == 201
    course_id = course_res.json()["id"]

    enroll_res = await client.post(
        f"/api/v1/courses/{course_id}/enroll",
        headers=TRAINEE_HEADERS,
    )
    assert enroll_res.status_code in (200, 201)
    enrollment_id = enroll_res.json()["id"]

    # 1. Cannot bypass /drop via progress update
    drop_bypass = await client.patch(
        f"/api/v1/enrollments/{enrollment_id}/progress",
        headers=TRAINEE_HEADERS,
        json={"progress_percent": 0, "status": "dropped"},
    )
    assert drop_bypass.status_code == 422

    # 2. Cannot mark completed below 100%
    premature_complete = await client.patch(
        f"/api/v1/enrollments/{enrollment_id}/progress",
        headers=TRAINEE_HEADERS,
        json={"progress_percent": 25, "status": "completed"},
    )
    assert premature_complete.status_code == 400
    assert premature_complete.json()["error"]["code"] == "invalid_enrollment_status"

    # 3. Cannot set non-completed status at 100%
    contradictory_100 = await client.patch(
        f"/api/v1/enrollments/{enrollment_id}/progress",
        headers=TRAINEE_HEADERS,
        json={"progress_percent": 100, "status": "in_progress"},
    )
    assert contradictory_100.status_code == 400
    assert contradictory_100.json()["error"]["code"] == "invalid_enrollment_status"

    # 4. Valid progression and regression keep status and completed_at consistent
    p50 = await client.patch(
        f"/api/v1/enrollments/{enrollment_id}/progress",
        headers=TRAINEE_HEADERS,
        json={"progress_percent": 50},
    )
    assert p50.status_code == 200
    assert p50.json()["status"] == "in_progress"
    assert p50.json()["completed_at"] is None

    p100 = await client.patch(
        f"/api/v1/enrollments/{enrollment_id}/progress",
        headers=TRAINEE_HEADERS,
        json={"progress_percent": 100},
    )
    assert p100.status_code == 200
    assert p100.json()["status"] == "completed"
    assert p100.json()["completed_at"] is not None

    # Lowering progress below 100% without explicit status reverts completed -> in_progress
    p_revert = await client.patch(
        f"/api/v1/enrollments/{enrollment_id}/progress",
        headers=TRAINEE_HEADERS,
        json={"progress_percent": 60},
    )
    assert p_revert.status_code == 200
    assert p_revert.json()["status"] == "in_progress"
    assert p_revert.json()["completed_at"] is None

    # Lowering progress to 0% without explicit status reverts to enrolled
    p_zero = await client.patch(
        f"/api/v1/enrollments/{enrollment_id}/progress",
        headers=TRAINEE_HEADERS,
        json={"progress_percent": 0},
    )
    assert p_zero.status_code == 200
    assert p_zero.json()["status"] == "enrolled"
    assert p_zero.json()["completed_at"] is None
