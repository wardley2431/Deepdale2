const els = {
  toast: document.querySelector("#toast"),
  quizForm: document.querySelector("#quizForm"),
  moduleSelect: document.querySelector("#moduleSelect"),
  lessonTitle: document.querySelector("#lessonTitle"),
  savedLessonSelect: document.querySelector("#savedLessonSelect"),
  refreshBankButton: document.querySelector("#refreshBankButton"),
  loadLessonButton: document.querySelector("#loadLessonButton"),
  saveLessonButton: document.querySelector("#saveLessonButton"),
  deleteLessonButton: document.querySelector("#deleteLessonButton"),
  quizTitle: document.querySelector("#quizTitle"),
  questionList: document.querySelector("#questionList"),
  questionTemplate: document.querySelector("#questionTemplate"),
  addQuestionButton: document.querySelector("#addQuestionButton"),
  loadSampleButton: document.querySelector("#loadSampleButton"),
  createSessionButton: document.querySelector("#createSessionButton"),
  hostPhaseBadge: document.querySelector("#hostPhaseBadge"),
  sessionPin: document.querySelector("#sessionPin"),
  copyJoinButton: document.querySelector("#copyJoinButton"),
  manualJoinLink: document.querySelector("#manualJoinLink"),
  joinLinkUrl: document.querySelector("#joinLinkUrl"),
  startButton: document.querySelector("#startButton"),
  revealButton: document.querySelector("#revealButton"),
  nextButton: document.querySelector("#nextButton"),
  finishButton: document.querySelector("#finishButton"),
  playerCount: document.querySelector("#playerCount"),
  questionProgress: document.querySelector("#questionProgress"),
  timerValue: document.querySelector("#timerValue"),
  hostQuestionText: document.querySelector("#hostQuestionText"),
  hostAnswerChart: document.querySelector("#hostAnswerChart"),
  playerList: document.querySelector("#playerList"),
  leaderboardList: document.querySelector("#leaderboardList"),
};

const starterQuiz = {
  title: "Starter Check",
  module: "SCC MOD1",
  lessonTitle: "Starter Check",
  questions: [
    {
      text: "Which number is a prime number?",
      timeLimitSeconds: 20,
      points: 1000,
      answers: [
        { text: "21", correct: false },
        { text: "29", correct: true },
        { text: "35", correct: false },
        { text: "39", correct: false },
      ],
    },
    {
      text: "What should a learner do before submitting group work?",
      timeLimitSeconds: 25,
      points: 1000,
      answers: [
        { text: "Check the rubric", correct: true },
        { text: "Close the tab", correct: false },
        { text: "Rename everyone", correct: false },
        { text: "Skip the sources", correct: false },
      ],
    },
    {
      text: "Which item is usually renewable energy?",
      timeLimitSeconds: 20,
      points: 1000,
      answers: [
        { text: "Coal", correct: false },
        { text: "Natural gas", correct: false },
        { text: "Solar power", correct: true },
        { text: "Diesel", correct: false },
      ],
    },
  ],
};

