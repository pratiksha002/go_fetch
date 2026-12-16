"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const SKILLS = ["React", "Python", "JavaScript", "Node.js", "Machine Learning", "Java", "SQL", "TypeScript", "AWS", "MongoDB"];
const ST = { token: localStorage.getItem("gf_token"), user: null, items: [], total: 0, page: 1, loading: false,
  countries: [], f: { q: "", types: [], modes: [], countries: [], skills: [], min_pay: 0, sort: "match" } };

async function api(path, opt = {}) {
  const h = { ...(opt.body && !(opt.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
    ...(ST.token ? { Authorization: "Bearer " + ST.token } : {}) };
  const r = await fetch("/api" + path, { ...opt, headers: h,
    body: opt.body && !(opt.body instanceof FormData) ? JSON.stringify(opt.body) : opt.body });
  if (r.status === 401 && ST.token) { logout(); throw new Error("Your session has expired. Sign in again."); }
  if (r.status === 204) return null;
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Check the highlighted fields and try again.");
  return d;
}
function toast(m) { const t = $("#toast"); t.textContent = m; t.style.display = "block"; clearTimeout(toast.h); toast.h = setTimeout(() => t.style.display = "none", 2600); }
function logout() { localStorage.removeItem("gf_token"); ST.token = null; ST.user = null; location.hash = "#/login"; route(); }
const money = n => n == null ? "Pay not listed" : n >= 100000 ? `₹${(n / 100000).toFixed(1)}L /mo` : `₹${Math.round(n / 1000)}K /mo`;
const where = o => (o.mode || "Location not listed") + (o.city ? " • " + o.city : "");
const LEVEL = { intern: "Intern", entry: "Entry level", senior: "Senior", lead: "Lead" };
const EMPLOY = { full_time: "Full time", part_time: "Part time", contract: "Contract", internship: "Internship" };
const ELIG = { eligible: ["ok", "Eligible"], potentially_eligible: ["warn", "Potentially eligible"], requires_verification: ["q", "Requires verification"], not_eligible: ["no", "Not eligible"] };
const dl = d => d ? new Date(d).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "Not listed";
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

const theme = () => document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
const themeBtn = () => `<button class="theme" data-theme-toggle type="button" aria-label="Switch to ${theme() === "dark" ? "light" : "dark"} theme">${theme() === "dark" ? "☀ Light" : "☾ Dark"}</button>`;
function setTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  try { localStorage.setItem("gf_theme", t); } catch (_) {}
  document.querySelectorAll("[data-theme-toggle]").forEach(b => { b.textContent = t === "dark" ? "☀ Light" : "☾ Dark"; b.setAttribute("aria-label", `Switch to ${t === "dark" ? "light" : "dark"} theme`); });
}
document.addEventListener("click", e => { if (e.target.closest("[data-theme-toggle]")) setTheme(theme() === "dark" ? "light" : "dark"); });

function shell(inner, sidebar = "", cls = "") {
  const h = location.hash || "#/";
  const link = (p, t) => `<a href="${p}" class="${h === p ? "on" : ""}">${t}</a>`;
  $("#app").innerHTML = `<header class="top"><a class="brand" href="#/"><span class="mark">G</span><span><b>Go Fetch</b><small>Your Opportunity Hub</small></span></a>
  <button class="menu" id="menu">Menu</button>
  <nav id="nav">${link("#/", "Discover")}${link("#/saved", "Saved")}${link("#/tracker", "Tracker")}${link("#/profile", "Profile")}${link("#/settings", "Settings")}${ST.user && ST.user.is_admin ? link("#/admin", "Admin") : ""}<a href="#" id="out">Sign out</a>${themeBtn()}</nav></header>
  ${sidebar ? `<div class="shell">${sidebar}<main>${inner}</main></div>` : `<div class="page ${cls}">${inner}</div>`}`;
  $("#menu").onclick = () => $("#nav").classList.toggle("open");
  $("#out").onclick = e => { e.preventDefault(); logout(); };
}

/* ---------- auth ---------- */
function authPage(mode) {
  const reg = mode === "register";
  $("#app").innerHTML = `<form class="auth" id="af">${themeBtn()}<a class="brand" href="#/login" style="color:var(--text)"><span class="mark">G</span><b style="font-size:22px">Go Fetch</b></a>
  <h1>${reg ? "Create your account" : "Welcome back"}</h1>
  ${reg ? `<label>Full name<input name="full_name" autocomplete="name" required></label>` : ""}
  <label>Email<input name="email" type="email" autocomplete="email" required></label>
  <label>Password<input name="password" type="password" minlength="8" autocomplete="${reg ? "new-password" : "current-password"}" required></label>
  ${reg ? `<label style="display:flex;gap:8px;align-items:flex-start;font-weight:400"><input type="checkbox" name="consent" required style="margin-top:4px">I agree that Go Fetch may process my resume and profile to find and rank opportunities for me. I can delete my data at any time.</label>` : ""}
  <div class="err" id="err"></div><button class="btn pri" style="padding:10px">${reg ? "Create account" : "Sign in"}</button>
  <a href="#/${reg ? "login" : "register"}">${reg ? "I already have an account" : "New here? Create an account"}</a></form>`;
  $("#af").onsubmit = async e => {
    e.preventDefault(); const f = new FormData(e.target), body = Object.fromEntries(f);
    try {
      if (reg) { await api("/auth/register", { method: "POST", body: { ...body, consent: !!f.get("consent") } }); }
      const r = await api("/auth/login", { method: "POST", body: { email: body.email, password: body.password } });
      ST.token = r.token; ST.user = r.user; localStorage.setItem("gf_token", r.token);
      location.hash = reg ? "#/profile" : "#/"; route();
    } catch (x) { $("#err").textContent = x.message; }
  };
}

/* ---------- discover ---------- */
const sidebar = () => `<aside id="side"><div class="fh"><h2>Filters</h2><button class="link" id="clr">Clear</button></div>
 <div class="grp"><h4>Type</h4>${["Internship", "Hackathon", "Job"].map(t => `<label><input type="checkbox" data-f="types" value="${t}" ${ST.f.types.includes(t) ? "checked" : ""}>${t}s</label>`).join("")}</div>
 <div class="grp"><h4>Location</h4>${["Remote", "On-site", "Hybrid"].map(t => `<label><input type="checkbox" data-f="modes" value="${t}" ${ST.f.modes.includes(t) ? "checked" : ""}>${t}</label>`).join("")}</div>
 ${ST.countries.length ? `<div class="grp"><h4>Country</h4>${ST.countries.slice(0, 8).map(t => `<label><input type="checkbox" data-f="countries" value="${t}" ${ST.f.countries.includes(t) ? "checked" : ""}>${t}</label>`).join("")}</div>` : ""}
 <div class="grp"><h4>Minimum stipend: <span id="rv"></span></h4><input type="range" id="rng" min="0" max="100000" step="5000" value="${ST.f.min_pay}"><div class="ends"><span>₹0</span><span>₹100K+</span></div></div>
 <div class="grp"><h4>Skills</h4><div class="chips">${SKILLS.map(s => `<button class="chip" data-skill="${s}" aria-pressed="${ST.f.skills.includes(s)}">${s}</button>`).join("")}</div></div>
 <button class="btn fbtn pri" id="done" style="width:100%;margin-top:10px">Show results</button></aside>`;

function card(o) {
  const m = o.match, e = ELIG[m.eligibility.status];
  return `<article class="card k-${o.type}"><div class="cb" data-open="${o.id}" tabindex="0" role="button">
  <div class="row1"><h3>${esc(o.title)}</h3><div class="score">${m.score}%<small>match</small></div></div>
  <div class="co">${esc(o.company)}</div>
  <div class="badges"><span class="b t">${o.type}</span><span class="b m">${esc(where(o))}</span><span class="b p">${money(o.pay_monthly)}</span><span class="b ${e[0]}">${e[1]}</span>${LEVEL[o.level] && o.level !== "intern" ? `<span class="b q">${LEVEL[o.level]}</span>` : ""}</div>
  <p class="desc">${esc(o.description || "No description provided by the source.")}</p>
  <div class="tags">${o.skills.slice(0, 5).map(s => `<span class="tag ${m.matching_skills.includes(s) ? "have" : ""}">${esc(s)}</span>`).join("")}</div>
  <div class="meta"><span>Deadline: ${dl(o.deadline)}</span>${o.duration ? `<span>${esc(o.duration)}</span>` : ""}</div></div>
  <div class="cf"><span>${o.attribution ? `<a class="attr" href="${esc(o.attribution.url)}" target="_blank" rel="noopener noreferrer">${esc(o.attribution.label)}</a>` : `via ${esc(o.source_name || "source")}`} ${o.is_sample ? '<span class="sample">sample</span>' : ""}</span>
  <span><button class="save" data-save="${o.id}" aria-pressed="${o.saved}">${o.saved ? "Saved" : "Save"}</button>
  <a class="apply" href="${esc(o.apply_url || "#")}" target="_blank" rel="noopener noreferrer" data-apply="${o.id}">Apply Now</a></span></div></article>`;
}

async function loadList(reset = true) {
  if (reset) { ST.page = 1; ST.items = []; }
  ST.loading = true; paintList();
  const f = ST.f, p = new URLSearchParams({ q: f.q, sort: f.sort, min_pay: f.min_pay, page: ST.page, page_size: 12 });
  ["types", "modes", "countries", "skills"].forEach(k => f[k].forEach(v => p.append(k, v)));
  try { const d = await api("/opportunities?" + p); ST.items = ST.items.concat(d.items); ST.total = d.total; ST.priority = d.priority_country || ""; ST.err = null; }
  catch (x) { ST.err = x.message; }
  ST.loading = false; paintList();
}
function paintList() {
  const g = $("#grid"); if (!g) return;
  if ($("#count")) $("#count").innerHTML = ST.loading && !ST.items.length ? "Loading opportunities..." : `Showing <b>${ST.total}</b> opportunities${ST.priority ? ` · <span class="note2">${esc(ST.priority)} first</span>` : ""}`;
  if ($("#rv")) $("#rv").textContent = ST.f.min_pay ? `₹${ST.f.min_pay / 1000}K+` : "Any";
  if ($("#credit")) $("#credit").innerHTML = ST.items.some(i => i.attribution) ? 'Some listings are provided by <a href="https://www.adzuna.in/" target="_blank" rel="noopener noreferrer">The Adzuna API</a>.' : "";
  g.innerHTML = ST.err ? `<div class="empty"><b>We couldn't load opportunities.</b><br>${esc(ST.err)}<br><button class="btn" id="retry">Try again</button></div>`
    : ST.items.length ? ST.items.map(card).join("") + (ST.items.length < ST.total ? `<div class="note"><button class="btn" id="more">Show more</button></div>` : "")
    : ST.loading ? "" : `<div class="empty"><b>No opportunities match these filters.</b><br>Clear a filter, or add sources in the admin API so Go Fetch can discover more.</div>`;
}
async function discover() {
  try { ST.countries = (await api("/opportunities/facets")).countries; } catch (_) { ST.countries = []; }
  shell(`<div id="banner"></div><div class="search"><span>🔍</span><input id="q" placeholder="Search opportunities, companies, skills..." value="${esc(ST.f.q)}" aria-label="Search"></div>
  <div class="bar"><span id="count"></span><span><button class="btn fbtn" id="openf">Filters</button>
  <select id="sort" aria-label="Sort">${[["match", "Best match"], ["new", "Recently added"], ["deadline", "Deadline approaching"], ["pay", "Highest stipend"]].map(([v, t]) => `<option value="${v}" ${ST.f.sort === v ? "selected" : ""}>${t}</option>`).join("")}</select></span></div>
  <div class="grid" id="grid"></div><p id="credit" style="color:var(--muted);font-size:12.5px;margin-top:18px"></p>`, sidebar());
  api("/profile").then(d => { if (!(d.profile.skills || []).length && $("#banner")) $("#banner").innerHTML = `<div class="banner">Add your resume so match scores reflect you. <a href="#/profile">Set up your profile</a></div>`; }).catch(() => {});
  $("#q").oninput = debounce(e => { ST.f.q = e.target.value; loadList(); }, 300);
  $("#sort").onchange = e => { ST.f.sort = e.target.value; loadList(); };
  $("#rng").oninput = debounce(e => { ST.f.min_pay = +e.target.value; loadList(); }, 250);
  $("#rng").addEventListener("input", e => $("#rv").textContent = +e.target.value ? `₹${e.target.value / 1000}K+` : "Any");
  $("#clr").onclick = () => { ST.f = { q: "", types: [], modes: [], countries: [], skills: [], min_pay: 0, sort: ST.f.sort }; discover(); };
  $("#openf").onclick = () => $("#side").classList.add("open"); $("#done").onclick = () => $("#side").classList.remove("open");
  document.querySelectorAll("[data-f]").forEach(c => c.onchange = () => { const a = ST.f[c.dataset.f]; c.checked ? a.push(c.value) : a.splice(a.indexOf(c.value), 1); loadList(); });
  document.querySelectorAll("[data-skill]").forEach(c => c.onclick = () => { const a = ST.f.skills, s = c.dataset.skill; a.includes(s) ? a.splice(a.indexOf(s), 1) : a.push(s); c.setAttribute("aria-pressed", a.includes(s)); loadList(); });
  loadList();
}

/* ---------- detail modal + shared card actions ---------- */
function openDetail(o) {
  const m = o.match, e = ELIG[m.eligibility.status], c = { Internship: "var(--blue)", Hackathon: "var(--orange)", Job: "var(--green)" }[o.type];
  const bars = Object.entries({ K: "Skills", R: "Role", P: "Projects", E: "Education", L: "Preferences" }).map(([k, t]) => `<span>${t}</span><div class="bar1"><i style="width:${m.components[k]}%"></i></div><span>${m.components[k]}</span>`).join("");
  $("#modal").style.setProperty("--c", c);
  $("#modal").innerHTML = `<div class="row1"><div><h2>${esc(o.title)}</h2><p>${esc(o.company)} · ${esc(where(o))}</p></div><button class="btn" data-x>Close</button></div>
  <div class="badges" style="margin-top:12px"><span class="b p">${money(o.pay_monthly)}</span><span class="b ${e[0]}">${e[1]}</span><span class="b p">${m.score}% match</span></div>
  <h4>About this role</h4><p style="white-space:pre-line">${esc((o.description || "No description provided by the source.").slice(0, 1500))}</p>
  <h4>Required skills</h4><div class="tags">${o.skills.map(s => `<span class="tag ${m.matching_skills.includes(s) ? "have" : ""}">${esc(s)}</span>`).join("") || "<p>None listed.</p>"}</div>
  ${(o.preferred_skills || []).length ? `<h4>Nice to have</h4><div class="tags">${o.preferred_skills.map(s => `<span class="tag ${m.preferred_matching.includes(s) ? "have" : ""}">${esc(s)}</span>`).join("")}</div>` : ""}
  ${(m.related_skills || []).length ? `<h4>Close matches</h4><p>${m.related_skills.map(esc).join(", ")}</p>` : ""}
  ${(() => { const f = [LEVEL[o.level], EMPLOY[o.employment_type], o.min_experience ? `${o.min_experience}+ years experience` : (o.min_experience === 0 ? "Freshers welcome" : ""), (o.grad_years || []).length ? `Graduating ${o.grad_years.join(", ")}` : "", (o.degree_required || []).length ? `${o.degree_required[0][0].toUpperCase() + o.degree_required[0].slice(1)}'s degree` : ""].filter(Boolean); return f.length ? `<h4>Requirements we found</h4><p>${f.map(esc).join(" · ")}</p>` : ""; })()}
  <h4>Why it matches</h4><p>${esc(m.explanation)}</p>
  ${m.concerns.length ? `<h4>Things to check</h4><p>${m.concerns.map(esc).join(" ")}</p>` : ""}
  <h4>Score breakdown</h4><div class="bars">${bars}</div>
  <h4>Our take</h4><p>${esc(m.recommendation)} This is guidance, not a guarantee of eligibility or selection.</p>
  <p style="margin-top:8px">Deadline: ${dl(o.deadline)} · Last checked ${dl(o.last_verified)}</p>
  <div class="acts"><button class="btn" data-save="${o.id}" aria-pressed="${o.saved}">${o.saved ? "Saved" : "Save opportunity"}</button>
  <button class="btn" data-track="${o.id}">Mark as applied</button><button class="btn" data-fb="${o.id}:irrelevant">Not relevant</button><button class="btn" data-fb="${o.id}:hide_company">Hide company</button>
  <a class="apply" href="${esc(o.apply_url || "#")}" target="_blank" rel="noopener noreferrer">Apply Now</a></div>`;
  $("#scrim").classList.add("on");
}
document.addEventListener("click", async e => {
  const t = e.target.closest("[data-open],[data-save],[data-track],[data-fb],[data-x],#more,#retry,#scrim");
  if (!t) return;
  const find = id => ST.items.find(i => i.id == id);
  try {
    if (t.id === "scrim") { if (e.target === t) t.classList.remove("on"); return; }
    if (t.dataset.x !== undefined) return $("#scrim").classList.remove("on");
    if (t.id === "more") { ST.page++; return loadList(false); }
    if (t.id === "retry") return loadList();
    if (t.dataset.open) return openDetail(find(t.dataset.open));
    if (t.dataset.save) {
      const o = find(t.dataset.save), on = !o.saved;
      await api(on ? "/saved-jobs" : "/saved-jobs/" + o.id, on ? { method: "POST", body: { opportunity_id: o.id } } : { method: "DELETE" });
      o.saved = on; toast(on ? "Saved" : "Removed from saved");
      if (location.hash === "#/saved" && !on) ST.items = ST.items.filter(i => i.id !== o.id);
      if (location.hash === "#/saved") savedPage(); else paintList(); if ($("#scrim").classList.contains("on")) openDetail(o);
    }
    if (t.dataset.track) { await api("/applications", { method: "POST", body: { opportunity_id: +t.dataset.track, status: "applied" } }); toast("Added to your tracker as applied"); }
    if (t.dataset.fb) { const [id, kind] = t.dataset.fb.split(":"); await api("/feedback", { method: "POST", body: { opportunity_id: +id, kind } }); toast("Got it. We'll show fewer like this."); $("#scrim").classList.remove("on"); loadList(); }
  } catch (x) { toast(x.message); }
});
document.addEventListener("keydown", e => { if (e.key === "Escape") $("#scrim")?.classList.remove("on"); if (e.key === "Enter" && e.target.dataset?.open) e.target.click(); });

/* ---------- saved / tracker ---------- */
async function savedPage() {
  shell(`<h1>Saved</h1><p>Opportunities you bookmarked. Closed listings are removed automatically.</p><div class="grid" id="grid"></div>`, "<span></span>");
  $(".shell").style.gridTemplateColumns = "1fr";
  try { ST.items = (await api("/saved-jobs")).items; ST.total = ST.items.length; ST.err = null; } catch (x) { ST.err = x.message; }
  paintList(); $("#count")?.remove(); if (!ST.items.length && !ST.err) $("#grid").innerHTML = `<div class="empty"><b>Nothing saved yet.</b><br>Save an opportunity from Discover and it will show up here.</div>`;
}
async function trackerPage() {
  shell(`<h1>Application tracker</h1><p>Move each application through your pipeline.</p><div class="kan" id="kan">Loading...</div>`);
  try {
    const d = await api("/applications");
    if (!$("#kan")) return;
    $("#kan").innerHTML = d.statuses.map(s => `<div class="col"><h3>${s[0].toUpperCase() + s.slice(1)}</h3>${d.items.filter(i => i.status === s).map(i => `<div class="mini"><b>${esc(i.opportunity.title)}</b><br>${esc(i.opportunity.company)}
      <select data-st="${i.opportunity.id}">${d.statuses.map(x => `<option ${x === s ? "selected" : ""}>${x}</option>`).join("")}</select></div>`).join("") || '<span style="color:var(--muted);font-size:13px">Empty</span>'}</div>`).join("");
    document.querySelectorAll("[data-st]").forEach(el => el.onchange = async () => { await api("/applications", { method: "POST", body: { opportunity_id: +el.dataset.st, status: el.value } }); toast("Status updated"); trackerPage(); });
  } catch (x) { $("#kan").textContent = x.message; }
}

/* ---------- profile ---------- */
async function profilePage() {
  shell(`<h1>Your profile</h1><p>Upload a resume and review what we read. Everything is editable, and your edits always win.</p><div id="pp">Loading...</div>`);
  let d; try { d = await api("/profile"); } catch (x) { if ($("#pp")) $("#pp").textContent = x.message; return; }
  if (!$("#pp")) return;
  const p = d.profile, sk = p.skills || [], L = p.links || {};
  $("#pp").innerHTML = `<div class="panel"><h2>Resume or CV</h2><form id="up" class="f"><input type="file" name="file" accept=".pdf,.docx" required><button class="btn pri">Upload and read it</button></form>
  <p style="color:var(--muted);margin:10px 0 0">PDF or DOCX, up to 5 MB. ${d.documents.map(x => `<span class="b q">${esc(x.filename)}</span> <button class="link" data-del="${x.id}">remove</button>`).join(" ") || "No documents yet."}</p></div>
  <div class="panel"><h2>About you</h2><div class="f">
  <label>Degree<input id="degree" value="${esc(p.degree)}"></label><label>Specialization<input id="specialization" value="${esc(p.specialization)}"></label>
  <label>Graduation year<input id="grad_year" type="number" value="${esc(p.grad_year)}"></label><label>Years of experience<input id="experience_years" type="number" step="0.5" value="${esc(p.experience_years)}"></label>
  <label>Country<input id="country" value="${esc(p.country)}"></label><label>Work authorization<select id="work_auth"><option value="">Not specified</option><option value="authorized" ${p.work_auth === "authorized" ? "selected" : ""}>Authorized to work in my country</option><option value="needs_sponsorship" ${p.work_auth === "needs_sponsorship" ? "selected" : ""}>Need sponsorship</option></select></label>
  <label>GitHub<input id="github" value="${esc(L.github)}"></label><label>LinkedIn<input id="linkedin" value="${esc(L.linkedin)}"></label><label>Portfolio<input id="portfolio" value="${esc(L.portfolio)}"></label></div></div>
  <div class="panel"><h2>Skills</h2><div class="chips" id="sk">${sk.map(s => `<button class="chip" data-rm="${esc(s.name)}" title="${s.origin === "stated" ? "Found in your resume or added by you" : "Inferred"}. Click to remove">${esc(s.name)} ✕</button>`).join("") || "No skills yet."}</div>
  <div class="f" style="margin-top:12px"><input id="newsk" placeholder="Add a skill, then press Enter"></div></div>
  <div class="panel"><h2>Projects found</h2>${(p.projects || []).map(x => `<p><b>${esc(x.title)}</b> <span style="color:var(--muted)">${(x.tech || []).map(esc).join(", ")}</span></p>`).join("") || "<p style='color:var(--muted)'>None found yet.</p>"}</div>
  <button class="btn pri" id="savep" style="padding:10px 20px">Save profile</button>`;
  let skills = sk.slice();
  const read = () => { const v = i => $("#" + i).value.trim(); return { ...p, degree: v("degree"), specialization: v("specialization"), country: v("country"), work_auth: v("work_auth") || null,
    grad_year: v("grad_year") ? +v("grad_year") : null, experience_years: v("experience_years") ? +v("experience_years") : null,
    links: { github: v("github"), linkedin: v("linkedin"), portfolio: v("portfolio") }, skills }; };
  $("#up").onsubmit = async e => { e.preventDefault(); try { await api("/profile/documents", { method: "POST", body: new FormData(e.target) }); await api("/profile/analyze", { method: "POST" }); toast("Resume read. Review the details below."); profilePage(); } catch (x) { toast(x.message); } };
  document.querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { await api("/profile/documents/" + b.dataset.del, { method: "DELETE" }); profilePage(); });
  $("#sk").onclick = e => { const c = e.target.closest("[data-rm]"); if (c) { skills = skills.filter(s => s.name !== c.dataset.rm); c.remove(); } };
  $("#newsk").onkeydown = e => { if (e.key === "Enter" && e.target.value.trim()) { skills.push({ name: e.target.value.trim(), origin: "stated" }); $("#sk").insertAdjacentHTML("beforeend", ` <button class="chip" data-rm="${esc(e.target.value.trim())}">${esc(e.target.value.trim())} ✕</button>`); e.target.value = ""; } };
  $("#savep").onclick = async () => { try { await api("/profile", { method: "PUT", body: { data: read() } }); toast("Profile saved"); } catch (x) { toast(x.message); } };
}

