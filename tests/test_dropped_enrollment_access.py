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
    "Authorization": f"Bearer {_dev_token('drop-trainer-1', 'drop-trainer@test.gov.in', 'trainer', 'Drop Trainer')}"
}
TRAINEE_HEADERS = {
    "Authorization": f"Bearer {_dev_token('drop-trainee-1', 'drop-trainee@test.gov.in', 'trainee', 'Drop Trainee')}"
}


async def _setup_published_course_with_assessment(client: AsyncClient) -> dict[str, str]:
    course_res = await client.post(
        "/api/v1/courses",
        headers=TRAINER_HEADERS,
        json={"title": "Dropped Enrollment Access Course", "status": "published"},
    )
    assert course_res.status_code == 201
    course_id = course_res.json()["id"]

    module_res = await client.post(
        f"/api/v1/courses/{course_id}/modules",
        headers=TRAINER_HEADERS,
        json={"title": "Module 1", "sequenceNo": 1},
    )
    assert module_res.status_code == 201
    module_id = module_res.json()["id"]

    resource_res = await client.post(
        f"/api/v1/modules/{module_id}/resources/link",
        headers=TRAINER_HEADERS,
        json={"title": "Reference Link", "url": "https://example.com/guide"},
    )
    assert resource_res.status_code == 201
    resource_id = resource_res.json()["id"]

    assess_res = await client.post(
        "/api/v1/assessments",
        headers=TRAINER_HEADERS,
        json={"course_id": course_id, "title": "Course Quiz", "status": "draft"},
    )
    assert assess_res.status_code == 201
    assessment_id = assess_res.json()["id"]

    q_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/questions",
        headers=TRAINER_HEADERS,
        json={
            "questions": [
                {
                    "question_text": "2 + 2 = ?",
                    "marks": 1,
                    "options": [
                        {"option_text": "3", "is_correct": False},
                        {"option_text": "4", "is_correct": True},
                    ],
                }
            ]
        },
    )
    assert q_res.status_code == 201
    q_data = q_res.json()["questions"][0]
    question_id = q_data["id"]
    correct_option_id = next(o["id"] for o in q_data["options"] if o["is_correct"])

    pub_res = await client.patch(
        f"/api/v1/assessments/{assessment_id}",
        headers=TRAINER_HEADERS,
        json={"status": "published"},
    )
    assert pub_res.status_code == 200

    return {
        "course_id": course_id,
        "resource_id": resource_id,
        "assessment_id": assessment_id,
        "question_id": question_id,
        "correct_option_id": correct_option_id,
    }


@pytest.mark.asyncio
async def test_dropped_enrollment_revokes_course_assessment_and_feedback_access(
    client: AsyncClient,
):
    ctx = await _setup_published_course_with_assessment(client)
    course_id = ctx["course_id"]
    resource_id = ctx["resource_id"]
    assessment_id = ctx["assessment_id"]

    # Enroll -> full trainee access works
    enroll_res = await client.post(f"/api/v1/courses/{course_id}/enroll", headers=TRAINEE_HEADERS)
    assert enroll_res.status_code == 201
    enrollment_id = enroll_res.json()["id"]

    detail_res = await client.get(f"/api/v1/courses/{course_id}", headers=TRAINEE_HEADERS)
    assert detail_res.status_code == 200
    assert detail_res.json()["modules"][0]["resources"][0]["file_url"] == "https://example.com/guide"

    dl_res = await client.get(f"/api/v1/resources/{resource_id}/download-url", headers=TRAINEE_HEADERS)
    assert dl_res.status_code == 200

    assess_list = await client.get(f"/api/v1/assessments?courseId={course_id}", headers=TRAINEE_HEADERS)
    assert assess_list.status_code == 200
    assert any(a["id"] == assessment_id for a in assess_list.json()["items"])

    # Drop the course
    drop_res = await client.post(f"/api/v1/enrollments/{enrollment_id}/drop", headers=TRAINEE_HEADERS)
    assert drop_res.status_code == 200

    # 1. Course detail hides resource URLs
    detail_after = await client.get(f"/api/v1/courses/{course_id}", headers=TRAINEE_HEADERS)
    assert detail_after.status_code == 200
    assert detail_after.json()["modules"][0]["resources"][0]["file_url"] is None

    # 2. Resource download URL is forbidden
    dl_after = await client.get(f"/api/v1/resources/{resource_id}/download-url", headers=TRAINEE_HEADERS)
    assert dl_after.status_code == 403

    # 3. Assessment listing, paper view, and attempt start are blocked
    assess_list_after = await client.get(
        f"/api/v1/assessments?courseId={course_id}", headers=TRAINEE_HEADERS
    )
    assert assess_list_after.status_code == 200
    assert all(a["id"] != assessment_id for a in assess_list_after.json()["items"])

    assess_get_after = await client.get(
        f"/api/v1/assessments/{assessment_id}", headers=TRAINEE_HEADERS
    )
    assert assess_get_after.status_code == 403

    attempt_after = await client.post(
        f"/api/v1/assessments/{assessment_id}/attempts", headers=TRAINEE_HEADERS
    )
    assert attempt_after.status_code == 403

    # 4. Progress update on a dropped enrollment is rejected
    prog_after = await client.patch(
        f"/api/v1/enrollments/{enrollment_id}/progress",
        headers=TRAINEE_HEADERS,
        json={"progress_percent": 100},
    )
    assert prog_after.status_code == 409

    # 5. Feedback submission on a dropped course is rejected
    fb_after = await client.post(
        f"/api/v1/courses/{course_id}/feedback",
        headers=TRAINEE_HEADERS,
        json={"rating": 5, "comments": "Dropped"},
    )
    assert fb_after.status_code == 403

    # Re-enrolling restores access
    reenroll_res = await client.post(f"/api/v1/courses/{course_id}/enroll", headers=TRAINEE_HEADERS)
    assert reenroll_res.status_code == 201
    assert reenroll_res.json()["status"] == "enrolled"

    dl_reenrolled = await client.get(
        f"/api/v1/resources/{resource_id}/download-url", headers=TRAINEE_HEADERS
    )
    assert dl_reenrolled.status_code == 200

    assess_reenrolled = await client.get(
        f"/api/v1/assessments/{assessment_id}", headers=TRAINEE_HEADERS
    )
    assert assess_reenrolled.status_code == 200


@pytest.mark.asyncio
async def test_cannot_submit_attempt_after_dropping_course(client: AsyncClient):
    ctx = await _setup_published_course_with_assessment(client)
    course_id = ctx["course_id"]
    assessment_id = ctx["assessment_id"]

    enroll_res = await client.post(f"/api/v1/courses/{course_id}/enroll", headers=TRAINEE_HEADERS)
    assert enroll_res.status_code == 201
    enrollment_id = enroll_res.json()["id"]

    attempt_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/attempts", headers=TRAINEE_HEADERS
    )
    assert attempt_res.status_code == 201
    attempt_id = attempt_res.json()["id"]

    drop_res = await client.post(f"/api/v1/enrollments/{enrollment_id}/drop", headers=TRAINEE_HEADERS)
    assert drop_res.status_code == 200

    submit_res = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        headers=TRAINEE_HEADERS,
        json={
            "answers": [
                {
                    "question_id": ctx["question_id"],
                    "selected_option_id": ctx["correct_option_id"],
                }
            ]
        },
    )
    assert submit_res.status_code == 403
