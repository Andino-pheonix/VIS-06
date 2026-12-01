"use strict";

const el = id => document.getElementById(id);
const put = (id, value) => { el(id).textContent = value; };
const pct = value => (100 * value).toFixed(1) + "%";
const signed = angle => angle === 0 ? "不转动" : `${angle < 0 ? "向左" : "向右"} ${Math.abs(angle)}°`;
const delayNames = {0: "即时到达", 6: "延迟 6 帧", "-1": "反馈缺失"};
const frameControls = ["play", "pause", "prev", "next", "frame"];
const rgb = el("rgb"), overlay = el("overlay"), map = el("map");
const sceneCtx = rgb.getContext("2d", {alpha: false});
const guideCtx = overlay.getContext("2d");
const fixedCtx = el("fixed-rgb").getContext("2d", {alpha: false});
const fixedGuide = el("fixed-overlay").getContext("2d");
const mapCtx = map.getContext("2d");
const state = {room: 1, frame: -1, revision: 0, timer: null, preview: null, frozen: null, source: -1,
               pendingScore: null, resultShown: false, batchRevision: null};

async function request(path, data) {
  const options = data ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)} : {};
  const response = await fetch(path, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "无法读取本机演示。");
  return payload;
}

function settings() {
  return {room: state.room, yaw: Number(el("yaw").value), red: el("red").checked,
          blue: el("blue").checked, delay: Number(el("delay").value)};
}

function drawPath(ctx, points) {
  ctx.beginPath();
  for (const [i, [x, y]] of points.entries()) {
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
}

function drawDot(ctx, x, y, radius, fill) {
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, Math.PI * 2);
  ctx.fillStyle = fill;
  ctx.fill();
}

function drawMap(view, index) {
  const ctx = mapCtx, width = map.width, height = map.height;
  ctx.fillStyle = "#102d2d";
  ctx.fillRect(0, 0, width, height);
  const left = 38, right = width - 38, top = 18, bottom = height - 28;
  const px = x => left + (x + view.room_width) / (2 * view.room_width) * (right - left);
  const py = z => bottom - (z + 2) / (view.room_depth + 2) * (bottom - top);
  ctx.fillStyle = "#1b3b38";
  ctx.fillRect(left, top, right - left, bottom - top);
  ctx.strokeStyle = "#45655d";
  ctx.strokeRect(left, top, right - left, bottom - top);
  ctx.strokeStyle = "#35564f";
  ctx.lineWidth = 1;
  for (let z = -1; z < view.room_depth; z++) drawPath(ctx, [[left, py(z)], [right, py(z)]]);
  for (let x = -4; x <= 4; x++) drawPath(ctx, [[px(x), top], [px(x), bottom]]);

  const worldAngle = angle => angle * Math.PI / 180;
  const endpoint = (angle, distance) => [px(Math.sin(worldAngle(angle)) * distance),
                                         py(Math.cos(worldAngle(angle)) * distance)];
  const eye = [px(0), py(0)];
  const current = view.yaw[index], half = view.horizontal_fov / 2;
  ctx.save();
  ctx.beginPath(); ctx.rect(left, top, right - left, bottom - top); ctx.clip();
  ctx.beginPath(); ctx.moveTo(...eye);
  for (let i = 0; i <= 24; i++) ctx.lineTo(...endpoint(current - half + i * half / 12, 5.35));
  ctx.closePath(); ctx.fillStyle = "#60ba9d43"; ctx.fill();
  ctx.strokeStyle = "#6cafa1"; ctx.lineWidth = 1.3; ctx.stroke();
  for (const [x, z, radius] of view.objects) drawDot(ctx, px(x), py(z), radius * 29, "#649082");
  const t = Math.min(1, Math.max(0, (view.timeline[index] + 1) / 6));
  const eased = t * t * (3 - 2 * t);
  for (const [ball, color] of view.balls.map((ball, i) => [ball, i === 0 ? "#ff8b78" : "#71c3ff"])) {
    const x = px(ball.x + eased * ball.dx), y = py(ball.z);
    if (ball.moved) {
      const originX = px(ball.x), targetX = px(ball.x + ball.dx);
      ctx.lineWidth = 1.4;
      ctx.strokeStyle = color;
      ctx.setLineDash([3, 3]);
      ctx.beginPath(); ctx.arc(originX, y, 8, 0, Math.PI * 2); ctx.stroke();
      ctx.setLineDash([]);
      const side = Math.sign(targetX - originX);
      if (side) {
        // Keep tiny motion vectors legible without moving the true endpoints.
        const row = y - 15, middle = (originX + targetX) / 2;
        const half = Math.max(9, Math.abs(targetX - originX) / 2);
        const tip = middle + side * half;
        drawPath(ctx, [[middle - side * half, row], [tip, row]]);
        drawPath(ctx, [[tip - side * 5, row - 3], [tip, row], [tip - side * 5, row + 3]]);
      }
    }
    drawDot(ctx, x, y, 7, "#193333");
    drawDot(ctx, x, y, 5.4, color);
  }
  ctx.strokeStyle = "#effdce"; ctx.lineWidth = 1.8;
  ctx.setLineDash([4, 4]); drawPath(ctx, [eye, endpoint(view.yaw[0], 2.4)]); ctx.setLineDash([]);
  const end = endpoint(view.yaw.at(-1), 2.4);
  drawPath(ctx, [eye, end]);
  const tip = Math.atan2(end[1] - eye[1], end[0] - eye[0]);
  drawPath(ctx, [[end[0] - Math.cos(tip + .52) * 9, end[1] - Math.sin(tip + .52) * 9],
                end, [end[0] - Math.cos(tip - .52) * 9, end[1] - Math.sin(tip - .52) * 9]]);
  drawDot(ctx, ...eye, 5, "#f6ffd8");
  ctx.restore();
  ctx.fillStyle = "#c4d8d2";
  ctx.font = '13px "Microsoft YaHei", sans-serif';
  ctx.fillText("眼睛", eye[0] + 11, eye[1] + 15);
}

