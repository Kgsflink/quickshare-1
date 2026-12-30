# ⚡ QuickShare

**Share text, files and locations in seconds — one short link, a QR code, an expiry and (optionally) a group.**

A tiny, single-file Flask app that implements every sharing mechanism end-to-end: short codes, QR generation,
expiring links with automatic cleanup, share groups, view counters, embedded maps and a full JSON API.

![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![Flask](https://img.shields.io/badge/flask-3.x-green)
![Tests](https://img.shields.io/badge/tests-16%20passed-brightgreen)
![License](https://img.shields.io/badge/license-MIT-yellow)

---

## ✨ Screenshots

| Home — create text, file or location shares | Share created — link + QR in one click |
|:---:|:---:|
| ![Home](screenshots/01-home.png) | ![Share created](screenshots/02-share-created.png) |

| Text share with view counter | Location share with embedded OpenStreetMap | Group page with QR + member shares |
|:---:|:---:|:---:|
| ![Text share](screenshots/03-text-share.png) | ![Location share](screenshots/04-location-share.png) | ![Group page](screenshots/05-group-page.png) |

---

## 🔧 Every mechanism, explained

| Mechanism | Where in the code | How it works |
|---|---|---|
| **Short codes** | `_new_code()` in `app.py` | 6-char `A–Z0–9` code from `secrets`, collision-checked against SQLite — easy to read aloud, safe to guess-proof |
| **Text shares** | `POST /api/shares` | Stored in SQLite, rendered fully escaped on `/s/<code>` (XSS-safe) |
| **File shares** | multipart `POST /api/shares` | 16 MB cap (`MAX_CONTENT_LENGTH`), `secure_filename`, stored as `<code>_<name>`, streamed back via `send_from_directory` |
| **Location shares** | `kind: "location"` | Latitude/longitude validated (−90…90 / −180…180), rendered on an **OpenStreetMap embed** (no API key needed) + Google Maps deep link |
| **Browser geolocation** | `static/app.js` | One-tap “Use my current location” fills lat/lng via `navigator.geolocation` |
| **QR codes** | `GET /qr/<code>.png` | Generated on the fly with `qrcode` — works for both shares **and** groups |
| **Groups** | `/api/groups`, `/g/<code>` | Create a group → get a code → attach any share via `group_code` → group page lists everything |
| **Expiring links** | `expiry` field + `purge_expired()` | 1 hour / 1 day / 1 week / never. Expired shares **and their uploaded files** are deleted automatically on every request |
| **View counter** | `GET /s/<code>` | Incremented on every page visit, shown with share metadata |
| **JSON API** | `/api/*` | Everything the UI does is scriptable with `curl` |

## 🚀 Quick start

```bash
git clone https://github.com/akashkushwaha921/quickshare.git
cd quickshare
pip install -r requirements.txt
python app.py
# open http://localhost:5000
```

## 🖥️ API reference

### Create a share — text
```bash
curl -s -X POST http://localhost:5000/api/shares \
     -H 'Content-Type: application/json' \
     -d '{"kind":"text","content":"hello from curl","title":"my note","expiry":"1d"}'
```

### Create a share — location
```bash
curl -s -X POST http://localhost:5000/api/shares \
     -H 'Content-Type: application/json' \
     -d '{"kind":"location","lat":12.9716,"lng":77.5946,"place":"Bangalore"}'
```

### Create a share — file
```bash
curl -s -X POST http://localhost:5000/api/shares -F file=@report.pdf -F expiry=1w
```

### Groups
```bash
curl -s -X POST http://localhost:5000/api/groups -H 'Content-Type: application/json' -d '{"name":"Weekend trip"}'
curl -s http://localhost:5000/api/groups/<code>        # group + all its shares
curl -s http://localhost:5000/api/shares?group=<code>  # shares filtered by group
```

### Other endpoints
| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/shares` | 50 most recent shares |
| `GET` | `/api/shares/<code>` | one share (JSON) |
| `DELETE` | `/api/shares/<code>` | delete share + its file |
| `GET` | `/s/<code>` | share page (HTML) |
| `GET` | `/s/<code>/download` | file download |
| `GET` | `/g/<code>` | group page (HTML) |
| `GET` | `/qr/<code>.png` | QR code PNG (share or group) |
| `GET` | `/health` | health check |

## ⚙️ Configuration

| Environment variable | Default | Purpose |
|---|---|---|
| `QUICKSHARE_DB` | `./quickshare.db` | SQLite database path |
| `QUICKSHARE_UPLOADS` | `./uploads` | Uploaded file storage |
| `QUICKSHARE_BASE_URL` | `http://localhost:5000` | Public base URL used in links & QR codes |
| `PORT` | `5000` | HTTP port |

## 🗂️ Project structure

```
quickshare/
├── app.py               # entire backend: routes, API, QR, expiry, SQLite
├── requirements.txt
├── conftest.py          # pytest bootstrap (temp DB/uploads)
├── tests/
│   └── test_api.py      # 16 end-to-end tests
├── scripts/
│   └── screenshot.py    # Playwright: regenerates all README screenshots
├── templates/
│   ├── base.html
│   ├── index.html       # tabs: text / file / location
│   ├── share.html       # text · file · map views
│   ├── group.html
│   └── 404.html
├── static/
│   ├── style.css
│   └── app.js           # tabs, geolocation, groups, recents
└── screenshots/         # captured UI screenshots
```

## ✅ Testing

```bash
pip install pytest
pytest -q
```

```
................                                                         [100%]
16 passed in 0.52s
```

Covers: text round-trips, location validation, QR output, group flows, file upload/download,
expired-link cleanup, deletion and the recent-shares listing.

## 📸 Regenerating the screenshots

```bash
pip install playwright && playwright install chromium
python app.py &                  # keep the app running
python scripts/screenshot.py     # writes screenshots/*.png
```

## 🔒 Notes

* This is a **demo project**: share codes are capability tokens — anyone with the code can open the share.
  Add authentication and rate limiting before running it publicly.
* Expired shares are purged lazily (on the next request after expiry) together with their uploaded files.

## 📄 License

[MIT](LICENSE)
