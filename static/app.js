/* QuickShare frontend — tabs, share creation, groups, geolocation, recents. */
"use strict";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

/* ---------- tiny toast ---------- */
let toastTimer = null;
function flash(message, ok = false) {
  const t = $("#toast");
  if (!t) return;
  t.textContent = message;
  t.classList.toggle("ok", ok);
  t.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), 2600);
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text ?? "";
  return div.innerHTML;
}

/* ---------- tabs ---------- */
$$(".tab").forEach((btn) =>
  btn.addEventListener("click", () => {
    $$(".tab").forEach((b) => b.classList.toggle("active", b === btn));
    $$(".tab-pane").forEach((p) =>
      p.classList.toggle("active", p.id === "pane-" + btn.dataset.tab)
    );
  })
);

/* ---------- create share ---------- */
const form = $("#share-form");
if (form) {
  form.addEventListener("submit", onCreate);
}

async function onCreate(event) {
  event.preventDefault();
  const kind = $(".tab.active").dataset.tab;
  const expiry = $("#expiry").value;
  const group = $("#group-code").value.trim().toUpperCase();
  const title = $("#title").value.trim();

  let body;
  let headers = {};

  if (kind === "file") {
    const f = $("#file").files[0];
    if (!f) return flash("Pick a file first 📎");
    body = new FormData();
    body.append("file", f);
    body.append("expiry", expiry);
    if (group) body.append("group_code", group);
    if (title) body.append("title", title);
  } else if (kind === "location") {
    const lat = parseFloat($("#lat").value);
    const lng = parseFloat($("#lng").value);
    if (Number.isNaN(lat) || Number.isNaN(lng)) {
      return flash("Latitude and longitude are required 📍");
    }
    const place = $("#place").value.trim();
    const person = $("#person").value.trim();
    const locFile = $("#loc-file") && $("#loc-file").files[0];
    if (locFile) {
      // location + file attachment travels as multipart form data
      body = new FormData();
      body.append("kind", "location");
      body.append("lat", lat);
      body.append("lng", lng);
      if (place) body.append("place", place);
      if (person) body.append("person", person);
      body.append("visibility", $("#visibility").value);
      body.append("expiry", expiry);
      if (group) body.append("group_code", group);
      if (title) body.append("title", title);
      body.append("file", locFile);
    } else {
      body = { kind, expiry, lat, lng, place, person, visibility: $("#visibility").value };
      if (group) body.group_code = group;
      if (title) body.title = title;
      headers = { "Content-Type": "application/json" };
    }
  } else {
    body = { kind, expiry };
    if (group) body.group_code = group;
    if (title) body.title = title;
    body.content = $("#content").value;
    if (!body.content.trim()) return flash("Write something to share ✍️");
    headers = { "Content-Type": "application/json" };
  }

  const res = await fetch("/api/shares", {
    method: "POST",
    headers,
    body: body instanceof FormData ? body : JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) return flash(data.error || "Something went wrong");

  showResult(data);
  flash("Share created! Link copied below 🔗", true);
  loadRecent();
}

function showResult(s) {
  const box = $("#result");
  box.classList.remove("hidden");
  $("#result-link").value = s.url;
  $("#result-qr").src = s.qr_url;
  $("#result-meta").textContent =
    `code ${s.code} · ${s.expiry_human}` + (s.group_code ? ` · group ${s.group_code}` : "");
  $("#result-open").href = s.url;
  box.scrollIntoView({ behavior: "smooth", block: "center" });
}

const copyBtn = $("#copy-btn");
if (copyBtn) {
  copyBtn.addEventListener("click", async () => {
    const link = $("#result-link");
    link.select();
    try {
      await navigator.clipboard.writeText(link.value);
    } catch (_) {
      document.execCommand("copy");
    }
    flash("Link copied! 📋", true);
  });
}

/* ---------- geolocation ---------- */
const geoBtn = $("#geo-btn");
if (geoBtn) {
  geoBtn.addEventListener("click", () => {
    const status = $("#geo-status");
    if (!navigator.geolocation) {
      status.textContent = "Geolocation is not supported in this browser.";
      return;
    }
    status.textContent = "Locating…";
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        $("#lat").value = pos.coords.latitude.toFixed(6);
        $("#lng").value = pos.coords.longitude.toFixed(6);
        status.textContent =
          `Got coordinates: ${pos.coords.latitude.toFixed(5)}, ${pos.coords.longitude.toFixed(5)}`;
      },
      (err) => {
        status.textContent = "Could not get location: " + err.message;
      },
      { enableHighAccuracy: true, timeout: 10000 }
    );
  });
}

