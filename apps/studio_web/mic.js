// The microphone: asking for it, showing that it hears something, and what to do when it is missing.
const $ = (id) => document.getElementById(id);

export async function openMic(audio = true) {
  if (!navigator.mediaDevices) throw new DOMException("", "SecurityError");
  return navigator.mediaDevices.getUserMedia({ audio });
}
export function closeMic(stream) { stream?.getTracks().forEach((t) => t.stop()); }

const FILE = "Hoặc ghi âm bằng điện thoại, chuyển file sang máy này rồi bấm Chọn file có sẵn.";
function advice(e) {
  if (e.name === "NotFoundError" || e.name === "OverconstrainedError") return ["Máy này chưa có micro nào", [
    "Cắm micro, hoặc tai nghe có micro.",
    "Nếu bạn đang điều khiển máy từ xa bằng Remote Desktop: ngắt kết nối, mở lại Remote Desktop Connection, chọn Show Options, Local Resources, Settings ở mục Remote audio, chọn Record from this computer rồi kết nối lại.",
    FILE]];
  if (e.name === "NotReadableError" || e.name === "AbortError") return ["Micro đang bận", [
    "Tắt các ứng dụng đang dùng micro, ví dụ Zoom, Zalo hoặc Discord.", "Rút micro ra rồi cắm lại.", FILE]];
  if (/system/i.test(e.message)) return ["Windows đang chặn micro", [
    "Mở Settings, chọn Privacy & security, rồi Microphone.",
    "Bật Microphone access và Let desktop apps access your microphone.", FILE]];
  if (e.name === "NotAllowedError") return ["Trình duyệt đang chặn micro", [
    "Bấm biểu tượng bên trái chữ localhost trên thanh địa chỉ.", "Bật Microphone (Micrô) cho trang này.", FILE]];
  return ["Chưa mở được micro", ["Tải lại trang rồi thử lại.", FILE]];
}

// Bars that move with the voice. Returns { heard(), stop() }.
export function meter(stream, canvas) {
  const ctx = new AudioContext(), node = ctx.createAnalyser(), css = getComputedStyle(document.documentElement);
  node.fftSize = 1024;
  ctx.createMediaStreamSource(stream).connect(node);
  const wave = new Float32Array(node.fftSize), past = [];
  let frame = 0, loudest = 0;
  const draw = () => {
    node.getFloatTimeDomainData(wave);
    const level = Math.sqrt(wave.reduce((s, x) => s + x * x, 0) / wave.length);
    loudest = Math.max(loudest, level);
    const w = canvas.clientWidth, h = canvas.clientHeight, dpr = devicePixelRatio || 1, n = Math.floor(w / 6);
    past.push(Math.min(1, Math.sqrt(level) * 2)); while (past.length > n) past.shift();
    canvas.width = w * dpr; canvas.height = h * dpr;
    const g = canvas.getContext("2d"); g.scale(dpr, dpr);
    for (let i = 0; i < n; i++) {
      const v = past[past.length - n + i] ?? 0, bar = Math.max(4, v * h);
      g.fillStyle = css.getPropertyValue(v > 0.12 ? "--leaf" : "--line");
      g.beginPath(); g.roundRect(i * 6, (h - bar) / 2, 3.5, bar, 1.75); g.fill();
    }
    frame = requestAnimationFrame(draw);
  };
  draw();
  return { heard: () => loudest > 0.006, stop() { cancelAnimationFrame(frame); ctx.close(); } };
}

// ── The dialog ──────────────────────────────────────────────────────────────
const box = $("mic");
let job = null;           // { stream, meter, recorder, timer, onclip, retry }
let turn = 0;

function view(name) { $("mic-live").hidden = name !== "live"; $("mic-help").hidden = name !== "help"; }
function release() {
  turn++;
  if (!job) return;
  clearInterval(job.timer); job.meter?.stop();
  if (job.recorder?.state === "recording") { job.recorder.onstop = null; job.recorder.stop(); }
  closeMic(job.stream);
  job = null;
}
box.addEventListener("close", release);
$("mic-close").addEventListener("click", () => box.close());
$("mic-retry").addEventListener("click", () => { const again = job?.retry; if (again) again(); });
$("mic-file").addEventListener("click", () => { const pick = job?.pick; box.close(); pick?.(); });
navigator.mediaDevices?.addEventListener("devicechange", () => { if (box.open && !$("mic-help").hidden && job?.auto) job.retry(); });

// Says what is wrong and stays open. `retry` runs again by itself when a microphone is plugged in.
export function micHelp(error, retry, pick, auto = false) {
  const [title, steps] = advice(error);
  release();
  job = { retry, pick, auto };
  $("mic-title").textContent = title;
  $("mic-steps").replaceChildren(...steps.filter((s) => pick || s !== FILE).map((s) => Object.assign(document.createElement("li"), { textContent: s })));
  $("mic-file").hidden = !pick;
  view("help");
  if (!box.open) box.showModal();
  $("mic-retry").focus();
}

// Opens at once, asks for the microphone, records one clip and hands it to `onclip`.
export async function recordClip(onclip, pick) {
  release();
  const mine = turn;
  $("mic-title").textContent = "Ghi âm giọng mới";
  $("mic-note").textContent = "Trình duyệt đang hỏi quyền dùng micro. Hãy bấm Cho phép (Allow).";
  $("mic-go").textContent = "Bắt đầu ghi"; $("mic-go").disabled = true; $("mic-go").classList.remove("live");
  view("live");
  if (!box.open) box.showModal();
  setTimeout(() => {
    if (mine === turn && !job) $("mic-note").textContent = "Trình duyệt vẫn chưa mở được micro. Nếu không thấy câu hỏi nào, bấm Đóng rồi bấm Ghi âm lại.";
  }, 8000);
  let stream;
  try { stream = await openMic(); }
  catch (e) { if (mine === turn) micHelp(e, () => recordClip(onclip, pick), pick, true); return; }
  if (mine !== turn) return closeMic(stream);            // closed while the browser was asking
  job = { stream, onclip, meter: meter(stream, $("mic-level")) };
  $("mic-note").textContent = "Micro đã sẵn sàng. Nói thử, các vạch xanh sẽ nhảy theo tiếng của bạn.";
  $("mic-go").disabled = false; $("mic-go").focus();
}

$("mic-go").addEventListener("click", () => {
  if (!job?.stream) return;
  if (job.recorder) return finish();
  const parts = [], rec = new MediaRecorder(job.stream), began = Date.now(), { onclip } = job;
  job.recorder = rec;
  rec.ondataavailable = (e) => parts.push(e.data);
  rec.onstop = () => { box.close(); onclip(new Blob(parts, { type: rec.mimeType })); };
  rec.start();
  $("mic-go").classList.add("live");
  $("mic-note").textContent = "Đang ghi. Đọc to đoạn trên, xong thì bấm nút hồng.";
  const tick = () => {
    const s = (Date.now() - began) / 1000;
    $("mic-go").textContent = `Đọc xong (${Math.floor(s)} giây)`;
    if (s > 3 && !job.meter.heard()) $("mic-note").textContent = "Chưa nghe thấy tiếng. Hãy ngồi gần micro hơn, hoặc kiểm tra micro có đang tắt tiếng không.";
    if (s >= 30) finish();
  };
  tick(); job.timer = setInterval(tick, 200);
});
function finish() {
  const { recorder } = job;
  clearInterval(job.timer); $("mic-go").disabled = true;
  setTimeout(() => { if (recorder.state === "recording") recorder.stop(); }, 200);   // the last word
}
