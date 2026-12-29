export const $ = (id) => document.getElementById(id);
export const ICON = {
  play: '<svg width="14" height="16" viewBox="0 0 14 16"><path d="M1 0l13 8-13 8z"/></svg>',
  pause: '<svg width="14" height="16" viewBox="0 0 14 16"><path d="M1 0h4v16H1zM9 0h4v16H9z"/></svg>',
};
const REGIONS = [["Bắc", "Miền Bắc"], ["Trung", "Miền Trung"], ["Nam", "Miền Nam"]];
const SHORT_LIST = ["Hải Đăng", "Mai Anh", "Quang Sơn", "Ngọc Trân", "Thùy Dung"];
const CLIP_SECONDS = 8;
const CSS = getComputedStyle(document.documentElement);
export const color = (name) => CSS.getPropertyValue(name).trim();

const memory = {
  get(key) { try { return JSON.parse(localStorage.getItem("studio." + key)); } catch { return null; } },
  set(key, value) { try { localStorage.setItem("studio." + key, JSON.stringify(value)); } catch { /* private mode */ } },
};

export async function api(path, options) {
  let r;
  try { r = await fetch(path, options); }
  catch { throw new Error("App đã tắt. Hãy mở lại app rồi thử lại."); }
  if (!r.ok) {
    const detail = (await r.json().catch(() => ({}))).detail;
    throw new Error(typeof detail === "string" ? detail : "Có lỗi xảy ra. Hãy thử lại.");
  }
  return r;
}

export function say(el, text, bad = false) { el.textContent = text; el.classList.toggle("bad", bad); }

// ── Getting ready ───────────────────────────────────────────────────────────
let ready = false;

async function waitUntilReady() {
  for (;;) {
    let s;
    try { s = await (await api("api/status")).json(); }
    catch (e) { say($("msg"), e.message, true); await sleep(1500); continue; }
    if (s.state === "ready") break;
    if (s.state === "error") {
      $("go").textContent = "Chưa mở được giọng đọc";
      return say($("msg"), "Hãy kiểm tra mạng, đóng app rồi mở lại. App sẽ tải tiếp phần còn thiếu.", true);
    }
    if (s.first_run) {
      $("go").textContent = `Đang tải giọng đọc ${s.progress ?? 0}%`;
      say($("msg"), "Chỉ tải một lần đầu tiên. Bạn có thể nhập văn bản trong lúc chờ.");
    } else say($("msg"), "Giọng đọc sẽ sẵn sàng sau vài giây.");
    await sleep(700);
  }
  ready = true;
  say($("msg"), "");
  $("add").disabled = false;
  await loadVoices();
  document.dispatchEvent(new Event("studio-ready"));
}
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ── Text ────────────────────────────────────────────────────────────────────
const text = $("text");
text.value = memory.get("text") ?? "";
text.addEventListener("input", onText);
text.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); $("go").click(); } });
$("clear").addEventListener("click", () => { text.value = ""; onText(); text.focus(); });

function onText() {
  memory.set("text", text.value);
  const n = text.value.trim().length;
  $("clear").hidden = !n;
  $("count").textContent = n ? `${n.toLocaleString("vi")} ký tự, đọc khoảng ${duration(n / 17)}` : "";
}
export function duration(s) {
  s = Math.max(1, Math.round(s));
  return s < 60 ? `${s} giây` : `${Math.floor(s / 60)} phút${s % 60 ? ` ${s % 60} giây` : ""}`;
}
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

// ── Voices ──────────────────────────────────────────────────────────────────
let voices = [], voice = memory.get("voice") ?? SHORT_LIST[0], showAll = false, gender = "", asking = null;

export async function chooseVoice(name) {
  voice = name; memory.set("voice", voice);
  await loadVoices();
}
async function loadVoices() {
  try { voices = await (await api("api/voices")).json(); }
  catch (e) { return say($("msg"), e.message, true); }
  if (!voices.some((v) => v.name === voice)) voice = voices.some((v) => v.name === SHORT_LIST[0]) ? SHORT_LIST[0] : voices[0].name;
  drawVoices();
}

