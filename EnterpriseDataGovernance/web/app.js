const $ = (selector) => document.querySelector(selector);
let dashboardData;

async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function render(data) {
  dashboardData = data;
  $("#metric-assets").textContent = data.assets.length;
  $("#metric-quality").innerHTML = `${data.average_quality}<small>/100</small>`;
  $("#metric-anomalies").textContent = data.anomalies.length;
  $("#metric-findings").textContent = data.governance_findings.length;
  $("#nav-asset-count").textContent = data.assets.length;
  $("#nav-issue-count").textContent = data.anomalies.length;
  $("#issue-pill").textContent = `${data.anomalies.length} signals`;
  $("#last-updated").textContent = new Date(data.generated_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  $("#health-list").innerHTML = data.assets.map((asset) => {
    const score = asset.quality.score;
    return `<div class="health-row"><span class="health-name" title="${esc(asset.full_name)}">${esc(asset.name)}</span><div class="health-bar"><i class="${score < 90 ? "watch" : ""}" style="width:${Math.max(0, Math.min(100, score))}%"></i></div><span class="health-score">${score}</span></div>`;
  }).join("") || '<div class="empty-state">No data products found.</div>';
  $("#anomaly-list").innerHTML = data.anomalies.map((item) =>
    `<div class="anomaly-item"><span class="anomaly-mark">!</span><div><strong>${esc(item.asset.split(".").pop())} · ${esc(item.type.replaceAll("_", " "))}</strong><p>${esc(item.detail)}</p></div></div>`
  ).join("") || '<div class="empty-state">No active anomaly signals.</div>';
  $("#asset-table").innerHTML = data.assets.map((asset) => {
    const score = asset.quality.score;
    const classification = (asset.tags || {}).classification || (asset.tags || {}).data_classification || "unclassified";
    return `<tr data-search="${esc(`${asset.full_name} ${asset.owner} ${classification}`.toLowerCase())}"><td><span class="product-name"><span class="table-icon">▤</span><span>${esc(asset.name)}<small class="subtext">${esc(asset.catalog_name)}.${esc(asset.schema_name)}</small></span></span></td><td>${esc(asset.owner || "Unassigned")}</td><td><span class="classification ${esc(classification.toLowerCase())}">${esc(classification)}</span></td><td><span class="mini-score"><b>${score}</b><i style="--score:${Math.max(0, Math.min(100, score))}%;--fill:${score < 90 ? "#e6a054" : "#43b590"}"></i></span></td><td>${asset.lineage.upstream.length ? esc(asset.lineage.upstream.map((name) => name.split(".").pop()).join(", ")) : "—"}</td><td><span class="status-label ${score < 90 ? "watch" : ""}">${score < 90 ? "Needs attention" : "Healthy"}</span></td></tr>`;
  }).join("") || '<tr><td colspan="6" class="loading">No catalog assets found.</td></tr>';
  $("#lineage-list").innerHTML = data.assets.map((asset) =>
    `<div class="lineage-row"><span class="lineage-node">${esc(asset.name)}</span><span class="lineage-arrow">←</span><span>${esc(asset.lineage.upstream.map((name) => name.split(".").pop()).join(", ") || "source / lineage unavailable")}</span><small>${asset.lineage.upstream.length ? "upstream" : "root asset"}</small></div>`
  ).join("");
  $("#recommendation-list").innerHTML = data.recommendations.map((item, index) =>
    `<div class="recommendation-row"><p><small>${esc(item.asset.split(".").pop())} · ${esc(item.dimension)}</small>${esc(item.action)}</p><button class="approve-button" data-approve="${index}">Review &amp; approve</button></div>`
  ).join("") || '<div class="empty-state">No remediation recommendations. All monitored dimensions are within threshold.</div>';
  $("#workspace-name").textContent = `${data.assets[0]?.catalog_name || "Unity Catalog"} · ${data.assets[0]?.schema_name || "all schemas"}`;
  $("#data-mode").textContent = `• ${$("#connection-label").textContent}`;
}

async function refresh() {
  $("#refresh-button").disabled = true;
  try {
    const [status, dashboard] = await Promise.all([
      request("/api/status"),
      request("/api/refresh", { method: "POST", body: "{}" }),
    ]);
    $("#connection-label").textContent = status.mode === "demo" ? "Demo catalog" : "Unity Catalog connected";
    $("#connection-dot").classList.toggle("offline", !status.connected);
    render(dashboard);
  } catch (error) {
    $("#connection-label").textContent = "Connection error";
    $("#connection-dot").classList.add("offline");
    $("#health-list").innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
  } finally {
    $("#refresh-button").disabled = false;
  }
}

$("#refresh-button").addEventListener("click", refresh);
$("#asset-search").addEventListener("input", (event) => {
  const query = event.target.value.toLowerCase();
  document.querySelectorAll("#asset-table tr[data-search]").forEach((row) => {
    row.hidden = !row.dataset.search.includes(query);
  });
});
$("#question-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = $("#question").value.trim();
  if (!question) return;
  const answer = $("#answer-box");
  answer.hidden = false;
  answer.textContent = "Investigating current catalog evidence…";
  try {
    const result = await request("/api/investigate", {
      method: "POST",
      body: JSON.stringify({ question }),
    });
    answer.textContent = `${result.answer}\n\nInvestigation: ${result.steps.join(" → ")}\nRun ID: ${result.run_id}`;
  } catch (error) {
    answer.textContent = `Investigation failed: ${error.message}`;
  }
});
document.querySelectorAll("[data-question]").forEach((button) => {
  button.addEventListener("click", () => {
    $("#question").value = button.dataset.question;
    $("#question-form").requestSubmit();
  });
});
$("#recommendation-list").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-approve]");
  if (!button) return;
  button.disabled = true;
  button.textContent = "Recording…";
  try {
    const result = await request("/api/approve", {
      method: "POST",
      body: JSON.stringify({ recommendation_index: Number(button.dataset.approve) }),
    });
    button.textContent = "Approved";
    button.title = `Approval ${result.approval_id}; human execution required`;
  } catch (error) {
    button.disabled = false;
    button.textContent = "Retry";
    button.title = error.message;
  }
});
refresh();
