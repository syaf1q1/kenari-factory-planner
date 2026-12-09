// The browser displays drafts. Only the Python server can submit a plan.
const byId = (id) => document.getElementById(id);
const escaped = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
const number = (value) => Number(value).toLocaleString("en-MY", { maximumFractionDigits: 2 });
const money = (value) => "RM " + number(value);
const badge = (label, style = "") => '<span class="badge ' + style + '">' + escaped(label) + "</span>";
const list = (items) => "<ul>" + items.map((item) => "<li>" + escaped(item) + "</li>").join("") + "</ul>";
const table = (headings, rows) => '<div class="table-wrap"><table><thead><tr>' +
  headings.map((heading) => '<th scope="col">' + escaped(heading) + "</th>").join("") +
  "</tr></thead><tbody>" + rows.map((row) => "<tr>" +
    row.map((cell) => "<td>" + cell + "</td>").join("") + "</tr>").join("") + "</tbody></table></div>";

let current;
let working = false;
let selectedMaterial;

function notice(message) {
  byId("notice").textContent = message;
  byId("notice").hidden = !message;
}

function submitState() {
  byId("submit").disabled = working || !current?.plan ||
    current.briefing.clock.plan_submitted_today ||
    (current.approvals.length > 0 && !byId("consent").checked);
}

function draw(data) {
  const isNewDraft = data.draft_id !== current?.draft_id;
  const before = current;
  current = data;
  const briefing = data.briefing;
  const kpi = data.report.kpi;
  byId("connection").textContent = "Simulator connected";
  const lastTrace = data.ai_trace.at(-1);
  byId("model").textContent = !data.ai_enabled ? "Inbox rules active" :
    lastTrace?.status?.startsWith("fallback") ? "AI unavailable · rules active" : "AI configured";
  byId("scenario").textContent = data.report.scenario + " · Day " + briefing.day + " of " + data.last_day;
  byId("heading").textContent = data.plan ? "Day " + briefing.day + " planning workspace" : "Scenario complete";
  byId("submit").textContent = briefing.clock.plan_submitted_today ? "Submitted for today" : "Approve and submit";
  if (isNewDraft) byId("consent").checked = false;
  byId("approval").hidden = !data.approvals?.length;
  if (!byId("approval").hidden) byId("approval-items").innerHTML = data.approvals.map((line) =>
    "<li>" + escaped(line) + "</li>").join("");
  submitState();
  if (!isNewDraft && before && before.report.total_cost === data.report.total_cost) return;
  const metrics = [["Cost to date", money(data.report.total_cost)], ["Orders completed", number(kpi.orders_done)],
    ["On-time share", number(kpi.on_time_pct) + "%"], ["Replan time", number(data.elapsed_ms) + " ms"]];
  byId("metrics").innerHTML = metrics.map(([label, value]) =>
    '<div class="metric"><span>' + escaped(label) + "</span><strong>" + escaped(value) + "</strong></div>").join("");
  drawProduction(data);
  drawMaterials(data);
  drawChanges(data);
  drawResults(data);
}

function drawProduction(data) {
  if (!data.plan) {
    byId("production").innerHTML = '<p class="empty">See Results for the final score.</p>';
    return;
  }
  const stations = data.stations.map((s) => {
    const state = badge(s.status, s.status === "DOWN" ? "bad" : s.status === "DEGRADED" ? "warn" : "");
    const future = s.future.map((d) => "Day " + d.day + ": " + number(d.capacity) + " min").join(" · ");
    const runs = s.runs.map((r) => r.order + " · " + number(r.requested) + " planned, " + number(r.done) + " good");
    const next = (s.tomorrow_runs || []).map((r) => r.order + " · " + number(r.qty) + " planned");
    const returnDate = s.return_day ? "Estimated return Day " + s.return_day :
      s.status === "UP" ? "" : "Return estimate pending";
    return '<article class="station"><header><h3><strong>' + escaped(s.station) + "</strong> " + escaped(s.name) +
      "</h3>" + state + "</header><p>" + number(Math.max(0, s.capacity - s.used)) + " min left of " +
      number(s.capacity) + " · " + number(s.overtime) + ' min overtime</p><meter min="0" max="' +
      Math.max(s.capacity, 1) + '" value="' + s.used + '" aria-label="Planned capacity use"></meter><p class="muted">' +
      escaped([returnDate, future].filter(Boolean).join(" · ")) + "</p><details><summary>Today's runs (" +
      runs.length + ")</summary>" + (runs.length ? list(runs) : '<p class="empty">No runs planned.</p>') +
      "</details><details><summary>Tomorrow's draft (" + next.length + ")</summary>" +
      (next.length ? list(next) : '<p class="empty">No runs projected.</p>') + "</details></article>";
  });
  const rows = data.orders.map((o) => [
    escaped(o.id), escaped(o.product), "Day " + o.due,
    money(o.penalty_per_day) + "/day " + (o.rush ? badge("Rush", "warn") : ""),
    Object.entries(o.wip).map(([station, units]) => escaped(station) + " " + number(units)).join(" · "),
    number(o.projected) + " / " + number(o.qty),
    o.risk ? badge("At risk", "warn") + " " + escaped(o.blockers.join(", ") || "Remaining work near due date") : "",
  ]);
  byId("production").innerHTML = "<h2>Station capacity &amp; runs</h2>" +
    '<div class="station-grid">' + stations.join("") + '</div><article class="panel"><h2>Order queue</h2>' +
    (rows.length ? table(["Order", "Product", "Due", "Priority", "Work completed", "Projected finished", "Risk"], rows)
      : '<p class="empty">No open orders.</p>') + "</article>";
}