function about(v) {
  if (v.trained) return "Giọng bạn đã luyện";
  if (v.mine) return "Giọng bạn đã thêm";
  const who = v.gender === "female" ? "Giọng nữ" : "Giọng nam";
  return v.region ? `${who}, miền ${v.region}` : who;
}

function voiceRow(v) {
  const row = document.createElement("div");
  row.className = "voice" + (v.name === voice ? " on" : "");
  row.innerHTML = `<button type="button" class="hear"><span>${ICON.play}</span></button>
    <label><input type="radio" name="voice"><b></b><small></small></label>`;
  const hear = row.querySelector(".hear"), radio = row.querySelector("input");
  row.querySelector("b").textContent = v.name;
  row.querySelector("small").textContent = about(v);
  hear.setAttribute("aria-label", `Nghe thử giọng ${v.name}`);
  hear.dataset.voice = v.name;
  hear.addEventListener("click", () => hearSample(hear, v.name));
  radio.checked = v.name === voice;
  radio.addEventListener("change", () => {
    voice = v.name; asking = null; memory.set("voice", voice); drawVoices();
    document.querySelector(".voice.on input")?.focus({ preventScroll: true });
  });
  if (!v.mine) return row;
  const box = document.createElement("div");
  box.append(row);
  if (asking === v.name) {
    const ask = document.createElement("div");
    ask.className = "ask";
    ask.innerHTML = '<p></p><button type="button" class="quiet">Xoá giọng</button><button type="button" class="quiet">Giữ lại</button>';
    ask.firstElementChild.textContent = v.recorded ? "Xoá giọng này cùng mọi câu đã ghi khỏi máy?" : "Xoá giọng này khỏi máy?";
    const [yes, no] = ask.querySelectorAll("button");
    yes.addEventListener("click", async () => {
      try { await api(`api/voices/${encodeURIComponent(v.name)}`, { method: "DELETE" }); asking = null; await loadVoices(); }
      catch (e) { say($("msg"), e.message, true); }
    });
    no.addEventListener("click", () => { asking = null; drawVoices(); });
    box.append(ask);
  } else {
    const del = document.createElement("button");
    del.type = "button"; del.className = "quiet"; del.textContent = "Xoá";
    del.setAttribute("aria-label", `Xoá giọng ${v.name}`);
    del.addEventListener("click", () => { asking = v.name; drawVoices(); });
    row.append(del);
  }
  return box;
}

function drawVoices() {
  const mine = voices.filter((v) => v.mine), builtin = voices.filter((v) => !v.mine);
  $("mine").replaceChildren(...mine.map(voiceRow));
  $("filter").hidden = !showAll;
  const out = [];
  if (showAll) {
    for (const [key, title] of REGIONS) {
      const list = builtin.filter((v) => v.region === key && (!gender || v.gender === gender));
      if (!list.length) continue;
      const h = document.createElement("h3");
      h.className = "group"; h.textContent = title;
      out.push(h, ...list.map(voiceRow));
    }
  } else {
    const names = SHORT_LIST.includes(voice) || mine.some((v) => v.name === voice) ? SHORT_LIST : [voice, ...SHORT_LIST.slice(0, 4)];
    out.push(...names.map((n) => builtin.find((v) => v.name === n)).filter(Boolean).map(voiceRow));
  }
  $("builtin").replaceChildren(...out);
  $("more").hidden = false;
  $("more").textContent = showAll ? "Thu gọn" : `Xem cả ${builtin.length} giọng`;
  $("more").setAttribute("aria-expanded", showAll);
  drawGo();
  markPlaying();
}
$("more").addEventListener("click", () => {
  showAll = !showAll; drawVoices();
  if (!showAll) document.querySelector("aside").scrollTo({ top: 0 });
});
$("filter").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  gender = b.dataset.gender;
  for (const x of $("filter").children) x.setAttribute("aria-pressed", x === b);
  drawVoices();
});

// ── One sound at a time: a voice sample, the new clip, or the reading ───────
const audio = $("audio"), sample = new Audio();
let sampleOf = null;

