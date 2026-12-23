"use strict";

const $ = (s) => document.querySelector(s);
const svg = (d) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
const ICON = {
  chart: "M3 12h4l2.500-6 5 12 2.500-6h4",
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14ZM16 16l5 5",
  clock: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 7v5l3.500 2",
  diff: "M12 4v8M8 8h8M8 19h8M4 3h16v18H4Z",
  mute: "M18 16v-5a6 6 0 0 0-9-5.200M6 11v5l-2 2h14M10 21h4M3 3l18 18",
  cal: "M4 6h16v14H4ZM4 11h16M8 3v5M16 3v5",
  stack: "M12 3 3 8l9 5 9-5-9-5ZM3 12.500l9 5 9-5M3 17l9 5 9-5",
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.400 1.400M17.600 17.600 19 19M5 19l1.400-1.400M17.600 6.400 19 5",
  moon: "M20 14.500A8.500 8.500 0 0 1 9.500 4 8.500 8.500 0 1 0 20 14.500Z",
  auto: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 3v18M12 8h4.500M12 12h6M12 16h4.500",
};

function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}
const fmtNum = (n) => (n == null ? "–" : Number(n).toLocaleString());
const plural = (n, word) => `${fmtNum(n)} ${word}${n === 1 ? "" : "s"}`;
const signed = (n) => (n > 0 ? "+" : "") + fmtNum(n);
function fmtTime(iso) {
  const d = new Date(iso);
  if (!iso || isNaN(d)) return esc(iso || "–");
  return d.toLocaleString([], { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
const scoreTone = (s) => (s < 50 ? "danger" : s < 80 ? "warn" : "ok");

const store = {
  get(k) { try { return localStorage.getItem("rd." + k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem("rd." + k, v); } catch { /* private mode */ } },
};

function toast(msg, kind = "") {
  const el = document.createElement("div");
  el.className = "toast " + kind;
  el.textContent = msg;
  $("#toasts").append(el);
  setTimeout(() => el.remove(), kind === "bad" ? 9000 : 4000);
}
// Runs an action and shows its failure, so no click ever fails silently.
async function attempt(fn) {
  try {
    return await fn();
  } catch (err) {
    toast(err.message || String(err), "bad");
  }
}

async function request(url, options) {
  const r = await fetch(url, options);
  if (r.ok) return r;
  const text = await r.text();
  let detail = text || r.statusText;
  try {
    const d = JSON.parse(text).detail;
    detail = Array.isArray(d) ? d.map((e) => e.msg).join("; ") : d || detail;
  } catch { /* not JSON */ }
  throw new Error(detail);
}
const jget = async (url) => (await request(url)).json();
const jpost = async (url, body) =>
  (await request(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).json();
const jdelete = (url) => request(url, { method: "DELETE" });

async function copyText(text, btn) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    return toast("The browser blocked clipboard access", "bad");
  }
  const prev = btn.textContent;
  if (prev === "✓") return;
  btn.textContent = "✓";
  setTimeout(() => (btn.textContent = prev), 900);
}

async function exportPdf(id) {
  const blob = await (await request(`/api/export/${id}.pdf`)).blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `redis-doctor-${id}.pdf`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}

function dataTable(cols, rows, empty) {
  if (!rows.length) return `<div class="empty">${empty}</div>`;
  const cls = (i) => (cols[i].startsWith("#") ? ' class="n"' : cols[i] ? "" : ' class="act"');
  const head = cols.map((c, i) => `<th${cls(i)}>${esc(c.replace(/^#/, ""))}</th>`).join("");
  const body = rows.map((r) => `<tr class="${r.cls || ""}">${r.cells.map((c, i) => `<td${cls(i)}>${c}</td>`).join("")}</tr>`).join("");
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

// --- Theme and navigation --------------------------------------------------

const THEMES = { auto: ["auto", "follows the system"], light: ["sun", "light"], dark: ["moon", "dark"] };
function setTheme(t) {
  if (!THEMES[t]) t = "dark";
  store.set("look", t);
  document.documentElement.style.colorScheme = t === "auto" ? "light dark" : t;
  const b = $("#theme");
  b.innerHTML = svg(ICON[THEMES[t][0]]);
  b.title = `Theme: ${THEMES[t][1]} (click to change)`;
  b.setAttribute("aria-label", b.title);
  b.dataset.theme = t;
}
$("#theme").onclick = () => {
  const k = Object.keys(THEMES);
  setTheme(k[(k.indexOf($("#theme").dataset.theme) + 1) % k.length]);
};

const LOADERS = {
  history: () => loadHistory(),
  diff: () => loadDiffChoices(),
  suppressions: () => loadSuppressions(),
  schedules: () => loadSchedules(),
  fleet: () => loadFleet(),
};
function showView(name) {
  if (!document.querySelector(`#nav [data-view="${CSS.escape(name)}"]`)) name = "dashboard";
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === name));
  document.querySelectorAll("#nav button").forEach((b) => {
    b.classList.toggle("on", b.dataset.view === name);
    b.toggleAttribute("aria-current", b.dataset.view === name);
  });
  if (location.hash.slice(1) !== name) history.pushState(null, "", "#" + name);
  scrollTo(0, 0);
  if (LOADERS[name]) attempt(LOADERS[name]);
}
document.querySelectorAll("#nav button").forEach((b) => {
  b.insertAdjacentHTML("afterbegin", svg(ICON[b.dataset.icon]));
  b.onclick = () => showView(b.dataset.view);
});
addEventListener("popstate", () => showView(location.hash.slice(1) || "dashboard"));

let pointer = null;
addEventListener("pointermove", (e) => {
  if (!pointer)
    requestAnimationFrame(() => {
      document.documentElement.style.setProperty("--mx", pointer[0] + "px");
      document.documentElement.style.setProperty("--my", pointer[1] + "px");
      pointer = null;
    });
  pointer = [e.clientX, e.clientY];
}, { passive: true });

// --- Health ----------------------------------------------------------------

const STATES = {
  active: ["--s1", "Had a command within the last 60 seconds."],
  idle: ["--muted", "No command for 60 seconds or more. Many long-idle clients with timeout=0 can leak connections."],
  blocked: ["--s2", "Waiting inside a blocking command (BLPOP, BRPOP, XREAD, WAIT)."],
  closing: ["--s4", "Will be closed after its reply is written."],
  slow_consumer: ["--s8", "Large output buffer: the client is not reading replies fast enough."],
  pubsub: ["--s7", "Pub/Sub subscriber."],
  monitor: ["--s5", "Running MONITOR, which streams every command and is heavy."],
  replica_link: ["--s3", "Replication link, not an application client."],
};
const SEVERITIES = ["critical", "warning", "info"];
const SEV_BADGE = { critical: "b-danger", warning: "b-warn", info: "b-info" };
let current = null; // { report, id }
let sevFilter = "all";

function tile(label, value, detail, tone = "") {
  return `<div class="ov"><div class="k">${esc(label)}</div><div class="v"><em class="${tone}">${esc(value)}</em></div><div class="d">${esc(detail)}</div></div>`;
}
const compact = (n) =>
  n == null ? "–" : n < 10000 ? fmtNum(n) : Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(n);

function renderOverview(report) {
  const ov = report.stats?.overview || {};
  const { keys, clients: c, memory: m, server: s, streams, scripting } = ov;
  const t = [tile("Health score", report.health_score, "out of 100", "t-" + scoreTone(report.health_score))];
  if (m)
    t.push(
      m.pct != null
        ? tile("Memory", m.pct + "%", `${humanBytes(m.used_bytes)} of ${humanBytes(m.max_bytes)}, ${m.policy}`, m.pct >= 90 ? "t-danger" : m.pct >= 80 ? "t-warn" : "")
        : tile("Memory", humanBytes(m.used_bytes), "no maxmemory limit set")
    );
  if (keys) t.push(tile("Keys", compact(keys.total), keys.complete ? "all keys in this database" : `${fmtNum(keys.sampled)} sampled in this database`));
  if (c) t.push(tile("Clients", compact(c.total), `${fmtNum(c.blocked)} blocked` + (c.maxclients ? `, limit ${fmtNum(c.maxclients)}` : "")));
  if (s) {
    t.push(tile("Commands per second", compact(s.ops_per_sec), "when the report ran"));
    if (s.hit_rate != null) t.push(tile("Hit rate", s.hit_rate + "%", "lookups that found their key"));
  }
  if (streams?.count || streams?.complete === false)
    t.push(tile("Streams", compact(streams.count), streams.complete === false ? "found so far, not all keys were searched" : `${plural(streams.total_pending, "message")} pending`));
  if (scripting && (scripting.cached_scripts || scripting.functions))
    t.push(tile("Cached scripts", compact(scripting.cached_scripts), `${plural(scripting.functions, "function")} registered`));

  let cards = "";
  const states = Object.entries(c?.states || {}).sort((a, b) => b[1] - a[1]);
  if (states.length) {
    const label = (n) => esc(n.replace(/_/g, " "));
    const color = (n) => `background:var(${STATES[n]?.[0] || "--muted"})`;
    cards +=
      `<div class="card"><div class="card-title">Client states</div><div class="statebar">` +
      states.map(([n, v]) => `<i style="flex:${Number(v)};${color(n)}" title="${label(n)}: ${v}"></i>`).join("") +
      `</div><div class="legend">` +
      states.map(([n, v]) => `<span title="${esc(STATES[n]?.[1] || n)}"><i style="${color(n)}"></i>${label(n)} <b>${fmtNum(v)}</b></span>`).join("") +
      `</div></div>`;
  }
  if (ov.databases?.length > 1)
    cards +=
      `<div class="table">` +
      dataTable(["Database", "#Keys", "#With TTL", "#No TTL"], ov.databases.map((d) => ({ cells: [esc(d.db), fmtNum(d.keys), fmtNum(d.expires), d.no_ttl_pct + "%"] })), "") +
      `</div>`;
  $("#overview").innerHTML = `<div class="overview">${t.join("")}</div>` + (cards ? `<div class="pair">${cards}</div>` : "");
}

function renderHero() {
  const hero = $("#hero");
  if (!current) {
    document.documentElement.dataset.tone = "ok";
    $("#arc").style.strokeDasharray = "0 100";
    hero.innerHTML =
      `<div class="big disp long">Check your Redis</div>` +
      `<p class="small">Enter a target above and press Analyze. Nothing is written to the server.</p>`;
    return;
  }
  const { report: r, id } = current;
  const { critical, warning } = r.summary;
  document.documentElement.dataset.tone = critical ? "danger" : warning ? "warn" : "ok";
  $("#arc").style.strokeDasharray = `${r.health_score} 100`;
  const title = critical ? `${critical} critical` : warning ? `${warning} warning${warning > 1 ? "s" : ""}` : "Healthy";
  const srv = r.server || {};
  hero.innerHTML =
    `<div class="big disp">${title}</div>` +
    `<p class="small"><span class="mono">${esc(r.target)}</span><br>${esc(srv.server_name || "Redis")} ${esc(srv.server_version || srv.redis_version)}, ${esc(srv.role)}, checked ${fmtTime(r.generated_at)}</p>` +
    (id != null
      ? `<div class="hero-act"><a class="btn" href="/api/export/${Number(id)}.md" target="_blank" rel="noopener">Markdown</a><button class="btn" id="pdf">PDF</button></div>`
      : "");
  if (id != null) $("#pdf").onclick = () => attempt(() => exportPdf(id));
}

function renderCategories(report) {
  const areas = Object.entries(report.category_scores || {})
    .filter(([, score]) => score < 100)
    .map(([name, score]) => {
      const count = (severity) => report.findings.filter((f) => f.category === name && f.severity === severity).length;
      return { name, lost: 100 - score, critical: count("critical"), warnings: count("warning") };
    })
    .sort((a, b) => b.lost - a.lost);
  $("#cat-wrap").hidden = !areas.length;
  if (!areas.length) return;
  // The scale starts at 30 points, so that a single warning never fills the bar.
  const scale = Math.max(30, areas[0].lost);
  const total = areas.reduce((sum, a) => sum + a.lost, 0);
  $("#cats").innerHTML = areas
    .map((a) => {
      const why = [a.critical && `${a.critical} critical`, a.warnings && plural(a.warnings, "warning")].filter(Boolean).join(", ");
      return `<div class="bar"><span>${esc(a.name)}</span><div class="track"><i style="width:${(a.lost / scale) * 100}%;--c:var(--${a.critical ? "danger" : "warn"})"></i></div><b>−${a.lost}</b><span class="why">${why}</span></div>`;
    })
    .join("") + `<p class="note">${plural(total, "point")} lost in total, so the score is ${report.health_score} out of 100.</p>`;
}

const plain = (v) => (v !== null && typeof v === "object" ? JSON.stringify(v) : String(v));

function findingCard(f) {
  const el = document.createElement("details");
  el.className = "finding";
  const evidence = Object.entries(f.evidence || {});
  const block = (title, html) => (html ? `<div><h4>${title}</h4>${html}</div>` : "");
  el.innerHTML =
    `<summary><span class="badge ${SEV_BADGE[f.severity]}">${esc(f.severity)}</span>` +
    `<span><span class="ttl">${esc(f.title)}</span><br><span class="fid">${esc(f.id)}</span></span>` +
    `<button class="btn sm ghost" title="Hide this finding and leave it out of the score for 24 hours">Mute 24h</button></summary>` +
    `<div class="fbody">` +
    (f.explanation ? `<div class="wide">${esc(f.explanation)}</div>` : "") +
    block("How to fix it", (f.suggested_fixes || []).length && `<ul>${f.suggested_fixes.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`) +
    block("Check it yourself", (f.suggested_checks || []).map((x) => `<div class="cmd"><code>${esc(x)}</code><button type="button">copy</button></div>`).join("")) +
    block("Evidence", evidence.length && `<div class="kvs">${evidence.map(([k, v]) => `<span>${esc(k.replace(/_/g, " "))}</span><b>${esc(plain(v))}</b>`).join("")}</div>`) +
    block("Affected", (f.affected || []).length && `<div class="chips">${f.affected.map((x) => `<span class="chip mono">${esc(x)}</span>`).join("")}</div>`) +
    `</div>`;
  el.querySelectorAll(".cmd").forEach((c) => {
    c.querySelector("button").onclick = (e) => copyText(c.querySelector("code").textContent, e.target);
  });
  el.querySelector("summary button").onclick = (e) => {
    e.preventDefault();
    const { report } = current;
    attempt(async () => {
      await jpost("/api/suppressions", {
        finding_id: f.id,
        for_seconds: 86400,
        affected: f.affected?.[0] ?? null,
        target: report.target,
        reason: "muted from the dashboard",
      });
      report.findings = report.findings.filter((x) => x !== f);
      report.summary[f.severity]--;
      if (current?.report === report) renderFindings();
      toast("Muted for 24 hours. The score updates on the next run.");
    });
  };
  return el;
}

function renderFindings() {
  const { report } = current;
  const count = (s) => report.findings.filter((f) => f.severity === s).length;
  $("#sev").innerHTML = ["all", ...SEVERITIES]
    .map((s) => `<button data-sev="${s}" class="${s === sevFilter ? "on" : ""}">${s} ${s === "all" ? report.findings.length : count(s)}</button>`)
    .join("");
  const shown = report.findings
    .filter((f) => sevFilter === "all" || f.severity === sevFilter)
    .sort((a, b) => SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity));
  const box = $("#findings");
  box.replaceChildren(...shown.map(findingCard));
  if (!shown.length) box.innerHTML = `<div class="card empty">${report.findings.length ? "None at this severity." : "Nothing to report."}</div>`;
  const notes = [];
  if (report.suppressed?.length) notes.push(`${report.suppressed.length} muted and not scored: ${report.suppressed.map((f) => f.id).join(", ")}.`);
  for (const p of report.partial || []) notes.push(`Partly checked, ${p.module}: ${p.reason}`);
  for (const s of report.skipped || []) notes.push(`Skipped ${s.module}: ${s.reason}`);
  $("#skipped").innerHTML = notes.map((n) => `<p class="note">${esc(n)}</p>`).join("");
}
$("#sev").onclick = (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  sevFilter = b.dataset.sev;
  renderFindings();
};

function renderDashboard(report, id) {
  current = { report, id };
  sevFilter = "all";
  $("#dash-content").hidden = false;
  renderHero();
  renderOverview(report);
  renderCategories(report);
  renderFindings();
}
async function openReport(id) {
  renderDashboard(await jget("/api/reports/" + id), id);
  showView("dashboard");
}

function currentTarget() {
  const t = $("#target").value.trim();
  if (!t) {
    $("#target").focus();
    throw new Error("Enter a Redis target first");
  }
  return t;
}
$("#target").onchange = () => {
  const t = $("#target").value.trim();
  if (!t.includes("@")) store.set("target", t); // never keep credentials in the browser
};
$("#run-form").onsubmit = (e) => {
  e.preventDefault();
  const btn = $("#run-btn");
  attempt(async () => {
    const target = currentTarget();
    btn.disabled = true;
    btn.textContent = "Analyzing…";
    document.body.classList.add("busy");
    try {
      const report = await jpost("/api/analyze", { target, options: {} });
      renderDashboard(report, report.id);
      showView("dashboard");
    } finally {
      btn.disabled = false;
      btn.textContent = "Analyze";
      document.body.classList.remove("busy");
    }
  });
};

// --- History ---------------------------------------------------------------

const METRICS = {
  health_score: ["Health score", (v) => String(Math.round(v))],
  memory_bytes: ["Memory", (v) => humanBytes(Math.round(v))],
  keys: ["Keys", compact],
  idle_clients: ["Idle clients", compact],
  stream_length: ["Stream entries", compact],
};
let trendData = [];
let trendMetric = "health_score";

async function loadTrends() {
  trendData = await jget("/api/trends");
  const targets = [...new Set(trendData.map((p) => p.target))];
  $("#trends").hidden = trendData.length < 2;
  if (trendData.length < 2) return;
  const sel = $("#trend-target");
  const prev = targets.includes(sel.value) ? sel.value : trendData.at(-1).target;
  sel.innerHTML = targets.map((t) => `<option>${esc(t)}</option>`).join("");
  sel.value = prev;
  drawTrend();
}

function drawTrend() {
  $("#trend-metric").innerHTML = Object.entries(METRICS)
    .map(([k, [label]]) => `<button data-metric="${k}" class="${k === trendMetric ? "on" : ""}">${label}</button>`)
    .join("");
  const box = $("#trend-chart");
  const [label, fmt] = METRICS[trendMetric];
  const pts = trendData.filter((p) => p.target === $("#trend-target").value && p[trendMetric] != null);
  if (pts.length < 2) {
    box.innerHTML = `<div class="empty">Two or more reports of this target are needed to draw a line.</div>`;
    return;
  }
  const W = box.clientWidth || 800, H = 240, L = 62, R = 16, T = 18, B = 28;
  const vals = pts.map((p) => p[trendMetric]);
  const max = trendMetric === "health_score" ? 100 : Math.max(...vals) * 1.1 || 1;
  const times = pts.map((p) => Date.parse(p.generated_at));
  const span = times.at(-1) - times[0] || 1;
  const x = (i) => L + ((times[i] - times[0]) / span) * (W - L - R);
  const y = (v) => H - B - (v / max) * (H - T - B);
  const line = pts.map((_, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(vals[i]).toFixed(1)}`).join("");
  const grid = [0, 0.5, 1]
    .map((f) => `<line x1="${L}" x2="${W - R}" y1="${y(max * f)}" y2="${y(max * f)}" stroke="var(--line)"/><text x="${L - 10}" y="${y(max * f) + 4}" text-anchor="end">${fmt(max * f)}</text>`)
    .join("");
  box.innerHTML =
    `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${label} over ${pts.length} reports">${grid}` +
    `<path d="${line}L${x(pts.length - 1)},${y(0)}L${x(0)},${y(0)}Z" fill="var(--accent)" opacity=".1"/>` +
    `<path d="${line}" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round"/>` +
    `<g class="cross" hidden><line y1="${T}" y2="${H - B}" stroke="var(--muted)"/><circle r="5" fill="var(--accent)" stroke="var(--solid)" stroke-width="2"/></g>` +
    `<text x="${L}" y="${H - 6}">${fmtTime(pts[0].generated_at)}</text><text x="${W - R}" y="${H - 6}" text-anchor="end">${fmtTime(pts.at(-1).generated_at)}</text></svg><div class="tip" hidden></div>`;
  const cross = box.querySelector(".cross");
  const tip = box.querySelector(".tip");
  box.onpointermove = (e) => {
    const px = e.clientX - box.getBoundingClientRect().left;
    let i = 0;
    pts.forEach((_, j) => { if (Math.abs(x(j) - px) < Math.abs(x(i) - px)) i = j; });
    cross.removeAttribute("hidden");
    cross.firstChild.setAttribute("x1", x(i));
    cross.firstChild.setAttribute("x2", x(i));
    cross.lastChild.setAttribute("cx", x(i));
    cross.lastChild.setAttribute("cy", y(vals[i]));
    tip.hidden = false;
    tip.innerHTML = `<b>${fmt(vals[i])}</b>${fmtTime(pts[i].generated_at)}`;
    tip.style.left = Math.min(Math.max(x(i), 90), W - 90) + "px";
    tip.style.top = Math.max(y(vals[i]), 62) + "px";
  };
  box.onpointerleave = () => {
    cross.setAttribute("hidden", "");
    tip.hidden = true;
  };
}
$("#trend-target").onchange = drawTrend;
$("#trend-metric").onclick = (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  trendMetric = b.dataset.metric;
  drawTrend();
};
addEventListener("resize", () => {
  if ($("#history").classList.contains("active") && !$("#trends").hidden) drawTrend();
});

async function loadHistory() {
  const [rows] = await Promise.all([jget("/api/reports"), loadTrends()]);
  $("#history-table").innerHTML = dataTable(
    ["When", "Target", "#Score", "#Critical", "#Warnings", ""],
    rows.map((r) => ({
      cells: [
        fmtTime(r.generated_at),
        `<span class="mono">${esc(r.target)}</span>`,
        `<b class="t-${scoreTone(r.health_score)}">${r.health_score}</b>`,
        r.critical,
        r.warning,
        `<button class="btn sm" data-open="${r.id}">Open</button> <a class="btn sm ghost" href="/api/export/${r.id}.md" target="_blank" rel="noopener">MD</a><button class="btn sm ghost" data-pdf="${r.id}">PDF</button>`,
      ],
    })),
    "No reports yet. Every analysis you run here is kept."
  );
}
$("#history-table").onclick = (e) => {
  const { open, pdf } = e.target.dataset;
  if (open) attempt(() => openReport(open));
  if (pdf) attempt(() => exportPdf(pdf));
};
$("#refresh-history").onclick = () => attempt(loadHistory);

// --- Diff ------------------------------------------------------------------

async function loadDiffChoices() {
  const rows = await jget("/api/reports");
  const options = rows.map((r) => `<option value="${r.id}">#${r.id}  ${fmtTime(r.generated_at)}  ${esc(r.target)}  score ${r.health_score}</option>`).join("");
  const before = $("#diff-before"), after = $("#diff-after");
  const kept = [before.value, after.value];
  before.innerHTML = after.innerHTML = options;
  const has = (v) => rows.some((r) => String(r.id) === v);
  after.value = has(kept[1]) ? kept[1] : String(rows[0]?.id ?? "");
  const older = rows.slice(1).find((r) => r.target === rows[0].target) || rows[1] || rows[0];
  before.value = has(kept[0]) ? kept[0] : String(older?.id ?? "");
  if (rows.length < 2) $("#diff-output").innerHTML = `<div class="card empty">Two reports are needed. Run another analysis first.</div>`;
}

function renderDiff(d) {
  const m = d.metric_deltas || {};
  const change = (label, x, fmt) => tile(label, fmt(x.after), x.delta ? `${x.delta > 0 ? "up" : "down"} ${fmt(Math.abs(x.delta))} from ${fmt(x.before)}` : "no change");
  const list = (title, items, badge) =>
    `<h2>${title} <span class="hint">${items.length}</span></h2>` +
    (items.length
      ? `<div class="table">${dataTable(["Severity", "Finding", "Affected"], items.map((f) => ({ cells: [`<span class="badge ${badge || SEV_BADGE[f.severity]}">${esc(f.severity)}</span>`, `${esc(f.title)}<br><span class="fid muted mono">${esc(f.id)}</span>`, `<span class="mono">${esc(f.affected)}</span>`] })), "")}</div>`
      : `<div class="card empty">None.</div>`);
  const counts = [
    ...Object.entries(d.category_deltas || {}).map(([k, v]) => [k, "category score", v]),
    ...Object.entries(m.stream_length_changes || {}).map(([k, v]) => [k, "stream entries", v]),
    ...Object.entries(m.prefix_count_changes || {}).map(([k, v]) => [k, "keys with prefix", v]),
  ];
  return (
    `<div class="overview">` +
    tile("Health score", d.score_after, d.score_delta ? `${signed(d.score_delta)} from ${d.score_before}` : "no change", d.score_delta < 0 ? "t-danger" : d.score_delta > 0 ? "t-ok" : "") +
    (m.used_memory_bytes ? change("Memory", m.used_memory_bytes, humanBytes) : "") +
    (m.total_keys ? change("Keys", m.total_keys, compact) : "") +
    (m.idle_clients ? change("Idle clients", m.idle_clients, compact) : "") +
    `</div>` +
    list("New", d.added) +
    list("Resolved", d.removed, "b-ok") +
    (counts.length
      ? `<h2>Other changes</h2><div class="table">${dataTable(["Name", "What", "#Change"], counts.map(([k, w, v]) => ({ cells: [`<span class="mono">${esc(k)}</span>`, w, signed(v)] })), "")}</div>`
      : "") +
    `<p class="note">In both reports: ${plural(d.unchanged.length, "finding")}.</p>`
  );
}
$("#diff-form").onsubmit = (e) => {
  e.preventDefault();
  const before = $("#diff-before").value, after = $("#diff-after").value;
  attempt(async () => {
    if (!before || !after) throw new Error("Pick two reports to compare");
    $("#diff-output").innerHTML = renderDiff(await jget(`/api/diff?before=${before}&after=${after}`));
  });
};

// --- Schedules, muted findings, fleet --------------------------------------

async function loadSchedules() {
  const rows = await jget("/api/schedule");
  $("#schedule-table").innerHTML = dataTable(
    ["Target", "Cron", "Next run", "Notify", ""],
    rows.map((s) => ({
      cells: [`<span class="mono">${esc(s.target)}</span>`, `<span class="mono">${esc(s.cron)}</span>`, fmtTime(s.next_run), s.notify ? "yes" : "no", `<button class="btn sm danger" data-id="${esc(s.id)}">Delete</button>`],
    })),
    "No schedules."
  );
}
$("#schedule-table").onclick = (e) => {
  const { id } = e.target.dataset;
  if (id) attempt(async () => { await jdelete("/api/schedule/" + id); await loadSchedules(); });
};
$("#schedule-form").onsubmit = (e) => {
  e.preventDefault();
  attempt(async () => {
    await jpost("/api/schedule", {
      target: $("#sched-target").value.trim(),
      cron: $("#sched-cron").value.trim(),
      notify: $("#sched-notify").checked,
    });
    $("#sched-target").value = "";
    await loadSchedules();
  });
};

async function loadSuppressions() {
  const rows = await jget("/api/suppressions");
  $("#suppress-table").innerHTML = dataTable(
    ["Finding", "Applies to", "Until", "Reason", ""],
    rows.map((s) => ({
      cls: s.active ? "" : "off",
      cells: [
        `<span class="mono">${esc(s.finding_id)}</span>`,
        `<span class="mono">${esc([s.affected, s.target].filter(Boolean).join(" on ")) || "everything"}</span>`,
        fmtTime(s.until) + (s.active ? "" : " (expired)"),
        esc(s.reason),
        `<button class="btn sm" data-id="${s.id}">${s.active ? "Unmute" : "Remove"}</button>`,
      ],
    })),
    "Nothing is muted."
  );
}
$("#suppress-table").onclick = (e) => {
  const { id } = e.target.dataset;
  if (id) attempt(async () => { await jdelete("/api/suppressions/" + id); await loadSuppressions(); });
};
$("#suppress-form").onsubmit = (e) => {
  e.preventDefault();
  attempt(async () => {
    await jpost("/api/suppressions", {
      finding_id: $("#sup-id").value.trim(),
      affected: $("#sup-affected").value.trim() || null,
      target: $("#sup-target").value.trim() || null,
      for_seconds: (parseInt($("#sup-hours").value, 10) || 24) * 3600,
      reason: $("#sup-reason").value.trim(),
    });
    $("#sup-id").value = "";
    await loadSuppressions();
  });
};

async function loadFleet() {
  const fleet = await jget("/api/fleet");
  const box = $("#fleet-cards");
  if (!fleet.length) {
    box.innerHTML = `<div class="card empty">No fleet configured. Start the server with <code>redis-doctor serve --fleet fleet.yml</code></div>`;
    return;
  }
  box.innerHTML = fleet
    .map(
      (f) =>
        `<button class="card fleet" data-id="${f.report_id ?? ""}" ${f.report_id == null ? "disabled" : ""}><span class="card-title">${esc(f.name)}</span>` +
        `<span class="score ${f.score == null ? "" : "t-" + scoreTone(f.score)}">${f.score ?? "–"}</span>` +
        `<span class="muted mono">${esc(f.target)}</span><span class="hint">${f.report_id == null ? "Not analyzed yet" : "Open the latest report"}</span></button>`
    )
    .join("");
}
$("#fleet-cards").onclick = (e) => {
  const id = e.target.closest(".fleet")?.dataset.id;
  if (id) attempt(() => openReport(id));
};

// --- Explore ---------------------------------------------------------------

// The scan being paged through. "Load more" must reuse it, a cursor means nothing
// for another target, db or pattern.
let scan = null;
let detailSeq = 0;
const exploreUnlocked = () => $("#exp-unlock").checked;
function exploreDb() {
  const v = $("#exp-db").value.trim();
  return v === "" ? null : parseInt(v, 10);
}

async function exploreScan(reset) {
  const list = $("#explore-keys");
  const status = $("#explore-status");
  const more = $("#explore-more");
  if (reset) {
    scan = { target: currentTarget(), match: $("#exp-match").value.trim() || null, db: exploreDb(), cursor: 0, seen: new Set() };
    detailSeq++;
    list.innerHTML = "";
    $("#explore-detail").innerHTML = `<p class="muted">Pick a key to see what is in it.</p>`;
  }
  const mine = scan;
  more.disabled = true;
  status.textContent = "Scanning…";
  try {
    const page = await jpost("/api/explore/scan", { target: mine.target, match: mine.match, cursor: mine.cursor, count: 500, db: mine.db });
    if (mine !== scan) return;
    mine.cursor = page.cursor;
    for (const k of page.keys) {
      if (mine.seen.has(k.key)) continue; // SCAN may repeat keys
      mine.seen.add(k.key);
      const row = document.createElement("button");
      row.type = "button";
      row.className = "key-row";
      const size = k.size != null ? `, ${plural(k.size, k.type === "string" ? "byte" : "item")}` : "";
      row.innerHTML = `<span class="badge">${esc(k.type)}</span><span class="kname">${esc(k.key)}</span><span class="kmeta">${humanBytes(k.memory)}${size}<br>${ttlText(k.ttl)}</span>`;
      row.onclick = () => {
        list.querySelector(".sel")?.classList.remove("sel");
        row.classList.add("sel");
        exploreDetail("/api/explore/key", { target: mine.target, key: k.key, db: mine.db }, renderKeyDetail);
      };
      list.append(row);
    }
    status.textContent = `${plural(mine.seen.size, "key")}${page.complete ? ", that is all of them" : " so far"}`;
    more.hidden = page.complete;
  } catch (err) {
    if (mine !== scan) return;
    status.textContent = "";
    throw err;
  } finally {
    if (mine === scan) more.disabled = false;
  }
}

async function exploreDetail(url, body, render) {
  const pane = $("#explore-detail");
  const seq = ++detailSeq;
  pane.innerHTML = `<p class="muted">Loading…</p>`;
  let html;
  try {
    html = render(await jpost(url, { ...body, full: exploreUnlocked() }));
  } catch (err) {
    html = `<p class="muted">${esc(err.message)}</p>`;
  }
  if (seq === detailSeq) pane.innerHTML = html;
}
$("#explore-form").onsubmit = (e) => {
  e.preventDefault();
  attempt(() => exploreScan(true));
};
$("#explore-more").onclick = () => attempt(() => exploreScan(false));
$("#exp-unlock").onchange = () => $("#explore-keys .sel")?.click();
$("#exp-functions").onclick = () =>
  attempt(async () => {
    const target = currentTarget();
    $("#explore-keys .sel")?.classList.remove("sel");
    await exploreDetail("/api/explore/functions", { target, db: exploreDb() }, renderFunctions);
  });

function renderFunctions(d) {
  const parts = [`<div class="kd-key">Scripts &amp; functions</div>`];

  // Section 1: the legacy EVAL/EVALSHA script cache. This is a SEPARATE subsystem
  // from Functions below; the two counts are unrelated.
  parts.push(`<h4>Legacy script cache (EVAL / EVALSHA)</h4>`);
  parts.push(
    `<p class="muted">Cached right now: <strong>${d.cached_scripts}</strong> · ` +
      `memory ${humanBytes(d.scripts_memory)}. These are scripts loaded with ` +
      `<code>SCRIPT LOAD</code> / <code>EVAL</code>; Redis cannot list their bodies. ` +
      `This count is unrelated to the Functions below.</p>`
  );
  const u = d.usage || {};
  if (u.eval_calls || u.evalsha_calls || u.fcall_calls || u.slowlog_script_calls) {
    let usage =
      `Usage since start: EVAL <strong>${u.eval_calls || 0}</strong> · ` +
      `EVALSHA <strong>${u.evalsha_calls || 0}</strong> · ` +
      `FCALL <strong>${u.fcall_calls || 0}</strong> calls`;
    if (u.slowlog_script_calls)
      usage += ` · ${u.distinct_in_slowlog} distinct script(s) seen in the slowlog`;
    parts.push(`<p class="muted">${usage}</p>`);
  }

  // Section 2: Functions (FUNCTION LOAD) — a different registry.
  parts.push(`<h4>Functions</h4>`);
  if (!d.supported) {
    parts.push(`<p class="muted">This server has no FUNCTION support (Redis &lt; 7.0).</p>`);
    return parts.join("");
  }
  if (!d.libraries.length) {
    parts.push(`<p class="muted">No Function libraries registered.</p>`);
    return parts.join("");
  }
  const fnCount = d.libraries.reduce((n, l) => n + l.functions.length, 0);
  const libWord = d.libraries.length === 1 ? "library" : "libraries";
  parts.push(
    `<p class="muted"><strong>${d.libraries.length}</strong> ${libWord}, ` +
      `<strong>${fnCount}</strong> function(s) registered ` +
      `(separate from the script cache above).` +
      (d.full ? "" : " Turn on full values and open this again to see the source.") +
      `</p>`
  );
  for (const lib of d.libraries) {
    const fns = lib.functions
      .map(
        (f) =>
          `<li><code>${esc(f.name)}</code>` +
          (f.flags.length ? ` <span class="muted">[${esc(f.flags.join(", "))}]</span>` : "") +
          `</li>`
      )
      .join("");
    let body =
      `<div class="kd-key">${esc(lib.name)}</div>` +
      `<p class="muted">engine ${esc(lib.engine)} · ${lib.functions.length} function(s)</p>` +
      `<ul>${fns}</ul>`;
    if (lib.code != null) body += `<pre class="strval">${esc(lib.code)}</pre>`;
    parts.push(`<div class="stream-entry">${body}</div>`);
  }
  return parts.join("");
}

function humanBytes(n) {
  if (n == null) return "?";
  if (n < 1024) return n + " B";
  const u = ["KB", "MB", "GB", "TB"];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < u.length - 1) {
    v /= 1024;
    i++;
  }
  return v.toFixed(1) + " " + u[i];
}
function ttlText(t) {
  if (t == null || t < 0) return "no TTL";
  if (t < 120) return `${t}s`;
  if (t < 7200) return `${Math.round(t / 60)}m`;
  return t < 172800 ? `${Math.round(t / 3600)}h` : `${Math.round(t / 86400)}d`;
}
function chip(label, value) {
  return `<span class="chip"><span class="chip-k">${esc(label)}</span> ${esc(value)}</span>`;
}

function renderKeyDetail(d) {
  jsonValues = []; // reset the copy registry for this key
  if (d.exists === false) return `<p class="muted">Key not found.</p>`;
  const chips = [
    `<span class="badge">${esc(d.type)}</span>`,
    d.encoding ? chip("enc", d.encoding) : "",
    chip("ttl", ttlText(d.ttl)),
    chip("memory", humanBytes(d.memory)),
    d.size != null ? chip("size", d.size) : "",
  ].join(" ");
  let note = `preview: ${d.preview_mode}`;
  if (d.truncated) {
    note += d.size != null ? ` · sample of ${d.size}` : " · sample";
    if (d.preview_mode === "bounded") note += ", turn on full values to see the rest";
  }
  return (
    `<div class="kd-head"><div class="kd-key">${esc(d.key)}</div>` +
    `<div class="chips">${chips}</div><p class="muted">${note}</p></div>` +
    `<div class="preview">${renderPreview(d)}</div>`
  );
}

// Collapsible JSON tree -----------------------------------------------------

function tryParseJson(s) {
  if (typeof s !== "string") return undefined;
  const t = s.trim();
  if (!(t.startsWith("{") || t.startsWith("["))) return undefined;
  try {
    // Keep integers that a double cannot hold exact, e.g. 64-bit ids.
    return JSON.parse(t, (_k, val, ctx) =>
      typeof val === "number" && !Number.isSafeInteger(val) && /^-?\d+$/.test(ctx?.source ?? "") ? BigInt(ctx.source) : val
    );
  } catch {
    return undefined;
  }
}

// Registry so copy buttons can recover a node's value without bloating the HTML.
let jsonValues = [];
function jsonRegister(v) {
  jsonValues.push(v);
  return jsonValues.length - 1;
}

function jsonNode(v, depth) {
  if (v === null) return `<span class="j-null">null</span>`;
  const t = typeof v;
  if (t === "number" || t === "bigint") return `<span class="j-num">${esc(v)}</span>`;
  if (t === "boolean") return `<span class="j-bool">${v}</span>`;
  if (t === "string") return `<span class="j-str">"${esc(v)}"</span>`;
  const open = depth < 1 ? " open" : "";
  const copy = `<button type="button" class="j-copy" data-jid="${jsonRegister(v)}" title="copy JSON">⧉</button>`;
  if (Array.isArray(v)) {
    if (!v.length) return `<span class="j-empty">[]</span>`;
    const items = v.map((it) => `<li>${jsonNode(it, depth + 1)}</li>`).join("");
    return `<details class="j-node"${open}><summary>${copy}<span class="j-sum">[ ] ${v.length}</span></summary><ul class="j-list">${items}</ul></details>`;
  }
  if (t === "object") {
    const keys = Object.keys(v);
    if (!keys.length) return `<span class="j-empty">{}</span>`;
    const items = keys
      .map((k) => `<li><span class="j-key">${esc(k)}</span>: ${jsonNode(v[k], depth + 1)}</li>`)
      .join("");
    return `<details class="j-node"${open}><summary>${copy}<span class="j-sum">{ } ${keys.length}</span></summary><ul class="j-list">${items}</ul></details>`;
  }
  return `<span>${esc(String(v))}</span>`;
}

function jsonBlock(parsed, raw, startDepth = 0) {
  const toolbar =
    `<div class="json-toolbar">` +
    `<input class="json-filter field" type="search" placeholder="filter keys/values…" />` +
    `<button type="button" class="btn sm json-expand">expand all</button>` +
    `<button type="button" class="btn sm json-collapse">collapse all</button>` +
    `</div>`;
  const tree = `<div class="jsonview">${jsonNode(parsed, startDepth)}</div>`;
  const rawd = `<details class="rawjson"><summary>raw</summary><pre class="strval">${esc(raw)}</pre></details>`;
  return `<div class="jsonblock">${toolbar}${tree}${rawd}</div>`;
}

// Render a value: a full JSON block (tree + toolbar) if it parses as JSON,
// collapsed by default to keep table cells compact; else escaped text.
function cellValue(v) {
  const parsed = tryParseJson(v);
  if (parsed !== undefined) return jsonBlock(parsed, v, 1);
  return esc(v);
}

function rawTable(cols, htmlRows) {
  const head = cols.map((c) => `<th>${esc(c)}</th>`).join("");
  const body = htmlRows
    .map((r) => "<tr>" + r.map((c) => `<td>${c}</td>`).join("") + "</tr>")
    .join("");
  return `<table class="kv"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function renderPreview(d) {
  const t = d.type;
  const p = d.preview;
  if (p && p.error) return `<p class="muted">preview unavailable: ${esc(p.error)}</p>`;
  if (p && p.note) return `<p class="muted">${esc(p.note)}</p>`;
  if (t === "string") {
    if (!p) return `<p class="muted">(empty string)</p>`;
    const parsed = tryParseJson(p);
    if (parsed !== undefined) return jsonBlock(parsed, p);
    return `<pre class="strval">${esc(p)}</pre>`;
  }
  if (t === "hash") {
    const rows = Object.entries(p);
    return rows.length
      ? rawTable(["Field", "Value"], rows.map(([k, v]) => [esc(k), cellValue(v)]))
      : `<p class="muted">(empty)</p>`;
  }
  if (t === "zset") {
    const rows = Array.isArray(p) ? p : Object.entries(p);
    return rows.length
      ? rawTable(["Member", "Score"], rows.map(([m, s]) => [cellValue(m), esc(s)]))
      : `<p class="muted">(empty)</p>`;
  }
  if (t === "set") {
    return (p || []).length
      ? `<div class="chips mono">${p.map((m) => `<span class="chip">${esc(m)}</span>`).join("")}</div>`
      : `<p class="muted">(empty)</p>`;
  }
  if (t === "list") {
    if (Array.isArray(p))
      return p.length
        ? rawTable(["#", "Value"], p.map((v, i) => [i, cellValue(v)]))
        : `<p class="muted">(empty)</p>`;
    return rawTable(
      ["Position", "Value"],
      [["head", cellValue(p.head)], ["tail", cellValue(p.tail)]]
    );
  }
  if (t === "stream") {
    if (!(p || []).length) return `<p class="muted">(no entries)</p>`;
    return p
      .map(
        (e) =>
          `<div class="stream-entry"><code>${esc(e.id)}</code>` +
          rawTable(
            ["Field", "Value"],
            Object.entries(e.fields || {}).map(([k, v]) => [esc(k), cellValue(v)])
          ) +
          `</div>`
      )
      .join("");
  }
  return `<pre>${esc(JSON.stringify(p, null, 2))}</pre>`;
}

// JSON tree controls (delegated, since the detail pane is re-rendered each open).
const exploreDetailEl = document.getElementById("explore-detail");

function setOpen(scope, open) {
  (scope || exploreDetailEl).querySelectorAll("details.j-node").forEach((d) => (d.open = open));
}
function copyJson(jid, btn) {
  const big = (_k, v) => (typeof v === "bigint" ? (JSON.rawJSON ? JSON.rawJSON(String(v)) : String(v)) : v);
  return copyText(JSON.stringify(jsonValues[jid], big, 2), btn);
}
function jsonFilter(view, q) {
  q = q.trim().toLowerCase();
  const lis = view.querySelectorAll("li");
  if (!q) {
    lis.forEach((li) => (li.style.display = ""));
    return;
  }
  view.querySelectorAll("details.j-node").forEach((d) => (d.open = true));
  lis.forEach((li) => {
    // Children of a matching key stay visible, otherwise the match looks empty.
    let hit = li.textContent.toLowerCase().includes(q);
    for (let up = li.parentElement.closest("li"); up && !hit; up = up.parentElement.closest("li"))
      hit = !!up.querySelector(":scope > .j-key")?.textContent.toLowerCase().includes(q);
    li.style.display = hit ? "" : "none";
  });
}

exploreDetailEl.addEventListener("click", (e) => {
  const copyBtn = e.target.closest(".j-copy");
  if (copyBtn) {
    e.preventDefault(); // don't toggle the <details> we live inside
    e.stopPropagation();
    copyJson(Number(copyBtn.dataset.jid), copyBtn);
    return;
  }
  const exp = e.target.closest(".json-expand");
  if (exp) {
    setOpen(exp.closest(".jsonblock"), true);
    return;
  }
  const col = e.target.closest(".json-collapse");
  if (col) setOpen(col.closest(".jsonblock"), false);
});
exploreDetailEl.addEventListener("input", (e) => {
  if (e.target.classList.contains("json-filter")) {
    const block = e.target.closest(".jsonblock");
    jsonFilter(block.querySelector(".jsonview"), e.target.value);
  }
});

setTheme(store.get("look") || "dark");
$("#target").value = new URLSearchParams(location.search).get("target") || store.get("target") || "";
renderHero();
showView(location.hash.slice(1) || "dashboard");
$("#explore-detail").innerHTML = `<p class="muted">Pick a key to see what is in it.</p>`;
// Start on the last report instead of an empty page.
attempt(async () => {
  const [latest] = await jget("/api/reports");
  if (!latest) return;
  const report = await jget("/api/reports/" + latest.id);
  if (!current) renderDashboard(report, latest.id);
});
