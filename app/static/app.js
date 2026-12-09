function safeGetToken() {
  try { return localStorage.getItem("campusfind_token"); } catch { return null; }
}
function safeSetToken(val) {
  try {
    if (val) localStorage.setItem("campusfind_token", val);
    else localStorage.removeItem("campusfind_token");
  } catch {}
}

const state = {
  token: safeGetToken(),
  user: null,
};

function apiHeaders(isJson = true) {
  const headers = {};
  if (isJson) headers["Content-Type"] = "application/json";
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
  return headers;
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, options);
  const rawText = await res.text();
  let data = {};
  try {
    data = rawText ? JSON.parse(rawText) : {};
  } catch {
    data = {};
  }
  if (!res.ok) {
    const msg = Array.isArray(data.detail)
      ? data.detail.map((d) => d.msg || JSON.stringify(d)).join(", ")
      : data.detail;
    throw new Error(msg || `HTTP ${res.status}: ${rawText.slice(0, 140) || "Request failed"}`);
  }
  return data;
}

// Auth UI
document.querySelectorAll("[data-auth-tab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("[data-auth-tab]").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const tab = btn.dataset.authTab;
    document.getElementById("login-form").classList.toggle("hidden", tab !== "login");
    document.getElementById("register-form").classList.toggle("hidden", tab !== "register");
    document.getElementById("auth-error").classList.add("hidden");
  });
});

document.getElementById("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errEl = document.getElementById("auth-error");
  errEl.classList.add("hidden");
  try {
    const data = await apiFetch("/api/auth/login", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({
        identifier: document.getElementById("login-identifier").value,
        password: document.getElementById("login-password").value,
      }),
    });
    setSession(data);
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  }
});

document.getElementById("register-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errEl = document.getElementById("auth-error");
  errEl.classList.add("hidden");
  try {
    const data = await apiFetch("/api/auth/register", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({
        full_name: document.getElementById("reg-name").value,
        usn_or_id: document.getElementById("reg-usn").value,
        email: document.getElementById("reg-email").value,
        role: document.getElementById("reg-role").value,
        department: document.getElementById("reg-dept").value || null,
        phone: document.getElementById("reg-phone").value || null,
        password: document.getElementById("reg-password").value,
      }),
    });
    setSession(data);
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  }
});

function setSession(tokenOut) {
  state.token = tokenOut.access_token;
  state.user = tokenOut.user;
  safeSetToken(state.token);
  showApp();
}

document.getElementById("logout-btn").addEventListener("click", () => {
  state.token = null;
  state.user = null;
  safeSetToken(null);
  document.getElementById("app-view").classList.add("hidden");
  document.getElementById("auth-view").classList.remove("hidden");
});

async function bootstrap() {
  if (!state.token) return;
  try {
    state.user = await apiFetch("/api/auth/me", { headers: apiHeaders() });
    showApp();
  } catch {
    safeSetToken(null);
    state.token = null;
  }
}

function showApp() {
  document.getElementById("auth-view").classList.add("hidden");
  document.getElementById("app-view").classList.remove("hidden");
  document.getElementById("user-display-name").textContent = state.user.full_name;
  document.getElementById("user-display-usn").textContent = `${state.user.usn_or_id} (${state.user.role})`;

  // Default datetime-local value to now
  const nowLocal = new Date(Date.now() - new Date().getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
  document.getElementById("rep-date").value = nowLocal;

  loadDashboard();
  loadNotifications();
}

// Navigation
window.navigateTo = (page) => {
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.page === page);
  });
  document.querySelectorAll(".page").forEach((p) => {
    p.classList.toggle("hidden", p.id !== `page-${page}`);
  });
  if (page === "dashboard") loadDashboard();
  if (page === "matches") loadMatches();
  if (page === "claims") loadClaims();
};

document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => navigateTo(btn.dataset.page));
});

// Dashboard & Reports
async function loadDashboard() {
  try {
    const stats = await apiFetch("/api/stats");
    document.getElementById("stat-lost").textContent = stats.total_lost;
    document.getElementById("stat-found").textContent = stats.total_found;
    document.getElementById("stat-matches").textContent = stats.total_matches;
    document.getElementById("stat-claims").textContent = stats.pending_claims;
    document.getElementById("stat-resolved").textContent = stats.resolved_items;
    document.getElementById("ai-mode-badge").textContent = stats.ai_mode;
  } catch (e) {
    console.error(e);
  }
  loadReports();
}

