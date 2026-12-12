// The website and the API live on the same server, so no API address is needed
const $ = (id) => document.getElementById(id);
let key = localStorage.getItem("ifthen_key");
let lastNudgeId = null;
let focusOn = false;
let lastLeft = 0;

async function api(path, method = "GET", body) {
  const res = await fetch(path, {
    method,
    keepalive: method === "POST", // lets the "I left the tab" message get through
    headers: { "Content-Type": "application/json", ...(key && { "X-Key": key }) },
    body: body && JSON.stringify(body),
  });
  if (res.status === 401 && key) { logout(); }
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "Something went wrong");
  return res.status === 204 ? null : res.json();
}

// Builds elements with textContent, so nobody can sneak HTML in through a rule
function el(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

function toast(text) {
  $("toast").textContent = text;
  $("toast").classList.remove("hidden");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => $("toast").classList.add("hidden"), 4000);
}

function show() {
  $("welcome").classList.toggle("hidden", !!key);
  $("app").classList.toggle("hidden", !key);
}

function logout() {
  localStorage.removeItem("ifthen_key");
  key = null;
  lastNudgeId = null;
  show();
}

// ---------- log in / sign up ----------
$("loginForm").onsubmit = async (e) => {
  e.preventDefault();
  const path = e.submitter?.name === "signup" ? "/signup" : "/login";
  try {
    const user = await api(path, "POST", {
      username: $("username").value.trim(),
      password: $("password").value,
      tz_offset: new Date().getTimezoneOffset(),
    });
    key = user.key;
    localStorage.setItem("ifthen_key", key);
    $("password").value = "";
    show();
    $("setup").open = path === "/signup";
    await refresh();
  } catch (err) { toast(err.message); }
};

$("logoutBtn").onclick = logout;

// ---------- drawing the screen ----------
function ruleText(r) {
  const app = r.context_filter?.active_app || "any tracked app";
  const n = r.threshold;
  const text = {
    app_minutes: n === 0 ? `I open ${app}` : `I stay on ${app} for ${n} min`,
    today_minutes: `${app} passes ${n} min today`,
    tab_left: "I leave this tab while focusing",
    scroll_minutes: `I scroll for ${n} min`,
    paste_events_per_5min: `I paste ${n} times in 5 min`,
  }[r.metric] || `${r.metric} ${r.operator} ${n}`;
  const focus = r.context_filter?.session_mode && r.metric !== "tab_left" ? " (focus time)" : "";
  return `If ${text}${focus}`;
}

function item(title, subtitle) {
  const row = el("div", "", "item");
  const words = el("div");
  words.append(el("p", title), el("p", subtitle, "small"));
  row.append(words);
  return row;
}

async function refresh() {
  if (!key) return;
  const [me, rules, nudges] = await Promise.all([api("/me"), api("/rules"), api("/nudges?limit=15")]);

  const apps = Object.entries(me.today).sort((a, b) => b[1] - a[1]);
  const total = apps.reduce((sum, [, mins]) => sum + mins, 0);
  $("totalMins").textContent = Math.round(total);
  $("heroNote").textContent = me.open_app
    ? `You're on ${me.open_app} right now 👀`
    : me.nudges_today ? `Nudged ${me.nudges_today} time(s) today.` : "Clean so far.";
  $("usage").replaceChildren(...apps.map(([name, mins]) => {
    const row = el("div", "", "bar");
    const fill = el("i");
    fill.style.width = `${(mins / apps[0][1]) * 100}%`;
    const track = el("span");
    track.append(fill);
    row.append(el("span", name), track, el("span", `${Math.round(mins)} min`));
    return row;
  }));

  focusOn = me.focus_seconds !== null;
  $("focusBtn").classList.toggle("on", focusOn);
  $("focusBtn").textContent = focusOn
    ? `Focusing for ${Math.floor(me.focus_seconds / 60)} min · tap to stop`
    : "Start focus time";

  $("rules").replaceChildren(...(rules.length ? rules.map((r) => {
    const row = item(ruleText(r), `“${r.action_payload.message}” · again every ${Math.round(r.cooldown_seconds / 60)} min`);
    const del = el("button", "Delete");
    del.onclick = async () => { await api(`/rules/${r.id}`, "DELETE"); refresh(); };
    row.append(del);
    return row;
  }) : [el("p", "Nothing yet. Make your first one above.", "small")]));

  $("nudges").replaceChildren(...(nudges.length ? nudges.map((n) => item(
    n.message || n.rule_name,
    `${n.rule_name} · ${new Date(n.triggered_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}`
      + (n.notification_status === "failed" ? " · push failed" : ""),
  )) : [el("p", "Nothing so far. Nice.", "small")]));

  const newest = nudges[0]?.id ?? 0;
  if (lastNudgeId !== null && newest > lastNudgeId) toast(nudges[0].message);
  lastNudgeId = newest;

  $("who").textContent = me.username;
  $("key").textContent = key;
  $("topic").textContent = me.topic;
  $("openUrl").textContent = `${location.origin}/phone/${me.phone_key}?state=open&app=instagram`;
  $("closeUrl").textContent = `${location.origin}/phone/${me.phone_key}?state=close`;
  $("phoneStatus").textContent = me.phone_connected ? "connected ✓" : "not yet";
  $("phoneStatus").classList.toggle("ok", me.phone_connected);
}

