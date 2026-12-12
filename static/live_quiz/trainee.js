const els = {
  toast: document.querySelector("#toast"),
  joinForm: document.querySelector("#joinForm"),
  joinPin: document.querySelector("#joinPin"),
  joinButton: document.querySelector("#joinButton"),
  learnerPhase: document.querySelector("#learnerPhase"),
  learnerTitle: document.querySelector("#learnerTitle"),
  learnerScore: document.querySelector("#learnerScore"),
  learnerTimer: document.querySelector("#learnerTimer"),
  learnerQuestion: document.querySelector("#learnerQuestion"),
  answerGrid: document.querySelector("#answerGrid"),
  learnerFeedback: document.querySelector("#learnerFeedback"),
  learnerLeaderboard: document.querySelector("#learnerLeaderboard"),
};

const state = {
  session: null,
  player: null,
  poll: 0,
  version: 0,
  answering: false,
};

function showToast(message) {
  els.toast.textContent = message;
  els.toast.classList.add("show");
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => els.toast.classList.remove("show"), 3200);
}

const apiBase = document.body.dataset.apiBase;
const csrfToken = document.querySelector('meta[name="csrf-token"]').content;

async function api(path, options = {}) {
  const method = options.method || "GET";
  const response = await fetch(apiBase + path, {
    ...options,
    mode: "same-origin",
    credentials: "same-origin",
    headers: {
      "Accept": "application/json",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(method === "GET" ? {} : { "X-CSRFToken": csrfToken }),
    },
  });
  const isJson = response.headers.get("content-type")?.includes("application/json");
  const payload = isJson ? await response.json() : {};
  if (response.redirected || response.status === 401) {
    throw new Error("Your sign-in expired. Return to Deepdale and sign in again.");
  }
  if (!response.ok || !isJson || payload.error) {
    throw new Error(payload.error || "The quiz request could not be completed.");
  }
  return payload;
}

function setBusy(button, busy, label) {
  button.disabled = busy;
  if (label) button.textContent = busy ? "Working..." : label;
}

function phaseLabel(phase) {
  return {
    lobby: "Lobby",
    question: "Question Open",
    reveal: "Results",
    finished: "Finished",
  }[phase] || "Waiting";
}

function renderList(target, items, emptyText) {
  target.replaceChildren();
  if (!items.length) {
    target.classList.add("empty");
    target.textContent = emptyText;
  }
}

function renderLeaderboard(target, players) {
  if (!players.length) {
    renderList(target, [], "Waiting for players");
    return;
  }
  target.classList.remove("empty");
  target.replaceChildren();
  players.forEach((player, index) => {
    const item = document.createElement("div");
    item.className = "list-item";
    const name = document.createElement("strong");
    name.textContent = `${index + 1}. ${player.name}`;
    const score = document.createElement("span");
    score.textContent = `${Number(player.score).toLocaleString()} pts`;
    item.append(name, score);
    target.append(item);
  });
}

function renderLearner(session) {
  state.session = session;
  const player = session?.player || state.player;
  if (player) state.player = player;

  const phase = session?.phase || "waiting";
  els.learnerPhase.textContent = phaseLabel(phase);
  els.learnerTitle.textContent = session?.quizTitle || "No active session";
  els.learnerScore.textContent = phase === "question"
    ? "Score after reveal"
    : `${Number(player?.score || 0).toLocaleString()} pts`;
  els.learnerTimer.textContent = session?.phase === "question" ? Math.ceil(session.timeRemainingMs / 1000) : "--";
  els.learnerFeedback.textContent = "";

  if (!session) {
    els.learnerQuestion.textContent = "Enter the session PIN to join.";
    els.answerGrid.replaceChildren();
    renderList(els.learnerLeaderboard, [], "Waiting for players");
    return;
  }

  if (!session.question) {
    els.learnerQuestion.textContent =
      phase === "finished" ? "Session finished. Check the leaderboard." : "Waiting for the host to start.";
    els.answerGrid.replaceChildren();
    renderLeaderboard(els.learnerLeaderboard, session.leaderboard || []);
    return;
  }

  els.learnerQuestion.textContent = session.question.text;
  renderLearnerAnswers(session);
  if (phase === "question") {
    renderList(els.learnerLeaderboard, [], "Scores appear when the host reveals the answer.");
  } else {
    renderLeaderboard(els.learnerLeaderboard, session.leaderboard || []);
  }
}