async function loadReports() {
  const params = new URLSearchParams();
  const q = document.getElementById("filter-search").value.trim();
  const type = document.getElementById("filter-type").value;
  const cat = document.getElementById("filter-category").value;
  const st = document.getElementById("filter-status").value;
  if (q) params.set("search", q);
  if (type) params.set("report_type", type);
  if (cat) params.set("category", cat);
  if (st) params.set("status", st);

  const reports = await apiFetch(`/api/reports?${params.toString()}`, { headers: apiHeaders() });
  const grid = document.getElementById("reports-grid");
  if (!reports.length) {
    grid.innerHTML = `<div class="panel">No item reports match the current filters.</div>`;
    return;
  }

  grid.innerHTML = reports
    .map((r) => {
      const imgHtml = r.image_path
        ? `<img class="item-img" src="${r.image_path}" alt="${escapeHtml(r.title)}" />`
        : "";
      const canClaim = r.report_type === "found" && r.status !== "resolved" && r.user_id !== state.user.id;
      return `
        <div class="item-card">
          ${imgHtml}
          <div class="item-body">
            <div class="item-meta">
              <span class="badge badge-${r.report_type}">${r.report_type}</span>
              <span class="badge badge-${r.status}">${r.status.replace("_", " ")}</span>
            </div>
            <div class="item-title">${escapeHtml(r.title)}</div>
            <div class="item-desc">${escapeHtml(r.description)}</div>
            <div class="item-info">
              <strong>Category:</strong> ${escapeHtml(r.category)}<br/>
              <strong>Location:</strong> ${escapeHtml(r.location)}<br/>
              <strong>Reported by:</strong> ${escapeHtml(r.reporter_name || "User")} (${escapeHtml(r.reporter_usn || "")})<br/>
              <strong>Date:</strong> ${new Date(r.incident_date).toLocaleString()}
            </div>
            <div class="item-actions">
              ${canClaim ? `<button class="btn btn-primary btn-sm" onclick="openClaimModal(${r.id}, '${escapeJs(r.title)}')">Claim Ownership</button>` : ""}
              <button class="btn btn-outline btn-sm" onclick="viewReportMatches(${r.id})">AI Matches</button>
            </div>
          </div>
        </div>
      `;
    })
    .join("");
}

["filter-search", "filter-type", "filter-category", "filter-status"].forEach((id) => {
  document.getElementById(id).addEventListener("input", loadReports);
  document.getElementById(id).addEventListener("change", loadReports);
});

// Image preview
document.getElementById("rep-image").addEventListener("change", (e) => {
  const file = e.target.files[0];
  const box = document.getElementById("image-preview-box");
  if (!file) {
    box.classList.add("hidden");
    return;
  }
  document.getElementById("image-preview-el").src = URL.createObjectURL(file);
  box.classList.remove("hidden");
});

// Submit Report
document.getElementById("report-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = document.getElementById("report-submit-btn");
  const fb = document.getElementById("report-feedback");
  fb.classList.add("hidden");
  btn.disabled = true;
  btn.textContent = "Analyzing with AI & Saving...";

  try {
    const fd = new FormData();
    fd.append("report_type", document.querySelector('input[name="report_type"]:checked').value);
    fd.append("title", document.getElementById("rep-title").value);
    fd.append("category", document.getElementById("rep-category").value);
    fd.append("location", document.getElementById("rep-location").value);
    fd.append("incident_date", document.getElementById("rep-date").value);
    fd.append("description", document.getElementById("rep-description").value);
    const hint = document.getElementById("rep-hint").value;
    if (hint) fd.append("verification_hint", hint);
    const imgFile = document.getElementById("rep-image").files[0];
    if (imgFile) fd.append("image", imgFile);

    const data = await apiFetch("/api/reports", {
      method: "POST",
      headers: apiHeaders(false),
      body: fd,
    });

    fb.className = "alert alert-success";
    fb.textContent = `Report #${data.report.id} saved! AI found ${data.matches.length} potential match(es).`;
    fb.classList.remove("hidden");

    const instantBox = document.getElementById("instant-matches-box");
    const instantList = document.getElementById("instant-matches-list");
    if (data.matches.length) {
      instantBox.classList.remove("hidden");
      instantList.innerHTML = data.matches.map(renderMatchCard).join("");
    } else {
      instantBox.classList.add("hidden");
    }

    document.getElementById("report-form").reset();
    document.getElementById("image-preview-box").classList.add("hidden");
    loadNotifications();
  } catch (err) {
    fb.className = "alert alert-error";
    fb.textContent = err.message;
    fb.classList.remove("hidden");
  } finally {
    btn.disabled = false;
    btn.textContent = "Submit Report & Run AI Matching";
  }
});

