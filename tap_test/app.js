"use strict";

const POSITIONS = [
  [0.50, 0.50],
  [0.15, 0.16],
  [0.85, 0.16],
  [0.15, 0.84],
  [0.85, 0.84],
  [0.50, 0.16],
  [0.50, 0.84],
  [0.15, 0.50],
  [0.85, 0.50],
];

const MESSAGES = {
  en: {
    controls: "Test controls",
    instruction: "Tap the crosshair. Each tap moves it.",
    tolerance: "Hit tolerance",
    reset: "Reset",
    export: "Export JSON",
    targetArea: "Tap accuracy target area",
    target: "Target",
    boardHint: "Your landing point will appear here",
    lastError: "Last error",
    results: "Measurement results",
    measurements: "Measurements",
    live: "LIVE",
    meanError: "Mean error",
    samples: "Samples",
    p95: "P95 error",
    hitRate: "Hit rate",
    bias: "Mean bias (X / Y)",
    note: "CSS pixels equal iOS logical points at default zoom. Keep browser zoom at 100%.",
    history: "Recent samples",
    sample: "Sample",
    distance: "Distance",
    result: "Result",
    noSamples: "No samples yet",
    footer: "Local-only measurement · No data leaves this browser",
    hit: "HIT",
    miss: "MISS",
    complete: "9 samples complete. Export or reset to run again.",
  },
  zh: {
    controls: "测试控制",
    instruction: "点击十字准星，每次点击后目标会移动。",
    tolerance: "命中容差",
    reset: "重置",
    export: "导出 JSON",
    targetArea: "点击精度目标区域",
    target: "目标",
    boardHint: "实际落点将显示在这里",
    lastError: "上次误差",
    results: "测量结果",
    measurements: "测量数据",
    live: "实时",
    meanError: "平均误差",
    samples: "样本",
    p95: "P95 误差",
    hitRate: "命中率",
    bias: "平均偏移（X / Y）",
    note: "默认缩放下，CSS 像素等于 iOS 逻辑点。请保持浏览器缩放为 100%。",
    history: "最近样本",
    sample: "样本",
    distance: "距离",
    result: "结果",
    noSamples: "暂无样本",
    footer: "仅本地测量 · 数据不会离开此浏览器",
    hit: "命中",
    miss: "未命中",
    complete: "已完成 9 个样本，可导出或重置后再测。",
  },
};

const board = document.querySelector("#board");
const target = document.querySelector("#target");
const landing = document.querySelector("#landing");
const toleranceInput = document.querySelector("#tolerance");
const historyBody = document.querySelector("#history");
let language = navigator.language.toLowerCase().startsWith("zh") ? "zh" : "en";
let samples = [];
let targetIndex = 0;

function t(key) {
  return MESSAGES[language][key];
}

function setLanguage(nextLanguage) {
  language = nextLanguage;
  document.documentElement.lang = language === "zh" ? "zh-CN" : "en";
  document.querySelector("#language").textContent = language === "zh" ? "English" : "中文";
  document.querySelectorAll("[data-i18n]").forEach((element) => {
    element.textContent = t(element.dataset.i18n);
  });
  document.querySelectorAll("[data-i18n-aria]").forEach((element) => {
    element.setAttribute("aria-label", t(element.dataset.i18nAria));
  });
  updateReadings();
  renderHistory();
}

function placeTarget() {
  const position = POSITIONS[targetIndex];
  target.style.left = `${position[0] * 100}%`;
  target.style.top = `${position[1] * 100}%`;
  document.querySelector("#target-coordinate").textContent = `${String(targetIndex + 1).padStart(2, "0")} / 09`;
}

function rounded(value) {
  return Math.round(value * 100) / 100;
}

function percentile95(values) {
  if (!values.length) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const index = (sorted.length - 1) * 0.95;
  const lower = Math.floor(index);
  const fraction = index - lower;
  return sorted[lower] + (sorted[Math.ceil(index)] - sorted[lower]) * fraction;
}

