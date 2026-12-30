// Training a voice: read sentences, watch the training, compare, keep.
// Without an NVIDIA card there is no training: five sentences, then the voice is saved.
import { $, ICON, api, chooseVoice, color, decode, duration, openNewVoice, quiet, say, sleep, wavBlob } from "./app.js";
import { closeMic, meter, micHelp, openMic } from "./mic.js";

const VIEWS = ["t-name", "t-record", "t-run", "t-compare"];
const BUSY = ["preparing", "training"];
let sentences = [], minTakes = 0, cloneTakes = 0, canTrain = false, projects = [], p = null, at = 0, askDelete = false;
const sound = new Audio();

const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });
const url = (tail = "") => `api/training/${p.id}${tail}`;
const taken = (n) => String(n) in p.takes;
const count = () => Object.keys(p.takes).length;

// ── The list of voices in training, in the side panel ───────────────────────
async function refresh() {
  const t = await (await api("api/training")).json();
  ({ sentences, min_takes: minTakes, clone_takes: cloneTakes, can_train: canTrain, projects } = t);
  $("train-offer").hidden = false;
  $("train-new").textContent = $("t-head").textContent = canTrain ? "Luyện giọng riêng" : `Ghi ${cloneTakes} câu`;
  $("train-why").textContent = canTrain ? `Đọc ${cloneTakes} câu ngắn là lưu được giọng. Đọc thêm nhiều câu thì máy luyện theo giọng của bạn, giống hơn nữa.`
    : `Đọc ${cloneTakes} câu ngắn thay cho một đoạn, giọng sẽ giống hơn.`;
  drawProjects();
  const busy = projects.find((x) => BUSY.includes(x.state));
  if (busy) watch(busy.id);
}
function drawProjects() {
  $("projects").replaceChildren(...projects.map((x) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "project";
    b.innerHTML = "<b></b><small></small>";
    b.firstChild.textContent = x.name;
    b.lastChild.textContent = BUSY.includes(x.state) ? `Đang luyện, xong ${x.percent}%`
      : x.state === "compare" ? "Đã luyện xong, bấm để nghe và chọn" : `Đã ghi ${Object.keys(x.takes).length} câu, bấm để ghi tiếp`;
    b.addEventListener("click", () => open(x));
    return b;
  }));
}
function update(view) {
  const i = projects.findIndex((x) => x.id === view.id);
  if (i < 0) projects.push(view); else projects[i] = view;
  if (p?.id === view.id) p = view;
  drawProjects();
}

// ── Opening and closing ─────────────────────────────────────────────────────
function show(id) {
  for (const v of VIEWS) $(v).hidden = v !== id;
}
function open(project) {
  quiet(); p = project; askDelete = false;
  document.body.classList.add("training"); $("train").hidden = false; $("train").scrollTo({ top: 0 });
  if (!p) { show("t-name"); $("train-name").value = ""; return $("train-name").focus(); }
  at = nextMissing(0);
  draw(true);
}
function close() {
  dropTake(); releaseMic(); sound.pause(); p = null;
  $("train").hidden = true; document.body.classList.remove("training");
  if (!$("new-voice").hidden) openNewVoice(false);
}
$("train-new").addEventListener("click", () => open(null));
$("train-back").addEventListener("click", close);
$("t-name").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { const made = await (await post("api/training", { name: $("train-name").value })).json(); update(made); open(made); }
  catch (err) { $("train-name").setCustomValidity(err.message); $("train-name").reportValidity(); }
});
$("train-name").addEventListener("input", () => $("train-name").setCustomValidity(""));

function draw(focus = false) {
  if (!p) return;
  if (BUSY.includes(p.state)) { show("t-run"); drawRun(); if (focus) $("t-title").focus(); }
  else if (p.state === "compare") { show("t-compare"); drawHear(); if (focus) $("t-compare").querySelector("h2").focus(); }
  else { show("t-record"); drawRecord(); say($("t-msg"), p.message, true); if (focus) $("t-rec").focus(); }
}

// ── Recording sentence by sentence ──────────────────────────────────────────
let mic = null, level = null, rec = null, saving = false, turn = 0;