// Matches
window.viewReportMatches = async (reportId) => {
  navigateTo("matches");
  const matches = await apiFetch(`/api/matches?report_id=${reportId}`, { headers: apiHeaders() });
  renderMatchesList(matches);
};

async function loadMatches() {
  const mine = document.getElementById("matches-mine-only").checked;
  const matches = await apiFetch(`/api/matches?mine=${mine}`, { headers: apiHeaders() });
  renderMatchesList(matches);
}

document.getElementById("matches-mine-only").addEventListener("change", loadMatches);

function renderMatchesList(matches) {
  const container = document.getElementById("matches-list");
  if (!matches.length) {
    container.innerHTML = `<div class="panel">No AI matches found yet.</div>`;
    return;
  }
  container.innerHTML = matches.map(renderMatchCard).join("");
}

function renderMatchCard(m) {
  const pct = (v) => Math.round((v || 0) * 100);
  const lost = m.lost_item || {};
  const found = m.found_item || {};
  const canClaim = found.status !== "resolved" && found.user_id !== state.user.id;

  return `
    <div class="match-card">
      <div class="match-header">
        <div>
          <strong>Match #${m.id}</strong>
          <span class="badge badge-${m.status}">${m.status}</span>
        </div>
        <span class="score-pill">${pct(m.overall_score)}% Overall Match</span>
      </div>
      <div class="match-pair">
        <div class="pair-box">
          <span class="badge badge-lost">Lost</span>
          <h4>${escapeHtml(lost.title || "")}</h4>
          <p>${escapeHtml(lost.description || "")}</p>
          <small>Location: ${escapeHtml(lost.location || "")} | By: ${escapeHtml(lost.reporter_name || "")}</small>
        </div>
        <div class="pair-box">
          <span class="badge badge-found">Found</span>
          <h4>${escapeHtml(found.title || "")}</h4>
          <p>${escapeHtml(found.description || "")}</p>
          <small>Location: ${escapeHtml(found.location || "")} | By: ${escapeHtml(found.reporter_name || "")}</small>
        </div>
      </div>
      <div class="score-bars">
        <div>
          <div class="bar-label"><span>NLP Description</span><span>${pct(m.text_score)}%</span></div>
          <div class="bar-track"><div class="bar-fill" style="width:${pct(m.text_score)}%"></div></div>
        </div>
        <div>
          <div class="bar-label"><span>CLIP Image</span><span>${pct(m.image_score)}%</span></div>
          <div class="bar-track"><div class="bar-fill" style="width:${pct(m.image_score)}%"></div></div>
        </div>
        <div>
          <div class="bar-label"><span>Location Match</span><span>${pct(m.location_score)}%</span></div>
          <div class="bar-track"><div class="bar-fill" style="width:${pct(m.location_score)}%"></div></div>
        </div>
        <div>
          <div class="bar-label"><span>Date Proximity</span><span>${pct(m.date_score)}%</span></div>
          <div class="bar-track"><div class="bar-fill" style="width:${pct(m.date_score)}%"></div></div>
        </div>
      </div>
      ${canClaim ? `<button class="btn btn-primary btn-sm" onclick="openClaimModal(${found.id}, '${escapeJs(found.title)}', ${lost.id || "null"}, ${m.id})">Verify &amp; Claim Ownership</button>` : ""}
    </div>
  `;
}

// Claims & Verification
window.openClaimModal = (foundId, title, lostId = null, matchId = null) => {
  document.getElementById("claim-found-id").value = foundId;
  document.getElementById("claim-lost-id").value = lostId || "";
  document.getElementById("claim-match-id").value = matchId || "";
  document.getElementById("claim-modal-item").textContent = `Found Item: ${title}`;
  document.getElementById("claim-modal-error").classList.add("hidden");
  document.getElementById("claim-modal").classList.remove("hidden");
};

window.closeClaimModal = () => {
  document.getElementById("claim-modal").classList.add("hidden");
};