/* ---------- settings ---------- */
const opts = (key, list, sel) => `<div class="opts">${list.map(v => `<label class="opt"><input type="checkbox" data-pk="${key}" value="${v}" ${(sel || []).includes(v) ? "checked" : ""}>${v}</label>`).join("")}</div>`;
async function settingsPage() {
  shell(`<h1>Settings</h1><p>Tell us what to look for and when to email you.</p><div id="sp">Loading...</div>`);
  let pr; try { pr = (await api("/preferences")).preferences; } catch (x) { if ($("#sp")) $("#sp").textContent = x.message; return; }
  if (!$("#sp")) return;
  const n = { daily: true, paused: false, hour: 8, max_items: 15, min_score: 35, ...(pr.notifications || {}) };
  let st = { delivers: false, provider: "log", to: "", last_digest: null }; try { st = await api("/notifications/status"); } catch (_) {}
  const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Kolkata";
  let countries = []; try { countries = (await api("/opportunities/facets")).countries.slice(0, 8); } catch (_) {}
  $("#sp").innerHTML = `<div class="panel"><h2>What you're looking for</h2>
  <div class="sg"><b>Opportunity types</b>${opts("types", ["Internship", "Hackathon", "Job"], pr.types)}</div>
  <div class="sg"><b>Work style</b>${opts("modes", ["Remote", "Hybrid", "On-site"], pr.modes)}</div>
  <div class="sg"><b>Home country</b><small>Roles here are listed first. Other countries are still shown, just after.</small>
    <select id="home" class="solo">${[...new Set(["India", ...countries, ...(pr.home_country ? [pr.home_country] : [])])].map(c => `<option value="${esc(c)}" ${(("home_country" in pr ? pr.home_country : "India") === c) ? "selected" : ""}>${esc(c)}</option>`).join("")}<option value="" ${"home_country" in pr && !pr.home_country ? "selected" : ""}>No priority</option></select></div>
  ${countries.length ? `<div class="sg"><b>Countries</b><small>Roles outside these countries rank lower.</small>${opts("countries", countries, pr.countries)}</div>` : ""}
  <div class="two"><label>Minimum stipend per month (₹)<input id="ms" type="number" min="0" step="1000" placeholder="No minimum" value="${esc(pr.min_stipend || "")}"></label>
  <label>Roles you want<input id="roles" placeholder="e.g. Data Analyst, ML Engineer" value="${esc((pr.roles || []).join(", "))}"></label></div></div>
  <div class="panel"><h2>Email</h2>
  <div class="mailstat ${st.delivers ? "good" : "warn"}">${st.delivers ? `Digests are sent to <b>${esc(st.to)}</b> through ${st.provider === "smtp" ? "your mail account (SMTP)" : "Resend"}.` : `Email delivery isn't set up yet, so digests are only written to the server log and nothing reaches your inbox. Follow “Receiving emails” in the README, then restart.`}
    ${st.last_digest ? `<br><small>Last scheduled digest: ${esc(st.last_digest.date)} · ${esc(st.last_digest.status)}${st.last_digest.items ? `, ${st.last_digest.items} listings` : ""}${st.last_digest.error ? ` · ${esc(st.last_digest.error)}` : ""}</small>` : ""}</div>
  <label class="sw"><span><b>Daily digest</b><small>The new listings that match you since your last email, best first.</small></span><input type="checkbox" id="daily" ${n.daily !== false ? "checked" : ""}></label>
  <label class="sw"><span><b>Pause all emails</b><small>Turn off every email until you switch this back.</small></span><input type="checkbox" id="paused" ${n.paused ? "checked" : ""}></label>
  <div class="two"><label>Send at<select id="hour">${[...Array(24).keys()].map(h => `<option value="${h}" ${h == n.hour ? "selected" : ""}>${String(h).padStart(2, "0")}:00</option>`).join("")}</select><small style="color:var(--muted);font-weight:400">In your time zone: ${esc(TZ)}</small></label>
  <label>Most listings per email<input id="maxitems" type="number" min="1" max="50" value="${esc(n.max_items || 15)}"></label>
  <label>Only matches of at least<select id="minscore">${[[0, "Any match"], [30, "30%"], [40, "40%"], [50, "50%"], [60, "60%"], [70, "70%"]].map(([v, t]) => `<option value="${v}" ${+n.min_score === v ? "selected" : ""}>${t}</option>`).join("")}</select><small style="color:var(--muted);font-weight:400">Needs a profile with skills to judge matches.</small></label></div>
  <div class="acts"><button class="btn" id="testmail">Send a test email</button><button class="btn" id="dig">Send a sample digest now</button></div>
  <div id="mailmsg" role="status" style="margin-top:10px;font-weight:600"></div></div>
  <div class="panel danger"><h2>Delete account</h2><p style="color:var(--muted);margin:0 0 12px">Permanently removes your account, resume and saved data.</p><button class="btn" id="del" style="color:var(--red);border-color:var(--red)">Delete my account</button></div>
  <div class="savebar"><span id="dirty" style="margin-right:auto;color:var(--muted)">Changes are saved when you press Save.</span><button class="btn pri" id="sv" style="padding:10px 24px">Save settings</button></div>`;
  $("#sp").oninput = $("#sp").onchange = () => { $("#dirty").textContent = "You have unsaved changes."; };
  $("#sv").onclick = async () => { const pk = k => [...document.querySelectorAll(`[data-pk=${k}]:checked`)].map(c => c.value);
    try { await api("/preferences", { method: "PUT", body: { data: { types: pk("types"), modes: pk("modes"), countries: pk("countries"), home_country: $("#home").value, min_stipend: +$("#ms").value || 0, roles: $("#roles").value.split(",").map(s => s.trim()).filter(Boolean) } } });
      await api("/notifications/preferences", { method: "PUT", body: { daily: $("#daily").checked, paused: $("#paused").checked, hour: +$("#hour").value, timezone: TZ, max_items: Math.max(1, Math.min(50, +$("#maxitems").value || 15)), min_score: +$("#minscore").value } });
      $("#dirty").textContent = "Saved."; toast("Settings saved"); } catch (x) { toast(x.message); } };
  const say = (t, ok) => { $("#mailmsg").style.color = ok ? "var(--green-x)" : "var(--red-x)"; $("#mailmsg").textContent = t; };
  $("#testmail").onclick = async e => { e.target.disabled = true; say("Sending...", true); try { const r = await api("/notifications/test", { method: "POST" }); r.ok ? say(`Test email sent to ${r.to}. Check your inbox, and your spam folder if it isn't there.`, true) : say(r.error, false); } catch (x) { say(x.message, false); } e.target.disabled = false; };
  $("#dig").onclick = async e => { e.target.disabled = true; say("Sending...", true); try { const r = await api("/notifications/send-digest", { method: "POST" });
    if (r.error) say(r.error, false); else if (!r.sent) say(r.skipped === "no new matches" ? "No matching listings from the last 7 days to send. Check your profile skills and minimum match." : (r.skipped || "Nothing to send."), false);
    else say(r.note || `Sample digest sent to ${r.to} with ${r.sent} listings.`, !r.note); } catch (x) { say(x.message, false); } e.target.disabled = false; };
  $("#del").onclick = async () => { if (confirm("This permanently deletes your account, resume and saved data. Continue?")) { await api("/me", { method: "DELETE" }); logout(); } };
}