function drawFixedOrigins(tracks, index) {
  fixedGuide.clearRect(0, 0, rgb.width, rgb.height);
  if (index === 0) return;
  for (const track of tracks) {
    const [x, y] = track.points[0];
    const [currentX, currentY] = track.points[index];
    fixedGuide.shadowColor = "#122523";
    fixedGuide.shadowBlur = 3;
    fixedGuide.strokeStyle = track.kind === "target" ? "#ffb0a2" : "#9cddff";
    fixedGuide.lineWidth = 1.7;
    fixedGuide.setLineDash([3, 3]);
    fixedGuide.beginPath();
    fixedGuide.arc(x, y, 7, 0, Math.PI * 2);
    fixedGuide.stroke();
    drawPath(fixedGuide, [[x, y], [currentX, currentY]]);
  }
  fixedGuide.setLineDash([]);
}

function paint() {
  const view = state.preview;
  if (!view) return;
  const index = view.timeline.indexOf(state.frame);
  const shown = Math.min(state.frame, view.input_times[1]);
  const source = view.display_times.indexOf(shown);
  if (state.source !== source) {
    sceneCtx.drawImage(view.images[source], 0, 0);
    fixedCtx.drawImage(view.fixedImages[source], 0, 0);
    drawFixedOrigins(view.fixed_tracks, source);
    state.source = source;
  }
  rgb.dataset.sceneTime = shown;
  if (view.input_times.includes(shown)) rgb.dataset.inputTime = shown;
  else delete rgb.dataset.inputTime;
  const ctx = guideCtx;
  ctx.clearRect(0, 0, rgb.width, rgb.height);
  const positions = view.gaze_path_px[source];
  const [x, y] = positions[index], [endX, endY] = positions.at(-1);
  ctx.shadowColor = "#0d302d"; ctx.shadowBlur = 3;
  ctx.strokeStyle = "#efffbd"; ctx.lineWidth = 1.8; ctx.setLineDash([5, 5]);
  drawPath(ctx, positions);
  ctx.setLineDash([]);
  drawPath(ctx, [[endX, endY - 6], [endX + 6, endY], [endX, endY + 6], [endX - 6, endY], [endX, endY - 6]]);
  ctx.beginPath(); ctx.arc(x, y, view.fovea_px, 0, Math.PI * 2); ctx.stroke();
  drawDot(ctx, x, y, 3, "#f5ffd3");
  drawMap(view, index);
  el("frame").value = state.frame;
  put("frame-label", `当前帧 ${String(state.frame).replace("-", "−")}`);
  el("readout-label").dataset.active = String(state.frame === view.readout);
  const name = shown === view.input_times[0] ? "扫前原图 · 模型输入" :
    shown === view.input_times[1] ? "落稳原图 · 模型输入" : "扫视中间帧 · 仅供观察";
  put("input-label", name);
  el("prev").disabled = state.frame <= view.timeline[0];
  el("next").disabled = state.frame >= view.timeline.at(-1);
  presentAtReadout();
}

function stop() {
  clearInterval(state.timer);
  state.timer = null;
}

function moveFrame(delta) {
  const frames = state.preview.timeline;
  state.frame = Math.max(frames[0], Math.min(frames.at(-1), state.frame + delta));
  paint();
}

