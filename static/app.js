const MATCH_ID = "demo";
let lastSeq = 0;
let currentInnings = 1;
let currentOver = 1;
let seenSeqs = new Set();
let ws = null;
let isSignupMode = false;

const getToken = () => localStorage.getItem("kb_token");
const getUser = () => JSON.parse(localStorage.getItem("kb_user") || "null");

// ---- Auth UI ----
function renderAuth() {
  const user = getUser();
  const area = document.getElementById("authArea");
  if (user) {
    area.innerHTML = `<span class="badge">${user.name}</span> <button id="logoutBtn" class="btn btn-sm">Log out</button>`;
    document.getElementById("logoutBtn").onclick = () => {
      localStorage.removeItem("kb_token");
      localStorage.removeItem("kb_user");
      renderAuth();
    };
  } else {
    area.innerHTML = `<button id="openAuthBtn" class="btn btn-sm">Log in / Sign up</button>`;
    document.getElementById("openAuthBtn").onclick = () => {
      document.getElementById("authModal").hidden = false;
    };
  }
}

document.getElementById("closeAuthBtn").onclick = () => {
  document.getElementById("authModal").hidden = true;
};

document.getElementById("toggleAuthMode").onclick = () => {
  isSignupMode = !isSignupMode;
  document.getElementById("authModalTitle").textContent = isSignupMode ? "Sign up" : "Log in";
  document.getElementById("authSubmitBtn").textContent = isSignupMode ? "Create account" : "Log in";
  document.getElementById("authName").hidden = !isSignupMode;
  document.getElementById("authName").required = isSignupMode;
  document.getElementById("toggleAuthMode").textContent = isSignupMode
    ? "Already have an account? Log in"
    : "Need an account? Sign up";
};

document.getElementById("authForm").onsubmit = async (e) => {
  e.preventDefault();
  const errEl = document.getElementById("authError");
  errEl.textContent = "";
  const endpoint = isSignupMode ? "/api/auth/signup" : "/api/auth/login";
  const body = {
    email: document.getElementById("authEmail").value,
    password: document.getElementById("authPassword").value,
  };
  if (isSignupMode) body.name = document.getElementById("authName").value;

  const res = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) {
    errEl.textContent = data.detail || "Authentication failed";
    return;
  }
  localStorage.setItem("kb_token", data.token);
  localStorage.setItem("kb_user", JSON.stringify(data.user));
  document.getElementById("authModal").hidden = true;
  renderAuth();
};

// ---- Tabs ----
document.querySelectorAll(".tab").forEach((btn) => {
  btn.onclick = () => {
    document.querySelectorAll(".tab").forEach((b) => {
      b.classList.remove("active");
      b.setAttribute("aria-selected", "false");
    });
    document.querySelectorAll(".panel").forEach((p) => {
      p.classList.remove("active");
      p.hidden = true;
    });
    btn.classList.add("active");
    btn.setAttribute("aria-selected", "true");
    const panel = document.getElementById(`tab-${btn.dataset.tab}`);
    panel.classList.add("active");
    panel.hidden = false;
    if (btn.dataset.tab === "predict") loadLeaderboard();
  };
});

// ---- Scoreboard & Balls ----
function updateScoreboard(sc) {
  if (!sc) return;
  document.getElementById("scoreRunsWkts").textContent = `${sc.runs}/${sc.wickets}`;
  document.getElementById("scoreOvers").textContent = `(${sc.overs} ov)`;
  document.getElementById("scoreRR").textContent = Number(sc.run_rate).toFixed(2);
}

function renderBall(ball) {
  if (seenSeqs.has(ball.seq)) return;
  seenSeqs.add(ball.seq);

  if (ball.seq > lastSeq) {
    lastSeq = ball.seq;
    document.getElementById("lastSeqDisplay").textContent = lastSeq;
  }
  currentInnings = ball.innings;
  currentOver = ball.over_num;
  document.getElementById("inningsTag").textContent = `Innings ${currentInnings}`;
  document.getElementById("predictTitle").textContent = `Predict runs in Over ${currentOver + 1}`;
  if (ball.scorecard) updateScoreboard(ball.scorecard);

  const loading = document.getElementById("feedLoading");
  if (loading) loading.remove();

  let label = String(ball.runs_batter);
  let pillClass = "";
  if (ball.is_wicket) { label = "W"; pillClass = "wicket"; }
  else if (ball.extra_type !== "none") { label = ball.extra_type === "wide" ? "WD" : "NB"; pillClass = "extra"; }
  else if (ball.runs_batter === 6) { pillClass = "six"; }
  else if (ball.runs_batter === 4) { pillClass = "four"; }

  const li = document.createElement("li");
  li.className = "ball-item";
  li.id = `ball-seq-${ball.seq}`;
  li.innerHTML = `
    <div class="ball-pill ${pillClass}">${label}</div>
    <div>
      <div class="ball-head">Ov ${ball.over_num - 1}.${ball.ball_in_over} · ${ball.bowler} to ${ball.batter}</div>
      <div class="ball-comm" id="comm-${ball.seq}">${ball.commentary || "Generating AI commentary..."}</div>
    </div>
  `;
  const list = document.getElementById("ballList");
  list.prepend(li);
  while (list.children.length > 40) list.removeChild(list.lastChild);
}