function drawMaterials(data) {
  if (!data.plan) {
    byId("materials").innerHTML = '<p class="empty">The scenario has finished.</p>';
    return;
  }
  const sorted = [...data.materials].sort((a, b) => (a.shortage ?? 999) - (b.shortage ?? 999));
  if (!selectedMaterial) selectedMaterial = sorted[0].material;
  const rows = sorted.map((m) => [
    escaped(m.material), escaped(m.name), number(m.stock),
    m.on_order.length ? m.on_order.map((p) => number(p.qty) + " · Day " + p.expected +
      (p.expected !== p.promised_arrival ? " (was " + p.promised_arrival + ")" : "")).join("<br>") : "—",
    m.shortage ? badge("Day " + m.shortage, "warn") : "—",
    m.buy ? number(m.buy.qty) + " · " + escaped(m.buy.supplier) + " · Day " + m.buy.arrival +
      (m.buy.expedite ? " " + badge("Expedite", "warn") : "") : "—",
  ]);
  byId("materials").innerHTML = '<article class="panel"><h2>Material requirements</h2>' +
    table(["Material", "Name", "Available today", "On order · expected", "Projected shortage", "Recommended buy"], rows) +
    '</article><article class="panel"><div class="toolrow"><h2>Material detail</h2><label for="material-choice">Select material</label>' +
    '<select id="material-choice">' + sorted.map((m) => '<option value="' + escaped(m.material) + '">' +
      escaped(m.material + " · " + m.name) + "</option>").join("") + '</select></div><div id="material-detail"></div></article>';
  byId("material-choice").value = selectedMaterial;
  byId("material-choice").addEventListener("change", (event) => {
    selectedMaterial = event.target.value;
    drawMaterialDetail(data.materials.find((m) => m.material === selectedMaterial));
  });
  drawMaterialDetail(data.materials.find((m) => m.material === selectedMaterial));
}

function drawMaterialDetail(material) {
  if (!material) return;
  const sources = material.needs.map((line) => line.order + " · " + number(line.qty));
  const rows = material.timeline.map((d) => [
    "Day " + d.day, number(d.required), number(d.incoming),
    d.balance < 0 ? badge(number(d.balance), "bad") : number(d.balance),
  ]);
  byId("material-detail").innerHTML =
    (material.buy ? "<p>Suggested arrival Day " + material.buy.arrival + " · expedite premium " +
      money(material.buy.premium) + "</p>" : "") + "<details><summary>Demand by order and forecast</summary>" +
    (sources.length ? list(sources) : '<p class="empty">No demand in this horizon.</p>') + "</details>" +
    table(["Day", "Required", "Future receipts", "Balance before new buys"], rows);
}

function explain(fact) {
  switch (fact.kind) {
    case "breakdown": return fact.station + " at " + number(fact.fraction * 100) + "% capacity, Days " + fact.start + "–" + fact.end + ".";
    case "supplier_delay": return fact.supplier + " deliveries for Days " + fact.start + "–" + fact.end + " delayed " + fact.delay + " days.";
    case "bom_change": return fact.product + " uses " + fact.qty + " × " + fact.material + " at " +
      fact.station + " from Day " + fact.effective + (fact.old === fact.material ? "." : " in place of " + fact.old + ".");
    case "quality_hold": return number(fact.qty) + " " + fact.material + " units held on Day " + fact.start + ".";
    case "yield_drop": return fact.station + " scrap estimated at " + number(fact.scrap * 100) + "%, Days " + fact.start + "–" + fact.end + ".";
    case "order": return "Order " + fact.order + " was updated. The queue uses the simulator's current order details.";
    default: return "";
  }
}