/* ---------- groups ---------- */
const createGroupBtn = $("#create-group");
if (createGroupBtn) {
  createGroupBtn.addEventListener("click", async () => {
    const name = $("#group-name").value.trim();
    if (!name) return flash("Give the group a name 👥");
    const res = await fetch("/api/groups", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const data = await res.json();
    if (!res.ok) return flash(data.error || "Could not create group");
    rememberGroup(data);
    $("#group-code").value = data.code;
    flash(`Group "${data.name}" created — code ${data.code}`, true);
  });
}

const openGroupBtn = $("#open-group-btn");
if (openGroupBtn) {
  openGroupBtn.addEventListener("click", () => {
    const code = $("#open-group").value.trim().toUpperCase();
    if (!code) return flash("Enter a group code first");
    window.location.href = "/g/" + code;
  });
  $("#open-group").addEventListener("keydown", (e) => {
    if (e.key === "Enter") openGroupBtn.click();
  });
}

function rememberGroup(g) {
  try {
    const mine = JSON.parse(localStorage.getItem("qs-groups") || "[]");
    if (!mine.some((x) => x.code === g.code)) {
      mine.unshift({ code: g.code, name: g.name });
      localStorage.setItem("qs-groups", JSON.stringify(mine.slice(0, 12)));
    }
  } catch (_) { /* private mode etc. — chips just won't persist */ }
  renderGroups();
}

function renderGroups() {
  const box = $("#my-groups");
  if (!box) return;
  let mine = [];
  try {
    mine = JSON.parse(localStorage.getItem("qs-groups") || "[]");
  } catch (_) {}
  box.innerHTML = "";
  mine.forEach((g) => {
    const a = document.createElement("a");
    a.className = "chip";
    a.href = "/g/" + g.code;
    a.textContent = `${g.name} · ${g.code}`;
    box.appendChild(a);
  });
}

/* ---------- recent shares ---------- */
function previewOf(s) {
  if (s.title) return s.title;
  if (s.kind === "text") return (s.content || "").slice(0, 48) || s.code;
  if (s.kind === "file") return s.file_name || s.code;
  if (s.kind === "location") return s.place || `${s.lat}, ${s.lng}`;
  return s.code;
}

async function loadRecent() {
  const res = await fetch("/api/shares");
  const items = await res.json();
  const ul = $("#recent");
  if (!ul) return;
  ul.innerHTML = "";
  for (const s of items.slice(0, 8)) {
    const li = document.createElement("li");
    li.innerHTML =
      `<span class="badge ${s.kind}">${s.kind}</span>` +
      `<a href="/s/${s.code}">${escapeHtml(previewOf(s))}</a>` +
      `<span class="muted small">${s.views} views</span>`;
    ul.appendChild(li);
  }
}

/* ---------- copy button on text share pages ---------- */
const copyTextBtn = document.getElementById("copy-text");
if (copyTextBtn) {
  copyTextBtn.addEventListener("click", async () => {
    const pre = document.querySelector(".share-text");
    try {
      await navigator.clipboard.writeText(pre.textContent);
    } catch (_) {
      document.execCommand("copy");
    }
    flash("Text copied! 📋", true);
  });
}

/* ---------- people nearby (/nearby) ---------- */
const nbFind = $("#nb-find");
if (nbFind) {
  const nbGeo = $("#nb-geo");
  nbGeo.addEventListener("click", () => {
    const status = $("#nb-geo-status");
    if (!navigator.geolocation) {
      status.textContent = "Geolocation is not supported in this browser.";
      return;
    }
    status.textContent = "Locating…";
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        $("#nb-lat").value = pos.coords.latitude.toFixed(6);
        $("#nb-lng").value = pos.coords.longitude.toFixed(6);
        status.textContent =
          `Got coordinates: ${pos.coords.latitude.toFixed(5)}, ${pos.coords.longitude.toFixed(5)}`;
      },
      (err) => {
        status.textContent = "Could not get location: " + err.message;
      },
      { enableHighAccuracy: true, timeout: 10000 }
    );
  });

  nbFind.addEventListener("click", async () => {
    const lat = parseFloat($("#nb-lat").value);
    const lng = parseFloat($("#nb-lng").value);
    if (Number.isNaN(lat) || Number.isNaN(lng)) {
      return flash("Enter (or grab) your latitude & longitude 📍");
    }
    const radius = $("#nb-radius").value;
    const res = await fetch(`/api/nearby?lat=${lat}&lng=${lng}&radius_km=${radius}`);
    const data = await res.json();
    if (!res.ok) return flash(data.error || "Could not search nearby");
    renderNearby(Array.isArray(data) ? data : []);
  });

  ["#nb-lat", "#nb-lng"].forEach((sel) => {
    const input = $(sel);
    if (input) {
      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter") nbFind.click();
      });
    }
  });
}

function renderNearby(items) {
  const box = $("#nb-results");
  const ul = $("#nb-list");
  if (!box || !ul) return;
  box.classList.remove("hidden");
  $("#nb-empty").style.display = items.length ? "none" : "block";
  $("#nb-summary").textContent =
    items.length ? `🧭 ${items.length} ${items.length === 1 ? "person" : "people"} nearby` : "🧭 Nobody found";
  ul.innerHTML = "";
  for (const s of items) {
    const li = document.createElement("li");
    li.innerHTML =
      `<span class="badge location">📍 ${escapeHtml(s.person || "Someone")}</span>` +
      `<a href="/s/${s.code}">${escapeHtml(s.place || "Shared location")}${s.file_name ? " 📎" : ""}</a>` +
      `<span class="muted small">${s.distance_km} km away · ${s.expiry_human}</span>`;
    ul.appendChild(li);
  }
}

/* ---------- boot ---------- */
loadRecent().catch(() => {});
renderGroups();
