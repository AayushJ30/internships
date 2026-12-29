// Board + tracker tests in a simulated browser (jsdom). Run: node tests/page_test.cjs
// Needs jsdom (the Tests workflow installs it; it is never part of the site).
// Everything the page would fetch is served from the repo folder or from fakes below.
"use strict";
process.env.TZ = process.env.TZ || "America/Chicago";   // a zone with daylight saving, so date math is tested across it
const fs = require("fs");
const path = require("path");
const { JSDOM, VirtualConsole } = require("jsdom");

const ROOT = path.join(__dirname, "..");
const HTML = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
const DAY = 86400000;
const pad = n => String(n).padStart(2, "0");
const fmt = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const dayOffset = n => { const d = new Date(); d.setDate(d.getDate() + n); return fmt(d); };
const TODAY = dayOffset(0);
const nowS = () => Math.floor(Date.now() / 1000);

// ---------- fixture data ----------
function fixtureJobs() {
  const base = { terms: ["Summer 2027"], sources: ["Simplify"], details_read: true, pay: null, deadline: null, deadline_iso: null,
    grad_year: null, grad_window: null, grad_fit: null, contacts: [], restrictions: [], export_note: false, no_sponsorship: false, opt_cpt: false };
  const old = nowS() - 10 * 86400;
  return {
    updated: nowS() - 3600, season: "Summer 2027", skills_total: 15, boards_checked: 12, my_grad: "2029-05", my_grad_label: "May 2029",
    jobs: [
      { ...base, id: "j1", company: "Alpha Robotics", title: "Firmware Intern", url: "https://example.com/1", locations: ["Chicago, IL"], posted: old, first_seen: old,
        skills: ["C / C++", "Embedded / firmware", "Python", "SPI / I2C / UART"], fit: 8, fit_parts: ["4 skills", "+2 preferred state", "+2 grad year fits"],
        grad_window: { min: "2027-12", max: "2029-06", text: "Dec 2027 – Jun 2029" }, grad_fit: true,
        deadline: "March 15, 2027", deadline_iso: "2027-03-15", pay: "$40/hr" },
      { ...base, id: "j2", company: "Beta, Inc; Radar", title: "RF Intern, Antennas", url: "https://example.com/2", locations: ["Austin, TX"], posted: old + 100, first_seen: old,
        skills: ["RF / radar / antennas"], fit: -4, fit_parts: ["1 skill", "-5 grad year doesn't fit"], grad_window: { min: "2028-01", max: "2028-12", text: "2028" }, grad_fit: false },
      { ...base, id: "j3", company: "Gamma Defense", title: "Hardware Intern", url: "https://example.com/3", locations: ["Remote"], posted: old + 200, first_seen: old,
        skills: ["PCB design"], fit: 2, fit_parts: ["1 skill", "+1 remote"], restrictions: ["Security clearance"] },
      { ...base, id: "j4", company: "Delta Chips", title: "FPGA Intern", url: "https://example.com/4", locations: ["San Jose, CA"], posted: nowS() - 600, first_seen: nowS() - 600,
        skills: ["FPGA / HDL", "Python"], fit: 2, fit_parts: ["2 skills"], export_note: true },
      { ...base, id: "j5", company: "Epsilon Power", title: "Power Electronics Intern", url: "https://example.com/5", locations: ["Boston, MA"], posted: old + 300, first_seen: old,
        skills: [], details_read: false, no_sponsorship: true, also_ids: ["oldj5"] },
    ],
  };
}
const fixtureClosed = () => ({
  c1: { closed: nowS() - 2 * 86400, job: { id: "c1", company: "Zeta Sensors", title: "Sensor Intern", url: "https://example.com/c1", locations: ["Denver, CO"], terms: ["Summer 2027"], skills: ["Sensors"], restrictions: [], contacts: [], posted: nowS() - 40 * 86400 } },
});
const fixtureStatus = (agoH = 1) => ({ finished: nowS() - agoH * 3600, updated: nowS() - agoH * 3600, run_minutes: 18.4, lists: [{ name: "Simplify", ok: true, rows: 100, kept: 40 }, { name: "vanshb03", ok: false, rows: 0, kept: 0 }],
  boards_total: 450, boards_read: 440, boards_failed: 3, failed_boards: ["gh|acme", "lever|foo", "wd|x|y"], boards_skipped: 7, postings_read: 120, postings_with_text: 90, fetch_budget: 400, time_limit_hit: true, jobs: 5, new_count: 1, closed_count: 1 });

// ---------- a fake GitHub gist API shared by "devices" ----------
class FakeGist {
  constructor() { this.gists = {}; this.n = 0; this.calls = []; this.token = "github_pat_TESTTOKEN123"; }
  handle(url, opts) {
    const u = new URL(url), method = (opts.method || "GET").toUpperCase();
    const auth = (opts.headers || {}).Authorization;
    this.calls.push({ method, path: u.pathname + u.search, auth });
    if (auth !== `Bearer ${this.token}`) return [401, { message: "Bad credentials" }];
    if (method === "GET" && u.pathname === "/gists") return [200, Object.values(this.gists).map(g => ({ id: g.id, files: Object.fromEntries(Object.keys(g.files).map(k => [k, { filename: k }])) }))];
    if (method === "POST" && u.pathname === "/gists") {
      const b = JSON.parse(opts.body), id = "g" + ++this.n;
      this.gists[id] = { id, public: b.public, description: b.description, files: Object.fromEntries(Object.entries(b.files).map(([k, v]) => [k, { content: v.content }])) };
      return [201, { id }];
    }
    const m = u.pathname.match(/^\/gists\/([^/]+)$/);
    if (m && this.gists[m[1]]) {
      const g = this.gists[m[1]];
      if (method === "GET") return [200, { id: g.id, files: Object.fromEntries(Object.entries(g.files).map(([k, v]) => [k, { filename: k, content: v.content, truncated: false }])) }];
      if (method === "PATCH") { const b = JSON.parse(opts.body); for (const [k, v] of Object.entries(b.files)) g.files[k] = { content: v.content }; return [200, { id: g.id }]; }
    }
    return [404, { message: "Not Found" }];
  }
}

// ---------- boot the page ----------
async function boot({ storage = {}, files = {}, gist = null, hash = "", width = 1280, raw = {}, setup = null } = {}) {
  const served = {
    "data/jobs.json": fixtureJobs(), "data/closed.json": fixtureClosed(), "data/status.json": fixtureStatus(),
    "config.json": JSON.parse(fs.readFileSync(path.join(ROOT, "config.json"), "utf8")), ...files,
  };
  const downloads = [], errors = [], fetched = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", e => { if (!/Not implemented: navigation/.test(e.message)) errors.push(e.message + (e.detail ? " " + e.detail : "")); });
  vc.on("error", e => errors.push(String(e)));
  const dom = new JSDOM(HTML, {
    url: "https://aayush.github.io/internships/" + hash, runScripts: "dangerously", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      for (const [k, v] of Object.entries(storage)) w.localStorage.setItem(k, typeof v === "string" ? v : JSON.stringify(v));
      w.TextEncoder = TextEncoder;
      w.confirm = () => (w.__confirmAnswer ?? true);
      if (setup) setup(w);
      w.innerWidth = width;
      w.URL.createObjectURL = blob => { downloads.push(blob); return "blob:fake/" + downloads.length; };
      w.URL.revokeObjectURL = () => {};
      w.addEventListener("error", e => errors.push("page error: " + (e.error && e.error.stack || e.message)));
      w.addEventListener("unhandledrejection", e => errors.push("unhandled rejection: " + e.reason));
      w.fetch = async (url, opts = {}) => {
        const full = new URL(url, w.location.href).href;
        fetched.push(full);
        let status = 200, body;
        if (full.startsWith("https://api.github.com/")) {
          if (!gist) throw new TypeError("Failed to fetch");
          [status, body] = gist.handle(full, opts);
        } else {
          const rel = full.replace("https://aayush.github.io/internships/", "");
          if (rel in raw) { status = raw[rel][0]; body = raw[rel][1]; }
          else if (!(rel in served) || served[rel] === null) { status = 404; body = {}; } else body = served[rel];
        }
        if (gist && gist.raw && full in gist.raw) body = gist.raw[full];
        const text = typeof body === "string" ? body : JSON.stringify(body);
        return { ok: status >= 200 && status < 300, status, json: async () => JSON.parse(text), text: async () => text };
      };
    },
  });
  const w = dom.window;
  await w.__board.ready;
  await tick();
  const $ = id => w.document.getElementById(id);
  const readBlob = blob => new Promise((res, rej) => { const r = new w.FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsText(blob); });
  return { dom, w, d: w.document, $, downloads, errors, fetched, readBlob, B: w.__board };
}
const tick = (ms = 0) => new Promise(r => setTimeout(r, ms));
function fire(w, el, type) { el.dispatchEvent(new w.Event(type, { bubbles: true })); }
function setVal(w, el, v, type = "change") { el.value = v; fire(w, el, type); }
function click(el) { el.click(); }