function nextMissing(from) {
  for (let i = 0; i < sentences.length; i++) { const n = (from + i) % sentences.length; if (!taken(n)) return n; }
  return Math.min(from, sentences.length - 1);
}
function drawRecord() {
  const n = count(), all = sentences.length;
  $("t-where").textContent = `Giọng ${p.name.replace(/^giọng /i, "")}, câu ${at + 1} trên ${all}`;
  $("t-sentence").textContent = sentences[at];
  $("t-rec").textContent = saving ? "Đang lưu…" : rec ? "Đọc xong" : taken(at) ? "Ghi lại câu này" : "Ghi câu này";
  $("t-rec").classList.toggle("live", !!rec); $("t-rec").disabled = saving;
  $("t-hear").hidden = !taken(at) || !!rec; $("t-next").hidden = !!rec;
  $("t-sum").textContent = n >= all ? `Đã ghi đủ ${all} câu.`
    : !canTrain ? `Đã ghi ${n} trên ${all} câu. Ngồi chỗ yên tĩnh, miệng cách micro một gang tay, đọc tự nhiên như đang kể chuyện.`
    : n >= minTakes ? `Đã ghi ${n} câu. Có thể luyện ngay, nhưng đọc đủ ${all} câu thì giọng giống hơn.`
    : n >= cloneTakes ? `Đã ghi ${n} câu, lưu giọng được rồi. Ghi thêm ${minTakes - n} câu nữa thì luyện được, giống hơn.`
    : n ? `Đã ghi ${n} câu. Đủ ${cloneTakes} câu là lưu được giọng.`
    : `Đủ ${cloneTakes} câu là lưu được giọng. Muốn luyện thì cần ít nhất ${minTakes} câu, đọc đủ ${all} câu (khoảng 10 phút) thì giọng giống hơn. Ngồi chỗ yên tĩnh, miệng cách micro một gang tay, đọc tự nhiên như đang kể chuyện.`;
  $("t-use").disabled = n < cloneTakes || !!rec || saving;
  $("t-use").className = (canTrain ? "outline" : "solid") + " big";
  $("t-start").hidden = !canTrain;
  $("t-start").disabled = n < minTakes || !!rec || saving;
  $("t-start").className = (n >= all ? "solid" : "outline") + " big";
  $("t-delete").textContent = askDelete ? "Bấm lần nữa để xoá hết" : "Xoá bản ghi";
  drawTakes();
}
function drawTakes() {
  const c = $("t-bars"), w = c.clientWidth, h = c.clientHeight, dpr = devicePixelRatio || 1, n = sentences.length;
  if (!w) return;
  c.width = w * dpr; c.height = h * dpr;
  const g = c.getContext("2d"), step = w / n, thick = Math.max(1.5, step - 3); g.scale(dpr, dpr);
  for (let i = 0; i < n; i++) {
    const bar = taken(i) ? h * Math.min(1, 0.35 + p.takes[i] / 10) : 6;
    g.fillStyle = i === at ? color("--breast") : taken(i) ? color("--leaf") : color("--line");
    g.beginPath(); g.roundRect(i * step, (h - bar) / 2, thick, bar, thick / 2); g.fill();
  }
  $("t-jump").max = n - 1; $("t-jump").value = at;
  $("t-jump").setAttribute("aria-valuetext", `Câu ${at + 1}${taken(at) ? ", đã ghi" : ""}`);
}
addEventListener("resize", () => { if (!$("t-record").hidden) drawTakes(); if (!$("t-run").hidden) drawChart(); });

function go(n) { dropTake(); sound.pause(); at = n; say($("t-msg"), ""); drawRecord(); }
$("t-jump").addEventListener("input", (e) => go(Number(e.target.value)));
$("t-next").addEventListener("click", () => { go(nextMissing((at + 1) % sentences.length)); $("t-rec").focus(); });
$("t-hear").addEventListener("click", () => { sound.src = url(`/takes/${at}?${Date.now()}`); sound.play(); });

