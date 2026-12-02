import base64
import csv
import io
import json

import pytest
from httpx import AsyncClient

from app.services.dashboard import sanitize_csv_cell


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
    "Authorization": f"Bearer {_dev_token('csv-admin-1', 'csv-admin@test.gov.in', 'admin', 'CSV Admin')}"
}
TRAINER_HEADERS = {
    "Authorization": f"Bearer {_dev_token('csv-trainer-1', 'csv-trainer@test.gov.in', 'trainer', 'CSV Trainer')}"
}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("=SUM(A1:A2)", "'=SUM(A1:A2)"),
        ("+1+1", "'+1+1"),
        ("-1+1", "'-1+1"),
        ("@SUM(1,2)", "'@SUM(1,2)"),
        ("\t=1+1", "'\t=1+1"),
        ("\r=1+1", "'\r=1+1"),
        ("  =HYPERLINK(\"https://evil.example\")", "'  =HYPERLINK(\"https://evil.example\")"),
        ("Python Basics", "Python Basics"),
        ("Data Science - Part 1", "Data Science - Part 1"),
        ("", ""),
        (42, 42),
        (0.0, 0.0),
        (None, None),
    ],
)
def test_sanitize_csv_cell(raw, expected):
    assert sanitize_csv_cell(raw) == expected


@pytest.mark.asyncio
async def test_course_csv_exports_neutralize_formula_injection(client: AsyncClient):
    dangerous_titles = [
        "=CMD|'/C calc'!A0",
        "+SUM(1,2)",
        "-1+1",
        "@SUM(1,2)",
    ]
    safe_title = "Cloud Architecture 101"

    for title in [*dangerous_titles, safe_title]:
        res = await client.post(
            "/api/v1/courses",
            headers=TRAINER_HEADERS,
            json={"title": title, "status": "published"},
        )
        assert res.status_code == 201

    for endpoint in (
        "/api/v1/dashboard/reports/courses.csv",
        "/api/v1/admin/reports/courses.csv",
    ):
        headers = TRAINER_HEADERS if "dashboard" in endpoint else ADMIN_HEADERS
        res = await client.get(endpoint, headers=headers)
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/csv")

        rows = list(csv.DictReader(io.StringIO(res.text)))
        titles_by_raw = {row["title"]: row for row in rows}

        for title in dangerous_titles:
            assert f"'{title}" in titles_by_raw
            assert title not in titles_by_raw

        assert safe_title in titles_by_raw
        assert titles_by_raw[safe_title]["enrollments"] == "0"