// ---------- tiny test runner ----------
const tests = [];
const test = (name, fn) => tests.push({ name, fn });
function assert(c, msg) { if (!c) throw new Error("assertion failed: " + msg); }
function eq(a, b, msg) { const sa = JSON.stringify(a), sb = JSON.stringify(b); if (sa !== sb) throw new Error(`${msg}\n   got:  ${sa}\n   want: ${sb}`); }
function noErrors(p) { eq(p.errors, [], "page errors"); }

function checkIcs(text, { minEvents = 1 } = {}) {
  assert(text.endsWith("\r\n"), "ics ends with CRLF");
  assert(!/[^\r]\n/.test(text), "every line break is CRLF");
  const lines = text.split("\r\n").slice(0, -1);
  const enc = new TextEncoder();
  for (const l of lines) assert(enc.encode(l).length <= 75, "line longer than 75 octets: " + l);
  const unfolded = text.replace(/\r\n[ \t]/g, "").split("\r\n").filter(Boolean);
  eq(unfolded[0], "BEGIN:VCALENDAR", "starts with VCALENDAR"); eq(unfolded[unfolded.length - 1], "END:VCALENDAR", "ends with VCALENDAR");
  assert(unfolded.includes("VERSION:2.0") && unfolded.some(l => l.startsWith("PRODID:")), "VERSION and PRODID");
  let depth = [], events = [];
  for (const l of unfolded) {
    assert(/^[A-Z-]+(;[A-Z-]+=[^:;]+)*:/.test(l), "line has NAME[;PARAM=..]:value form: " + l);
    if (l.startsWith("BEGIN:")) { depth.push(l.slice(6)); if (l === "BEGIN:VEVENT") events.push({}); }
    else if (l.startsWith("END:")) eq(depth.pop(), l.slice(4), "BEGIN/END match");
    else if (depth[depth.length - 1] === "VEVENT") { const i = l.indexOf(":"); events[events.length - 1][l.slice(0, i)] = l.slice(i + 1); }
  }
  eq(depth, [], "all blocks closed");
  assert(events.length >= minEvents, "has events");
  for (const e of events) {
    for (const k of ["UID", "DTSTAMP", "DTSTART;VALUE=DATE", "DTEND;VALUE=DATE", "SUMMARY"]) assert(e[k], "event has " + k);
    assert(/^\d{8}T\d{6}Z$/.test(e.DTSTAMP), "DTSTAMP format");
    assert(/^\d{8}$/.test(e["DTSTART;VALUE=DATE"]) && e["DTEND;VALUE=DATE"] > e["DTSTART;VALUE=DATE"], "all-day dates");
    assert(!/(^|[^\\])[,;]/.test(e.SUMMARY), "commas and semicolons escaped in SUMMARY: " + e.SUMMARY);
  }
  return events;
}

// ======================================================================
test("old tracker data migrates cleanly and keeps working", async () => {
  const v1 = { rows: [
    { id: "r1", jobId: "j1", company: "Alpha Robotics", role: "Firmware Intern", link: "https://example.com/1", date: dayOffset(-5), status: "Applied", since: dayOffset(-5), fromDate: true, notes: "hi" },
    { id: "r2", company: "Old Co", role: "EE Intern", link: "", date: dayOffset(-40), status: "Applied", since: dayOffset(-40), fromDate: true, notes: "" },
    { id: "r3", company: "Rej Co", role: "Intern", link: "", date: dayOffset(-20), status: "Rejected", since: dayOffset(-3), notes: "" },
    { id: "r4", company: "", role: "", link: "", date: "", status: "Not applied", since: dayOffset(-1), notes: "" },
    "garbage", null,
  ], hidden: ["j4"] };
  const p = await boot({ storage: { "ee-tracker-v1": v1 } });
  const st = p.B.st;
  eq(st.v, 2, "version"); eq(st.rows.length, 4, "bad rows dropped, good rows kept");
  const r = id => st.rows.find(x => x.id === id);
  eq(r("r1").followUp, dayOffset(2), "follow-up = date applied + 7");
  eq(r("r1").history, [{ status: "Applied", at: dayOffset(-5) }], "history started");
  eq(r("r1").notes, "hi", "notes kept");
  eq(r("r2").status, "Ghosted", "40-day-old application ghosted");
  eq(r("r2").history.map(h => h.status), ["Applied", "Ghosted"], "ghosting recorded");
  assert(r("r2").history[1].auto, "ghost is automatic");
  eq(r("r3").followUp, "", "no follow-up for rejected rows");
  eq(st.marks.j4.hidden, true, "old hidden list became marks");
  eq(p.$("rows").querySelectorAll("tr[data-row]:not(.more)").length, 4, "4 rows render");
  const saved = JSON.parse(p.w.localStorage.getItem("ee-tracker-v1"));
  eq(saved.v, 2, "migrated data saved back");
  // the hidden job (j4) and the applied job (j1) are off the board by default
  const ids = [...p.d.querySelectorAll("#jobs [data-job]")].map(e => e.dataset.job);
  assert(!ids.includes("j4") && !ids.includes("j1"), "hidden and applied jobs hidden: " + ids);
  noErrors(p);
});

test("unreadable saved data is kept aside, not lost", async () => {
  const p = await boot({ storage: { "ee-tracker-v1": "{not json" } });
  const keys = Object.keys(p.w.localStorage).filter(k => k.startsWith("ee-tracker-v1-unreadable-"));
  eq(keys.length, 1, "copy kept"); eq(p.w.localStorage.getItem(keys[0]), "{not json", "copy is the original text");
  eq(p.B.st.rows.length, 0, "starts empty");
  noErrors(p);
});

