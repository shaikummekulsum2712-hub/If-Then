const apiUrlInput = document.getElementById("apiUrl");
apiUrlInput.value = localStorage.getItem("rulecoach_api") || "http://127.0.0.1:8000";

let sessionActive = false;
let secondsElapsed = 0;
let pasteTimestamps = [];
let scrollSeconds = 0;
let lastBlurSentAt = 0;
let timerInterval = null;
let latestNudgeId = null;

function getApiUrl() {
  return apiUrlInput.value.replace(/\/$/, "");
}

// Modal controls
const modal = document.getElementById("ruleModal");
document.getElementById("openModalBtn").onclick = () => modal.classList.remove("hidden");
document.getElementById("closeModalBtn").onclick = () => modal.classList.add("hidden");
document.getElementById("cancelModalBtn").onclick = () => modal.classList.add("hidden");

document.getElementById("saveApiBtn").addEventListener("click", () => {
  localStorage.setItem("rulecoach_api", getApiUrl());
  checkHealthAndLoad();
});

// Subtle Web Audio chime when a rule nudges you
function playChime() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(587.33, ctx.currentTime);
    gain.gain.setValueAtTime(0.12, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.35);
  } catch {}
}

function triggerVisualNudge(nudge) {
  playChime();
  const toast = document.getElementById("liveToast");
  const title = nudge.action_payload.title || nudge.rule_name;
  const msg = nudge.action_payload.message || "Rule triggered!";
  toast.innerHTML = `<strong>⚡ ${title}</strong><div style="font-size:0.84rem;opacity:0.9;margin-top:0.2rem">${msg}</div>`;
  toast.classList.remove("hidden");
  setTimeout(() => toast.classList.add("hidden"), 5000);

  if ("Notification" in window && Notification.permission === "granted") {
    new Notification(title, { body: msg });
  }
}

document.getElementById("enableNotifBtn").addEventListener("click", async () => {
  if ("Notification" in window) {
    const perm = await Notification.requestPermission();
    alert("Desktop notification status: " + perm);
  }
});

// Start / Stop Study Session
document.getElementById("toggleSessionBtn").addEventListener("click", (e) => {
  sessionActive = !sessionActive;
  const pulse = document.getElementById("sessionPulse");
  const statusTxt = document.getElementById("sessionStatusText");

  if (sessionActive) {
    e.target.textContent = "⏹ End Study Session";
    e.target.classList.add("running");
    pulse.classList.add("active");
    statusTxt.textContent = "LIVE TRACKING ACTIVE";
    timerInterval = setInterval(() => {
      secondsElapsed++;
      const mins = String(Math.floor(secondsElapsed / 60)).padStart(2, "0");
      const secs = String(secondsElapsed % 60).padStart(2, "0");
      document.getElementById("timerDisplay").textContent = `${mins}:${secs}`;
    }, 1000);
  } else {
    e.target.textContent = "▶ Start Study Session";
    e.target.classList.remove("running");
    pulse.classList.remove("active");
    statusTxt.textContent = "SESSION PAUSED";
    clearInterval(timerInterval);
  }
});

// SENSOR 1: Detects BOTH switching browser tabs AND clicking into any other window
function handleFocusLoss() {
  if (!sessionActive) return;
  const now = Date.now();
  if (now - lastBlurSentAt < 2000) return;
  lastBlurSentAt = now;

  sendActivityEvent({
    tab_left: true,
    session_mode: "study",
  });
}

window.addEventListener("blur", handleFocusLoss);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) handleFocusLoss();
});

// SENSOR 2: Detects copy-paste bursts inside the Study Scratchpad
document.getElementById("studyPad").addEventListener("paste", () => {
  if (!sessionActive) return;
  const now = Date.now();
  pasteTimestamps.push(now);
  pasteTimestamps = pasteTimestamps.filter((t) => now - t <= 5 * 60 * 1000);
  document.getElementById("pasteCount").textContent = pasteTimestamps.length;

  sendActivityEvent({
    paste_events_per_5min: pasteTimestamps.length,
    session_mode: "study",
  });
});

// SENSOR 3: Tracks continuous scrolling inside the Study Scratchpad
let lastScrollPing = 0;
document.getElementById("studyPad").addEventListener("scroll", () => {
  if (!sessionActive) return;
  const now = Date.now();
  if (now - lastScrollPing > 1000) {
    lastScrollPing = now;
    scrollSeconds += 1;
    const mins = Number((scrollSeconds / 60).toFixed(2));
    document.getElementById("scrollMinsDisplay").textContent = `${mins} min`;
    if (scrollSeconds % 5 === 0) {
      sendActivityEvent({ scroll_minutes: mins, session_mode: "study" });
    }
  }
});