function drawChanges(data) {
  const differences = [...(data.order_changes || []), ...(data.differences || [])];
  const messages = [...data.messages].reverse().map((row) => {
    const m = row.message;
    const pending = row.review && !row.reviewed;
    const reviewButtons = !pending || !data.plan ? "" :
      (row.proposed ? '<button class="secondary" data-accept="' + escaped(m.id) + '">Apply model proposal</button>' : "") +
      '<button class="secondary" data-review="' + escaped(m.id) + '">' + (row.proposed ? "Keep current plan facts" : "Mark reviewed") + "</button>";
    return '<article class="message"><strong>' + escaped(m.id + " · Day " + m.day + " · " + m.from_) +
      "</strong> " + badge(row.reviewed ? "Reviewed" : pending ? "Review" : row.source, pending ? "warn" : "") +
      '<p class="muted">' + escaped(m.text) + "</p><p>" + escaped(row.fact ? explain(row.fact) : "No confirmed planning fact.") +
      "</p>" + (row.proposed && !row.reviewed ? "<p>Model proposal: " + escaped(explain(row.proposed)) + "</p>" : "") +
      reviewButtons + "</article>";
  });
  const verification = [
    ...(data.adjustments || []),
    ...(data.arrivals_today || []).map((p) => p.po + " arrived with " + p.qty + " " + p.material + "."),
    ...(data.holds_today || []).map((p) => p.qty + " " + p.material + " units held."),
    ...(data.overtime_note ? [data.overtime_note] : []),
  ];
  byId("changes").innerHTML = '<article class="panel"><h2>Before → after</h2>' +
    (differences.length ? list(differences) :
      '<p class="empty">' + (data.before?.day === data.plan?.day && data.plan
        ? "The last update did not change runs, buys, or overtime." : "No earlier draft for this day.") + "</p>") +
    '</article><article class="panel"><h2>Simulator checks</h2>' +
    (verification.length ? list(verification) : '<p class="empty">No run adjustments or stock movements to report.</p>') +
    '</article><article class="panel"><h2>Inbox</h2>' +
    (messages.length ? messages.join("") : '<p class="empty">No inbox messages received.</p>') + "</article>";
  document.querySelectorAll("[data-accept], [data-review]").forEach((button) => {
    button.addEventListener("click", () => action("/api/review",
      { id: button.dataset.accept || button.dataset.review, accept_model: Boolean(button.dataset.accept), draft_id: data.draft_id }));
  });
}

function drawResults(data) {
  const costNames = { late_penalty: "Late penalties", overtime: "Overtime", expedite: "Expedite premium",
    holding: "Inventory holding", waste: "Cancelled-order waste", obsolete: "Obsolete stock" };
  const trace = data.ai_trace.map((row) => [escaped(row.version), escaped(row.model), escaped(row.status),
    number(row.input_tokens), number(row.output_tokens), number(row.ms)]);
  const kpi = data.report.kpi;
  byId("results").innerHTML = '<article class="panel"><h2>Scenario score</h2>' +
    "<p>" + number(kpi.orders_done) + " completed · " + number(kpi.open_orders) + " open · " +
    number(kpi.shortage_events) + " execution shortages · " + number(kpi.shortage_units) + " shortage units</p>" +
    table(["Cost", "Amount"], Object.entries(data.report.cost).map(([key, value]) => [escaped(costNames[key] || key), money(value)])) +
    '</article><article class="panel"><h2>Model trace</h2><p>Replan target: ' + number(data.target_ms) + " ms.</p>" +
    (trace.length ? table(["Prompt", "Model", "Call status", "Input tokens", "Output tokens", "Time (ms)"], trace)
      : '<p class="empty">No model calls in this session.</p>') + "</article>";
}

async function refresh() {
  try {
    const response = await fetch("/api/snapshot");
    if (response.status === 401) {
      window.location.assign("/");
      return;
    }
    const data = await response.json();
    if (!response.ok) {
      byId("connection").textContent = data.error;
      byId("submit").disabled = true;
      return;
    }
    draw(data);
  } catch {
    byId("connection").textContent = "Dashboard disconnected";
    byId("submit").disabled = true;
  }
}

async function action(path, body) {
  if (working) return;
  working = true;
  submitState();
  notice("");
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Planner-Token": document.querySelector('meta[name="planner-token"]').content },
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "The request failed.");
    notice(path === "/api/submit" ? (data.accepted ? "Plan accepted for the end of the day." : "Plan applied. The simulator advanced to the next day.") : "Draft updated.");
  } catch (error) {
    notice(error.message);
  } finally {
    working = false;
    await refresh();
  }
}

document.querySelectorAll(".tab").forEach((tab) => tab.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach((button) => {
    const selected = button === tab;
    button.classList.toggle("current", selected);
    button.setAttribute("aria-selected", selected);
    byId(button.dataset.view).hidden = !selected;
  });
}));
byId("consent").addEventListener("change", submitState);
byId("submit").addEventListener("click", () => action("/api/submit",
  { draft_id: current.draft_id, consent: byId("consent").checked }));
byId("reset")?.addEventListener("click", () => {
  if (confirm("Reset the simulator and discard the current practice run?")) {
    action("/api/practice", { action: "reset", scenario: byId("practice").value });
  }
});
byId("delay")?.addEventListener("click", () => action("/api/practice", { action: "delay" }));
byId("breakdown")?.addEventListener("click", () => action("/api/practice", { action: "breakdown" }));
refresh();
setInterval(() => { if (!working) refresh(); }, 2000);
