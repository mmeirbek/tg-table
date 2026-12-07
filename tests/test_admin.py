import json
from datetime import timedelta

import httpx
import pytest

from admin import auth
from admin.app import create_app
from core.i18n import LANGUAGE_NAMES, TEXTS
from tests.helpers import logs, make_user, school_days

H = {"X-TGTable": "1"}


@pytest.fixture
async def anon():
    auth._failures.clear()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        yield client


@pytest.fixture
async def admin(anon):
    r = await anon.post("/api/login", json={"username": "admin", "password": "test-password-123"})
    assert r.status_code == 200
    return anon


def upload(obj) -> dict:
    return {"file": ("s.json", json.dumps(obj).encode(), "application/json")}


async def test_everything_but_login_needs_a_session(anon):
    for method, path in [("GET", "/api/overview"), ("GET", "/api/dir/classes"), ("POST", "/api/import"),
                         ("GET", "/api/export"), ("POST", "/api/replacements"), ("GET", "/api/notifications")]:
        assert (await anon.request(method, path, headers=H)).status_code == 401, path
    assert (await anon.get("/api/me")).json() == {"signed_in": False}


async def test_wrong_password_is_rejected_and_throttled(anon):
    for _ in range(10):
        r = await anon.post("/api/login", json={"username": "admin", "password": "nope"})
        assert r.status_code == 401
    r = await anon.post("/api/login", json={"username": "admin", "password": "test-password-123"})
    assert r.status_code == 429


async def test_forged_cookie_is_rejected(anon):
    anon.cookies.set(auth.COOKIE, "eyJ1IjoiYWRtaW4ifQ.forged.sig")
    assert (await anon.get("/api/overview")).status_code == 401


async def test_state_changes_need_the_csrf_header(admin):
    assert (await admin.post("/api/dir/classes", json={"name": "7A"})).status_code == 403
    assert (await admin.post("/api/dir/classes", json={"name": "7A"}, headers=H)).status_code == 201


async def test_directory_crud_and_in_use_protection(admin, today):
    r = await admin.post("/api/dir/teachers", json={"name": "  Jane   Doe "}, headers=H)
    assert r.json()["name"] == "Jane Doe"
    assert (await admin.post("/api/dir/teachers", json={"name": "jane doe"}, headers=H)).status_code == 409
    tid = r.json()["id"]
    assert (await admin.put(f"/api/dir/teachers/{tid}", json={"name": "Jane Roe"}, headers=H)).json()["name"] == "Jane Roe"

    await admin.post("/api/import", files=upload(school_days(today)), headers=H)
    subjects = {s["name"]: s["id"] for s in (await admin.get("/api/dir/subjects")).json()}
    r = await admin.delete(f"/api/dir/subjects/{subjects['Mathematics']}", headers=H)
    assert r.status_code == 409 and "used in lessons" in r.json()["detail"]
    assert (await admin.delete(f"/api/dir/teachers/{tid}", headers=H)).status_code == 200


async def test_lesson_editing_uses_bells(admin, today):
    await admin.post("/api/dir/classes", json={"name": "5A"}, headers=H)
    await admin.post("/api/dir/subjects", json={"name": "Music"}, headers=H)
    body = {"class_id": 1, "date": today.isoformat(), "lesson_number": 1, "subject_id": 1}
    r = await admin.post("/api/lessons", json=body, headers=H)
    assert r.status_code == 400 and "bell schedule" in r.json()["detail"]
    await admin.put("/api/bells", json={"bells": [{"lesson_number": 1, "start_time": "08:00", "end_time": "08:45"}]}, headers=H)
    r = await admin.post("/api/lessons", json=body, headers=H)
    assert r.status_code == 201 and (r.json()["start_time"], r.json()["end_time"]) == ("08:00", "08:45")
    assert (await admin.post("/api/lessons", json=body, headers=H)).status_code == 409
    lesson_id = r.json()["id"]
    r = await admin.put(f"/api/lessons/{lesson_id}", json=body | {"homework": "Sing"}, headers=H)
    assert r.json()["homework"] == "Sing"
    assert (await admin.delete(f"/api/lessons/{lesson_id}", headers=H)).status_code == 200


async def test_import_validate_reports_errors_and_writes_nothing(admin, today):
    bad = school_days(today)
    bad[0]["lessons"][0]["start_time"] = "8.30"
    r = (await admin.post("/api/import/validate", files=upload(bad), headers=H)).json()
    assert r["valid"] is False and r["errors"][0].startswith("schedules[0].lessons[0].start_time")
    r = (await admin.post("/api/import", files=upload(bad), headers=H)).json()
    assert r["imported"] is False
    assert (await admin.get("/api/dir/classes")).json() == []


async def test_import_then_replacement_through_the_api_notifies_and_shows_history(admin, today):
    r = (await admin.post("/api/import", files=upload(school_days(today)), headers=H)).json()
    assert r["imported"] and r["result"]["lessons_saved"] == 4
    await make_user(101, "student", "10A")
    await make_user(201, "student", "10B")
    body = {"class_id": 1, "date": today.isoformat(), "lesson_number": 2, "status": "replaced", "new_room_id": 1}
    r = await admin.post("/api/replacements", json=body, headers=H)
    assert r.status_code == 201 and r.json()["created"] and r.json()["notifications"] == {"pending": 1}
    assert {n.user.telegram_id for n in await logs()} == {101}

    rid = r.json()["id"]
    assert (await admin.post(f"/api/replacements/{rid}/revoke", headers=H)).json()["revoked_at"]
    history = (await admin.get(f"/api/replacements?from={today}&to={today}")).json()
    assert len(history) == 1 and history[0]["revoked_at"] and history[0]["notifications"] == {"pending": 2}
    active = (await admin.get(f"/api/replacements?from={today}&to={today}&include_revoked=false")).json()
    assert active == []
    ntf = (await admin.get("/api/notifications")).json()
    assert [n["status"] for n in ntf] == ["pending", "pending"]


async def test_export_download(admin, today):
    await admin.post("/api/import", files=upload(school_days(today)), headers=H)
    r = await admin.get(f"/api/export?from={today}&to={today + timedelta(days=1)}&class_id=2")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert [d["class"] for d in data["schedules"]] == ["10B"]
    assert data["teachers"] == ["Anna Lee", "John Smith", "Mark Twain"]


async def test_bad_bells_are_explained(admin):
    r = await admin.put("/api/bells", json={"bells": [{"lesson_number": 1, "start_time": "09:00", "end_time": "08:00"}]}, headers=H)
    assert r.status_code == 400 and "before end time" in r.json()["detail"]


def test_every_text_exists_in_all_three_languages():
    for key, variants in TEXTS.items():
        assert set(variants) == set(LANGUAGE_NAMES), key
        assert all(v.strip() for v in variants.values()), key