$("t-rec").addEventListener("click", async () => {
  if (rec) return finishTake();
  sound.pause(); askDelete = false;
  const mine = ++turn;
  if (!mic) {
    say($("t-msg"), "Hãy cho phép trang dùng micro.");
    let stream;
    try { stream = await openMic({ echoCancellation: false, noiseSuppression: false, autoGainControl: true }); }
    catch (e) {
      say($("t-msg"), "");
      if (mine === turn && p) micHelp(e, () => { $("mic").close(); $("t-rec").click(); });
      return;
    }
    if (mine !== turn || !p) return closeMic(stream);
    mic = stream;
  }
  const parts = [], r = new MediaRecorder(mic), n = at;
  r.ondataavailable = (e) => parts.push(e.data);
  r.onstop = () => { if (!r.dropped) saveTake(n, new Blob(parts, { type: r.mimeType })); };
  r.start(); rec = r;
  r.timer = setTimeout(finishTake, 20000);
  say($("t-msg"), "Đang ghi. Đọc to câu trên rồi bấm Đọc xong.");
  $("t-level").hidden = false; level = meter(mic, $("t-level"));
  drawRecord();
});
function hideLevel() { level?.stop(); level = null; $("t-level").hidden = true; }
function finishTake() {
  const r = rec; if (!r) return;
  clearTimeout(r.timer); hideLevel(); rec = null; saving = true; drawRecord();
  setTimeout(() => r.stop(), 200);                  // people press the button on the last word
}
function dropTake() {
  turn++; hideLevel();
  if (rec) { rec.dropped = true; clearTimeout(rec.timer); rec.stop(); rec = null; }
}
function releaseMic() { closeMic(mic); mic = null; }

async function saveTake(n, blob) {
  const id = p?.id;
  try {
    if (!id) return;
    const { samples, rate } = await decode(blob);
    const view = await (await api(`api/training/${id}/takes/${n}`, { method: "PUT", body: wavBlob(samples, rate) })).json();
    update(view);
    if (p?.id !== id) return;
    say($("t-msg"), "");
    if (at === n) at = nextMissing(n);
  } catch (e) { say($("t-msg"), e.message, true); }
  finally { saving = false; if (p?.id === id && !$("t-record").hidden) { drawRecord(); $("t-rec").focus(); } }
}

async function finish(name) { close(); await chooseVoice(name); $("player").hidden = true;
  say($("msg"), `Đã lưu giọng “${name}”. Bấm nút bên trái để nghe giọng này đọc văn bản của bạn.`); }

$("t-use").addEventListener("click", async () => {
  dropTake(); saving = true; drawRecord(); say($("t-msg"), "Đang lưu giọng…");
  try {
    const { name } = await (await post(url("/clone"))).json();
    projects = (await (await api("api/training")).json()).projects; drawProjects();
    saving = false; await finish(name);
  } catch (e) { saving = false; if (p) { drawRecord(); say($("t-msg"), e.message, true); } }
});
$("t-start").addEventListener("click", async () => {
  dropTake(); releaseMic(); sound.pause();
  try { update(await (await post(url("/start"))).json()); draw(true); watch(p.id); }
  catch (e) { say($("t-msg"), e.message, true); }
});
$("t-delete").addEventListener("click", async () => {
  if (!askDelete) { askDelete = true; return drawRecord(); }
  try {
    await api(url(), { method: "DELETE" });
    projects = projects.filter((x) => x.id !== p.id); drawProjects(); close();
  } catch (e) { say($("t-msg"), e.message, true); }
});

// ── Watching the training ───────────────────────────────────────────────────
let watching = null;
async function watch(id) {
  if (watching === id) return;
  watching = id;
  while (watching === id) {
    let view;
    try { view = await (await api(`api/training/${id}`)).json(); }
    catch (e) { if (p?.id === id) $("t-left").textContent = e.message; await sleep(2000); continue; }
    const over = !BUSY.includes(view.state);
    update(view);
    if (p?.id === id) draw(over);
    if (over) { watching = null; return; }
    await sleep(1000);
  }
}
function drawRun() {
  const training = p.state === "training", going = training && p.done > 0;
  $("t-title").textContent = `Đang luyện giọng ${p.name.replace(/^giọng /i, "")}`;
  $("t-percent").textContent = `${p.percent}%`; $("t-bar").value = p.percent;
  $("t-left").textContent = (p.left != null ? (p.left > 5 ? `Còn khoảng ${duration(p.left)}. ` : "Sắp xong. ") : "")
    + "Bạn có thể quay lại đọc văn bản, chỉ cần đừng tắt app.";
  const steps = [
    training ? `Đã chuẩn bị ${count()} câu ghi âm` : `Đang chuẩn bị câu ghi âm ${p.done} trên ${p.total}`,
    going ? `Đang luyện, lượt ${p.done} trên ${p.total}` : training ? "Đang mở công cụ luyện giọng" : "Luyện theo giọng của bạn",
    "Nghe so sánh rồi chọn bản muốn giữ",
  ];
  [...$("t-steps").children].forEach((li, i) => { li.textContent = steps[i]; li.className = i < training ? "done" : i === +training ? "now" : ""; });
  drawChart();
}

