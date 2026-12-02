import base64
import datetime as dt
import json
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from app.db.models import Assessment, AssessmentAttempt
from tests.conftest import test_session_factory as _session_factory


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
    "Authorization": f"Bearer {_dev_token('exp-trainer-1', 'exp-trainer@test.gov.in', 'trainer', 'Expiry Trainer')}"
}
TRAINEE_HEADERS = {
    "Authorization": f"Bearer {_dev_token('exp-trainee-1', 'exp-trainee@test.gov.in', 'trainee', 'Expiry Trainee')}"
}


async def _create_published_assessment(
    client: AsyncClient,
    *,
    time_limit_minutes: int | None = 15,
    deadline: dt.datetime | None = None,
) -> dict[str, str]:
    course_res = await client.post(
        "/api/v1/courses",
        headers=TRAINER_HEADERS,
        json={"title": "Timed Assessment Course", "status": "published"},
    )
    assert course_res.status_code == 201
    course_id = course_res.json()["id"]

    enroll_res = await client.post(
        f"/api/v1/courses/{course_id}/enroll", headers=TRAINEE_HEADERS
    )
    assert enroll_res.status_code == 201

    payload: dict = {
        "course_id": course_id,
        "title": "Timed Quiz",
        "status": "draft",
    }
    if time_limit_minutes is not None:
        payload["time_limit_minutes"] = time_limit_minutes
    if deadline is not None:
        payload["deadline"] = deadline.isoformat()

    assess_res = await client.post(
        "/api/v1/assessments", headers=TRAINER_HEADERS, json=payload
    )
    assert assess_res.status_code == 201
    assessment_id = assess_res.json()["id"]

    q_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/questions",
        headers=TRAINER_HEADERS,
        json={
            "questions": [
                {
                    "question_text": "1 + 1 = ?",
                    "marks": 1,
                    "options": [
                        {"option_text": "1", "is_correct": False},
                        {"option_text": "2", "is_correct": True},
                    ],
                }
            ]
        },
    )
    assert q_res.status_code == 201
    q_data = q_res.json()["questions"][0]
    correct_opt = next(o["id"] for o in q_data["options"] if o["is_correct"])

    pub_res = await client.patch(
        f"/api/v1/assessments/{assessment_id}",
        headers=TRAINER_HEADERS,
        json={"status": "published"},
    )
    assert pub_res.status_code == 200

    return {
        "assessment_id": assessment_id,
        "question_id": q_data["id"],
        "correct_option_id": correct_opt,
    }


@pytest.mark.asyncio
async def test_expired_attempt_status_is_persisted_on_submit_and_blocks_retake(
    client: AsyncClient,
):
    ctx = await _create_published_assessment(client, time_limit_minutes=10)
    assessment_id = ctx["assessment_id"]

    start_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/attempts", headers=TRAINEE_HEADERS
    )
    assert start_res.status_code == 201
    attempt_id = start_res.json()["id"]

    # Backdate started_at so the 10-minute timer has elapsed.
    past_start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=20)
    async with _session_factory() as session:
        await session.execute(
            update(AssessmentAttempt)
            .where(AssessmentAttempt.id == uuid.UUID(attempt_id))
            .values(started_at=past_start)
        )
        await session.commit()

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
    assert submit_res.status_code == 409
    assert submit_res.json()["error"]["code"] == "attempt_expired"

    # Verify the expired status was actually committed (not rolled back).
    list_res = await client.get(
        f"/api/v1/attempts?assessmentId={assessment_id}", headers=TRAINEE_HEADERS
    )
    assert list_res.status_code == 200
    assert list_res.json()["items"][0]["status"] == "expired"

    # Starting a new attempt must be rejected once the previous attempt expired.
    retry_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/attempts", headers=TRAINEE_HEADERS
    )
    assert retry_res.status_code == 409
    assert retry_res.json()["error"]["code"] == "attempt_expired"


@pytest.mark.asyncio
async def test_expired_attempt_status_is_persisted_on_resume_attempt(
    client: AsyncClient,
):
    ctx = await _create_published_assessment(client, time_limit_minutes=5)
    assessment_id = ctx["assessment_id"]

    start_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/attempts", headers=TRAINEE_HEADERS
    )
    assert start_res.status_code == 201
    attempt_id = start_res.json()["id"]

    past_start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=15)
    async with _session_factory() as session:
        await session.execute(
            update(AssessmentAttempt)
            .where(AssessmentAttempt.id == uuid.UUID(attempt_id))
            .values(started_at=past_start)
        )
        await session.commit()

    resume_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/attempts", headers=TRAINEE_HEADERS
    )
    assert resume_res.status_code == 409
    assert resume_res.json()["error"]["code"] == "attempt_expired"

    list_res = await client.get(
        f"/api/v1/attempts?assessmentId={assessment_id}", headers=TRAINEE_HEADERS
    )
    assert list_res.status_code == 200
    assert list_res.json()["items"][0]["status"] == "expired"

    # A second call still rejects rather than opening a fresh attempt.
    retry_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/attempts", headers=TRAINEE_HEADERS
    )
    assert retry_res.status_code == 409
    assert retry_res.json()["error"]["code"] == "attempt_expired"


@pytest.mark.asyncio
async def test_submit_attempt_enforces_assessment_deadline(client: AsyncClient):
    future_deadline = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)
    ctx = await _create_published_assessment(
        client, time_limit_minutes=None, deadline=future_deadline
    )
    assessment_id = ctx["assessment_id"]

    start_res = await client.post(
        f"/api/v1/assessments/{assessment_id}/attempts", headers=TRAINEE_HEADERS
    )
    assert start_res.status_code == 201
    attempt_id = start_res.json()["id"]

    # Move the assessment deadline into the past while the attempt is in progress.
    past_deadline = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)
    async with _session_factory() as session:
        await session.execute(
            update(Assessment)
            .where(Assessment.id == uuid.UUID(assessment_id))
            .values(deadline=past_deadline)
        )
        await session.commit()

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
    assert submit_res.status_code == 409
    assert submit_res.json()["error"]["code"] == "deadline_passed"

    list_res = await client.get(
        f"/api/v1/attempts?assessmentId={assessment_id}", headers=TRAINEE_HEADERS
    )
    assert list_res.status_code == 200
    assert list_res.json()["items"][0]["status"] == "expired"