/* ---------- admin ---------- */
const utc = s => s ? new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : s + "Z") : null;
function ago(s) {
  const d = utc(s); if (!d) return "never";
  const m = Math.round((Date.now() - d) / 60000);
  if (m < -1) { const f = -m; return f < 60 ? `in ${f} min` : f < 1440 ? `in ${Math.round(f / 60)} h` : `in ${Math.round(f / 1440)} d`; }
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
}
const HEALTH = { ok: ["ok", "Healthy"], failing: ["no", "Failing"], new: ["q", "Not run yet"], pending: ["warn", "Needs approval"], paused: ["warn", "Paused (cap reached)"], rejected: ["no", "Rejected"], disabled: ["q", "Disabled"] };
async function adminPage() {
  shell(`<h1>Admin</h1><p>Where jobs come from, whether each source is working, and what the paid ones have used.</p><div id="ad">Loading...</div>`, "", "wide");
  let d, runs;
  let qual; try { [d, runs, qual] = await Promise.all([api("/admin/overview"), api("/admin/runs?limit=12"), api("/admin/quality")]); }
  catch (x) { if ($("#ad")) $("#ad").innerHTML = `<div class="panel"><b>${esc(x.message)}</b><p style="color:var(--muted)">Admin screens need your email in <code>ADMIN_EMAILS</code> in the <code>.env</code> file, then a restart.</p></div>`; return; }
  if (!$("#ad")) return;
  const name = Object.fromEntries(d.sources.map(s => [s.id, s.company])), cfg = Object.fromEntries(d.sources.map(s => [s.id, s.config || {}]));
  const sum = Object.entries(d.summary).map(([k, v]) => `<span class="b ${(HEALTH[k] || ["q"])[0]}">${v} ${(HEALTH[k] || [0, k])[1].toLowerCase()}</span>`).join(" ");
  const usage = d.usage.length ? d.usage.map(u => `<div class="usage"><b>${esc(u.provider)}</b> <span>${u.requests} requests, ${u.fetched} jobs fetched${u.credit_cap != null ? `, <b>${u.credits}</b> of ${u.credit_cap} credits used (${u.credits_remaining} left)` : ""}${u.estimated_cost_usd != null ? ` (worth about $${u.estimated_cost_usd} at paid prices; free on the free plan)` : ""}</span></div>`).join("") : '<p style="color:var(--muted);margin:0">No usage yet this month.</p>';
  const rows = d.sources.map(s => {
    const h = HEALTH[s.approval !== "approved" ? s.approval : (!s.enabled ? "disabled" : s.health)] || HEALTH.new, r = s.last_run;
    const acts = [`<button class="btn" data-a="sync:${s.id}">Sync now</button>`];
    if (s.approval === "pending") acts.push(`<button class="btn pri" data-a="approve:${s.id}">Approve</button>`, `<button class="btn" data-a="reject:${s.id}">Reject</button>`);
    else acts.push(s.health === "failing" ? `<button class="btn" data-a="retry:${s.id}">Retry</button>` : "", `<button class="btn" data-a="toggle:${s.id}:${s.enabled}">${s.enabled ? "Disable" : "Enable"}</button>`);
    return `<tr><td><b>${esc(s.company)}</b><br><small>${esc(s.provider)}${s.source_type === "query" ? " · search" : ""}</small></td>
      <td><span class="b ${h[0]}">${h[1]}</span>${s.consecutive_failures ? `<br><small>${s.consecutive_failures} failure${s.consecutive_failures > 1 ? "s" : ""} in a row</small>` : ""}</td>
      <td>${r ? `${r.fetched} fetched<br><small>${r.created} new · ${r.closed} closed</small>` : "—"}</td>
      <td>${ago(s.last_success)}<br><small>next ${s.next_sync ? ago(s.next_sync) : "when due"}</small></td>
      <td class="err">${s.last_error ? `<span title="${esc(s.last_error)}">${esc(s.last_error.slice(0, 90))}</span>` : ""}</td>
      <td class="sched"><select data-f="${s.id}" aria-label="How often">${[[6, "Every 6 hours"], [12, "Every 12 hours"], [24, "Daily"], [48, "Every 2 days"], [72, "Every 3 days"], [168, "Weekly"]].map(([h, t]) => `<option value="${h}" ${h === s.frequency_hours ? "selected" : ""}>${t}</option>`).join("")}${[6, 12, 24, 48, 72, 168].includes(s.frequency_hours) ? "" : `<option value="${s.frequency_hours}" selected>Every ${s.frequency_hours} h</option>`}</select>
      ${s.provider === "theirstack" ? `<br><label class="mini2">Max jobs per run <input type="number" min="1" max="100" data-m="${s.id}" value="${s.config.max_results || 100}"></label>` : ""}</td><td class="acts2">${acts.join(" ")}</td></tr>`;
  }).join("");
  const list = (a, empty) => a.length ? a.map(x => `<div class="usage"><b>${esc(x.name)}</b> <span>${x.count}</span></div>`).join("") : `<p style="color:var(--muted);margin:0">${empty}</p>`;
  $("#ad").innerHTML = `<div class="panel"><h2>Sources ${sum}</h2><div class="scrollx"><table class="tbl"><thead><tr><th>Source</th><th>Health</th><th>Last sync</th><th>Updated</th><th>Problem</th><th>Schedule</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="acts"><button class="btn pri" data-a="syncdue">Sync everything due</button><button class="btn" data-a="discover">Look for new company boards</button></div></div>
  <div class="two"><div class="panel"><h2>Usage this month</h2><p style="color:var(--muted);margin:-4px 0 8px;font-size:13px">Requests and jobs fetched per provider. Only providers with a credit cap are metered.</p>${usage}</div>
  <div class="panel"><h2>Where ${d.counts.open_listings} open listings come from</h2><p style="color:var(--muted);margin:-4px 0 8px;font-size:13px">Matching model has processed ${d.counts.embedded} of ${d.counts.open_listings} listings${d.counts.embedded < d.counts.open_listings ? "; the rest use simpler keyword matching until it catches up" : ""}.</p>${list(d.counts.by_provider, "No listings yet.")}<h4 style="margin:14px 0 6px">Original site (when a provider says)</h4>${list(d.counts.by_origin, "No origin data yet. It appears once an aggregator such as TheirStack returns listings.")}</div></div>
  <div class="panel"><h2>Listing data quality</h2><p style="color:var(--muted);margin:-4px 0 10px;font-size:13px">How much the app could read from ${qual.total} open listings. Higher means better matching and eligibility checks.</p>
    <div class="two"><div>${[["with_skills", "Has required skills"], ["with_3plus_skills", "Has 3 or more skills"], ["with_nice_to_have", "Separates nice-to-have skills"], ["with_experience", "Experience requirement found"], ["with_grad_years", "Graduation years found"], ["with_degree", "Degree requirement found"], ["with_level", "Seniority level found"]].map(([k, t]) => `<div class="qrow"><span>${t}</span><div class="bar1"><i style="width:${qual.percent[k]}%"></i></div><b>${qual.percent[k]}%</b></div>`).join("")}</div>
    <div><b>By level</b><div class="chips" style="margin:6px 0 12px">${Object.entries(qual.by_level).map(([k, v]) => `<span class="chip">${esc(k)}: ${v}</span>`).join("")}</div>
    <b>Short or missing description</b> <span class="b q">${qual.short_or_missing_description}</span>
    <h4 style="margin:14px 0 6px">Skills the app doesn't know yet</h4>${qual.suggested_skills.length ? `<div class="chips">${qual.suggested_skills.map(x => `<span class="chip">${esc(x.term)} ×${x.count}</span>`).join("")}</div><p style="color:var(--muted);font-size:12.5px;margin:6px 0 0">Frequent terms that follow “experience with”. Tell me which to add.</p>` : '<p style="color:var(--muted);margin:0">None found yet.</p>'}</div></div>
    <div class="acts"><button class="btn" data-a="reanalyze">Re-read all listings</button></div></div>
  <div class="panel"><h2>Recent syncs</h2>${runs.items.length ? runs.items.map(r => `<div class="usage"><span><b>${esc(name[r.source_id] || "Source " + r.source_id)}</b> · ${ago(r.started_at)}</span><span><span class="b ${r.status === "ok" ? "ok" : "no"}">${r.status}</span> ${r.fetched} fetched, ${r.created} new${r.error ? ` · <small title="${esc(r.error)}">${esc(r.error.slice(0, 60))}</small>` : ""}</span></div>`).join("") : '<p style="color:var(--muted);margin:0">Nothing has run yet.</p>'}</div>`;
  $("#ad").onchange = async e => {
    const t = e.target;
    try {
      if (t.dataset.f) { await api(`/admin/sources/${t.dataset.f}`, { method: "PATCH", body: { frequency_hours: +t.value } }); toast("Schedule saved"); }
      else if (t.dataset.m) { const n = Math.max(1, Math.min(100, +t.value || 1)); await api(`/admin/sources/${t.dataset.m}`, { method: "PATCH", body: { config: { ...cfg[t.dataset.m], max_results: n } } }); cfg[t.dataset.m].max_results = n; toast(`Max ${n} jobs per run saved`); }
    } catch (x) { toast(x.message); }
  };
  $("#ad").onclick = async e => {
    const b = e.target.closest("[data-a]"); if (!b) return;
    const [act, id, en] = b.dataset.a.split(":"); b.disabled = true; const old = b.textContent; b.textContent = "Working...";
    try {
      if (act === "sync" || act === "retry") { const r = await api(`/admin/sources/${id}/${act}`, { method: "POST" }); toast(r.ok ? `Done: ${r.fetched} jobs fetched, ${r.created} new` : `Failed: ${r.error}`); }
      else if (act === "approve" || act === "reject") { await api(`/admin/sources/${id}/${act}`, { method: "POST" }); toast(act === "approve" ? "Approved. It will sync soon." : "Rejected"); }
      else if (act === "toggle") { await api(`/admin/sources/${id}`, { method: "PATCH", body: { enabled: en !== "true" } }); toast(en === "true" ? "Disabled" : "Enabled"); }
      else if (act === "syncdue") { const r = await api("/admin/sync-due", { method: "POST" }); toast(`Synced ${r.results.length} sources`); }
      else if (act === "reanalyze") { const r = await api("/admin/reanalyze", { method: "POST" }); toast(`Re-read ${r.analysed} listings; ${r.changed} changed`); }
      else if (act === "discover") { const r = await api("/admin/discovery/run", { method: "POST" }); toast(`Found ${r.candidates} candidate boards; added ${r.registered.length + r.pending.length}`); }
    } catch (x) { toast(x.message); }
    adminPage();
  };
}

async function route() {
  if (ST.token && !ST.user) { try { ST.user = await api("/me"); } catch (_) { return; } }
  const h = location.hash || "#/";
  if (!ST.token && h !== "#/register") return authPage("login");
  if (h === "#/register") return authPage("register");
  if (h === "#/login") { location.hash = "#/"; return; }
  ({ "#/saved": savedPage, "#/tracker": trackerPage, "#/profile": profilePage, "#/settings": settingsPage, "#/admin": adminPage }[h] || discover)();
}
window.addEventListener("hashchange", route);
document.body.insertAdjacentHTML("beforeend", `<div class="scrim" id="scrim"><div class="modal" id="modal" role="dialog" aria-modal="true"></div></div>`);
route();
