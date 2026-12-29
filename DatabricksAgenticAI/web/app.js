const questionInput = document.querySelector("#question");
const chatForm = document.querySelector("#chat-form");
const conversation = document.querySelector("#conversation");
const sendButton = document.querySelector("#send-button");
const history = [];

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function renderAssets(assets) {
  const list = document.querySelector("#asset-list");
  list.replaceChildren();
  if (!assets.length) {
    list.append(node("div", "asset-loading", "No tables found in this schema"));
    return;
  }
  for (const asset of assets) {
    const row = node("div", "asset-row");
    row.title = asset.comment || asset.full_name;
    row.append(node("span", "table-icon", "▦"));
    row.append(node("span", "asset-name", asset.name || asset.full_name));
    row.append(node("span", "asset-kind", "TABLE"));
    list.append(row);
  }
}

function renderTable(execution) {
  const meta = node(
    "div",
    "result-meta",
    `${execution.rows.length} row${execution.rows.length === 1 ? "" : "s"} returned${execution.truncated ? " · showing first 200" : ""}`
  );
  const wrapper = node("div", "table-wrap");
  const table = node("table", "result-table");
  const head = node("thead");
  const headerRow = node("tr");
  for (const column of execution.columns) headerRow.append(node("th", "", column));
  head.append(headerRow);
  const body = node("tbody");
  for (const row of execution.rows) {
    const tr = node("tr");
    for (const value of row) {
      tr.append(node("td", "", value === null ? "—" : String(value)));
    }
    body.append(tr);
  }
  table.append(head, body);
  wrapper.append(table);
  return [meta, wrapper];
}

function renderResult(parent, result) {
  const card = node("section", "assistant-card");
  const head = node("div", "assistant-head");
  head.append(node("span", "brand-mark", "f."));
  head.append(node("strong", "", "Fieldnotes"));
  head.append(node("span", "", "·"));
  head.append(node("span", "", "Grounded in your data"));
  card.append(head, node("div", "answer", result.answer));

  if (result.steps?.length || result.executions?.length || result.assets?.length) {
    const audit = node("details", "audit");
    audit.open = true;
    audit.append(node("summary", "", "How I got this answer"));
    const steps = node("div", "step-list");
    for (const step of result.steps || []) steps.append(node("span", "step-chip", step));
    audit.append(steps);
    for (const execution of result.executions || []) {
      const sql = node("div", "sql-block");
      sql.append(node("div", "sql-title", "VALIDATED READ-ONLY SQL"));
      sql.append(node("pre", "", execution.sql));
      audit.append(sql);
      for (const child of renderTable(execution)) audit.append(child);
      if (execution.statement_id) {
        audit.append(node("div", "result-meta", `Databricks statement · ${execution.statement_id}`));
      }
    }
    const usedAssets = (result.assets || []).filter((asset) =>
      (result.executions || []).some((execution) =>
        execution.sql.toLowerCase().includes(asset.full_name.toLowerCase())
        || execution.sql.toLowerCase().includes(asset.name.toLowerCase())
      )
    );
    if (usedAssets.length) {
      const sources = node("div", "source-list");
      for (const asset of usedAssets) {
        const tag = node("span", "source-tag", asset.full_name);
        tag.title = `${asset.comment || "No description"} · ${(asset.columns || []).length} columns`;
        sources.append(tag);
      }
      audit.append(sources);
    }
    card.append(audit);
  }
  parent.append(card);
}

function renderError(parent, message) {
  parent.append(node("div", "assistant-card error-card", message));
}

async function submitQuestion(question) {
  const turn = node("article", "turn");
  turn.append(node("div", "user-bubble", question));
  const pending = node("div", "assistant-card pending");
  pending.append(node("span", "mini-spinner"), node("span", "", "Finding the right data and checking the numbers…"));
  turn.append(pending);
  conversation.append(turn);
  turn.scrollIntoView({ behavior: "smooth", block: "nearest" });
  sendButton.disabled = true;
  questionInput.disabled = true;
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, history }),
    });
    const payload = await response.json();
    pending.remove();
    if (!response.ok) throw new Error(payload.error || "The request could not be completed.");
    renderResult(turn, payload);
    history.push({ role: "user", content: question });
    history.push({ role: "assistant", content: payload.answer });
  } catch (error) {
    pending.remove();
    renderError(turn, error.message || "Something went wrong. Please try again.");
  } finally {
    sendButton.disabled = false;
    questionInput.disabled = false;
    questionInput.focus();
    turn.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const question = questionInput.value.trim();
  if (!question || sendButton.disabled) return;
  questionInput.value = "";
  questionInput.style.height = "auto";
  submitQuestion(question);
});

questionInput.addEventListener("input", () => {
  questionInput.style.height = "auto";
  questionInput.style.height = `${Math.min(questionInput.scrollHeight, 140)}px`;
});

questionInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    chatForm.requestSubmit();
  }
});

document.querySelectorAll(".suggestion").forEach((button) => {
  button.addEventListener("click", () => {
    questionInput.value = button.dataset.question;
    chatForm.requestSubmit();
  });
});

const dialog = document.querySelector("#info-dialog");
document.querySelector("#info-button").addEventListener("click", () => dialog.showModal());
document.querySelector("#close-dialog").addEventListener("click", () => dialog.close());

async function initialize() {
  try {
    const [statusResponse, assetsResponse] = await Promise.all([
      fetch("/api/status"),
      fetch("/api/assets"),
    ]);
    const status = await statusResponse.json();
    const assetData = await assetsResponse.json();
    if (!assetsResponse.ok) throw new Error(assetData.error || "Catalog discovery failed.");
    renderAssets(assetData.assets || []);
    document.querySelector("#connection-dot").classList.add(
      status.mode === "databricks" ? "ok" : "offline"
    );
    document.querySelector("#connection-label").textContent =
      status.mode === "databricks" ? "Unity Catalog connected" : "Demo catalog";
    document.querySelector("#connection-detail").textContent =
      `${status.mode === "databricks" ? "Unity Catalog" : "Local sample data"} · ${status.catalog}.${status.schema} · ${assetData.assets.length} data product${assetData.assets.length === 1 ? "" : "s"}${status.ai_configured ? " · AI ready" : " · AI provider key not configured"}`;
  } catch (error) {
    document.querySelector("#connection-dot").classList.add("offline");
    document.querySelector("#connection-label").textContent = "Catalog unavailable";
    document.querySelector("#asset-list").replaceChildren(
      node("div", "asset-loading", error.message || "Could not load catalog data")
    );
    document.querySelector("#connection-detail").textContent = error.message || "Could not connect to the data catalog.";
  }
}

initialize();