document.getElementById("claim-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errEl = document.getElementById("claim-modal-error");
  errEl.classList.add("hidden");
  try {
    const lostIdVal = document.getElementById("claim-lost-id").value;
    const matchIdVal = document.getElementById("claim-match-id").value;
    await apiFetch("/api/claims", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({
        found_item_id: Number(document.getElementById("claim-found-id").value),
        lost_item_id: lostIdVal ? Number(lostIdVal) : null,
        match_id: matchIdVal ? Number(matchIdVal) : null,
        proof_description: document.getElementById("claim-proof").value,
        contact_info: document.getElementById("claim-contact").value || null,
      }),
    });
    closeClaimModal();
    document.getElementById("claim-form").reset();
    navigateTo("claims");
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  }
});

async function loadClaims() {
  const claims = await apiFetch("/api/claims", { headers: apiHeaders() });
  const container = document.getElementById("claims-list");
  if (!claims.length) {
    container.innerHTML = `<div class="panel">No ownership claims yet.</div>`;
    return;
  }

  container.innerHTML = claims
    .map((c) => {
      const found = c.found_item || {};
      const canReview =
        c.status === "pending" &&
        (found.user_id === state.user.id || state.user.role === "admin");

      return `
        <div class="claim-card">
          <div class="match-header">
            <div>
              <strong>Claim #${c.id} — ${escapeHtml(found.title || "Item")}</strong>
              <span class="badge badge-${c.status === "approved" ? "resolved" : c.status === "rejected" ? "lost" : "claim_pending"}">${c.status}</span>
            </div>
            <small>${new Date(c.created_at).toLocaleString()}</small>
          </div>
          <p><strong>Claimant:</strong> ${escapeHtml(c.claimant_name || "")} (${escapeHtml(c.claimant_usn || "")}) | <strong>Contact:</strong> ${escapeHtml(c.contact_info || "N/A")}</p>
          <p><strong>Verification Proof:</strong> ${escapeHtml(c.proof_description)}</p>
          ${found.verification_hint ? `<p><strong>Finder's Hint:</strong> ${escapeHtml(found.verification_hint)}</p>` : ""}
          ${c.reviewer_notes ? `<p><strong>Reviewer Notes:</strong> ${escapeHtml(c.reviewer_notes)}</p>` : ""}
          ${
            canReview
              ? `<div class="item-actions">
                  <button class="btn btn-success btn-sm" onclick="reviewClaim(${c.id}, 'approved')">Approve &amp; Mark Recovered</button>
                  <button class="btn btn-danger btn-sm" onclick="reviewClaim(${c.id}, 'rejected')">Reject</button>
                </div>`
              : ""
          }
        </div>
      `;
    })
    .join("");
}

window.reviewClaim = async (claimId, decision) => {
  const notes = prompt(`Enter optional notes for ${decision}:`) || "";
  await apiFetch(`/api/claims/${claimId}/review`, {
    method: "PATCH",
    headers: apiHeaders(),
    body: JSON.stringify({ status: decision, reviewer_notes: notes }),
  });
  loadClaims();
  loadNotifications();
};

// Notifications
document.getElementById("notif-toggle").addEventListener("click", () => {
  document.getElementById("notif-dropdown").classList.toggle("hidden");
});

async function loadNotifications() {
  if (!state.token) return;
  const notifs = await apiFetch("/api/notifications", { headers: apiHeaders() });
  const unread = notifs.filter((n) => !n.is_read).length;
  const pill = document.getElementById("notif-count");
  pill.textContent = unread;
  pill.classList.toggle("hidden", unread === 0);

  const list = document.getElementById("notif-list");
  if (!notifs.length) {
    list.innerHTML = `<div class="notif-item">No notifications yet.</div>`;
    return;
  }
  list.innerHTML = notifs
    .map(
      (n) => `
      <div class="notif-item ${n.is_read ? "" : "unread"}" onclick="markNotifRead(${n.id})">
        <strong>${escapeHtml(n.title)}</strong>
        <span>${escapeHtml(n.message)}</span>
      </div>
    `
    )
    .join("");
}

window.markNotifRead = async (id) => {
  await apiFetch(`/api/notifications/${id}/read`, {
    method: "PATCH",
    headers: apiHeaders(),
  });
  loadNotifications();
};

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function escapeJs(str) {
  return String(str).replace(/'/g, "\\'");
}

bootstrap();