async function hearSample(button, name) {
  if (sampleOf === name && !sample.paused) return sample.pause();
  audio.pause(); clipSound.pause(); sample.pause();
  sampleOf = name;
  button.classList.add("busy");
  try {
    const blob = await (await api(`api/voices/${encodeURIComponent(name)}/sample`)).blob();
    if (sampleOf !== name) return;
    sample.src = URL.createObjectURL(blob);
    await sample.play();
  } catch (e) { if (e.name !== "AbortError") say($("msg"), e.message, true); }
  finally { button.classList.remove("busy"); }
}
function markPlaying() {
  for (const b of document.querySelectorAll(".hear"))
    b.firstElementChild.innerHTML = b.dataset.voice === sampleOf && !sample.paused ? ICON.pause : ICON.play;
}
for (const ev of ["play", "pause", "ended"]) sample.addEventListener(ev, markPlaying);

// ── Reading ─────────────────────────────────────────────────────────────────
let reading = null, peaks = [], seconds = 0;

function drawGo() {
  if (!ready) return;
  $("go").disabled = false;
  $("go").textContent = reading ? "Dừng" : `Đọc bằng ${/^giọng /i.test(voice) ? voice.replace(/^G/, "g") : `giọng ${voice}`}`;
}

$("go").addEventListener("click", async () => {
  if (reading) return reading.abort();
  const body = text.value.trim();
  if (!body) { say($("msg"), "Hãy nhập văn bản cần đọc trước."); $("player").hidden = true; return text.focus(); }
  audio.pause(); sample.pause();
  reading = new AbortController();
  $("player").hidden = true;
  say($("msg"), "Đang đọc văn bản…");
  drawGo();
  const by = voice;
  try {
    const r = await api("api/clips", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: body, voice: by }), signal: reading.signal,
    });
    let made = null;
    for await (const m of jsonLines(r.body)) {
      if (m.error) throw new Error(m.error);
      if (m.id) made = m;
      else if (m.total > 1) say($("msg"), `Đang đọc văn bản, xong ${Math.round((m.done / m.total) * 100)}%`);
    }
    if (!made) throw new Error("App dừng giữa chừng. Hãy thử lại.");
    say($("msg"), "");
    showClip({ ...made, name: fileName(body, by) });
    audio.play().catch(() => { /* the browser wants a click first: the play button is right there */ });
  } catch (e) {
    if (reading.signal.aborted) say($("msg"), "Đã dừng.");
    else say($("msg"), e.message, true);
  } finally { reading = null; drawGo(); }
});

async function* jsonLines(stream) {
  const reader = stream.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    const lines = (rest + value).split("\n");
    rest = lines.pop();
    for (const l of lines) yield JSON.parse(l);
  }
}

function fileName(body, by) {
  const start = body.replace(/[^\p{L}\p{N}\s]/gu, "").trim().split(/\s+/).slice(0, 7).join(" ").slice(0, 60);
  return `${start || "Bản đọc"} (${by}).mp3`;
}

function showClip(c) {
  memory.set("clip", c);
  peaks = c.peaks; seconds = c.seconds;
  audio.src = `api/clips/${c.id}.mp3`;
  $("download").href = audio.src; $("download").download = c.name;
  $("player").hidden = false;
  drawPlayer();
}

function drawPlayer() {
  const at = Math.min(audio.currentTime / (seconds || 1), 1);
  drawBars($("wave"), peaks, (x) => (x < at ? color("--leaf") : color("--leaf-pale")), at);
  $("seek").value = at * 1000;
  $("seek").setAttribute("aria-valuetext", `${clock(audio.currentTime)} trên ${clock(seconds)}`);
  $("time").textContent = `${clock(audio.currentTime)} / ${clock(seconds)}`;
  $("play").innerHTML = audio.paused ? ICON.play : ICON.pause;
  $("play").setAttribute("aria-label", audio.paused ? "Nghe" : "Tạm dừng");
}

function drawBars(canvas, values, paint, head = null) {
  const w = canvas.clientWidth, h = canvas.clientHeight, dpr = devicePixelRatio || 1;
  if (!w) return;
  canvas.width = w * dpr; canvas.height = h * dpr;
  const g = canvas.getContext("2d"); g.scale(dpr, dpr);
  const n = Math.max(1, Math.floor(w / 5));
  for (let i = 0; i < n; i++) {
    const bar = Math.max(3, (values[Math.floor((i / n) * values.length)] || 0) * h * 0.94);
    g.fillStyle = paint(i / n);
    g.beginPath(); g.roundRect(i * 5, (h - bar) / 2, 3, bar, 1.5); g.fill();
  }
  if (head) { g.fillStyle = color("--breast"); g.fillRect(Math.min(head * w, w - 2.5), 0, 2.5, h); }
}

