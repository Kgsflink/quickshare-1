"""QuickShare — instant sharing of text, files and locations.

A single-file Flask application that demonstrates every sharing mechanism:

* Text shares      — paste text, get a short link (/s/<code>)
* File shares      — upload a file (up to 16 MB), get a download link
* Location shares  — share coordinates, view them on an embedded map
* QR codes         — every link gets a scannable QR code (/qr/<code>.png)
* Groups           — bundle shares under a group code (/g/<code>)
* Expiring links   — 1 hour / 1 day / 1 week / never, with automatic cleanup
* View counters    — every visit to a share page is counted
* JSON API         — everything the UI does is also available via /api/*

Run:
    pip install -r requirements.txt
    python app.py            # then open http://localhost:5000
"""

from __future__ import annotations

import io
import os
import secrets
import sqlite3
import string
from datetime import datetime, timedelta, timezone

import qrcode
from flask import (
    Flask,
    abort,
    g,
    jsonify,
    render_template,
    request,
    send_file,
    send_from_directory,
)
from werkzeug.utils import secure_filename

# ---------------------------------------------------------------------------
# Configuration — every path/URL can be overridden with environment variables
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("QUICKSHARE_DB", os.path.join(BASE_DIR, "quickshare.db"))
UPLOAD_DIR = os.environ.get("QUICKSHARE_UPLOADS", os.path.join(BASE_DIR, "uploads"))
BASE_URL = os.environ.get("QUICKSHARE_BASE_URL", "http://localhost:5000")
MAX_FILE_SIZE = 16 * 1024 * 1024  # 16 MB

ALPHABET = string.ascii_uppercase + string.digits  # uppercase only: easy to read aloud
CODE_LENGTH = 6

# expiry option -> lifetime in hours (None = never expires)
EXPIRY_CHOICES: dict[str, int | None] = {"1h": 1, "1d": 24, "1w": 168, "never": None}

