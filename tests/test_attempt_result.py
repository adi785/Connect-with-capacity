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
    "Authorization": f"Bearer {_dev_token('res-admin-1', 'res-admin@test.gov.in', 'admin', 'Result Admin')}"
}
TRAINER_HEADERS = {
    "Authorization": f"Bearer {_dev_token('res-trainer-1', 'res-trainer@test.gov.in', 'trainer', 'Result Trainer')}"
}
OTHER_TRAINER_HEADERS = {
    "Authorization": f"Bearer {_dev_token('res-trainer-2', 'res-trainer2@test.gov.in', 'trainer', 'Other Trainer')}"
}
TRAINEE_HEADERS = {
    "Authorization": f"Bearer {_dev_token('res-trainee-1', 'res-trainee@test.gov.in', 'trainee', 'Result Trainee')}"
}
OTHER_TRAINEE_HEADERS = {
    "Authorization": f"Bearer {_dev_token('res-trainee-2', 'res-trainee2@test.gov.in', 'trainee', 'Other Trainee')}"
}


@pytest.mark.asyncio
async def test_get_attempt_result_returns_graded_answers_for_authorized_callers(
    client: AsyncClient,
):
    course_res = await client.post(
        "/api/v1/courses",
        headers=TRAINER_HEADERS,
        json={"title": "Attempt Result Course", "status": "published"},
    )
    assert course_res.status_code == 201
    course_id = course_res.json()["id"]

    assess_res = await client.post(
        "/api/v1/assessments",
        headers=TRAINER_HEADERS,
        json={"course_id": course_id, "title": "Result Quiz", "pass_percentage": 50, "status": "draft"},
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
                    "marks": 2,
                    "options": [
                        {"option_text": "3", "is_correct": False},
                        {"option_text": "4", "is_correct": True},
                    ],
                }
            ]
        },
    )
    assert q_res.status_code == 201
    question = q_res.json()["questions"][0]
    correct_opt = next(o["id"] for o in question["options"] if o["is_correct"])

    pub_res = await client.patch(
        f"/api/v1/assessments/{assessment_id}",
        headers=TRAINER_HEADERS,
        json={"status": "published"},
    )
    assert pub_res.status_code == 200

    enroll_res = await client.post(
        f"/api/v1/courses/{course_id}/enroll",
        headers=TRAINEE_HEADERS,
    )
    assert enroll_res.status_code in (200, 201)

    start_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/attempts",
        headers=TRAINEE_HEADERS,
    )
    assert start_res.status_code == 201
    attempt_id = start_res.json()["id"]

    # In-progress attempt must hide the answer key (409)
    in_prog = await client.get(f"/api/v1/attempts/{attempt_id}", headers=TRAINEE_HEADERS)
    assert in_prog.status_code == 409
    assert in_prog.json()["error"]["code"] == "attempt_in_progress"

    submit_res = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        headers=TRAINEE_HEADERS,
        json={"answers": [{"question_id": question["id"], "selected_option_id": correct_opt}]},
    )
    assert submit_res.status_code == 200

    # Owning trainee, course-owning trainer, and admin can all read the submitted result
    for headers in (TRAINEE_HEADERS, TRAINER_HEADERS, ADMIN_HEADERS):
        res = await client.get(f"/api/v1/attempts/{attempt_id}", headers=headers)
        assert res.status_code == 200
        body = res.json()
        assert body["id"] == attempt_id
        assert body["status"] == "submitted"
        assert body["passed"] is True
        assert body["total_marks"] == 2
        assert body["obtained_marks"] == 2
        assert body["certificate_issued"] is True
        assert len(body["answers"]) == 1
        assert body["answers"][0]["correct_option_id"] == correct_opt
        assert body["answers"][0]["is_correct"] is True

    # Unrelated trainee and non-owning trainer receive 404
    for headers in (OTHER_TRAINEE_HEADERS, OTHER_TRAINER_HEADERS):
        denied = await client.get(f"/api/v1/attempts/{attempt_id}", headers=headers)
        assert denied.status_code == 404
        assert denied.json()["error"]["code"] == "attempt_not_found"