test("board: filters for grad year, restrictions, new, starred, tier; closed starred postings", async () => {
  const p = await boot({ storage: { "ee-board-visit": { prev: Date.now() - 9 * DAY, last: Date.now() - 3 * 3600e3 } } });
  const ids = () => [...p.d.querySelectorAll("#jobs [data-job]")].map(e => e.dataset.job);
  eq(ids(), ["j4", "j5", "j1"], "defaults hide grad mismatch (j2) and clearance (j3), newest first");
  assert(p.$("f-grad-label").textContent.includes("May 2029"), "grad label");
  // New since last visit: only j4 was first seen after the last visit (3h ago)
  assert(p.d.querySelector('[data-job="j4"] .badge.new'), "j4 has New badge");
  assert(!p.d.querySelector('[data-job="j1"] .badge.new'), "j1 has no New badge");
  assert(p.$("count").textContent.includes("1 new since your last visit"), "count mentions new");
  p.$("f-new").checked = true; fire(p.w, p.$("f-new"), "input");
  eq(ids(), ["j4"], "New only");
  p.$("f-new").checked = false; fire(p.w, p.$("f-new"), "input");
  // grad filter off shows j2 with the window on the card
  p.$("f-grad").checked = false; fire(p.w, p.$("f-grad"), "input");
  assert(ids().includes("j2"), "j2 shows when the grad filter is off");
  const j2 = p.d.querySelector('[data-job="j2"]').textContent;
  assert(j2.includes("2028") && j2.includes("rules out May 2029"), "grad window on card: " + j2);
  assert(p.d.querySelector('[data-job="j1"]').textContent.includes("fits May 2029"), "fits shown");
  // fit on the card, sorting by fit
  assert(p.d.querySelector('[data-job="j1"]').textContent.includes("+2 preferred state"), "fit parts shown");
  setVal(p.w, p.$("sort"), "fit", "input");
  eq(ids()[0], "j1", "best fit first"); eq(ids()[ids().length - 1], "j2", "negative fit last");
  // star + tier
  click(p.d.querySelector('[data-star="j5"]'));
  eq(p.d.querySelector('[data-star="j5"]').getAttribute("aria-pressed"), "true", "star pressed");
  setVal(p.w, p.d.querySelector('[data-tier="j4"]'), "1");
  setVal(p.w, p.d.querySelector('[data-tier="j5"]'), "2");
  p.$("f-star").checked = true; fire(p.w, p.$("f-star"), "input");
  eq(ids(), ["j5"], "Starred only");
  p.$("f-star").checked = false; fire(p.w, p.$("f-star"), "input");
  setVal(p.w, p.$("f-tier"), "1", "input"); eq(ids(), ["j4"], "Tier 1 filter");
  setVal(p.w, p.$("f-tier"), "none", "input"); assert(!ids().includes("j4") && !ids().includes("j5"), "No tier filter");
  setVal(p.w, p.$("f-tier"), "any", "input");
  setVal(p.w, p.$("sort"), "tier", "input"); eq(ids().slice(0, 2), ["j4", "j5"], "tier sort");
  // closed posting shows only once starred
  assert(!ids().includes("c1"), "unstarred closed posting hidden");
  p.B.st.marks.c1 = { star: true, t: Date.now() }; p.B.renderBoard();
  assert(ids().includes("c1"), "starred closed posting shows");
  const c1 = p.d.querySelector('[data-job="c1"]');
  assert(c1.querySelector(".badge.closed") && c1.textContent.includes("closed"), "closed badge");
  // restrictions filter
  p.$("f-restrict").checked = false; fire(p.w, p.$("f-restrict"), "input");
  assert(ids().includes("j3"), "clearance posting shows when unticked");
  assert(p.d.querySelector('[data-job="j4"]').textContent.includes("Mentions export control"), "export note");
  // persisted
  const saved = JSON.parse(p.w.localStorage.getItem("ee-tracker-v1"));
  eq([saved.marks.j5.star, saved.marks.j4.tier, saved.marks.j5.tier], [true, 1, 2], "marks saved");
  noErrors(p);
});

test("first visit marks nothing new; a visit is 2 hours of quiet", async () => {
  const p = await boot();
  eq(p.d.querySelectorAll(".badge.new").length, 0, "first visit: no New badges");
  const v = JSON.parse(p.w.localStorage.getItem("ee-board-visit"));
  assert(v.prev > 0 && v.last >= v.prev, "visit saved");
  // reload 30 minutes later: same visit, prev unchanged
  const p2 = await boot({ storage: { "ee-board-visit": { prev: 1000, last: Date.now() - 30 * 60e3 } } });
  eq(p2.B.visit.prev, 1000, "prev kept within a visit");
  noErrors(p); noErrors(p2);
});

test("Save to calendar downloads a valid .ics for the deadline", async () => {
  const p = await boot();
  click(p.d.querySelector('[data-ics="j1"]'));
  eq(p.downloads.length, 1, "one download");
  const blob = p.downloads[0];
  eq(blob.type, "text/calendar", "mime type");
  const ev = checkIcs(await p.readBlob(blob));
  eq(ev.length, 1, "one event"); eq(ev[0]["DTSTART;VALUE=DATE"], "20270315", "deadline date"); eq(ev[0]["DTEND;VALUE=DATE"], "20270316", "next day");
  assert(ev[0].UID.includes("j1"), "uid");
  assert(!p.d.querySelector('[data-ics="j2"]'), "no button without a deadline");
  // commas/semicolons and long lines in a company name
  const long = p.B.icsCalendar([p.B.deadlineEvent({ id: "x", company: "Beta, Inc; Radar — Ünïcödé " + "very long name ".repeat(8), title: "RF Intern, Antennas", deadline: "March 1, 2027", deadline_iso: "2027-03-01", url: "https://example.com/x" })]);
  checkIcs(long);
  assert(long.includes("Beta\\, Inc\\; Radar"), "escaped");
  noErrors(p);
});

test("I applied: adds a row with follow-up date, star carries over, card says In tracker", async () => {
  const p = await boot();
  click(p.d.querySelector('[data-star="j4"]'));
  click(p.d.querySelector('[data-apply="j4"]'));
  const r = p.B.st.rows[0];
  eq([r.jobId, r.status, r.date, r.followUp, r.star], ["j4", "Applied", TODAY, dayOffset(7), true], "new row");
  eq(r.history, [{ status: "Applied", at: TODAY }], "history");
  p.$("f-applied").checked = false; fire(p.w, p.$("f-applied"), "input");
  eq(p.d.querySelector('[data-apply="j4"]').textContent.trim(), "In tracker ✓", "card updated");
  // also_ids: a row saved under an old id still counts as applied
  p.B.st.rows.push({ ...r, id: "rr5", jobId: "oldj5", star: false });
  p.B.renderBoard();
  eq(p.d.querySelector('[data-apply="j5"]').textContent.trim(), "In tracker ✓", "matched through also_ids");
  noErrors(p);
});

