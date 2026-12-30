"""Capture the QuickShare screenshots used in the README.

Prerequisites:
    pip install playwright
    playwright install chromium
    the app running on http://127.0.0.1:5000  (python app.py)

Run from the repository root:
    python scripts/screenshot.py
"""

import json
import os
import sys
import urllib.request

from playwright.sync_api import sync_playwright

BASE = os.environ.get("QUICKSHARE_BASE_URL", "http://127.0.0.1:5000")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "screenshots")


def api_post(path: str, payload: dict) -> dict:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE + path, data=data,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp)


def seed() -> dict:
    """Create the demo content that appears in the screenshots."""
    text = api_post("/api/shares", {
        "kind": "text",
        "title": "Deploy checklist",
        "content": (
            "# deploy checklist\n"
            "tests:        pytest -q          # all green\n"
            "migrations:   flask db upgrade\n"
            "rollback:     keep last 2 releases\n"
            "monitor:      watch error rate for 15 min\n"
        ),
    })
    location = api_post("/api/shares", {
        "kind": "location",
        "place": "Indiranagar meetup spot",
        "lat": 12.9716,
        "lng": 77.5946,
    })
    group = api_post("/api/groups", {"name": "Weekend trip"})
    api_post("/api/shares", {
        "kind": "text",
        "title": "Itinerary — day 1",
        "content": "07:30 train · 10:00 check-in · 16:00 beach · 20:00 barbecue",
        "group_code": group["code"],
    })
    api_post("/api/shares", {
        "kind": "location",
        "place": "Sunset point",
        "lat": 15.2993,
        "lng": 74.1240,
        "group_code": group["code"],
    })
    return {"text": text, "location": location, "group": group}


def goto(page, url):
    try:
        page.goto(url, wait_until="networkidle", timeout=30000)
    except Exception:
        page.wait_for_timeout(2500)  # network can be slow — screenshot anyway


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    demo = seed()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900}, device_scale_factor=2)

        def shot(name, full=True):
            page.screenshot(path=os.path.join(OUT, name), full_page=full)
            print("saved", name)

        # 1 — home page (recent shares already seeded)
        goto(page, BASE + "/")
        shot("01-home.png")

        # 2 — create a text share through the UI → result card with QR
        page.fill("#content", "Meet at the cafe at 6, bring the projector 🙂")
        page.click("#create-btn")
        page.wait_for_selector("#result:not(.hidden)")
        page.wait_for_timeout(800)
        shot("02-share-created.png")

        # 3 — text share page
        goto(page, f"{BASE}/s/{demo['text']['code']}")
        shot("03-text-share.png")

        # 4 — location share page with the embedded map
        try:
            page.goto(f"{BASE}/s/{demo['location']['code']}", wait_until="load", timeout=30000)
        except Exception:
            pass
        page.wait_for_timeout(4500)  # give the OpenStreetMap iframe time to draw
        shot("04-location-share.png")

        # 5 — group page
        goto(page, f"{BASE}/g/{demo['group']['code']}")
        shot("05-group-page.png")

        browser.close()
    print("done →", OUT)


if __name__ == "__main__":
    sys.exit(main())