function frameImage(src) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("无法解码输入帧。"));
    img.src = src;
  });
}

function updateArchive() {
  if (!state.frozen) return;
  const archive = state.frozen, delay = settings().delay;
  put("effect", `+${archive.effect.toFixed(2)} d′`);
  put("ci", `95% 区间 [${archive.ci.map(v => v.toFixed(2)).join("，")}] · ${archive.rooms} 房 / ${archive.trials} 试次`);
  put("archive-delay", "干扰试次（仅蓝球移动）");
  put("archive-count", `${delayNames[delay]} · ${archive.trap_trials} 题`);
  put("frozen-missing", `眼位反馈缺失时，CD+ 正确率为 ${pct(archive.missing_accuracy.full)}，CD− 为 ${pct(archive.missing_accuracy.zero)}（与随机水平相当，本对照在此阈值下全判静止）。`);
  put("archive-full", pct(archive.trap_accuracy[delay].full));
  put("archive-zero", pct(archive.trap_accuracy[delay].zero));
}

function status(message) {
  put("preview-status", message);
  put("result-status", message);
}

function markChanged() {
  stop();
  state.revision++;
  put("room", String(state.room).padStart(2, "0"));
  put("yaw-label", signed(settings().yaw));
  updateArchive();
  state.pendingScore = null;
  if (state.preview || state.caseSettings) {
    status("实验条件已变更，请点击「运行实验」重新推理");
    el("trial-output").classList.add("stale");
    document.querySelector(".view-grid").classList.add("stale");
    document.querySelector(".map-card").classList.add("stale");
  }
  if (state.batchRevision !== null) el("live-batch").classList.add("stale");
  document.body.dataset.scored = "false";
  for (const id of frameControls) el(id).disabled = true;
  el("run-trial").disabled = !state.frozen;
}

function mechanism(score, params) {
  const feedback = params.delay === 0 ? "早期读出已获得眼位反馈" :
    params.delay === 6 ? "早期读出时眼位反馈仍不完整" : "早期读出全程无扫后眼位反馈";
  const full = score.results.full.moved === score.truth;
  const zero = score.results.zero.moved === score.truth;
  if (!score.truth && params.blue) {
    if (full && zero) return `${feedback}。两组均排除了蓝球位移造成的干扰。`;
    const mistaken = !full && !zero ? "两组" : full ? "CD−" : "CD+";
    return `${feedback}。${mistaken}把仅蓝球移动的试次判为目标运动，出现干扰误报。`;
  }
  const outcome = score.truth ? "检出目标运动" : "排除由眼动造成的目标表观位移";
  if (full && !zero) return `${feedback}。CD+ 正确${outcome}而 CD− 判错，符合扫视指令副本可提供补偿线索的预期。`;
  if (!full && zero) return `${feedback}。CD− 正确${outcome}，CD+ 在本试次判错。`;
  if (full && zero) return `${feedback}。两组均正确${outcome}。`;
  return `${feedback}。两组均${score.truth ? "漏报了目标运动" : "将静止目标误判为移动"}。`;
}

function showScore(score, params) {
  put("truth", score.truth ? "真值：目标移动" : "真值：目标静止");
  put("agreement", score.results.full.moved === score.results.zero.moved ? "两组判定一致" : "两组判定不同");
  for (const [name, result] of Object.entries(score.results)) {
    put(`${name}-decision`, result.moved ? "判定：目标移动" : "判定：目标静止");
    put(`${name}-probability`, pct(result.probability));
    el(`${name}-progress`).value = result.probability;
    const correct = result.moved === score.truth;
    put(`${name}-verdict`, correct ? "✓ 正确" : "✗ 错误");
    el(`${name}-verdict`).dataset.correct = String(correct);
  }
  put("score-note", `早期读出 t=7 · 共同判动阈值 ${pct(score.threshold)} · 双网络推理 ${score.inference_ms.toFixed(0)} 毫秒。分数为模型输出。`);
  put("mechanism", `机制解读｜${mechanism(score, params)}`);
  el("mechanism").hidden = false;
  el("trial-output").classList.remove("stale");
  put("result-status", "早期读出已完成");
  document.body.dataset.scored = "true";
}

function presentAtReadout() {
  if (!state.resultShown && state.pendingScore && state.frame === state.preview.readout) {
    state.resultShown = true;
    showScore(state.pendingScore, state.caseSettings);
  }
}

function replay() {
  stop();
  if (state.frame === state.preview.timeline.at(-1)) {
    state.frame = state.preview.timeline[0];
    paint();
  }
  state.timer = setInterval(() => {
    moveFrame(1);
    if (state.frame === state.preview.timeline.at(-1)) stop();
  }, 215);
}