// Rule Templates
window.fillPreset = function(type) {
  if (type === "youtube") {
    document.getElementById("name").value = "No YouTube While Studying";
    document.getElementById("metric").value = "active_app";
    document.getElementById("operator").value = "eq";
    document.getElementById("threshold").value = "youtube";
    document.getElementById("contextFilter").value = '{"session_mode": "study"}';
    document.getElementById("alertTitle").value = "YouTube Blocked";
    document.getElementById("alertMessage").value = "Close YouTube until your study session finishes!";
  } else if (type === "paste") {
    document.getElementById("name").value = "Anti Copy-Paste Limit";
    document.getElementById("metric").value = "paste_events_per_5min";
    document.getElementById("operator").value = "gte";
    document.getElementById("threshold").value = "5";
    document.getElementById("contextFilter").value = '{"session_mode": "study"}';
    document.getElementById("alertTitle").value = "Too Much Copy-Pasting";
    document.getElementById("alertMessage").value = "Type it out yourself to learn it better!";
  } else if (type === "scroll") {
    document.getElementById("name").value = "Scroll Drift Alert";
    document.getElementById("metric").value = "scroll_minutes";
    document.getElementById("operator").value = "gte";
    document.getElementById("threshold").value = "15";
    document.getElementById("contextFilter").value = '{"session_mode": "study"}';
    document.getElementById("alertTitle").value = "Stop Scrolling";
    document.getElementById("alertMessage").value = "15+ minutes scrolled—take a quick break and refocus!";
  } else if (type === "tab") {
    document.getElementById("name").value = "Tab & Window Guard";
    document.getElementById("metric").value = "tab_left";
    document.getElementById("operator").value = "eq";
    document.getElementById("threshold").value = "true";
    document.getElementById("contextFilter").value = '{"session_mode": "study"}';
    document.getElementById("alertTitle").value = "Focus Check!";
    document.getElementById("alertMessage").value = "You switched away from your study workspace!";
  }
};

function parseThreshold(raw) {
  const trimmed = raw.trim();
  if (trimmed === "true") return true;
  if (trimmed === "false") return false;
  if (!isNaN(trimmed) && trimmed !== "") return Number(trimmed);
  return trimmed;
}

document.getElementById("ruleForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const rawContext = document.getElementById("contextFilter").value.trim();
  let contextFilter = null;
  if (rawContext) {
    try { contextFilter = JSON.parse(rawContext); }
    catch { alert('Context Filter must be valid JSON, e.g. {"session_mode": "study"}'); return; }
  }

  const payload = {
    name: document.getElementById("name").value,
    metric: document.getElementById("metric").value,
    operator: document.getElementById("operator").value,
    threshold: parseThreshold(document.getElementById("threshold").value),
    context_filter: contextFilter,
    cooldown_seconds: Number(document.getElementById("cooldown").value),
    action_type: document.getElementById("actionType").value,
    action_payload: {
      title: document.getElementById("alertTitle").value,
      message: document.getElementById("alertMessage").value,
    },
  };

  const res = await fetch(`${getApiUrl()}/rules`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (res.ok) {
    e.target.reset();
    document.getElementById("cooldown").value = 15;
    modal.classList.add("hidden");
    loadRules();
  }
});

async function sendActivityEvent(metricsObj) {
  try {
    const res = await fetch(`${getApiUrl()}/events`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ metrics: metricsObj }),
    });
    const data = await res.json();
    if (data.triggered_count > 0) {
      data.nudges.forEach(triggerVisualNudge);
      loadNudges();
    }
  } catch {}
}

async function loadRules() {
  const list = document.getElementById("rulesList");
  const res = await fetch(`${getApiUrl()}/rules`);
  const rules = await res.json();
  document.getElementById("ruleCount").textContent = rules.length;

  if (rules.length === 0) {
    list.innerHTML = `<div class="card-meta">No rules defined yet. Click <strong>+ New Rule</strong> in the top right to create one!</div>`;
    return;
  }

  list.innerHTML = rules.map((r) => `
    <div class="rule-card">
      <div>
        <div class="card-title">${r.name} <span class="pill-badge">${r.action_type}</span></div>
        <div class="card-meta">
          If <code>${r.metric} ${r.operator} ${JSON.stringify(r.threshold)}</code> • Cooldown ${r.cooldown_seconds}s<br/>
          "${r.action_payload.title || ""}: ${r.action_payload.message || ""}"
        </div>
      </div>
      <button class="btn-del" onclick="deleteRule(${r.id})">Delete</button>
    </div>
  `).join("");
}

window.deleteRule = async function(id) {
  await fetch(`${getApiUrl()}/rules/${id}`, { method: "DELETE" });
  loadRules();
};

async function loadNudges() {
  const list = document.getElementById("nudgesList");
  const res = await fetch(`${getApiUrl()}/nudges?limit=50`);
  const nudges = await res.json();

  document.getElementById("triggeredTotalCount").textContent = nudges.length;

  if (nudges.length > 0) {
    const newest = nudges[0];
    if (latestNudgeId !== null && newest.id > latestNudgeId) {
      triggerVisualNudge({
        rule_name: `Rule #${newest.rule_id}`,
        action_payload: {
          title: "RuleCoach Guardrail Triggered!",
          message: `Detected: ${JSON.stringify(newest.event_payload)}`,
        },
      });
    }
    latestNudgeId = newest.id;
  }

  if (nudges.length === 0) {
    list.innerHTML = `<div class="card-meta">No triggers recorded yet. Start a session or run tracker.py!</div>`;
    return;
  }

  list.innerHTML = nudges.map((n) => `
    <div class="nudge-card">
      <div>
        <div class="card-title">Rule #${n.rule_id} <span class="pill-badge">${n.notification_status}</span></div>
        <div class="card-meta">
          Captured: <code>${JSON.stringify(n.event_payload)}</code><br/>
          ${new Date(n.triggered_at).toLocaleTimeString()}
        </div>
      </div>
    </div>
  `).join("");
}

async function checkHealthAndLoad() {
  const dot = document.getElementById("connDot");
  try {
    const res = await fetch(`${getApiUrl()}/health`);
    dot.className = res.ok ? "status-dot online" : "status-dot offline";
    if (res.ok) { loadRules(); loadNudges(); }
  } catch {
    dot.className = "status-dot offline";
  }
}

setInterval(loadNudges, 5000);

document.getElementById("refreshRulesBtn").onclick = loadRules;
document.getElementById("refreshNudgesBtn").onclick = loadNudges;
checkHealthAndLoad();