const state = {
  savedLessons: [],
  host: {
    session: null,
    poll: 0,
    version: 0,
    commanding: false,
  },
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

function setQuizEditor(quiz) {
  els.quizTitle.value = quiz.title || "Untitled Quiz";
  els.moduleSelect.value = normalizeModule(quiz.module);
  els.lessonTitle.value = quiz.lessonTitle || quiz.title || "Untitled Lesson";
  els.questionList.replaceChildren();
  for (const question of quiz.questions || []) {
    addQuestion(question);
  }
  if (!els.questionList.children.length) {
    addQuestion();
  }
  numberQuestions();
}

function clearQuizEditor() {
  els.quizTitle.value = "";
  els.moduleSelect.value = "SCC MOD1";
  els.lessonTitle.value = "";
  els.questionList.replaceChildren();
  addQuestion();
}

function addQuestion(question = {}) {
  const node = els.questionTemplate.content.firstElementChild.cloneNode(true);
  node.querySelector(".question-text").value = question.text || "";
  node.querySelector(".question-time").value = question.timeLimitSeconds || 30;
  node.querySelector(".question-points").value = question.points || 1000;

  const answers = question.answers || [
    { text: "", correct: true },
    { text: "", correct: false },
    { text: "", correct: false },
    { text: "", correct: false },
  ];
  const editor = node.querySelector(".answers-editor");
  const radioName = `correct-${crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(16).slice(2)}`;
  for (let index = 0; index < 4; index += 1) {
    const answer = answers[index] || { text: "", correct: false };
    const row = document.createElement("label");
    row.className = "answer-edit";
    const correct = document.createElement("input");
    correct.type = "radio";
    correct.name = radioName;
    correct.checked = Boolean(answer.correct);
    correct.setAttribute("aria-label", `Mark answer ${index + 1} correct`);
    const text = document.createElement("input");
    text.className = "answer-text";
    text.maxLength = 180;
    text.placeholder = `Answer ${index + 1}`;
    text.setAttribute("aria-label", text.placeholder);
    text.value = answer.text || "";
    row.append(correct, text);
    editor.append(row);
  }
  if (!editor.querySelector("input[type='radio']:checked")) {
    editor.querySelector("input[type='radio']").checked = true;
  }

  node.querySelector(".remove-question").addEventListener("click", () => {
    if (els.questionList.children.length <= 1) {
      showToast("Keep at least one question.");
      return;
    }
    node.remove();
    numberQuestions();
  });

  els.questionList.append(node);
  numberQuestions();
}

function numberQuestions() {
  [...els.questionList.children].forEach((node, index) => {
    node.querySelector(".question-number").textContent = `Question ${index + 1}`;
  });
}

function collectQuiz() {
  const questions = [...els.questionList.children].map((node, questionIndex) => {
    const answers = [...node.querySelectorAll(".answer-edit")]
      .map((row) => ({
        text: row.querySelector(".answer-text").value.trim(),
        correct: row.querySelector("input[type='radio']").checked,
      }))
      .filter((answer) => answer.text);

    if (answers.length < 2) {
      throw new Error(`Question ${questionIndex + 1} needs at least two answers.`);
    }
    if (!answers.some((answer) => answer.correct)) {
      answers[0].correct = true;
    }

    const text = node.querySelector(".question-text").value.trim();
    if (!text) {
      throw new Error(`Question ${questionIndex + 1} needs a prompt.`);
    }

    return {
      text,
      timeLimitSeconds: Number(node.querySelector(".question-time").value),
      points: Number(node.querySelector(".question-points").value),
      answers,
    };
  });

  const lessonTitle = els.lessonTitle.value.trim() || els.quizTitle.value.trim() || "Untitled Lesson";
  const module = normalizeModule(els.moduleSelect.value);
  return {
    title: els.quizTitle.value.trim() || lessonTitle,
    module,
    lessonTitle,
    questions,
  };
}

function normalizeModule(value) {
  const text = String(value || "").trim().toUpperCase();
  const legacy = {
    "1": "SCC MOD1",
    "2": "SCC MOD2",
    "3": "SCC MOD3",
    "4": "SCC MOD4",
    "5": "SCC MOD5",
    "MODULE 1": "SCC MOD1",
    "MODULE 2": "SCC MOD2",
    "MODULE 3": "SCC MOD3",
    "MODULE 4": "SCC MOD4",
    "MODULE 5": "SCC MOD5",
  };
  const module = legacy[text] || text;
  return ["SCC MOD1", "SCC MOD2", "SCC MOD3", "SCC MOD4", "SCC MOD5", "ALS", "SAPC"].includes(module)
    ? module
    : "SCC MOD1";
}

function renderSavedLessons() {
  els.savedLessonSelect.replaceChildren();
  const activeModule = normalizeModule(els.moduleSelect.value);
  const lessons = state.savedLessons.filter((lesson) => normalizeModule(lesson.module) === activeModule);
  if (!lessons.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = `No saved lessons for ${activeModule}`;
    els.savedLessonSelect.append(option);
    return;
  }

  for (const lesson of lessons) {
    const option = document.createElement("option");
    option.value = lesson.id;
    option.textContent = `${lesson.lessonTitle || lesson.title} (${lesson.questionCount})`;
    els.savedLessonSelect.append(option);
  }
}

async function refreshQuestionBank() {
  const data = await api("quizzes");
  state.savedLessons = data.quizzes || [];
  renderSavedLessons();
}

async function saveLessonToBank() {
  setBusy(els.saveLessonButton, true, "Save To Bank");
  try {
    const quiz = collectQuiz();
    const result = await api("quizzes", {
      method: "POST",
      body: JSON.stringify(quiz),
    });
    await refreshQuestionBank();
    els.savedLessonSelect.value = result.quiz.id;
    showToast("Lesson saved to question bank.");
  } catch (error) {
    showToast(error.message);
  } finally {
    setBusy(els.saveLessonButton, false, "Save To Bank");
  }
}

async function loadSelectedLesson() {
  const quizId = els.savedLessonSelect.value;
  if (!quizId) {
    showToast("Choose a saved lesson first.");
    return;
  }
  setBusy(els.loadLessonButton, true, "Load Lesson");
  try {
    const data = await api(`quizzes/${encodeURIComponent(quizId)}`);
    setQuizEditor(data.quiz);
    showToast("Lesson loaded.");
  } catch (error) {
    showToast(error.message);
  } finally {
    setBusy(els.loadLessonButton, false, "Load Lesson");
  }
}

async function deleteSelectedLesson() {
  const quizId = els.savedLessonSelect.value;
  if (!quizId) {
    showToast("Choose a saved lesson first.");
    return;
  }
  if (quizId === "starter_check") {
    showToast("The starter quiz cannot be deleted.");
    return;
  }
  const lesson = state.savedLessons.find((item) => item.id === quizId);
  const label = lesson ? `${normalizeModule(lesson.module)}: ${lesson.lessonTitle || lesson.title}` : "this lesson";
  if (!window.confirm(`Delete ${label} from the question bank?`)) {
    return;
  }
  setBusy(els.deleteLessonButton, true, "Delete Lesson");
  try {
    await api(`quizzes/${encodeURIComponent(quizId)}`, {
      method: "DELETE",
    });
    await refreshQuestionBank();
    showToast("Lesson deleted.");
  } catch (error) {
    showToast(error.message);
  } finally {
    setBusy(els.deleteLessonButton, false, "Delete Lesson");
  }
}

function phaseLabel(phase) {
  return {
    lobby: "Lobby",
    question: "Question Open",
    reveal: "Results",
    finished: "Finished",
  }[phase] || "No session";
}

function renderHost(session) {
  state.host.session = session;
  const hasSession = Boolean(session);
  const phase = session?.phase || "";
  els.hostPhaseBadge.textContent = hasSession ? phaseLabel(phase) : "No session";
  els.sessionPin.textContent = hasSession ? session.pin : "------";
  els.playerCount.textContent = hasSession ? session.playerCount : "0";
  els.questionProgress.textContent =
    hasSession && session.questionIndex >= 0 ? `${session.questionIndex + 1}/${session.totalQuestions}` : "-";
  els.timerValue.textContent =
    hasSession && phase === "question" ? `${Math.ceil(session.timeRemainingMs / 1000)}s` : "-";
  els.copyJoinButton.disabled = !hasSession;

  els.startButton.disabled = !hasSession || phase !== "lobby";
  els.revealButton.disabled = !hasSession || phase !== "question";
  els.nextButton.disabled = !hasSession || !["question", "reveal", "lobby"].includes(phase);
  els.finishButton.disabled = !hasSession || phase === "finished";

  if (!hasSession) {
    els.hostQuestionText.textContent = "Create a session to begin.";
    els.hostAnswerChart.replaceChildren();
    renderList(els.playerList, [], "No players yet");
    renderList(els.leaderboardList, [], "No scores yet");
    return;
  }

  if (!session.question) {
    els.hostQuestionText.textContent = phase === "finished" ? "Session finished." : "Waiting for players.";
    els.hostAnswerChart.replaceChildren();
  } else {
    els.hostQuestionText.textContent = session.question.text;
    renderAnswerChart(session);
  }

  renderPlayers(session.players || []);
  renderLeaderboard(els.leaderboardList, session.leaderboard || []);
}

function renderAnswerChart(session) {
  const chart = els.hostAnswerChart;
  chart.replaceChildren();
  const answers = session.question.answers;
  const counts = session.stats?.counts || [];
  const max = Math.max(1, ...counts);
  answers.forEach((answer, index) => {
    const count = Number(counts[index]) || 0;
    const row = document.createElement("div");
    row.className = "chart-row";
    const track = document.createElement("div");
    track.className = "chart-track";
    if (answer.correct) track.classList.add("correct");
    const fill = document.createElement("div");
    fill.className = "chart-fill";
    fill.style.width = `${Math.round((count / max) * 100)}%`;
    const text = document.createElement("div");
    text.className = "chart-text";
    text.textContent = answer.text;
    track.append(fill, text);
    const countLabel = document.createElement("div");
    countLabel.className = "chart-count";
    countLabel.textContent = count;
    row.append(track, countLabel);
    chart.append(row);
  });
}

function renderPlayers(players) {
  if (!players.length) {
    renderList(els.playerList, [], "No players yet");
    return;
  }
  els.playerList.classList.remove("empty");
  els.playerList.replaceChildren();
  for (const player of players) {
    const item = document.createElement("div");
    item.className = "list-item";
    const name = document.createElement("strong");
    name.textContent = player.name;
    const answered = document.createElement("span");
    answered.className = "answered-dot";
    if (player.answered) answered.classList.add("on");
    answered.title = player.answered ? "Answered" : "No answer yet";
    item.append(name, answered);
    els.playerList.append(item);
  }
}

function renderLeaderboard(target, players) {
  if (!players.length) {
    renderList(target, [], "No scores yet");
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

function renderList(target, items, emptyText) {
  target.replaceChildren();
  if (!items.length) {
    target.classList.add("empty");
    target.textContent = emptyText;
  }
}

async function createSession(event) {
  event.preventDefault();
  setBusy(els.createSessionButton, true, "Create Session");
  try {
    const quiz = collectQuiz();
    const result = await api("sessions", {
      method: "POST",
      body: JSON.stringify({ quiz }),
    });
    els.manualJoinLink.hidden = true;
    renderHost(result.session);
    startHostPolling();
    const page = new URL(window.location.href);
    page.search = new URLSearchParams({ session: result.session.id });
    window.history.replaceState({}, "", page);
    showToast("Session created.");
  } catch (error) {
    showToast(error.message);
  } finally {
    setBusy(els.createSessionButton, false, "Create Session");
  }
}

async function hostCommand(action) {
  if (!state.host.session || state.host.commanding) return;
  const sessionId = state.host.session.id;
  const version = suspendHostPolling();
  state.host.commanding = true;
  try {
    const result = await api(`sessions/${encodeURIComponent(sessionId)}/${action}`, {
      method: "POST",
      body: JSON.stringify({}),
    });
    if (version === state.host.version) renderHost(result.session);
  } catch (error) {
    showToast(error.message);
  } finally {
    state.host.commanding = false;
    if (version === state.host.version) startHostPolling();
  }
}

async function pollHost(version) {
  if (!state.host.session) return false;
  try {
    const result = await api(
      `sessions/${encodeURIComponent(state.host.session.id)}?view=host`
    );
    if (version !== state.host.version) return false;
    renderHost(result.session);
    return true;
  } catch (error) {
    if (version === state.host.version) showToast(error.message);
    return false;
  }
}

function suspendHostPolling() {
  window.clearTimeout(state.host.poll);
  return ++state.host.version;
}

function startHostPolling() {
  const version = suspendHostPolling();
  const tick = async () => {
    if (version === state.host.version && await pollHost(version) && state.host.session?.phase !== "finished") {
      state.host.poll = window.setTimeout(tick, 1000);
    }
  };
  if (state.host.session?.phase !== "finished") state.host.poll = window.setTimeout(tick, 1000);
}

async function copyJoinLink() {
  const session = state.host.session;
  if (!session?.pin) return;
  const join = new URL(document.body.dataset.traineeUrl, window.location.origin);
  join.searchParams.set("pin", session.pin);
  const url = join.href;
  try {
    await navigator.clipboard.writeText(url);
    showToast("Join link copied.");
  } catch {
    els.manualJoinLink.hidden = false;
    els.joinLinkUrl.value = url;
    els.joinLinkUrl.select();
    showToast("Select and copy the join link manually.");
  }
}

async function loadStarterQuiz() {
  try {
    const data = await api("quizzes/starter_check");
    setQuizEditor(data.quiz);
  } catch {
    setQuizEditor(starterQuiz);
  }
}

async function restoreFromUrl() {
  const sessionId = new URLSearchParams(window.location.search).get("session");
  if (!sessionId || !/^[a-zA-Z0-9_-]+$/.test(sessionId)) return;
  state.host.session = { id: sessionId };
  if (await pollHost(state.host.version)) startHostPolling();
}

els.addQuestionButton.addEventListener("click", () => addQuestion());
els.loadSampleButton.addEventListener("click", loadStarterQuiz);
els.refreshBankButton.addEventListener("click", () => refreshQuestionBank().catch((error) => showToast(error.message)));
els.saveLessonButton.addEventListener("click", saveLessonToBank);
els.loadLessonButton.addEventListener("click", loadSelectedLesson);
els.deleteLessonButton.addEventListener("click", deleteSelectedLesson);
els.savedLessonSelect.addEventListener("change", async () => {
  const lesson = state.savedLessons.find((item) => item.id === els.savedLessonSelect.value);
  if (!lesson) return;
  els.moduleSelect.value = normalizeModule(lesson.module);
  els.lessonTitle.value = lesson.lessonTitle || lesson.title || "";
});
els.moduleSelect.addEventListener("change", renderSavedLessons);
els.quizForm.addEventListener("submit", createSession);
els.copyJoinButton.addEventListener("click", copyJoinLink);
els.startButton.addEventListener("click", () => hostCommand("start"));
els.revealButton.addEventListener("click", () => hostCommand("reveal"));
els.nextButton.addEventListener("click", () => hostCommand("next"));
els.finishButton.addEventListener("click", () => hostCommand("finish"));
clearQuizEditor();
refreshQuestionBank().catch((error) => showToast(error.message));
restoreFromUrl().catch((error) => showToast(error.message));
