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
    "Authorization": f"Bearer {_dev_token('qlock-trainer-1', 'qlock-trainer@test.gov.in', 'trainer', 'QLock Trainer')}"
}
TRAINEE_HEADERS = {
    "Authorization": f"Bearer {_dev_token('qlock-trainee-1', 'qlock-trainee@test.gov.in', 'trainee', 'QLock Trainee')}"
}


@pytest.mark.asyncio
async def test_questions_editable_before_attempts_then_locked_after_attempt(
    client: AsyncClient,
):
    course_res = await client.post(
        "/api/v1/courses",
        headers=TRAINER_HEADERS,
        json={"title": "Question Lock Course", "status": "published"},
    )
    assert course_res.status_code == 201
    course_id = course_res.json()["id"]

    enroll_res = await client.post(
        f"/api/v1/courses/{course_id}/enroll", headers=TRAINEE_HEADERS
    )
    assert enroll_res.status_code == 201

    assess_res = await client.post(
        "/api/v1/assessments",
        headers=TRAINER_HEADERS,
        json={"course_id": course_id, "title": "Locked Quiz", "status": "draft"},
    )
    assert assess_res.status_code == 201
    assessment_id = assess_res.json()["id"]

    # Add two questions before any attempts exist -> allowed.
    q_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/questions",
        headers=TRAINER_HEADERS,
        json={
            "questions": [
                {
                    "question_text": "Q1",
                    "marks": 5,
                    "options": [
                        {"option_text": "A", "is_correct": True},
                        {"option_text": "B", "is_correct": False},
                    ],
                },
                {
                    "question_text": "Q2 (to delete)",
                    "marks": 5,
                    "options": [
                        {"option_text": "C", "is_correct": True},
                        {"option_text": "D", "is_correct": False},
                    ],
                },
            ]
        },
    )
    assert q_res.status_code == 201
    questions = q_res.json()["questions"]
    q1_id = questions[0]["id"]
    q1_correct = next(o["id"] for o in questions[0]["options"] if o["is_correct"])
    q2_id = questions[1]["id"]

    # Deleting a question before any attempts exist -> allowed.
    del_ok = await client.delete(
        f"/api/v1/questions/{q2_id}", headers=TRAINER_HEADERS
    )
    assert del_ok.status_code == 204

    pub_res = await client.patch(
        f"/api/v1/assessments/{assessment_id}",
        headers=TRAINER_HEADERS,
        json={"status": "published"},
    )
    assert pub_res.status_code == 200

    # Trainee starts and submits an attempt.
    start_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/attempts", headers=TRAINEE_HEADERS
    )
    assert start_res.status_code == 201
    attempt_id = start_res.json()["id"]

    # Even while in_progress, adding or deleting questions must be rejected.
    add_locked = await client.post(
        f"/api/v1/assessments/{assessment_id}/questions",
        headers=TRAINER_HEADERS,
        json={
            "questions": [
                {
                    "question_text": "Q3",
                    "marks": 5,
                    "options": [
                        {"option_text": "E", "is_correct": True},
                        {"option_text": "F", "is_correct": False},
                    ],
                }
            ]
        },
    )
    assert add_locked.status_code == 409
    assert add_locked.json()["error"]["code"] == "assessment_has_attempts"

    del_locked = await client.delete(
        f"/api/v1/questions/{q1_id}", headers=TRAINER_HEADERS
    )
    assert del_locked.status_code == 409
    assert del_locked.json()["error"]["code"] == "assessment_has_attempts"

    # Submit and verify score/total_marks remain intact.
    submit_res = await client.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        headers=TRAINEE_HEADERS,
        json={"answers": [{"question_id": q1_id, "selected_option_id": q1_correct}]},
    )
    assert submit_res.status_code == 200
    result = submit_res.json()
    assert result["obtained_marks"] == 5
    assert result["total_marks"] == 5
    assert result["score"] == 100.0