KIND_TITLES = {"text": "Text share", "file": "File share", "location": "Location share"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_SIZE


# ---------------------------------------------------------------------------
# Database helpers (SQLite, no ORM needed for a project this size)
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS groups (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    code       TEXT UNIQUE NOT NULL,
    name       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shares (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    code       TEXT UNIQUE NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('text', 'file', 'location')),
    title      TEXT,
    content    TEXT,
    file_name  TEXT,
    file_path  TEXT,
    file_size  INTEGER,
    mime       TEXT,
    lat        REAL,
    lng        REAL,
    place      TEXT,
    group_code TEXT REFERENCES groups(code) ON DELETE CASCADE,
    views      INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_shares_group ON shares(group_code);
"""


def init_db() -> None:
    """Create the tables and the uploads directory if they don't exist yet."""
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.executescript(SCHEMA)
    db.commit()
    db.close()


def get_db() -> sqlite3.Connection:
    """One connection per request, stored on the Flask application context."""
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _expiry_to_timestamp(choice: str | None) -> str | None:
    """Turn '1h' / '1d' / '1w' / 'never' into an absolute UTC timestamp."""
    hours = EXPIRY_CHOICES.get((choice or "never").lower())
    if hours is None:
        return None
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")


def _new_code(table: str) -> str:
    """Random collision-checked short code (A-Z0-9), e.g. 'K3X9QP'."""
    db = get_db()
    for _ in range(50):
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
        if db.execute(f"SELECT 1 FROM {table} WHERE code = ?", (code,)).fetchone() is None:
            return code
    raise RuntimeError("could not generate a unique code")


def _parse_coord(value, lo: float, hi: float) -> float | None:
    """Parse and validate latitude (-90..90) or longitude (-180..180)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not (lo <= v <= hi):
        return None
    return round(v, 6)


def _share_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d.pop("file_path", None)  # never expose server-side paths through the API
    d["url"] = f"{BASE_URL}/s/{row['code']}"
    d["qr_url"] = f"{BASE_URL}/qr/{row['code']}.png"
    exp = row["expires_at"]
    d["expiry_human"] = "never expires" if not exp else f"expires {exp[:16].replace('T', ' ')} UTC"
    return d


def _group_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["url"] = f"{BASE_URL}/g/{row['code']}"
    d["qr_url"] = f"{BASE_URL}/qr/{row['code']}.png"
    return d


def _qr_png(data: str) -> bytes:
    """Render a URL to a PNG QR code in memory."""
    qr = qrcode.QRCode(box_size=10, border=2)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0b0d12", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def purge_expired() -> int:
    """Delete expired shares (and their uploaded files). Runs on every request."""
    db = get_db()
    now = _now()
    stale = db.execute(
        "SELECT file_path FROM shares WHERE expires_at IS NOT NULL AND expires_at <= ?",
        (now,),
    ).fetchall()
    for r in stale:
        if r["file_path"]:
            try:
                os.remove(r["file_path"])
            except OSError:
                pass
    cur = db.execute(
        "DELETE FROM shares WHERE expires_at IS NOT NULL AND expires_at <= ?", (now,)
    )
    db.commit()
    return cur.rowcount


@app.before_request
def _housekeeping():
    purge_expired()


# ---------------------------------------------------------------------------
# JSON API — everything the UI does is scriptable
# ---------------------------------------------------------------------------
@app.post("/api/shares")
def api_create_share():
    """Create a share.

    Accepts JSON ({"kind": "text"|"location", ...}) or multipart form data
    (with a "file" field) for file uploads.
    """
    db = get_db()

    if request.content_type and request.content_type.startswith("multipart/"):
        payload, uploaded = request.form, request.files.get("file")
        kind = "file"
        if uploaded is None or not uploaded.filename:
            return jsonify(error="multipart requests must include a 'file' field"), 400
    else:
        payload = request.get_json(silent=True) or {}
        kind = (payload.get("kind") or "").strip().lower()
        uploaded = None

    group_code = (payload.get("group_code") or "").strip().upper() or None
    if group_code and not db.execute(
        "SELECT 1 FROM groups WHERE code = ?", (group_code,)
    ).fetchone():
        return jsonify(error=f"group '{group_code}' does not exist — create it first"), 400

    title = (payload.get("title") or "").strip()[:120] or None
    expires_at = _expiry_to_timestamp(payload.get("expiry") or "never")
    now = _now()

    if kind == "text":
        content = (payload.get("content") or "").strip()
        if not content:
            return jsonify(error="'content' must not be empty for text shares"), 400
        db.execute(
            "INSERT INTO shares (code, kind, title, content, group_code, expires_at, created_at)"
            " VALUES (?, 'text', ?, ?, ?, ?, ?)",
            (_new_code("shares"), title, content, group_code, expires_at, now),
        )
    elif kind == "location":
        lat = _parse_coord(payload.get("lat"), -90.0, 90.0)
        lng = _parse_coord(payload.get("lng"), -180.0, 180.0)
        if lat is None or lng is None:
            return jsonify(error="valid 'lat' (-90..90) and 'lng' (-180..180) are required"), 400
        place = (payload.get("place") or "").strip()[:120] or None
        db.execute(
            "INSERT INTO shares (code, kind, title, lat, lng, place,"
            " group_code, expires_at, created_at)"
            " VALUES (?, 'location', ?, ?, ?, ?, ?, ?, ?)",
            (_new_code("shares"), title, lat, lng, place, group_code, expires_at, now),
        )
    elif kind == "file":
        original = secure_filename(uploaded.filename) or "upload.bin"
        code = _new_code("shares")
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        path = os.path.join(UPLOAD_DIR, f"{code}_{original}")
        uploaded.save(path)
        db.execute(
            "INSERT INTO shares (code, kind, title, file_name, file_path, file_size, mime,"
            " group_code, expires_at, created_at)"
            " VALUES (?, 'file', ?, ?, ?, ?, ?, ?, ?, ?)",
            (code, title, original, path, os.path.getsize(path),
             uploaded.mimetype or "application/octet-stream", group_code, expires_at, now),
        )
    else:
        return jsonify(error="'kind' must be one of: text, file, location"), 400

    db.commit()
    code = db.execute("SELECT code FROM shares ORDER BY id DESC LIMIT 1").fetchone()["code"]
    row = db.execute("SELECT * FROM shares WHERE code = ?", (code,)).fetchone()
    return jsonify(_share_dict(row)), 201


@app.get("/api/shares")
def api_list_shares():
    """List the most recent, still-valid shares (newest first)."""
    db = get_db()
    sql, args = "SELECT * FROM shares", []
    if request.args.get("group"):
        sql += " WHERE group_code = ?"
        args.append(request.args["group"].strip().upper())
    sql += " ORDER BY id DESC LIMIT 50"
    return jsonify([_share_dict(r) for r in db.execute(sql, args).fetchall()])


@app.get("/api/shares/<code>")
def api_share_detail(code):
    row = get_db().execute("SELECT * FROM shares WHERE code = ?", (code,)).fetchone()
    if row is None:
        return jsonify(error="share not found (or expired)"), 404
    return jsonify(_share_dict(row))


@app.delete("/api/shares/<code>")
def api_delete_share(code):
    """Delete a share by code — also removes the uploaded file from disk."""
    db = get_db()
    row = db.execute("SELECT * FROM shares WHERE code = ?", (code,)).fetchone()
    if row is None:
        return jsonify(error="share not found"), 404
    if row["file_path"]:
        try:
            os.remove(row["file_path"])
        except OSError:
            pass
    db.execute("DELETE FROM shares WHERE code = ?", (code,))
    db.commit()
    return jsonify(deleted=code)


@app.post("/api/groups")
def api_create_group():
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()[:80]
    if not name:
        return jsonify(error="'name' is required"), 400
    db = get_db()
    code = _new_code("groups")
    db.execute("INSERT INTO groups (code, name, created_at) VALUES (?, ?, ?)", (code, name, _now()))
    db.commit()
    row = db.execute("SELECT * FROM groups WHERE code = ?", (code,)).fetchone()
    return jsonify(_group_dict(row)), 201


@app.get("/api/groups")
def api_list_groups():
    db = get_db()
    rows = db.execute(
        "SELECT g.*, (SELECT COUNT(*) FROM shares s WHERE s.group_code = g.code) AS share_count"
        " FROM groups g ORDER BY g.id DESC LIMIT 50"
    ).fetchall()
    return jsonify([_group_dict(r) for r in rows])


@app.get("/api/groups/<code>")
def api_group_detail(code):
    db = get_db()
    grp = db.execute("SELECT * FROM groups WHERE code = ?", (code,)).fetchone()
    if grp is None:
        return jsonify(error="group not found"), 404
    shares = db.execute(
        "SELECT * FROM shares WHERE group_code = ? ORDER BY id DESC", (code,)
    ).fetchall()
    out = _group_dict(grp)
    out["shares"] = [_share_dict(s) for s in shares]
    out["share_count"] = len(shares)
    return jsonify(out)


@app.get("/health")
def health():
    return jsonify(status="ok", time=_now())


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@app.get("/")
def index():
    return render_template("index.html")


@app.get("/s/<code>")
def view_share(code):
    db = get_db()
    row = db.execute("SELECT * FROM shares WHERE code = ?", (code,)).fetchone()
    if row is None:
        abort(404)

    db.execute("UPDATE shares SET views = views + 1 WHERE code = ?", (code,))
    db.commit()
    row = db.execute("SELECT * FROM shares WHERE code = ?", (code,)).fetchone()
    share = dict(row)

    ctx = {
        "share": share,
        "share_url": f"{BASE_URL}/s/{code}",
        "default_title": KIND_TITLES[share["kind"]],
    }
    if share["kind"] == "location":
        lat, lng = share["lat"], share["lng"]
        d = 0.01  # bounding box half-size in degrees
        ctx["osm_embed"] = (
            "https://www.openstreetmap.org/export/embed.html"
            f"?bbox={lng - d:.5f}%2C{lat - d:.5f}%2C{lng + d:.5f}%2C{lat + d:.5f}"
            f"&layer=mapnik&marker={lat:.5f}%2C{lng:.5f}"
        )
        ctx["gmaps"] = f"https://www.google.com/maps?q={lat:.5f},{lng:.5f}"
        ctx["osm_link"] = (
            f"https://www.openstreetmap.org/?mlat={lat:.5f}&mlon={lng:.5f}#map=16/{lat:.5f}/{lng:.5f}"
        )
    return render_template("share.html", **ctx)


@app.get("/s/<code>/download")
def download_share(code):
    row = get_db().execute("SELECT * FROM shares WHERE code = ?", (code,)).fetchone()
    if row is None or row["kind"] != "file":
        abort(404)
    directory, stored = os.path.split(row["file_path"])
    return send_from_directory(
        directory, stored,
        download_name=row["file_name"],
        mimetype=row["mime"] or "application/octet-stream",
        as_attachment=True,
    )


@app.get("/g/<code>")
def view_group(code):
    db = get_db()
    grp = db.execute("SELECT * FROM groups WHERE code = ?", (code,)).fetchone()
    if grp is None:
        abort(404)
    shares = db.execute(
        "SELECT * FROM shares WHERE group_code = ? ORDER BY id DESC", (code,)
    ).fetchall()
    return render_template(
        "group.html",
        group=dict(grp),
        shares=[dict(s) for s in shares],
        group_url=f"{BASE_URL}/g/{code}",
    )


@app.get("/qr/<code>.png")
def qr(code):
    """QR code for a share or a group URL, generated on the fly."""
    db = get_db()
    if db.execute("SELECT 1 FROM shares WHERE code = ?", (code,)).fetchone():
        target = f"{BASE_URL}/s/{code}"
    elif db.execute("SELECT 1 FROM groups WHERE code = ?", (code,)).fetchone():
        target = f"{BASE_URL}/g/{code}"
    else:
        abort(404)
    resp = send_file(io.BytesIO(_qr_png(target)), mimetype="image/png")
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


@app.errorhandler(404)
def not_found(_e):
    if request.path.startswith("/api/"):
        return jsonify(error="not found"), 404
    return render_template("404.html"), 404


init_db()

if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", 5000)),
        debug=False,
        threaded=True,
    )