function updateReadings() {
  const distances = samples.map((sample) => sample.error);
  const mean = distances.length ? distances.reduce((sum, value) => sum + value, 0) / distances.length : null;
  const hits = samples.filter((sample) => sample.hit).length;
  document.querySelector("#sample-count").textContent = String(samples.length);
  document.querySelector("#mean-error").textContent = mean === null ? "—" : rounded(mean).toFixed(2);
  document.querySelector("#p95-error").textContent = distances.length ? rounded(percentile95(distances)).toFixed(2) : "—";
  document.querySelector("#hit-rate").textContent = samples.length ? rounded(hits / samples.length * 100).toFixed(1) : "—";
  document.querySelector("#bias-x").textContent = samples.length ? rounded(samples.reduce((sum, sample) => sum + sample.dx, 0) / samples.length).toFixed(2) : "—";
  document.querySelector("#bias-y").textContent = samples.length ? rounded(samples.reduce((sum, sample) => sum + sample.dy, 0) / samples.length).toFixed(2) : "—";
  document.querySelector("#board-empty").textContent = samples.length >= POSITIONS.length ? t("complete") : t("boardHint");
}

function renderHistory() {
  if (!samples.length) {
    historyBody.innerHTML = `<tr class="empty-row"><td colspan="5">${t("noSamples")}</td></tr>`;
    return;
  }
  historyBody.replaceChildren();
  samples.slice(-6).reverse().forEach((sample) => {
    const row = document.createElement("tr");
    const values = [String(sample.index + 1).padStart(2, "0"), signed(sample.dx), signed(sample.dy), sample.error.toFixed(2)];
    values.forEach((value) => {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.appendChild(cell);
    });
    const result = document.createElement("td");
    result.textContent = sample.hit ? t("hit") : t("miss");
    result.className = sample.hit ? "result-hit" : "result-miss";
    row.appendChild(result);
    historyBody.appendChild(row);
  });
}

function signed(value) {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}`;
}

function recordTap(event) {
  if (!event.isPrimary || samples.length >= POSITIONS.length) return;
  event.preventDefault();
  const boardBox = board.getBoundingClientRect();
  const targetBox = target.getBoundingClientRect();
  const expectedX = targetBox.left + targetBox.width / 2;
  const expectedY = targetBox.top + targetBox.height / 2;
  const dx = event.clientX - expectedX;
  const dy = event.clientY - expectedY;
  const error = Math.hypot(dx, dy);
  const tolerance = Number(toleranceInput.value);
  const sample = {
    index: targetIndex,
    expected: { x: rounded(expectedX - boardBox.left), y: rounded(expectedY - boardBox.top) },
    actual: { x: rounded(event.clientX - boardBox.left), y: rounded(event.clientY - boardBox.top) },
    dx: rounded(dx),
    dy: rounded(dy),
    error: rounded(error),
    hit: error <= tolerance,
    pointerType: event.pointerType,
    timestamp: new Date().toISOString(),
  };
  samples.push(sample);
  landing.style.left = `${event.clientX - boardBox.left}px`;
  landing.style.top = `${event.clientY - boardBox.top}px`;
  landing.classList.add("visible");
  document.querySelector("#last-error").textContent = `${sample.error.toFixed(2)} px`;
  document.querySelector("#last-detail").textContent = `ΔX ${signed(sample.dx)} · ΔY ${signed(sample.dy)}`;
  targetIndex = Math.min(samples.length, POSITIONS.length - 1);
  placeTarget();
  updateReadings();
  renderHistory();
}

function reset() {
  samples = [];
  targetIndex = 0;
  landing.classList.remove("visible");
  document.querySelector("#last-error").textContent = "—";
  document.querySelector("#last-detail").textContent = "ΔX — · ΔY —";
  placeTarget();
  updateReadings();
  renderHistory();
}

function exportJson() {
  const report = {
    schemaVersion: 1,
    exportedAt: new Date().toISOString(),
    language,
    tolerance: Number(toleranceInput.value),
    viewport: { width: window.innerWidth, height: window.innerHeight, devicePixelRatio: window.devicePixelRatio },
    userAgent: navigator.userAgent,
    samples,
  };
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `tap-lab-${Date.now()}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

board.addEventListener("pointerdown", recordTap);
document.querySelector("#reset").addEventListener("click", reset);
document.querySelector("#export").addEventListener("click", exportJson);
document.querySelector("#language").addEventListener("click", () => setLanguage(language === "zh" ? "en" : "zh"));
window.addEventListener("resize", placeTarget);

document.querySelector("#device-info").textContent = `${window.innerWidth}×${window.innerHeight} · DPR ${window.devicePixelRatio}`;
window.tapLab = Object.freeze({
  getState: () => ({ targetIndex, sampleCount: samples.length, samples: samples.map((sample) => ({ ...sample })) }),
});
setLanguage(language);
placeTarget();
