const rows = document.getElementById("shipment-rows");
let shipments = [];

document.getElementById("today-date").textContent = new Intl.DateTimeFormat("en-US", {
  weekday: "long",
  month: "long",
  day: "numeric",
  year: "numeric",
}).format(new Date()).toUpperCase();

function prettyStatus(status) {
  return status.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function renderShipments() {
  const query = document.getElementById("shipment-search").value.trim().toLowerCase();
  const visible = shipments.filter((shipment) =>
    [shipment.shipment_id, shipment.product, shipment.origin, shipment.destination, shipment.status]
      .some((value) => value.toLowerCase().includes(query)),
  );
  rows.replaceChildren();
  if (!visible.length) {
    const empty = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 6;
    cell.className = "loading-cell";
    cell.textContent = "No shipments match that search.";
    empty.append(cell);
    rows.append(empty);
  }
  for (const shipment of visible) {
    const row = document.createElement("tr");
    const values = [
      `<span class="product-name"></span><div class="shipment-id"></div>`,
      `<span class="route"></span>`,
      `<span class="status"></span>`,
      `<span></span>`,
      `<span class="risk"></span>`,
      `<button class="details-button" aria-label="Ask about this shipment">···</button>`,
    ];
    for (const value of values) {
      const cell = document.createElement("td");
      cell.innerHTML = value;
      row.append(cell);
    }
    row.cells[0].querySelector(".product-name").textContent = shipment.product;
    row.cells[0].querySelector(".shipment-id").textContent = shipment.shipment_id;
    const route = row.cells[1].querySelector(".route");
    route.textContent = `${shipment.origin}  →  ${shipment.destination}`;
    const status = row.cells[2].querySelector(".status");
    status.classList.add(shipment.status);
    status.textContent = prettyStatus(shipment.status);
    row.cells[3].firstElementChild.textContent = shipment.expected_delivery;
    const risk = row.cells[4].querySelector(".risk");
    risk.classList.add(shipment.risk);
    risk.textContent = `${prettyStatus(shipment.risk)} risk`;
    row.cells[5].querySelector("button").addEventListener("click", () => {
      askAssistant(`Can you check shipment ${shipment.shipment_id} and recommend next steps?`);
    });
    rows.append(row);
  }
  document.getElementById("table-count").textContent = `Showing ${visible.length} of ${shipments.length} shipments`;
}

async function loadShipments() {
  const response = await fetch("/api/shipments");
  if (!response.ok) throw new Error("Could not load shipment data.");
  const result = await response.json();
  shipments = result.shipments;
  const active = shipments.filter((shipment) => shipment.status !== "delivered");
  const attention = shipments.filter((shipment) => shipment.risk !== "low");
  const delivered = shipments.filter((shipment) => shipment.status === "delivered");
  document.getElementById("active-count").textContent = active.length;
  document.getElementById("attention-count").textContent = attention.length;
  document.getElementById("on-time-rate").textContent = `${Math.round((active.length - attention.length) / Math.max(active.length, 1) * 100)}%`;
  document.getElementById("delivered-count").textContent = delivered.length;
  document.getElementById("nav-count").textContent = shipments.length;
  renderShipments();
}

function addMessage(text, role) {
  const message = document.createElement("div");
  message.className = role === "user" ? "user-message" : "assistant-message";
  if (role !== "user") {
    const mark = document.createElement("span");
    mark.className = "mini-mark";
    mark.textContent = "✳";
    message.append(mark);
  }
  const body = document.createElement("p");
  body.textContent = text;
  message.append(body);
  const container = document.getElementById("chat-messages");
  container.append(message);
  container.scrollTop = container.scrollHeight;
  return message;
}

async function askAssistant(goal) {
  const input = document.getElementById("chat-input");
  const form = document.getElementById("chat-form");
  const button = form.querySelector("button");
  if (!goal.trim() || button.disabled) return;
  addMessage(goal, "user");
  input.value = "";
  button.disabled = true;
  const pending = addMessage("Looking into that…", "assistant");
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ goal }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "The assistant could not answer.");
    pending.querySelector("p").textContent = result.answer;
  } catch (error) {
    pending.querySelector("p").textContent = error.message || "Could not connect to the assistant.";
  } finally {
    button.disabled = false;
    input.focus();
  }
}

document.getElementById("shipment-search").addEventListener("input", renderShipments);
document.getElementById("refresh-button").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await loadShipments();
  } catch (error) {
    rows.innerHTML = `<tr><td colspan="6" class="loading-cell">${error.message}</td></tr>`;
  } finally {
    button.disabled = false;
  }
});
document.querySelectorAll(".suggestion").forEach((button) => {
  button.addEventListener("click", () => askAssistant(button.dataset.prompt));
});
document.getElementById("chat-form").addEventListener("submit", (event) => {
  event.preventDefault();
  askAssistant(document.getElementById("chat-input").value);
});
loadShipments().catch((error) => {
  rows.innerHTML = `<tr><td colspan="6" class="loading-cell">${error.message}</td></tr>`;
  document.getElementById("table-count").textContent = "Could not load shipments";
});