async function runExperiment() {
  stop();
  const revision = ++state.revision;
  const params = settings();
  state.caseSettings = params;
  state.pendingScore = null;
  state.resultShown = false;
  document.body.dataset.scored = "false";
  el("run-trial").disabled = true;
  for (const id of frameControls) el(id).disabled = true;
  el("trial-output").classList.add("stale");
  status("正在渲染模型输入并准备推理");
  try {
    const preview = await request("/api/preview", params);
    const [images, fixedAfterStart] = await Promise.all([
      Promise.all(preview.frames.map(frameImage)),
      Promise.all((preview.fixed_after_start ?? []).map(frameImage))
    ]);
    preview.images = images;
    preview.fixedImages = preview.fixed_after_start === null ? images :
      fixedAfterStart.length ? [images[0], ...fixedAfterStart] : images.map(() => images[0]);
    if (revision !== state.revision) return;
    state.preview = preview;
    state.frame = preview.timeline[0];
    state.source = -1;
    document.querySelector(".view-grid").classList.remove("stale");
    document.querySelector(".map-card").classList.remove("stale");
    for (const id of frameControls) el(id).disabled = false;
    paint();
    put("preview-status", "真实视觉输入已加载");
    put("result-status", "等待早期读出");
    replay();
    const score = await request("/api/score", params);
    if (revision !== state.revision) return;
    state.pendingScore = score;
    presentAtReadout();
  } catch (error) {
    if (revision === state.revision) status(error.message);
  } finally {
    if (revision === state.revision) el("run-trial").disabled = false;
  }
}

el("next-room").addEventListener("click", () => { state.room++; markChanged(); });
el("yaw").addEventListener("input", markChanged);
for (const id of ["red", "blue", "delay"]) el(id).addEventListener("change", markChanged);
el("randomize").addEventListener("click", () => {
  state.room += 1 + Math.floor(Math.random() * 50);
  el("yaw").value = Math.floor(Math.random() * 37) - 18;
  el("red").checked = Math.random() < .5;
  el("blue").checked = Math.random() < .5;
  el("delay").value = [0, 6, -1][Math.floor(Math.random() * 3)];
  markChanged();
});
el("run-trial").addEventListener("click", runExperiment);
el("prev").addEventListener("click", () => { stop(); moveFrame(-1); });
el("next").addEventListener("click", () => { stop(); moveFrame(1); });
el("pause").addEventListener("click", stop);
el("frame").addEventListener("input", () => {
  stop(); state.frame = Number(el("frame").value); paint();
});
el("play").addEventListener("click", () => {
  state.frame = state.preview.timeline[0];
  paint();
  replay();
});

el("count").addEventListener("input", () => {
  put("run", el("count").validity.valid && el("count").value !== "" ? `连跑 ${el("count").value} 轮` : "开始连跑");
});

el("run").addEventListener("click", async () => {
  const count = Number(el("count").value);
  if (count < 4 || count > 80 || !Number.isInteger(count)) {
    put("batch-status", "轮数请输入 4 至 80 之间的整数。");
    return;
  }
  const revision = state.revision;
  const button = el("run");
  state.batchRevision = null;
  el("live-batch").classList.remove("stale");
  button.disabled = true;
  document.body.dataset.batch = "false";
  put("batch-status", `计算中 · 正在运行 ${count} 个新房间`);
  for (const id of ["batch-full", "batch-zero", "batch-trap-full", "batch-trap-zero"]) put(id, "—");
  try {
    const report = await request("/api/batch", {...settings(), count});
    for (const [mode, metrics] of Object.entries(report.metrics)) {
      put(`batch-${mode}`, pct(metrics.accuracy));
      put(`batch-trap-${mode}`, pct(metrics.trap_accuracy));
    }
    put("batch-status", `${report.trials} 轮完成 · 其中 ${report.trap_trials} 道只动蓝球正确率 · ${signed(report.yaw)} · ${delayNames[report.delay]} · ${(report.wall_ms / 1000).toFixed(1)} 秒`);
    state.batchRevision = revision;
    el("live-batch").classList.toggle("stale", revision !== state.revision);
    document.body.dataset.batch = "true";
  } catch (error) {
    put("batch-status", error.message);
  } finally {
    button.disabled = false;
  }
});

request("/api/info").then(info => {
  const params = info.default;
  state.room = params.room;
  el("yaw").value = params.yaw; el("red").checked = params.red;
  el("blue").checked = params.blue; el("delay").value = params.delay;
  state.frozen = info.frozen;
  put("device", `${info.device.toUpperCase()} · 训练种子 0 的两套权重`);
  markChanged();
  el("run").disabled = false;
}).catch(error => put("preview-status", error.message));