// ---- WebSocket with Auto-Reconnect Replay ----
function connectWS() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const dot = document.getElementById("connDot");
  const statusEl = document.getElementById("connStatus");

  ws = new WebSocket(`${proto}://${location.host}/ws?matchId=${MATCH_ID}&since=${lastSeq}`);

  ws.onopen = () => {
    dot.className = "dot live";
    statusEl.textContent = "Live";
  };

  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "ball") {
      renderBall(msg);
    } else if (msg.type === "commentary_update") {
      const el = document.getElementById(`comm-${msg.seq}`);
      if (el) el.textContent = msg.commentary;
    } else if (msg.type === "chat") {
      appendChat(msg);
    } else if (msg.type === "leaderboard_update") {
      loadLeaderboard();
    }
  };

  ws.onclose = () => {
    dot.className = "dot offline";
    statusEl.textContent = "Reconnecting...";
    setTimeout(connectWS, 2000);
  };
}

// ---- Predictions & Leaderboard ----
document.querySelectorAll(".bucket-btn").forEach((btn) => {
  btn.onclick = async () => {
    const msgEl = document.getElementById("predictMsg");
    msgEl.className = "status-banner";
    if (!getToken()) {
      document.getElementById("authModal").hidden = false;
      return;
    }
    const res = await fetch(`/api/matches/${MATCH_ID}/predictions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${getToken()}`,
      },
      body: JSON.stringify({
        innings: currentInnings,
        over: currentOver + 1,
        bucket: btn.dataset.bucket,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      msgEl.className = "status-banner error";
      msgEl.textContent = data.detail || "Could not submit prediction";
    } else {
      msgEl.textContent = `Locked in ${btn.dataset.bucket} runs for Over ${currentOver + 1}!`;
      loadLeaderboard();
    }
  };
});

async function loadLeaderboard() {
  const res = await fetch(`/api/matches/${MATCH_ID}/leaderboard`);
  const data = await res.json();
  const list = document.getElementById("leaderboardList");
  const empty = document.getElementById("leaderboardEmpty");
  list.innerHTML = "";
  if (!data.leaderboard || data.leaderboard.length === 0) {
    empty.hidden = false;
    return;
  }
  empty.hidden = true;
  data.leaderboard.forEach((row) => {
    const li = document.createElement("li");
    li.innerHTML = `<span>${row.name}</span><strong>${row.points} pts</strong>`;
    list.appendChild(li);
  });
}

// ---- Fan Chat ----
function appendChat(msg) {
  const box = document.getElementById("chatMessages");
  const empty = box.querySelector(".state-msg");
  if (empty) empty.remove();
  const div = document.createElement("div");
  div.className = "chat-msg";
  div.innerHTML = `<strong>${msg.user_name}:</strong><span></span>`;
  div.querySelector("span").textContent = msg.text;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}

async function loadChat() {
  const res = await fetch(`/api/matches/${MATCH_ID}/chat`);
  const data = await res.json();
  (data.messages || []).forEach(appendChat);
}

document.getElementById("chatForm").onsubmit = async (e) => {
  e.preventDefault();
  const errEl = document.getElementById("chatError");
  errEl.textContent = "";
  if (!getToken()) {
    document.getElementById("authModal").hidden = false;
    return;
  }
  const input = document.getElementById("chatInput");
  const res = await fetch(`/api/matches/${MATCH_ID}/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${getToken()}`,
    },
    body: JSON.stringify({ text: input.value }),
  });
  const data = await res.json();
  if (!res.ok) {
    errEl.textContent = data.detail || "Message rejected";
    return;
  }
  input.value = "";
};

// ---- Ask the Match ----
async function submitAsk(question) {
  const ansEl = document.getElementById("askAnswer");
  ansEl.innerHTML = `<p class="muted">Checking match records...</p>`;
  const res = await fetch(`/api/matches/${MATCH_ID}/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  const data = await res.json();
  ansEl.textContent = data.answer || "No answer available.";
}

document.getElementById("askForm").onsubmit = (e) => {
  e.preventDefault();
  const q = document.getElementById("askInput").value.trim();
  if (q) submitAsk(q);
};

document.querySelectorAll(".chip").forEach((c) => {
  c.onclick = () => {
    document.getElementById("askInput").value = c.dataset.q;
    submitAsk(c.dataset.q);
  };
});

// ---- Init ----
async function init() {
  renderAuth();
  const res = await fetch("/api/matches");
  const data = await res.json();
  const demo = (data.matches || []).find((m) => m.id === MATCH_ID);
  if (demo) {
    document.getElementById("matchTeams").textContent = `${demo.team_a} vs ${demo.team_b}`;
    updateScoreboard(demo.scorecard);
  }
  loadChat();
  connectWS();
}

init();