"""End-to-end tests for QuickShare — API, pages, QR, groups, expiry, files.

Run:  pytest -q
"""

import io
import sqlite3

import pytest

from app import DB_PATH, app


@pytest.fixture()
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def _text(client, **kw):
    payload = {"kind": "text", "content": kw.pop("content", "hello world"), **kw}
    return client.post("/api/shares", json=payload)


# ---------------------------------------------------------------- basics
def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.get_json()["status"] == "ok"


def test_home_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert b"QuickShare" in r.data


# ---------------------------------------------------------------- text shares
def test_text_share_roundtrip(client):
    r = _text(client, content="print('hi')", title="snippet")
    assert r.status_code == 201
    body = r.get_json()
    assert len(body["code"]) == 6
    assert body["url"].endswith(f"/s/{body['code']}")

    page = client.get(f"/s/{body['code']}")
    assert page.status_code == 200
    assert b"print(" in page.data

    # view counter incremented by the page visit
    detail = client.get(f"/api/shares/{body['code']}").get_json()
    assert detail["views"] >= 1


def test_empty_text_rejected(client):
    r = client.post("/api/shares", json={"kind": "text", "content": "   "})
    assert r.status_code == 400


def test_unknown_kind_rejected(client):
    r = client.post("/api/shares", json={"kind": "video"})
    assert r.status_code == 400


# ---------------------------------------------------------------- QR codes
def test_qr_is_png(client):
    code = _text(client).get_json()["code"]
    r = client.get(f"/qr/{code}.png")
    assert r.status_code == 200
    assert r.mimetype == "image/png"
    assert len(r.data) > 100


def test_qr_unknown_code_404(client):
    assert client.get("/qr/ZZZZZZ.png").status_code == 404


# ---------------------------------------------------------------- locations
def test_location_share_with_map(client):
    r = client.post(
        "/api/shares",
        json={"kind": "location", "lat": 12.9716, "lng": 77.5946, "place": "Bangalore"},
    )
    assert r.status_code == 201
    body = r.get_json()
    assert body["lat"] == 12.9716 and body["lng"] == 77.5946

    page = client.get(f"/s/{body['code']}")
    assert page.status_code == 200
    assert b"openstreetmap.org/export/embed" in page.data
    assert b"google.com/maps" in page.data


def test_location_validation(client):
    assert client.post("/api/shares", json={"kind": "location", "lat": 999, "lng": 0}).status_code == 400
    assert client.post("/api/shares", json={"kind": "location", "lat": "abc", "lng": 0}).status_code == 400


# ---------------------------------------------------------------- groups
def test_group_flow(client):
    g = client.post("/api/groups", json={"name": "Trip to Goa"}).get_json()
    assert g["url"].endswith(f"/g/{g['code']}")

    r = _text(client, content="boarding pass 42", title="Boarding pass", group_code=g["code"])
    assert r.status_code == 201

    # unknown group codes are rejected
    assert _text(client, group_code="ZZZZZZ").status_code == 400

    page = client.get(f"/g/{g['code']}")
    assert page.status_code == 200
    assert b"Boarding pass" in page.data

    detail = client.get(f"/api/groups/{g['code']}").get_json()
    assert detail["share_count"] == 1
    assert detail["shares"][0]["group_code"] == g["code"]


def test_group_requires_name(client):
    assert client.post("/api/groups", json={"name": "  "}).status_code == 400


# ---------------------------------------------------------------- files
def test_file_share_roundtrip(client):
    r = client.post(
        "/api/shares",
        data={"title": "notes", "expiry": "1d", "file": (io.BytesIO(b"PDF-ish bytes"), "notes.txt")},
        content_type="multipart/form-data",
    )
    assert r.status_code == 201
    body = r.get_json()
    assert body["kind"] == "file"
    assert body["file_name"] == "notes.txt"
    assert body["file_size"] == 13
    assert "file_path" not in body  # server paths never leak through the API

    dl = client.get(f"/s/{body['code']}/download")
    assert dl.status_code == 200
    assert dl.data == b"PDF-ish bytes"
    assert "notes.txt" in dl.headers["Content-Disposition"]


def test_file_share_requires_file(client):
    r = client.post("/api/shares", data={"expiry": "never"}, content_type="multipart/form-data")
    assert r.status_code == 400


# ---------------------------------------------------------------- expiry
def test_expired_shares_disappear(client):
    code = _text(client).get_json()["code"]
    assert client.get(f"/s/{code}").status_code == 200

    # force the share to be expired directly in the database
    conn = sqlite3.connect(DB_PATH)
    conn.execute("UPDATE shares SET expires_at = '2000-01-01T00:00:00+00:00' WHERE code = ?", (code,))
    conn.commit()
    conn.close()

    assert client.get(f"/s/{code}").status_code == 404
    assert client.get(f"/api/shares/{code}").status_code == 404


# ---------------------------------------------------------------- delete
def test_delete_share(client):
    code = _text(client).get_json()["code"]
    assert client.delete(f"/api/shares/{code}").status_code == 200
    assert client.get(f"/s/{code}").status_code == 404
    assert client.delete(f"/api/shares/{code}").status_code == 404


# ---------------------------------------------------------------- listing
def test_recent_listing(client):
    _text(client, content="item one")
    _text(client, content="item two")
    items = client.get("/api/shares").get_json()
    contents = [i["content"] for i in items if i["kind"] == "text"]
    assert "item one" in contents and "item two" in contents