// One line: the error on a few recordings the training never sees.
function drawChart(hover = null) {
  const pts = p?.curve ?? [];
  $("t-chart").hidden = pts.length < 2;
  if (pts.length < 2) return;
  const svg = $("t-chart").querySelector("svg"), w = svg.clientWidth, h = 150, left = 4, right = 52, top = 22, bottom = 26;
  const values = pts.map((x) => x[1]), lo = Math.min(...values), hi = Math.max(...values), total = p.total || pts.at(-1)[0];
  const X = (s) => left + (s / total) * (w - left - right), Y = (v) => top + ((hi - v) / (hi - lo || 1)) * (h - top - bottom);
  const num = (v) => v.toFixed(2).replace(".", ","), [first, last] = [pts[0], pts.at(-1)], text = (x, y, t, a = "start") => `<text x="${x}" y="${y}" text-anchor="${a}">${t}</text>`;
  const mark = hover == null ? last : pts[hover];
  svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  svg.innerHTML = `<line class="base" x1="${left}" x2="${w - right}" y1="${h - bottom + 6}" y2="${h - bottom + 6}"/>`
    + text(left, h - 4, "Lượt 1") + text(w - right, h - 4, `Lượt ${total}`, "end")
    + (hover == null ? "" : `<line class="base" x1="${X(mark[0])}" x2="${X(mark[0])}" y1="${top - 6}" y2="${h - bottom + 6}"/>`)
    + `<polyline points="${pts.map(([s, v]) => `${X(s)},${Y(v)}`).join(" ")}"/>`
    + `<circle cx="${X(mark[0])}" cy="${Y(mark[1])}" r="5"/>`
    + text(X(first[0]), Y(first[1]) - 9, num(first[1])) + text(X(last[0]) + 10, Y(last[1]) + 5, num(last[1]));
  $("t-tip").textContent = hover == null ? "" : `Lượt ${mark[0]}: mức sai ${num(mark[1])}`;
  svg.onpointermove = (e) => {
    const x = e.clientX - svg.getBoundingClientRect().left;
    let best = 0; pts.forEach((q, i) => { if (Math.abs(X(q[0]) - x) < Math.abs(X(pts[best][0]) - x)) best = i; });
    drawChart(best);
  };
  svg.onpointerleave = () => drawChart();
}
$("t-stop").addEventListener("click", async () => {
  $("t-stop").disabled = true; $("t-stop").textContent = "Đang dừng…";
  try { await post(url("/stop")); } catch (e) { $("t-left").textContent = e.message; }
  finally { $("t-stop").disabled = false; $("t-stop").textContent = "Dừng luyện"; }
});

// ── Compare and keep ────────────────────────────────────────────────────────
let hearing = null;
function drawHear() {
  for (const b of $("t-compare").querySelectorAll("[data-hear]"))
    b.innerHTML = hearing === b.dataset.hear && !sound.paused ? ICON.pause : ICON.play;
}
for (const ev of ["play", "pause", "ended"]) sound.addEventListener(ev, drawHear);
$("t-compare").addEventListener("click", async (e) => {
  const hear = e.target.closest("[data-hear]"), keep = e.target.closest("[data-keep]");
  if (hear) {
    const which = hear.dataset.hear;
    if (hearing === which && !sound.paused) return sound.pause();
    sound.pause(); hearing = which; hear.classList.add("busy"); say($("t-compare-msg"), "");
    try {
      const blob = await (await api(url(`/sample?trained=${which === "1"}`))).blob();
      if (hearing === which && p) { sound.src = URL.createObjectURL(blob); await sound.play(); }
    } catch (err) { if (err.name !== "AbortError") say($("t-compare-msg"), err.message, true); }
    finally { hear.classList.remove("busy"); }
  } else if (keep) {
    try {
      const { name } = await (await post(url("/keep"), { trained: keep.dataset.keep === "1" })).json();
      projects = projects.filter((x) => x.id !== p.id); drawProjects();
      await finish(name);
    } catch (err) { say($("t-compare-msg"), err.message, true); }
  }
});

document.addEventListener("studio-ready", () => refresh().catch((e) => say($("msg"), e.message, true)));