test("tracker: Interview asks for round and date, history shows in the expandable row", async () => {
  const p = await boot({ storage: { "ee-tracker-v1": { rows: [{ id: "r1", company: "Alpha", role: "FW", date: dayOffset(-3), status: "Applied", since: dayOffset(-3), fromDate: true }] } } });
  const sel = p.d.querySelector('tr[data-row="r1"] select[data-f="status"]');
  setVal(p.w, sel, "Interview");
  assert(!p.$("modal").hidden, "dialog open");
  assert(p.$("m-sub").textContent.includes("Alpha"), "dialog names the row");
  eq(p.d.activeElement, p.$("m-round"), "round field focused");
  p.$("m-round").value = "Technical interview"; p.$("m-date").value = dayOffset(4); p.$("m-notes").value = "Bring PCB";
  p.$("m-form").dispatchEvent(new p.w.Event("submit", { bubbles: true, cancelable: true }));
  assert(p.$("modal").hidden, "dialog closed");
  const r = p.B.st.rows[0];
  eq(r.interviews.map(i => [i.round, i.date, i.notes]), [["Technical interview", dayOffset(4), "Bring PCB"]], "round saved");
  eq(r.history.map(h => h.status), ["Applied", "Interview"], "history");
  const more = p.d.querySelector('tr.more[data-row="r1"]');
  assert(more && more.textContent.includes("Status history") && more.textContent.includes("Interview"), "details open with history");
  // skip leaves status as Interview with no round
  setVal(p.w, p.d.querySelector('tr[data-row="r1"] select[data-f="status"]'), "Rejected");
  setVal(p.w, p.d.querySelector('tr[data-row="r1"] select[data-f="status"]'), "Interview");
  assert(!p.$("modal").hidden, "asks again on a new Interview");
  click(p.$("m-skip"));
  assert(p.$("modal").hidden, "skip closes");
  eq(p.B.st.rows[0].interviews.length, 1, "skip adds nothing");
  eq(p.B.st.rows[0].history.map(h => h.status), ["Applied", "Interview", "Rejected", "Interview"], "every change recorded");
  // add a round from the details row; Escape closes the dialog
  click(p.d.querySelector('tr.more[data-row="r1"] [data-add-iv]'));
  assert(!p.$("modal").hidden, "add round opens the dialog");
  p.$("modal").dispatchEvent(new p.w.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  assert(p.$("modal").hidden, "Escape closes");
  // edit an interview date in place, then remove it
  const ivDate = p.d.querySelector('tr.more[data-row="r1"] input[data-iv="date"]');
  setVal(p.w, ivDate, dayOffset(6));
  eq(p.B.st.rows[0].interviews[0].date, dayOffset(6), "interview date edited");
  click(p.d.querySelector('tr.more[data-row="r1"] [data-del-iv]'));
  eq(p.B.st.rows[0].interviews.length, 0, "round removed");
  noErrors(p);
});

test("follow-ups: overdue highlight, Needs follow-up filter, Done, date changes", async () => {
  const p = await boot({ storage: { "ee-tracker-v1": { rows: [
    { id: "a", company: "Late Co", date: dayOffset(-9), status: "Applied", since: dayOffset(-9), fromDate: true },
    { id: "b", company: "Today Co", date: dayOffset(-7), status: "Applied", since: dayOffset(-7), fromDate: true },
    { id: "c", company: "Fresh Co", date: dayOffset(-1), status: "Applied", since: dayOffset(-1), fromDate: true },
    { id: "d", company: "Rejected Co", date: dayOffset(-20), status: "Rejected", since: dayOffset(-2), followUp: dayOffset(-13) },
  ] } } });
  const tr = id => p.d.querySelector(`tr[data-row="${id}"]`);
  assert(tr("a").classList.contains("overdue") && tr("a").textContent.includes("Overdue"), "a overdue");
  assert(tr("b").textContent.includes("Due today") && !tr("b").classList.contains("overdue"), "b due today");
  assert(!tr("c").textContent.includes("Overdue") && !tr("d").textContent.includes("Overdue"), "c, d fine");
  assert(p.$("tf").options[1].textContent.includes("(2)"), "filter shows count");
  setVal(p.w, p.$("tf"), "follow", "input");
  eq([...p.d.querySelectorAll("tr[data-row]:not(.more)")].map(e => e.dataset.row).sort(), ["a", "b"], "Needs follow-up filter");
  click(tr("a").querySelector("[data-fdone]"));
  eq([...p.d.querySelectorAll("tr[data-row]:not(.more)")].map(e => e.dataset.row), ["b"], "Done clears it");
  assert(p.B.st.rows.find(r => r.id === "a").followDone, "saved");
  setVal(p.w, p.$("tf"), "all", "input");
  // changing the date applied moves an automatic follow-up date
  setVal(p.w, tr("c").querySelector('input[data-f="date"]'), dayOffset(-2));
  eq(p.B.st.rows.find(r => r.id === "c").followUp, dayOffset(5), "follow-up moved with date");
  // a hand-set follow-up date is kept
  setVal(p.w, tr("c").querySelector('input[data-f="followUp"]'), dayOffset(10));
  setVal(p.w, tr("c").querySelector('input[data-f="date"]'), dayOffset(-3));
  eq(p.B.st.rows.find(r => r.id === "c").followUp, dayOffset(10), "hand-set date kept");
  // Not applied -> Applied with an old date: ghost clock and follow-up count from that date
  const now = p.B.st.rows; now.unshift({ ...now[0], id: "e", company: "Back Co", status: "Not applied", date: dayOffset(-10), history: [], followUp: "", created: Date.now() + 5 });
  p.B.renderTrack();
  setVal(p.w, tr("e").querySelector('select[data-f="status"]'), "Applied");
  const e = p.B.st.rows.find(r => r.id === "e");
  eq([e.since, e.followUp], [dayOffset(-10), dayOffset(-3)], "clocks from date applied");
  assert(p.d.querySelector('tr[data-row="e"]').textContent.includes("10 days"), "days shown");
  noErrors(p);
});

test("contacts, resume, star and tier on tracker rows; sorting and filters", async () => {
  const p = await boot({ storage: { "ee-tracker-v1": { rows: [
    { id: "a", jobId: "j1", company: "Alpha", date: dayOffset(-3), status: "Applied", since: dayOffset(-3), fromDate: true, resume: "My custom resume" },
    { id: "b", company: "Bravo", date: dayOffset(-1), status: "Interview", since: dayOffset(-1) },
  ] } } });
  const tr = id => p.d.querySelector(`tr[data-row="${id}"]`);
  // resume dropdown: names from config.json plus a name the row already had
  const cfg = JSON.parse(fs.readFileSync(path.join(ROOT, "config.json"), "utf8"));
  const opts = [...tr("a").querySelector('select[data-f="resume"]').options].map(o => o.textContent);
  eq(opts, ["—", ...cfg.resumes, "My custom resume"], "resume options");
  setVal(p.w, tr("b").querySelector('select[data-f="resume"]'), cfg.resumes[1]);
  eq(p.B.st.rows.find(r => r.id === "b").resume, cfg.resumes[1], "resume saved");
  // contacts
  click(tr("a").querySelector("[data-more]"));
  click(p.d.querySelector('tr.more[data-row="a"] [data-add-c]'));
  const name = p.d.querySelector('tr.more[data-row="a"] input[data-c="name"]');
  setVal(p.w, name, "Jane Smith");
  setVal(p.w, p.d.querySelector('tr.more[data-row="a"] select[data-c="how"]'), "LinkedIn");
  setVal(p.w, p.d.querySelector('tr.more[data-row="a"] select[data-c="reply"]'), "Replied");
  const c = p.B.st.rows.find(r => r.id === "a").contacts;
  eq(c.map(x => [x.name, x.how, x.date, x.reply]), [["Jane Smith", "LinkedIn", TODAY, "Replied"]], "contact saved");
  assert(tr("a").querySelector("[data-more]").textContent.includes("1 contact"), "count on the row");
  // star + tier on rows (and they show on the card for j1)
  click(tr("a").querySelector("[data-star]"));
  setVal(p.w, tr("a").querySelector('select[data-f="tier"]'), "1");
  setVal(p.w, tr("b").querySelector('select[data-f="tier"]'), "3");
  p.$("f-applied").checked = false; fire(p.w, p.$("f-applied"), "input");
  eq(p.d.querySelector('[data-star="j1"]').getAttribute("aria-pressed"), "true", "row star shows on card");
  eq(p.d.querySelector('[data-tier="j1"]').value, "1", "row tier shows on card");
  setVal(p.w, p.$("tf"), "star", "input"); eq([...p.d.querySelectorAll("tr[data-row]:not(.more)")].map(e => e.dataset.row), ["a"], "starred filter");
  setVal(p.w, p.$("tf"), "t3", "input"); eq([...p.d.querySelectorAll("tr[data-row]:not(.more)")].map(e => e.dataset.row), ["b"], "tier 3 filter");
  setVal(p.w, p.$("tf"), "interview", "input"); eq([...p.d.querySelectorAll("tr[data-row]:not(.more)")].map(e => e.dataset.row), ["b"], "interviewing filter");
  setVal(p.w, p.$("tf"), "all", "input");
  setVal(p.w, p.$("ts"), "tier", "input"); eq([...p.d.querySelectorAll("tr[data-row]:not(.more)")].map(e => e.dataset.row), ["a", "b"], "tier sort");
  setVal(p.w, p.$("ts"), "company", "input"); eq([...p.d.querySelectorAll("tr[data-row]:not(.more)")].map(e => e.dataset.row), ["a", "b"], "company sort");
  setVal(p.w, p.$("ts"), "date", "input"); eq([...p.d.querySelectorAll("tr[data-row]:not(.more)")].map(e => e.dataset.row), ["b", "a"], "date sort");
  // remove the contact
  click(p.d.querySelector('tr.more[data-row="a"] [data-del-c]'));
  eq(p.B.st.rows.find(r => r.id === "a").contacts.length, 0, "contact removed");
  noErrors(p);
});

test("focus stays on the next field after an edit re-draws the table", async () => {
  const p = await boot({ storage: { "ee-tracker-v1": { rows: [{ id: "a", company: "Alpha", role: "", status: "Not applied" }] } } });
  const co = p.d.querySelector('tr[data-row="a"] input[data-f="company"]');
  const role = p.d.querySelector('tr[data-row="a"] input[data-f="role"]');
  co.focus(); co.value = "Alpha Labs"; role.focus();      // tab to the next field, then the change event fires
  fire(p.w, co, "change");
  const nowRole = p.d.querySelector('tr[data-row="a"] input[data-f="role"]');
  assert(nowRole !== role, "table was re-drawn");
  eq(p.d.activeElement, nowRole, "focus restored to Role");
  noErrors(p);
});

test("delete can be undone; CSV has every column", async () => {
  const p = await boot({ storage: { "ee-tracker-v1": { rows: [
    { id: "a", company: 'Quote "Co", Inc', role: "FW", link: "https://x.com/a", date: dayOffset(-3), status: "Applied", since: dayOffset(-3), fromDate: true, notes: "line1",
      star: true, tier: 2, resume: "Embedded / firmware", interviews: [{ id: "i1", round: "Phone screen", date: "2027-01-10" }], contacts: [{ id: "c1", name: "Jane", how: "Email", date: "2027-01-02", reply: "Waiting" }] },
    { id: "b", company: "Bravo", status: "Not applied" },
  ] } } });
  click(p.d.querySelector('tr[data-row="b"] [data-del]'));
  eq(p.B.st.rows.map(r => r.id), ["a"], "deleted");
  assert(p.B.st.deleted.b > 0, "tombstone kept for sync");
  assert(p.$("toast").classList.contains("on") && !p.$("toast-undo").hidden, "undo offered");
  click(p.$("toast-undo"));
  eq(p.B.st.rows.map(r => r.id).sort(), ["a", "b"], "undo brings it back");
  assert(!("b" in p.B.st.deleted), "tombstone removed");
  click(p.$("csv"));
  const csv = await p.readBlob(p.downloads[p.downloads.length - 1]);
  const lines = csv.replace(/^\ufeff/, "").trimEnd().split("\r\n");
  eq(lines[0], "Company,Role,Link,Date applied,Status,Status since,Follow up by,Followed up,Resume,Starred,Tier,Posting closed,Interviews,Contacts,Notes", "header");
  const a = lines.find(l => l.startsWith('"Quote'));
  assert(a.startsWith('"Quote ""Co"", Inc","FW","https://x.com/a"'), "quotes escaped: " + a);
  assert(a.includes(`"${dayOffset(4)}"`) && a.includes('"Embedded / firmware","yes","Tier 2",""') && a.includes('"Phone screen 2027-01-10"') && a.includes('"Jane (Email, 2027-01-02, Waiting)"'), "row values: " + a);
  eq(lines.length, 3, "header + 2 rows");
  noErrors(p);
});

test("backup and restore round trip; the sync token never goes into a backup", async () => {
  const p = await boot({ storage: { "ee-gist-token": "github_pat_SECRET_SHOULD_NOT_LEAK", "ee-tracker-v1": { rows: [
    { id: "a", jobId: "j1", company: "Alpha", date: dayOffset(-3), status: "Interview", since: dayOffset(-1), interviews: [{ id: "i", round: "Onsite", date: dayOffset(3) }], contacts: [{ id: "c", name: "Bo" }], star: true, tier: 1, resume: "General EE" },
  ], marks: { j2: { hidden: true, t: 5 } } } }, gist: null });
  click(p.$("exp"));
  const text = await p.readBlob(p.downloads[p.downloads.length - 1]);
  assert(!text.includes("SECRET") && !text.includes("github_pat"), "no token in backup");
  const back = JSON.parse(text);
  // restore into a fresh browser
  const q = await boot();
  const input = q.$("imp");
  const file = new q.w.File([text], "backup.json", { type: "application/json" });
  Object.defineProperty(input, "files", { value: [file], configurable: true });
  fire(q.w, input, "change");
  await tick(20);
  eq(q.B.st.rows, back.rows, "rows identical after restore");
  eq(q.B.st.marks, back.marks, "marks identical after restore");
  eq(q.$("toast-msg").textContent, "Backup restored", "toast");
  // an old-format backup (hidden list, no new fields) restores too
  const oldBackup = JSON.stringify({ rows: [{ id: "z", company: "Old", date: dayOffset(-2), status: "Applied", since: dayOffset(-2), fromDate: true }], hidden: ["j3"] });
  Object.defineProperty(input, "files", { value: [new q.w.File([oldBackup], "old.json")], configurable: true });
  fire(q.w, input, "change"); await tick(20);
  eq(q.B.st.rows[0].followUp, dayOffset(5), "old backup migrated"); eq(q.B.st.marks.j3.hidden, true, "hidden list migrated");
  // a file that isn't a backup changes nothing
  Object.defineProperty(input, "files", { value: [new q.w.File(["[1,2]"], "x.json")], configurable: true });
  fire(q.w, input, "change"); await tick(20);
  eq(q.$("toast-msg").textContent, "That file isn't a tracker backup", "rejected");
  eq(q.B.st.rows[0].id, "z", "data untouched");
  noErrors(p); noErrors(q);
});

test("Export follow-up dates makes one valid .ics with follow-ups and interviews", async () => {
  const p = await boot({ storage: { "ee-tracker-v1": { rows: [
    { id: "a", company: "Alpha, LLC", role: "FW", date: dayOffset(-3), status: "Applied", since: dayOffset(-3), fromDate: true },
    { id: "b", company: "Bravo", status: "Interview", date: dayOffset(-10), interviews: [{ id: "i1", round: "Onsite", date: dayOffset(2), notes: "Line one\nline two; bring laptop" }] },
    { id: "c", company: "Done Co", status: "Rejected", date: dayOffset(-10), followUp: dayOffset(1) },
  ] } } });
  click(p.$("ics-all"));
  const ev = checkIcs(await p.readBlob(p.downloads[0]), { minEvents: 2 });
  eq(ev.map(e => e.SUMMARY), ["Interview: Bravo (Onsite)", "Follow up: Alpha\\, LLC · FW"], "events, sorted by date");
  eq(ev.map(e => e["DTSTART;VALUE=DATE"]), [dayOffset(2).replace(/-/g, ""), dayOffset(4).replace(/-/g, "")], "dates");
  assert(ev[0].DESCRIPTION.includes("Line one\\nline two\\; bring laptop"), "newline and semicolon escaped");
  // nothing to export -> message, no file
  const q = await boot();
  click(q.$("ics-all"));
  eq(q.downloads.length, 0, "no file"); assert(q.$("toast-msg").textContent.includes("No follow-up"), "message");
  noErrors(p); noErrors(q);
});

test("stats page: charts render and numbers add up", async () => {
  const p = await boot({ hash: "#stats", storage: { "ee-tracker-v1": { rows: [
    { id: "a", date: dayOffset(-30), status: "Rejected", history: [{ status: "Applied", at: dayOffset(-30) }, { status: "Rejected", at: dayOffset(-20) }] },
    { id: "b", date: dayOffset(-25), status: "Interview", history: [{ status: "Applied", at: dayOffset(-25) }, { status: "Interview", at: dayOffset(-21) }] },
    { id: "c", date: dayOffset(-60), status: "Ghosted", history: [{ status: "Applied", at: dayOffset(-60) }, { status: "Ghosted", at: dayOffset(-29), auto: true }] },
    { id: "d", date: dayOffset(-2), status: "Applied", since: dayOffset(-2), fromDate: true },
    { id: "e", status: "Not applied" },
    { id: "f", date: dayOffset(-15), status: "Accepted :)", history: [{ status: "Applied", at: dayOffset(-15) }, { status: "Interview", at: dayOffset(-8) }, { status: "Accepted :)", at: dayOffset(-1) }] },
  ] } } });
  assert(!p.$("statsview").hidden && p.$("board").hidden, "stats tab open from #stats");
  const S = p.B.statsData();
  eq(S.applied.length, 5, "applied"); eq(S.answered.length, 3, "answered"); eq(S.rate, 60, "rate");
  eq(S.ds, [4, 7, 10], "days to answer"); eq(S.median, 7, "median");
  eq(S.outcome, { offers: 1, interviews: 1, rejected: 1, waiting: 1, ghosted: 1 }, "outcomes");
  for (const id of ["ch-week", "ch-resp", "ch-time"]) {
    const svg = p.$(id).querySelector("svg");
    assert(svg && svg.getAttribute("role") === "img" && svg.querySelector("title"), id + " svg");
    assert(svg.querySelectorAll("rect.b").length > 0, id + " has bars");
    assert(!/NaN|undefined|Infinity/.test(svg.outerHTML), id + " has no NaN");
  }
  eq(p.$("ch-week").querySelectorAll("rect.b").length, 5, "5 weeks with applications");
  assert(p.$("st-tiles").textContent.includes("60%"), "tile");
  // empty tracker
  const q = await boot({ hash: "#stats" });
  assert(q.$("ch-week").textContent.includes("Charts show up"), "empty state");
  noErrors(p); noErrors(q);
});

test("run health panel and the 36-hour warning", async () => {
  const p = await boot();
  const h = p.$("health");
  assert(!h.querySelector(".stale"), "fresh: no warning");
  const t = h.textContent;
  assert(t.includes("440 boards read, 3 failed") && t.includes("120 postings read") && t.includes("18.4 min"), "summary: " + t);
  assert(t.includes("couldn't load") && t.includes("gh|acme") && t.includes("7 skipped"), "details");
  const q = await boot({ files: { "data/status.json": fixtureStatus(40) } });
  assert(q.$("health").querySelector(".stale").textContent.includes("40 hours"), "stale warning");
  // no status.json (old repo): warning still comes from jobs.json's time
  const old = fixtureJobs(); old.updated = nowS() - 50 * 3600;
  const r = await boot({ files: { "data/status.json": null, "data/jobs.json": old } });
  assert(r.$("health").querySelector(".stale"), "warning without status.json");
  noErrors(p); noErrors(q); noErrors(r);
});

test("posting closed: tracker flag and filter", async () => {
  const p = await boot({ storage: { "ee-tracker-v1": { rows: [
    { id: "a", jobId: "c1", company: "Zeta Sensors", date: dayOffset(-3), status: "Applied", since: dayOffset(-3), fromDate: true },
    { id: "b", jobId: "j1", company: "Alpha", date: dayOffset(-3), status: "Applied", since: dayOffset(-3), fromDate: true },
    { id: "c", jobId: "oldj5", company: "Epsilon", date: dayOffset(-3), status: "Applied", since: dayOffset(-3), fromDate: true },
  ] } }, files: { "data/closed.json": { ...fixtureClosed(), oldj5: { closed: nowS() - 86400, job: { id: "oldj5", company: "Epsilon" } } } } });
  const tr = id => p.d.querySelector(`tr[data-row="${id}"]`);
  assert(tr("a").textContent.includes("Posting closed"), "closed flag");
  assert(!tr("b").textContent.includes("Posting closed"), "live posting not flagged");
  assert(!tr("c").textContent.includes("Posting closed"), "moved posting (also_ids) not flagged");
  setVal(p.w, p.$("tf"), "closed", "input");
  eq([...p.d.querySelectorAll("tr[data-row]:not(.more)")].map(e => e.dataset.row), ["a"], "closed filter");
  click(p.$("csv"));
  assert((await p.readBlob(p.downloads[0])).includes('"Zeta Sensors"'), "csv");
  noErrors(p);
});

test("gist sync: two devices merge, newest edit wins, deletes carry over, token stays local", async () => {
  const gist = new FakeGist();
  const tok = { "ee-gist-token": gist.token };
  const A = await boot({ gist, storage: { ...tok, "ee-tracker-v1": { rows: [
    { id: "r1", company: "Alpha", date: dayOffset(-3), status: "Applied", since: dayOffset(-3), fromDate: true },
    { id: "r2", company: "Bravo", date: dayOffset(-2), status: "Applied", since: dayOffset(-2), fromDate: true },
  ] } } });
  await tick(30);   // page syncs on load when a token is saved
  eq(Object.keys(gist.gists).length, 1, "gist created on first sync");
  const g = Object.values(gist.gists)[0];
  eq(g.public, false, "secret gist");
  assert(!g.files["ee-tracker.json"].content.includes(gist.token), "token not in the gist");
  assert(gist.calls.every(c => c.auth === `Bearer ${gist.token}`), "every call authorized");
  assert(A.$("sync-msg").textContent.startsWith("Synced"), "status message");
  eq(A.$("sync-toggle").textContent, "Sync: on", "button label");
  // device B: empty tracker + same token finds the gist (no duplicate)
  const B = await boot({ gist, storage: tok });
  await tick(30);
  eq(Object.keys(gist.gists).length, 1, "no second gist");
  eq(B.B.st.rows.map(r => r.id).sort(), ["r1", "r2"], "B got A's rows");
  // B edits r1, A deletes r2 (both later than the last sync)
  await tick(5);
  setVal(B.w, B.d.querySelector('tr[data-row="r1"] select[data-f="status"]'), "Rejected");
  click(A.d.querySelector('tr[data-row="r2"] [data-del]'));
  eq(await B.B.syncNow(), "ok", "B sync");
  eq(await A.B.syncNow(), "ok", "A sync");
  eq(A.B.st.rows.map(r => [r.id, r.status]), [["r1", "Rejected"]], "A has B's edit, r2 gone");
  eq(await B.B.syncNow(), "ok", "B sync again");
  eq(B.B.st.rows.map(r => [r.id, r.status]), [["r1", "Rejected"]], "B lost r2 too");
  // an older edit doesn't overwrite a newer one
  const r1 = B.B.st.rows[0]; r1.notes = "stale edit"; r1.updated = 1; B.B.renderTrack();
  await B.B.syncNow();
  eq(B.B.st.rows[0].notes, "", "newer copy kept");
  // a sync that brings changes waits while you're typing in the table
  click(A.d.querySelector('tr[data-row="r1"] [data-star]'));
  await A.B.syncNow();
  const notes = B.d.querySelector('tr[data-row="r1"] input[data-f="notes"]');
  notes.focus(); notes.value = "typing…";
  await B.B.syncNow();
  assert(B.d.querySelector('tr[data-row="r1"] input[data-f="notes"]') === notes && notes.value === "typing…", "table not re-drawn while typing");
  notes.blur(); await tick(5);
  eq(B.d.querySelector('tr[data-row="r1"] [data-star]').getAttribute("aria-pressed"), "true", "re-drawn after leaving the field");
  // bad token
  const C = await boot({ gist, storage: { "ee-gist-token": "nope" } });
  await tick(30);
  assert(C.$("sync-msg").textContent.includes("didn't accept the token"), "401 message: " + C.$("sync-msg").textContent);
  // offline
  const D = await boot({ gist: null, storage: { "ee-gist-token": "x" } });
  await tick(30);
  assert(D.$("sync-msg").textContent.includes("Couldn't reach GitHub"), "offline message");
  // turning sync off forgets the token and gist id, keeps rows
  click(A.$("tok-forget"));
  assert(!A.w.localStorage.getItem("ee-gist-token") && !A.w.localStorage.getItem("ee-gist-id"), "forgotten");
  eq(A.B.st.rows.length, 1, "rows kept");
  // saving a token from the form syncs
  A.$("tok").value = "  " + gist.token + "  "; click(A.$("tok-save")); await tick(30);
  eq(A.w.localStorage.getItem("ee-gist-token"), gist.token, "token trimmed and saved"); eq(A.$("tok").value, "", "field cleared");
  assert(A.$("sync-msg").textContent.startsWith("Synced"), "synced after saving token");
  for (const p of [A, B, C, D]) noErrors(p);
});

test("the real data/jobs.json loads and renders", async () => {
  const real = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "jobs.json"), "utf8"));
  const files = { "data/jobs.json": real };
  for (const f of ["closed", "status"]) { const p = path.join(ROOT, "data", f + ".json"); files[`data/${f}.json`] = fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, "utf8")) : null; }
  const p = await boot({ files });
  assert(p.$("meta").textContent.startsWith(`${real.jobs.length} internships`), "meta: " + p.$("meta").textContent);
  const cards = p.d.querySelectorAll("#jobs .job").length;
  assert(cards > 0 && cards <= 60, "first page of cards: " + cards);
  assert(!/undefined|NaN|\[object Object\]/.test(p.$("jobs").innerHTML), "no broken values on cards");
  click(p.$("more"));
  assert(p.d.querySelectorAll("#jobs .job").length > cards || p.$("more").hidden, "show more");
  noErrors(p);
});