$("play").addEventListener("click", () => { sample.pause(); clipSound.pause(); audio.paused ? audio.play() : audio.pause(); });
$("seek").addEventListener("input", (e) => { audio.currentTime = (e.target.value / 1000) * seconds; drawPlayer(); });
for (const ev of ["play", "pause", "ended", "seeked"]) audio.addEventListener(ev, drawPlayer);
audio.addEventListener("play", function tick() { if (!audio.paused) { drawPlayer(); requestAnimationFrame(tick); } });
audio.addEventListener("error", () => { if (audio.getAttribute("src")) { $("player").hidden = true; memory.set("clip", null); } });
addEventListener("resize", () => { if (!$("player").hidden) drawPlayer(); if (clip) drawClip(); });

// ── A new voice ─────────────────────────────────────────────────────────────
const clipSound = new Audio();
let clip = null, recorder = null, openMic = 0;      // clip: { samples, rate, seconds, peaks }

export function quiet() { audio.pause(); clipSound.pause(); sample.pause(); }

export function openNewVoice(open) {
  stopRecording(true); clipSound.pause(); sample.pause();
  $("voices").hidden = open; $("new-voice").hidden = !open;
  clip = null; $("clip").hidden = true; $("script").hidden = true; $("voice-name").value = ""; say($("voice-msg"), ""); say($("msg"), "");
  document.querySelector("aside").scrollTo({ top: 0 });
  open ? $("new-voice").querySelector("h2").focus() : $("add").focus();
}
$("add").addEventListener("click", () => openNewVoice(true));
$("back").addEventListener("click", () => openNewVoice(false));

$("choose").addEventListener("click", () => { stopRecording(true); $("file").click(); });
$("file").addEventListener("change", () => { const f = $("file").files[0]; $("file").value = ""; if (f) useClip(f); });

$("record").addEventListener("click", async () => {
  if (recorder) return stopRecording();
  const turn = ++openMic;
  audio.pause(); clipSound.pause();
  $("clip").hidden = true; clip = null;
  $("script").hidden = false;
  say($("voice-msg"), "Hãy cho phép trang dùng micro.");
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch (e) {
    $("script").hidden = true;
    return say($("voice-msg"), e.name === "NotFoundError" ? "Máy chưa có micro. Hãy cắm micro, hoặc chọn file có sẵn."
      : "Trang chưa được dùng micro. Bấm biểu tượng bên trái thanh địa chỉ để cho phép, rồi thử lại.", true);
  }
  if (turn !== openMic) return stream.getTracks().forEach((t) => t.stop());   // left while the browser was asking
  const parts = [], rec = new MediaRecorder(stream), began = Date.now();
  recorder = rec;
  rec.ondataavailable = (e) => parts.push(e.data);
  const timer = setInterval(() => {
    const s = (Date.now() - began) / 1000;
    $("record").textContent = `Dừng ghi (${Math.floor(s)} giây)`;
    if (s >= 30) stopRecording();
  }, 200);
  rec.onstop = () => {
    clearInterval(timer); stream.getTracks().forEach((t) => t.stop());
    $("record").classList.remove("live"); $("record").textContent = "Ghi âm lại"; $("script").hidden = true;
    if (!rec.dropped) useClip(new Blob(parts, { type: rec.mimeType }));
  };
  rec.start();
  $("record").classList.add("live"); $("record").textContent = "Dừng ghi (0 giây)";
  say($("voice-msg"), "Đọc to đoạn trên, xong thì bấm Dừng ghi.");
});
function stopRecording(drop = false) {
  if (drop) { openMic++; $("record").textContent = "Ghi âm"; }
  if (recorder) { recorder.dropped = drop; recorder.stop(); recorder = null; }
}

