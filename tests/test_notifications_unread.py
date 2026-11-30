import base64
import datetime as dt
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
    "Authorization": f"Bearer {_dev_token('notif-admin-1', 'notif-admin@test.gov.in', 'admin', 'Notif Admin')}"
}
TRAINEE_HEADERS = {
    "Authorization": f"Bearer {_dev_token('notif-trainee-1', 'notif-trainee@test.gov.in', 'trainee', 'Notif Trainee')}"
}


@pytest.mark.asyncio
async def test_unread_count_ignores_archived_expired_and_draft_notifications(
    client: AsyncClient,
):
    # 1. Admin publishes two notifications, trainee reads the first one, then admin archives it
    n1 = await client.post(
        "/api/v1/notifications",
        headers=ADMIN_HEADERS,
        json={"title": "Notice 1 (will archive)", "targetRole": "all", "status": "published"},
    )
    assert n1.status_code == 201
    n1_id = n1.json()["id"]

    n2 = await client.post(
        "/api/v1/notifications",
        headers=ADMIN_HEADERS,
        json={"title": "Notice 2 (stays unread)", "targetRole": "trainee", "status": "published"},
    )
    assert n2.status_code == 201
    n2_id = n2.json()["id"]

    mark_res = await client.post(f"/api/v1/notifications/{n1_id}/read", headers=TRAINEE_HEADERS)
    assert mark_res.status_code == 200

    # Archive n1 (so trainee has a NotificationRead row for an archived item)
    arch_res = await client.patch(
        f"/api/v1/notifications/{n1_id}",
        headers=ADMIN_HEADERS,
        json={"status": "archived"},
    )
    assert arch_res.status_code == 200

    # 2. Admin also creates a draft and an already-expired notification
    draft_res = await client.post(
        "/api/v1/notifications",
        headers=ADMIN_HEADERS,
        json={"title": "Draft Notice", "targetRole": "all", "status": "draft"},
    )
    assert draft_res.status_code == 201

    past = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)).isoformat()
    exp_res = await client.post(
        "/api/v1/notifications",
        headers=ADMIN_HEADERS,
        json={"title": "Expired Notice", "targetRole": "all", "status": "published", "expiresAt": past},
    )
    assert exp_res.status_code == 201

    # 3. Unread count must still be 1 (Notice 2) across unread-count, feed, and trainee dashboard
    badge_res = await client.get("/api/v1/notifications/unread-count", headers=TRAINEE_HEADERS)
    assert badge_res.status_code == 200
    assert badge_res.json()["unread_count"] == 1

    feed_res = await client.get("/api/v1/notifications", headers=TRAINEE_HEADERS)
    assert feed_res.status_code == 200
    feed_data = feed_res.json()
    assert feed_data["unread_count"] == 1
    assert feed_data["total"] == 1
    assert [item["id"] for item in feed_data["items"]] == [n2_id]

    dash_res = await client.get("/api/v1/dashboard/trainee", headers=TRAINEE_HEADERS)
    assert dash_res.status_code == 200
    assert dash_res.json()["unread_notifications"] == 1


@pytest.mark.asyncio
async def test_unread_only_feed_returns_filtered_total(client: AsyncClient):
    # Create two published notifications for trainees, mark one read
    a1 = await client.post(
        "/api/v1/notifications",
        headers=ADMIN_HEADERS,
        json={"title": "Read Item", "targetRole": "trainee", "status": "published"},
    )
    assert a1.status_code == 201
    a1_id = a1.json()["id"]

    a2 = await client.post(
        "/api/v1/notifications",
        headers=ADMIN_HEADERS,
        json={"title": "Unread Item", "targetRole": "trainee", "status": "published"},
    )
    assert a2.status_code == 201
    a2_id = a2.json()["id"]

    mark_res = await client.post(f"/api/v1/notifications/{a1_id}/read", headers=TRAINEE_HEADERS)
    assert mark_res.status_code == 200

    unread_feed = await client.get(
        "/api/v1/notifications?unreadOnly=true", headers=TRAINEE_HEADERS
    )
    assert unread_feed.status_code == 200
    data = unread_feed.json()
    # total must match the unread-only filter, not include the read item
    assert data["total"] == data["unread_count"]
    item_ids = {item["id"] for item in data["items"]}
    assert a2_id in item_ids
    assert a1_id not in item_ids