test("phone width: page builds the same (layout is checked by CSS, not here)", async () => {
  const p = await boot({ width: 375 });
  assert(p.d.querySelectorAll("#jobs .job").length > 0, "cards");
  assert(p.d.querySelector('meta[name=viewport]'), "viewport meta");
  noErrors(p);
});


// ======================================================================
// edge cases
test("broken jobs.json: empty, null, a list, HTML, 404, or junk inside", async () => {
  for (const [name, raw] of [["empty object", [200, "{}"]], ["null", [200, "null"]], ["a list", [200, "[]"]], ["HTML page", [200, "<!DOCTYPE html><h1>hi</h1>"]], ["404", [404, "Not found"]]]) {
    const p = await boot({ raw: { "data/jobs.json": raw } });
    const meta = p.$("meta").textContent;
    assert(!/Invalid Date|undefined|NaN/.test(meta), name + ": meta " + meta);
    assert(name === "empty object" ? meta.startsWith("0 internships") : meta.startsWith("Couldn't load"), name + ": " + meta);
    assert(p.$("jobs").textContent.includes("Nothing matches"), name + ": empty board");
    noErrors(p);
  }
  const junk = fixtureJobs();
  junk.updated = "yesterday"; junk.boards_checked = "many";
  junk.jobs.push(null, "x", 5, { title: "no id" }, { id: "j1", company: "Duplicate id", title: "Dup" },
    { id: "k1" }, { id: "k2", company: 7, title: ["a"], locations: "Austin, TX", skills: [null, "Python", {}], posted: "soon", fit: "high", grad_window: "2028", deadline_iso: "March 3" });
  const p = await boot({ files: { "data/jobs.json": junk } });
  p.$("f-applied").checked = false; fire(p.w, p.$("f-applied"), "input");
  const ids = [...p.d.querySelectorAll("#jobs [data-job]")].map(e => e.dataset.job);
  assert(ids.includes("k1") && ids.includes("k2"), "junk-but-usable jobs show: " + ids);
  eq(ids.filter(x => x === "j1").length, 1, "duplicate id shown once");
  assert(!/undefined|NaN|\[object Object\]|Invalid Date/.test(p.$("jobs").innerHTML + p.$("meta").textContent), "no broken values");
  assert(p.d.querySelector('[data-job="k1"]').textContent.includes("Unknown company"), "missing company");
  noErrors(p);
});