// The browser decodes whatever it can play (m4a, mp3, webm…); the server gets plain WAV.
export async function decode(blob) {
  const ctx = new AudioContext();
  try {
    const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
    const samples = new Float32Array(decoded.length);
    for (let c = 0; c < decoded.numberOfChannels; c++)
      decoded.getChannelData(c).forEach((x, i) => { samples[i] += x / decoded.numberOfChannels; });
    return { samples, rate: decoded.sampleRate, seconds: decoded.duration };
  } finally { ctx.close(); }
}
async function useClip(blob) {
  say($("voice-msg"), "Đang mở đoạn ghi âm…");
  let decoded;
  try { decoded = await decode(blob); }
  catch { return say($("voice-msg"), "Không mở được file này. Hãy chọn file âm thanh khác, ví dụ MP3 hoặc M4A.", true); }
  const { samples } = decoded;
  if (decoded.seconds < 2) { $("clip").hidden = true; clip = null; return say($("voice-msg"), "Đoạn này ngắn quá. Cần ít nhất 3 giây có tiếng nói.", true); }
  const size = Math.ceil(samples.length / 240), levels = [];
  for (let i = 0; i < samples.length; i += size) {
    let sum = 0; const end = Math.min(i + size, samples.length);
    for (let j = i; j < end; j++) sum += samples[j] ** 2;
    levels.push(Math.sqrt(sum / (end - i)));
  }
  const top = Math.max(...levels);
  if (top < 0.003) { $("clip").hidden = true; clip = null; return say($("voice-msg"), "Không nghe thấy tiếng nói trong đoạn này. Hãy kiểm tra micro rồi thử lại.", true); }
  clip = { ...decoded, peaks: levels.map((x) => x / top) };
  $("clip").hidden = false;
  $("trim-row").hidden = clip.seconds <= CLIP_SECONDS;
  $("trim").max = Math.max(0, clip.seconds - CLIP_SECONDS); $("trim").value = 0;
  say($("voice-msg"), "");
  drawClip();
  $("voice-name").focus({ preventScroll: true });
}
function drawClip() {
  const from = $("trim").value / clip.seconds, to = from + CLIP_SECONDS / clip.seconds;
  drawBars($("clip-wave"), clip.peaks, (x) => (x >= from && x <= to ? color("--leaf") : color("--line")));
}
$("trim").addEventListener("input", () => { clipSound.pause(); drawClip(); });

function clipWav() {
  const start = Math.floor($("trim").value * clip.rate);
  return wavBlob(clip.samples.subarray(start, start + CLIP_SECONDS * clip.rate), clip.rate);
}
export function wavBlob(s, rate) {
  const v = new DataView(new ArrayBuffer(44 + s.length * 2));
  const str = (at, t) => [...t].forEach((ch, i) => v.setUint8(at + i, ch.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + s.length * 2, true); str(8, "WAVEfmt "); v.setUint32(16, 16, true);
  v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true);
  v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, "data"); v.setUint32(40, s.length * 2, true);
  s.forEach((x, i) => v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, x)) * 32767, true));
  return new Blob([v], { type: "audio/wav" });
}
$("clip-play").addEventListener("click", () => {
  if (!clipSound.paused) return clipSound.pause();
  audio.pause(); sample.pause();
  clipSound.src = URL.createObjectURL(clipWav()); clipSound.play();
});
for (const ev of ["play", "pause", "ended"]) clipSound.addEventListener(ev, () => {
  $("clip-play").textContent = clipSound.paused ? "Nghe thử đoạn này" : "Dừng nghe";
});

$("save-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = $("voice-name").value.trim();
  if (!name || !clip) return $("voice-name").focus();
  const form = new FormData();
  form.append("name", name); form.append("file", clipWav(), "giong.wav");
  $("save").disabled = true; clipSound.pause(); say($("voice-msg"), "Đang lưu giọng…");
  try {
    voice = (await (await api("api/voices", { method: "POST", body: form })).json()).name;
    memory.set("voice", voice);
    await loadVoices();
    if (!$("new-voice").hidden) openNewVoice(false);
    say($("msg"), `Đã lưu giọng “${voice}”. Bấm nút bên trái để nghe giọng này đọc văn bản của bạn.`);
    $("player").hidden = true;
  } catch (err) { say($("voice-msg"), err.message, true); }
  finally { $("save").disabled = false; }
});

// ── Start ───────────────────────────────────────────────────────────────────
onText();
const last = memory.get("clip");
if (last) showClip(last);
waitUntilReady();