function renderLearnerAnswers(session) {
  els.answerGrid.replaceChildren();
  const submitted = session.playerAnswer;
  const reveal = ["reveal", "finished"].includes(session.phase);
  const locked = Boolean(submitted) || session.phase !== "question" || session.timeRemainingMs <= 0;

  session.question.answers.forEach((answer, index) => {
    const button = document.createElement("button");
    button.className = "answer-button";
    button.type = "button";
    button.textContent = answer.text;
    button.disabled = locked;
    if (submitted?.answerIndex === index) button.classList.add("selected");
    if (reveal && answer.correct) button.classList.add("correct");
    if (reveal && submitted?.answerIndex === index && !submitted.correct) button.classList.add("incorrect");
    button.addEventListener("click", () => submitAnswer(index, session.questionIndex));
    els.answerGrid.append(button);
  });

  if (submitted && session.phase === "question") {
    els.learnerFeedback.textContent = "Answer locked.";
  }
  if (reveal && submitted?.correct) {
    els.learnerFeedback.textContent = `Correct. +${Number(submitted.score).toLocaleString()} pts`;
  } else if (reveal && submitted) {
    els.learnerFeedback.textContent = "Not this time.";
  } else if (reveal && !submitted) {
    els.learnerFeedback.textContent = "No answer submitted.";
  }
}

async function joinSession(event) {
  event.preventDefault();
  setBusy(els.joinButton, true, "Join Session");
  try {
    const result = await api("join", {
      method: "POST",
      body: JSON.stringify({
        pin: els.joinPin.value,
      }),
    });
    state.player = result.player;
    renderLearner(result.session);
    startPolling();
    const page = new URL(window.location.href);
    page.search = new URLSearchParams({ pin: result.session.pin, session: result.session.id });
    window.history.replaceState({}, "", page);
    showToast("Joined session.");
  } catch (error) {
    showToast(error.message);
  } finally {
    setBusy(els.joinButton, false, "Join Session");
  }
}

async function submitAnswer(answerIndex, questionIndex) {
  if (!state.session || !state.player || state.answering || state.session.questionIndex !== questionIndex) return;
  const sessionId = state.session.id;
  const version = suspendPolling();
  state.answering = true;
  try {
    const result = await api(`sessions/${encodeURIComponent(sessionId)}/answer`, {
      method: "POST",
      body: JSON.stringify({
        answerIndex,
        questionIndex,
      }),
    });
    if (version === state.version) renderLearner(result.session);
  } catch (error) {
    showToast(error.message);
  } finally {
    state.answering = false;
    if (version === state.version) startPolling();
  }
}

async function pollLearner(version) {
  if (!state.session) return false;
  try {
    const result = await api(
      `sessions/${encodeURIComponent(state.session.id)}?view=player`
    );
    if (version !== state.version) return false;
    renderLearner(result.session);
    return true;
  } catch (error) {
    if (version === state.version) showToast(error.message);
    return false;
  }
}

function suspendPolling() {
  window.clearTimeout(state.poll);
  return ++state.version;
}

function startPolling() {
  const version = suspendPolling();
  const tick = async () => {
    if (version === state.version && await pollLearner(version) && state.session?.phase !== "finished") {
      state.poll = window.setTimeout(tick, 1000);
    }
  };
  if (state.session?.phase !== "finished") state.poll = window.setTimeout(tick, 1000);
}

async function restoreFromUrl() {
  const params = new URLSearchParams(window.location.search);
  const sessionId = params.get("session");
  const pin = params.get("pin");

  if (pin && /^[0-9]{6}$/.test(pin)) {
    els.joinPin.value = pin;
  }

  if (sessionId && /^[a-zA-Z0-9_-]+$/.test(sessionId)) {
    state.session = { id: sessionId };
    if (await pollLearner(state.version)) startPolling();
  }
}

els.joinForm.addEventListener("submit", joinSession);
els.joinPin.addEventListener("input", () => {
  els.joinPin.value = els.joinPin.value.replace(/\D/g, "").slice(0, 6);
});

restoreFromUrl().catch((error) => showToast(error.message));