test("text from the job lists can't inject HTML or links", async () => {
  const evil = fixtureJobs();
  evil.jobs[0] = { ...evil.jobs[0], title: '<img src=x onerror="window.__pwned=1">', company: '"><script>window.__pwned=2</script>', url: "javascript:window.__pwned=3",
    skills: ["<b>x</b>"], pay: "<i>$</i>", contacts: ["<a href=x>y</a>"], locations: ["<svg onload=1>"], fit_parts: ["<u>1</u>"], grad_window: { text: "<s>2028</s>" } };
  const p = await boot({ files: { "data/jobs.json": evil, "data/status.json": { ...fixtureStatus(), failed_boards: ["<img src=x>"], lists: [{ name: "<b>L</b>", ok: true, rows: 1, kept: 1 }] } } });
  const card = p.d.querySelector('[data-job="j1"]');
  eq(card.querySelectorAll("img,script,a[href='x'],svg,u,s").length, 0, "no injected elements");
  assert(card.textContent.includes("<b>x</b>") && card.textContent.includes("<i>$</i>"), "tags shown as text");
  eq(card.querySelector("h3 a").getAttribute("href"), "#", "javascript: link neutralised");
  eq(p.$("health").querySelectorAll("img,b").length, 0, "health panel escaped");
  assert(!p.w.__pwned, "nothing ran");
  click(card.querySelector("[data-apply]"));
  const row = p.d.querySelector("tr[data-row]:not(.more)");
  eq(row.querySelectorAll("img,script").length, 0, "tracker escaped");
  assert(!row.querySelector("td.lk a"), "no Open link for a javascript: URL");
  noErrors(p);
});