// ---------- rule builder ----------
const NEEDS_APP = ["app", "open", "today"];

function updateForm() {
  const type = $("type").value;
  $("appLine").classList.toggle("hidden", !NEEDS_APP.includes(type));
  $("otherApp").classList.toggle("hidden", $("appName").value !== "other");
  $("numLine").classList.toggle("hidden", type === "open" || type === "tab");
  $("focusLine").classList.toggle("hidden", type === "tab");
  $("numBefore").textContent = type === "paste" ? "more than" : type === "today" ? "goes over" : "for";
  $("numAfter").textContent = type === "paste" ? "times in 5 minutes" : "minutes";
}
$("type").onchange = $("appName").onchange = updateForm;

$("ruleForm").onsubmit = async (e) => {
  e.preventDefault();
  const type = $("type").value;
  const n = Number($("num").value) || 10;
  const picked = $("appName").value;
  let app = picked === "other" ? $("otherApp").value.trim().toLowerCase() : picked;
  if (NEEDS_APP.includes(type) && picked === "other" && !app) return toast("Type the app name");

  const [metric, operator, threshold] = {
    app: ["app_minutes", "gte", n],
    open: ["app_minutes", "gte", 0],
    today: ["today_minutes", "gte", n],
    tab: ["tab_left", "eq", true],
    scroll: ["scroll_minutes", "gte", n],
    paste: ["paste_events_per_5min", "gte", n],
  }[type];

  const context = {};
  if (NEEDS_APP.includes(type) && app) context.active_app = app;
  if (type === "tab" || $("focusOnly").checked) context.session_mode = "study";

  try {
    const rule = {
      name: "", metric, operator, threshold,
      context_filter: Object.keys(context).length ? context : null,
      cooldown_seconds: Math.max(1, Number($("every").value) || 10) * 60,
      action_type: "ntfy_push",
      action_payload: { title: "If-Then", message: $("message").value.trim() },
    };
    rule.name = ruleText(rule).slice(0, 100);
    await api("/rules", "POST", rule);
    toast("Rule saved");
    await refresh();
  } catch (err) { toast(err.message); }
};

// ---------- focus time + tab leaving ----------
$("focusBtn").onclick = async () => {
  await api("/focus", "POST", { on: !focusOn });
  refresh();
};

function leftTab() {
  if (!key || !focusOn || Date.now() - lastLeft < 2000) return;
  lastLeft = Date.now();
  api("/events", "POST", { metrics: { tab_left: true } }).catch(() => {});
}
document.addEventListener("visibilitychange", () => (document.hidden ? leftTab() : refresh()));
window.addEventListener("blur", leftTab);

// ---------- misc ----------
document.querySelectorAll("[data-copy]").forEach((btn) => {
  btn.onclick = async () => {
    await navigator.clipboard.writeText($(btn.dataset.copy).textContent);
    toast("Copied");
  };
});

$("testBtn").onclick = async () => {
  const { status } = await api("/test-push", "POST");
  toast(status === "sent" ? "Sent! Check your phone." : "Couldn't send. Try again in a bit.");
};

updateForm();
show();
refresh().catch((e) => toast(e.message));
setInterval(() => refresh().catch(() => {}), 10000);
