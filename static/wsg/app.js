const form = document.querySelector("#signalForm");
const generateButton = document.querySelector("#generateButton");
const refreshButton = document.querySelector("#refreshButton");
const toast = document.querySelector("#toast");

const fieldIds = [
  "mode", "payloadMode", "asciiText", "bitstring", "toneSymbols", "fs", "baud", "amp", "seed", "bits", "symbols",
  "fc", "exc", "M", "spacing", "gray", "mtNcar", "mtStart", "mtSpacing",
  "mtExc", "mtPskM", "mtPskShare", "mtMod", "impair", "interferencePercent",
  "interferers", "fadeMs", "pre", "post"
];

const fields = Object.fromEntries(fieldIds.map((id) => [id, document.querySelector(`#${id}`)]));
const labels = {
  mode: document.querySelector("#modeLabel"),
  samples: document.querySelector("#samplesLabel"),
  duration: document.querySelector("#durationLabel"),
  rms: document.querySelector("#rmsLabel"),
};
const downloads = {
  wav: document.querySelector("#wavDownload"),
  raw16: document.querySelector("#rawDownload"),
  csv: document.querySelector("#csvDownload"),
};
const canvases = {
  time: document.querySelector("#timeCanvas"),
  spectrum: document.querySelector("#spectrumCanvas"),
};
const interferenceValue = document.querySelector("#interferenceValue");

let lastResult = null;

const defaults = {
  mode: "fsk",
  payloadMode: "random",
  asciiText: "",
  bitstring: "",
  toneSymbols: "",
  fs: 48000,
  baud: 200,
  amp: 0.9,
  seed: 42,
  bits: 2000,
  symbols: 2000,
  fc: 1700,
  exc: 1000,
  M: 4,
  spacing: 300,
  gray: true,
  mtNcar: 8,
  mtStart: 600,
  mtSpacing: 250,
  mtExc: 120,
  mtPskM: 4,
  mtPskShare: 0.5,
  mtMod: "mixed",
  impair: false,
  interferencePercent: 35,
  interferers: 2,
  fadeMs: 5,
  pre: 150,
  post: 150,
};

function showToast(message) {
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => toast.classList.remove("show"), 3500);
}

function setBusy(isBusy) {
  generateButton.disabled = isBusy;
  generateButton.textContent = isBusy ? "Generating..." : "Generate capture";
}

function getFieldValue(id) {
  const field = fields[id];
  if (field.type === "checkbox") return field.checked;
  if (field.tagName === "SELECT" || field.tagName === "TEXTAREA") return field.value;
  return Number(field.value);
}

function readPayload() {
  const payload = Object.fromEntries(fieldIds.map((id) => [id, getFieldValue(id)]));
  // The generation API and saved captures use seconds for silence.
  payload.pre /= 1000;
  payload.post /= 1000;
  return payload;
}

function writePayload(values) {
  const merged = { ...defaults, ...values };
  for (const [id, value] of Object.entries(merged)) {
    const field = fields[id];
    if (!field) continue;
    if (field.type === "checkbox") field.checked = Boolean(value);
    else field.value = value;
  }
  updateImpairmentLabels();
}

function updateImpairmentLabels() {
  interferenceValue.textContent = `${fields.interferencePercent.value}%`;
}

function scaleCanvas(canvas) {
  const rect = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, Math.floor(rect.width * ratio));
  canvas.height = Math.max(1, Math.floor(rect.height * ratio));
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  return { ctx, width: rect.width, height: rect.height };
}

function clearPlot(ctx, width, height) {
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = "#e4e8e3";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let i = 0; i <= 10; i += 1) {
    const x = (width * i) / 10;
    ctx.moveTo(x, 0);
    ctx.lineTo(x, height);
  }
  for (let i = 0; i <= 4; i += 1) {
    const y = (height * i) / 4;
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
  }
  ctx.stroke();
}

function drawLine(canvas, data, xKey, yKey, yMin, yMax, color, xLabel, yLabel) {
  const { ctx, width, height } = scaleCanvas(canvas);
  clearPlot(ctx, width, height);
  if (!data.length) return;
  const xMin = data[0][xKey];
  const xMax = data[data.length - 1][xKey] || 1;
  const yRange = yMax - yMin || 1;

  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  ctx.beginPath();
  data.forEach((point, index) => {
    const x = ((point[xKey] - xMin) / (xMax - xMin || 1)) * width;
    const y = height - ((point[yKey] - yMin) / yRange) * height;
    if (index === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();

  ctx.fillStyle = "#5f6f69";
  ctx.font = "12px Segoe UI, sans-serif";
  ctx.fillText(yLabel, 10, 18);
  ctx.textAlign = "right";
  ctx.fillText(xLabel, width - 10, height - 10);
  ctx.textAlign = "left";
}

function render(result) {
  lastResult = result;
  const taskLink = document.querySelector("#createTaskLink");
  taskLink.href = result.createTaskUrl;
  taskLink.classList.remove("disabled");
  const meta = result.metadata;
  labels.mode.textContent = meta.mode.toUpperCase();
  labels.samples.textContent = meta.samples.toLocaleString();
  labels.duration.textContent = `${meta.durationMs} ms`;
  labels.rms.textContent = meta.rms.toFixed(5);

  downloads.wav.href = result.downloads.wav;
  downloads.raw16.href = result.downloads.raw16;
  downloads.csv.href = result.downloads.csv;
  for (const link of Object.values(downloads)) link.classList.remove("disabled");

  drawLine(canvases.time, result.timeSeries, "t", "v", -1, 1, "#00796b", "ms", "Amplitude");
  drawLine(canvases.spectrum, result.spectrum, "f", "db", -80, 2, "#ad5d00", "Hz", "dB");
}

function clearAllPlots() {
  for (const canvas of Object.values(canvases)) {
    const { ctx, width, height } = scaleCanvas(canvas);
    clearPlot(ctx, width, height);
  }
}

function syncVisibleOptions() {
  const mode = fields.mode.value;
  const payloadMode = fields.payloadMode.value;

  document.querySelectorAll(".mode-panel, .mode-field").forEach((element) => {
    element.hidden = !element.classList.contains(`mode-${mode}`);
  });

  document.querySelectorAll(".payload-field").forEach((element) => {
    element.hidden = !element.classList.contains(`payload-${payloadMode}`);
  });
}

async function generateSignal(event) {
  if (event) event.preventDefault();
  setBusy(true);
  try {
    const response = await fetch(form.dataset.generateUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": form.querySelector('[name=csrfmiddlewaretoken]').value },
      credentials: "same-origin",
      body: JSON.stringify(readPayload()),
    });
    const result = await response.json();
    if (!response.ok || result.error) throw new Error(result.error || "Generation failed");
    render(result);
  } catch (error) {
    showToast(error.message);
  } finally {
    setBusy(false);
  }
}

async function boot() {
  writePayload(defaults);
  syncVisibleOptions();
  clearAllPlots();
}

form.addEventListener("submit", generateSignal);
refreshButton.addEventListener("click", () => {
  if (lastResult) render(lastResult);
});
fields.mode.addEventListener("change", syncVisibleOptions);
fields.payloadMode.addEventListener("change", syncVisibleOptions);
fields.interferencePercent.addEventListener("input", updateImpairmentLabels);

boot().catch((error) => showToast(error.message));