test("storage full or blocked: page still works and warns once", async () => {
  const full = await boot({ setup(w) { const orig = w.localStorage.setItem.bind(w.localStorage); w.Storage.prototype.setItem = function () { throw new w.DOMException("full", "QuotaExceededError"); }; } });
  click(full.d.querySelector('[data-apply="j1"]'));
  assert(!full.$("savewarn").hidden, "warning shown");
  eq(full.B.st.rows.length, 1, "row kept in memory");
  click(full.d.querySelector('[data-star="j4"]'));
  eq(full.d.querySelectorAll(".savewarn").length, 1, "one warning");
  const ok = await boot();
  assert(ok.$("savewarn").hidden, "no warning when saving works");
  noErrors(full);
  const blocked = await boot({ setup(w) { Object.defineProperty(w, "localStorage", { get() { throw new w.DOMException("denied", "SecurityError"); } }); } });
  assert(blocked.d.querySelectorAll("#jobs .job").length > 0, "board works with storage blocked");
  click(blocked.d.querySelector('[data-apply="j1"]'));
  eq(blocked.B.st.rows.length, 1, "tracker works in memory");
  assert(!blocked.$("savewarn").hidden, "warning shown when storage is blocked");
  noErrors(blocked);
});

test("ghosting happens on day 30, not before", async () => {
  const p = await boot({ storage: { "ee-tracker-v1": { rows: [
    { id: "d29", company: "A", date: dayOffset(-29), status: "Applied", since: dayOffset(-29), fromDate: true },
    { id: "d30", company: "B", date: dayOffset(-30), status: "Applied", since: dayOffset(-30), fromDate: true },
    { id: "back", company: "C", date: dayOffset(-60), status: "Applied", since: dayOffset(-1), fromDate: false },
  ] } } });
  const st = id => p.B.st.rows.find(r => r.id === id).status;
  eq([st("d29"), st("d30"), st("back")], ["Applied", "Ghosted", "Applied"], "day 29 stays, day 30 ghosts, the clock counts from 'since'");
  assert(p.d.querySelector('tr[data-row="d29"]').textContent.includes("29 days, ghosts at 30"), "label");
  noErrors(p);
});

test("dates across month ends, leap days and daylight saving", async () => {
  const p = await boot();
  const { addDays, daysBetween, normDate } = p.B;
  eq(addDays("2027-12-28", 7), "2028-01-04", "year end");
  eq(addDays("2028-02-25", 7), "2028-03-03", "leap year");
  eq(addDays("2027-02-25", 7), "2027-03-04", "non-leap year");
  eq(addDays("2027-03-13", 1), "2027-03-14", "DST starts");
  eq(addDays("2027-11-06", 1), "2027-11-07", "DST ends");
  eq([daysBetween("2027-03-13", "2027-03-15"), daysBetween("2027-11-06", "2027-11-08"), daysBetween("2027-12-31", "2028-01-01")], [2, 2, 1], "whole days");
  eq([normDate("12/25/2026"), normDate("1/2/27"), normDate("2026-12-25T13:00:00Z"), normDate("2027-02-30"), normDate("soon"), normDate(null)],
     ["2026-12-25", "2027-01-02", "2026-12-25", "", "", ""], "date formats");
  // a row added on Dec 28 follows up on Jan 4, and the .ics spans the year end
  const q = await boot({ storage: { "ee-tracker-v1": { rows: [{ id: "a", company: "A", date: "2099-12-28", status: "Applied", since: "2099-12-28", fromDate: true }] } } });
  eq(q.B.st.rows[0].followUp, "2100-01-04", "follow-up across the year");
  click(q.$("ics-all"));
  const ev = checkIcs(await q.readBlob(q.downloads[0]));
  eq([ev[0]["DTSTART;VALUE=DATE"], ev[0]["DTEND;VALUE=DATE"]], ["21000104", "21000105"], "ics dates");
  noErrors(p); noErrors(q);
});

test("very old or odd backups restore without losing rows", async () => {
  const q = await boot();
  const input = q.$("imp");
  const restore = async text => { Object.defineProperty(input, "files", { value: [new q.w.File([text], "b.json")], configurable: true }); fire(q.w, input, "change"); await tick(20); };
  await restore(JSON.stringify({ rows: [
    { company: "No id", status: "Offer", date: "12/25/2026" },
    { id: "x", company: "Weird", status: "Waiting on HR", date: "2026-12-20T09:00:00Z", notes: "n" },
    { id: "x", company: "Same id twice", status: "interviewing" },
    "garbage", 42, null,
    { id: "y", company: "Ünïcödé \"quotes\" <tags> & co", status: "Applied", date: dayOffset(-2), followUp: "2027-13-40", interviews: "none", contacts: [null, { name: "Jo" }], history: [{ status: "Nope" }] },
  ] }));
  const rows = q.B.st.rows;
  eq(rows.length, 4, "every real row kept");
  eq(rows.map(r => r.status), ["Accepted :)", "Not applied", "Interview", "Applied"], "statuses mapped");
  eq(rows[1].notes, 'n (status was "Waiting on HR")', "unknown status kept in notes");
  eq([rows[0].date, rows[1].date], ["2026-12-25", "2026-12-20"], "old date formats read");
  assert(rows[0].id && rows[2].id !== "x", "ids made unique");
  eq([rows[3].followUp, rows[3].interviews, rows[3].contacts.map(c => c.name)], [dayOffset(5), [], ["Jo"]], "bad fields repaired");
  const inp = q.d.querySelector(`tr[data-row="${rows[3].id}"] input[data-f="company"]`);
  eq(inp.value, 'Ünïcödé "quotes" <tags> & co', "unicode and quotes round-trip in the table");
  // restoring over existing rows asks first; saying no changes nothing
  q.w.__confirmAnswer = false;
  await restore(JSON.stringify({ rows: [] }));
  eq(q.B.st.rows.length, 4, "kept after saying no");
  q.w.__confirmAnswer = true;
  for (const bad of ["", "{", "null", '{"rows": null}', '{"rows": "x"}', "[]"]) {
    await restore(bad);
    eq(q.$("toast-msg").textContent, "That file isn't a tracker backup", "rejected: " + bad);
    eq(q.B.st.rows.length, 4, "nothing changed after a bad file");
  }
  noErrors(q);
});

test("thousands of rows and jobs stay quick", async () => {
  const many = fixtureJobs();
  many.jobs = Array.from({ length: 3000 }, (_, i) => ({ ...many.jobs[0], id: "m" + i, company: "Co " + i, posted: nowS() - i }));
  const rows = Array.from({ length: 3000 }, (_, i) => ({ id: "r" + i, jobId: "m" + (i * 2), company: "Co " + i, date: dayOffset(-(i % 25)), status: i % 3 ? "Applied" : "Rejected", since: dayOffset(-(i % 25)), fromDate: true }));
  const t = Date.now();
  const p = await boot({ files: { "data/jobs.json": many }, storage: { "ee-tracker-v1": { rows } } });
  const t2 = Date.now();
  p.$("f-applied").checked = false; fire(p.w, p.$("f-applied"), "input");
  setVal(p.w, p.$("sort"), "tier", "input");
  p.B.renderTrack();
  const t3 = Date.now();
  assert(t2 - t < 20000 && t3 - t2 < 10000, `load ${t2 - t} ms, redraw ${t3 - t2} ms`);
  eq(p.d.querySelectorAll("tr[data-row]:not(.more)").length, 3000, "all rows drawn");
  eq(p.d.querySelector('[data-apply="m0"]').textContent.trim(), "In tracker ✓", "index finds rows");
  noErrors(p);
});

test("CSV cells that look like formulas are made safe", async () => {
  const p = await boot({ storage: { "ee-tracker-v1": { rows: [{ id: "a", company: "=HYPERLINK(\"http://x\")", role: "+1", notes: "@SUM(A1)", link: "-2+3", status: "Applied", date: dayOffset(-1) }] } } });
  click(p.$("csv"));
  const line = (await p.readBlob(p.downloads[0])).split("\r\n")[1];
  assert(line.startsWith(`"'=HYPERLINK(""http://x"")","'+1","'-2+3"`) && line.includes(`"'@SUM(A1)"`), line);
  noErrors(p);
});

test("sync edge cases: 403, deleted gist, hand-edited gist, big gist, two devices at once, bad token text", async () => {
  const gist = new FakeGist();
  const tok = { "ee-gist-token": gist.token };
  const A = await boot({ gist, storage: { ...tok, "ee-tracker-v1": { rows: [{ id: "r1", company: "Alpha" }, { id: "r2", company: "Bravo" }] } } });
  await tick(30);
  const B = await boot({ gist, storage: tok }); await tick(30);
  eq(B.B.st.rows.length, 2, "B synced");
  // both devices edit different rows and sync at the same moment
  await tick(5);
  setVal(A.w, A.d.querySelector('tr[data-row="r1"] input[data-f="notes"]'), "from A");
  setVal(B.w, B.d.querySelector('tr[data-row="r2"] input[data-f="notes"]'), "from B");
  await Promise.all([A.B.syncNow(), B.B.syncNow()]);
  await A.B.syncNow(); await B.B.syncNow();
  for (const D of [A, B]) eq(D.B.st.rows.map(r => r.notes).sort(), ["from A", "from B"], "both edits survive a clash");
  // someone edits the gist by hand and breaks it: it gets rewritten from this device
  const g = Object.values(gist.gists)[0];
  g.files["ee-tracker.json"].content = "{oops";
  eq(await A.B.syncNow(), "ok", "broken gist doesn't block sync");
  assert(JSON.parse(g.files["ee-tracker.json"].content).rows.length === 2, "gist repaired");
  // a gist over 1 MB comes back truncated and is read from its raw link
  const full = g.files["ee-tracker.json"].content;
  const origHandle = gist.handle.bind(gist);
  gist.raw = { "https://gist.githubusercontent.com/raw/big": full };
  gist.handle = (url, opts) => { const r = origHandle(url, opts); if ((opts.method || "GET") === "GET" && /\/gists\/g/.test(url)) for (const f of Object.values(r[1].files)) { f.truncated = true; f.content = full.slice(0, 50); f.raw_url = "https://gist.githubusercontent.com/raw/big"; } return r; };
  eq(await B.B.syncNow(), "ok", "truncated gist read via raw link");
  eq(B.B.st.rows.length, 2, "rows intact");
  gist.handle = origHandle;
  // the gist was deleted on GitHub: a new one is made
  delete gist.gists[g.id];
  eq(await A.B.syncNow(), "ok", "deleted gist recreated");
  eq(Object.keys(gist.gists).length, 1, "one new gist");
  eq(A.w.localStorage.getItem("ee-gist-id"), Object.keys(gist.gists)[0], "new id saved");
  // GitHub says 403 (no gist permission or rate limit)
  gist.handle = () => [403, { message: "rate limited" }];
  eq(await A.B.syncNow(), "error", "403");
  assert(A.$("sync-msg").textContent.includes("403"), "403 message: " + A.$("sync-msg").textContent);
  eq(A.B.st.rows.length, 2, "rows untouched after an error");
  gist.handle = origHandle;
  // pasted text that isn't a token
  A.$("tok").value = "my password 123"; click(A.$("tok-save"));
  assert(A.$("sync-msg").textContent.includes("doesn't look like a GitHub token"), "token check");
  eq(A.w.localStorage.getItem("ee-gist-token"), gist.token, "old token kept");
  noErrors(A); noErrors(B);
});

// ---------- run ----------
(async () => {
  let failed = 0;
  for (const t of tests) {
    try { await t.fn(); console.log("ok   " + t.name); }
    catch (e) { failed++; console.log("FAIL " + t.name + "\n     " + String(e.stack || e).split("\n").slice(0, 4).join("\n     ")); }
  }
  console.log(`\n${tests.length - failed} of ${tests.length} page tests passed`);
  process.exit(failed ? 1 : 0);
})();
