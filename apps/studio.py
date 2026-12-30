"""TuanKiet x VieNeu: the simple reading page (type, pick a voice, listen, download).

    uv run --no-sync python -m apps.studio        # http://127.0.0.1:7860

The page opens at once and the model loads behind it, so there is no "load model"
step. Runs on the torch-free CPU install and on CUDA. Needs neither Gradio nor
librosa: ``apps/studio-requirements.txt`` is the whole dependency list.

Environment:
    PORT=7860            first port to try (the next free one is used)
    VIENEU_HOME          saved voices and the last readings (default ~/.vieneu)
    VIENEU_PRECISION     fp32 | int8, CPU only
    VIENEU_NO_BROWSER=1  do not open the browser
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import platform
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Iterator, Optional
from urllib.parse import urlsplit

import numpy as np
from anyio import to_thread
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from apps.user_voices import USER_MARK, delete_user_voice, load_user_voices, save_user_voice, voices_home
from apps.voice_training import CLONE_TAKES, MIN_TAKES, SENTENCES, Project, Trainer, VoiceWeights

log = logging.getLogger("vieneu.studio")

APP_ID = "vieneu-studio"
WEB_DIR = Path(__file__).with_name("studio_web")
SAMPLE_TEXT = "Xin chào, đây là giọng đọc của tôi. Rất vui được gặp bạn."
COMPARE_TEXT = ("Chiều nay tôi đi ngang qua ngôi trường cũ. Sân trường vắng lặng, chỉ còn tiếng lá xào xạc. "
                "Bạn có còn nhớ những ngày ấy không?")
MAX_TEXT = 20_000
MAX_CLIP_BYTES = 20 * 1024 * 1024
KEEP_CLIPS = 30
GPU_GROUP = 16          # pieces read together on the GPU; progress is reported per group
PEAK_BARS = 240
# What a first run downloads, for the progress bar (MB, measured December 2026).
DOWNLOAD_MB = {"fp32": 635, "int8": 325, "cuda": 410}


class Studio:
    """The model, its loading state, and one lock: a single reading runs at a time."""

    def __init__(self) -> None:
        self.tts: Any = None
        self.state = "loading"      # loading | ready | error
        self.first_run = False
        self.lock = threading.Lock()
        self.samples: dict[str, bytes] = {}
        self.weights = VoiceWeights()
        self.trainer: Optional[Trainer] = None

    def load(self) -> None:
        cuda = importlib.util.find_spec("torch") is not None
        precision = os.environ.get("VIENEU_PRECISION", "fp32")
        marker = voices_home() / f"downloaded-{'cuda' if cuda else precision}"
        self.kind = "cuda" if cuda else precision
        self.first_run = not marker.is_file()
        if not self.first_run:
            # Everything is on disk: skip the online checks (about 10 s) and work offline.
            # Must be set before huggingface_hub is imported.
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("HF_HUB_VERBOSITY", "error")     # no token warnings in the user's window
        try:
            _use_bundled_runtime()
            from vieneu import Vieneu
            tts = Vieneu(mode="v3turbo", precision=precision)
            load_user_voices(tts)
            for _ in _read(tts, "Xin chào.", None):
                pass
            self.trainer = Trainer(tts, self.lock)
            self.tts, self.state = tts, "ready"
            log.info("ready (%s)", tts.backend)
        except Exception:
            log.exception("loading failed")
            marker.unlink(missing_ok=True)     # the next start downloads what is missing
            self.state = "error"
            return
        try:
            # Cloning loads three more graphs; do it now so adding a voice is quick,
            # and so a first run leaves nothing to download later.
            with self.lock:
                _warm_cloning(tts)
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
        except Exception:
            log.exception("preparing voice cloning failed")

    def progress(self) -> Optional[int]:
        """Percent downloaded on a first run, from the size of the model cache."""
        if self.state != "loading" or not self.first_run:
            return None
        from huggingface_hub.constants import HF_HUB_CACHE
        size = 0
        for repo in Path(HF_HUB_CACHE).glob("models--*"):
            if repo.name.endswith(("VieNeu-TTS-v3-Turbo", "MOSS-Audio-Tokenizer-Nano", "MOSS-Audio-Tokenizer-Nano-ONNX")):
                for path in repo.rglob("*"):       # Windows keeps files in snapshots/, others in blobs/
                    try:
                        if path.is_file() and not path.is_symlink():
                            size += path.stat().st_size
                    except OSError:                # renamed between listing and reading
                        pass
        return min(99, int(size / 1e6 / DOWNLOAD_MB.get(self.kind, 635) * 100))


studio = Studio()


def _use_bundled_runtime() -> None:
    """Windows without the Visual C++ runtime cannot load ONNX Runtime. The installer
    puts Microsoft's DLLs next to python.exe; loading them first makes them found."""
    if os.name != "nt":
        return
    import ctypes
    for name in ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll"):
        path = Path(sys.executable).with_name(name)
        if path.is_file():
            ctypes.WinDLL(str(path))


def _warm_cloning(tts) -> None:
    import soundfile as sf
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        t = np.arange(4 * 16_000) / 16_000
        sf.write(path, (0.2 * np.sin(2 * np.pi * 180 * t) * (np.sin(2 * np.pi * 3 * t) > -0.5)).astype("float32"), 16_000)
        tts.encode_reference(path)
    finally:
        os.unlink(path)


def _read(tts, text: str, voice: Any, adapter: Optional[Path] = None) -> Iterator[Any]:
    """Read ``text`` group by group: yields ``(done, total)``, then the finished audio.

    Same steps as ``V3TurboVieNeuTTS.infer``, opened up so the page can show progress
    and stop between groups. ``voice`` is a name, or an entry with its own ``adapter``."""
    from vieneu._v3_turbo_engine.rep_history import DEFAULT_REP_WINDOW
    from vieneu_utils.core_utils import gaps_to_silence, join_audio_chunks
    from vieneu_utils.phonemize_text import normalize_to_chunks_v3_with_gaps
    pieces, gaps = normalize_to_chunks_v3_with_gaps(text, max_chars=256)
    if not pieces:
        raise ValueError("Văn bản không có chữ nào đọc được.")
    emb, codes = tts._resolve_ref(voice, None, False, True)
    if isinstance(voice, str) and studio.trainer:
        adapter = studio.trainer.adapter_of(voice)
    sampling = dict(temperature=0.8, top_k=25, top_p=0.95, max_new_frames=300,
                    repetition_penalty=1.2, repetition_window=DEFAULT_REP_WINDOW)
    group = GPU_GROUP if tts.backend == "pytorch" else 1
    wavs: list[np.ndarray] = []
    yield 0, len(pieces)
    for i in range(0, len(pieces), group):
        studio.weights.use(tts, adapter)       # every group: another voice may have read in between
        wavs += tts._infer_chunks(pieces[i:i + group], emb, codes, True, group, sampling)
        yield len(wavs), len(pieces)
    audio = np.asarray(tts._apply_watermark(
        join_audio_chunks(wavs, tts.sample_rate, silence_ps=gaps_to_silence(gaps))), dtype=np.float32)
    # The model can overshoot full scale; writing that as is would crackle.
    yield audio / max(1.0, float(np.abs(audio).max(initial=0.0)))


def _peaks(audio: np.ndarray) -> list[float]:
    level = np.array([np.sqrt(np.mean(b ** 2)) if len(b) else 0.0 for b in np.array_split(audio, PEAK_BARS)])
    return (level / max(float(level.max()), 1e-6)).round(3).tolist()


def _clips_dir() -> Path:
    path = voices_home() / "clips"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _mp3(audio: np.ndarray, rate: int) -> bytes:
    import io

    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, audio, rate, format="MP3")
    return buf.getvalue()


def _store(audio: np.ndarray, rate: int) -> str:
    import soundfile as sf
    folder, clip_id = _clips_dir(), uuid.uuid4().hex
    sf.write(str(folder / f"{clip_id}.mp3"), audio, rate, format="MP3")
    for old in sorted(folder.glob("*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP_CLIPS:]:
        old.unlink(missing_ok=True)
    return clip_id


# ── web ──────────────────────────────────────────────────────────────────────

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    threading.Thread(target=studio.load, name="load-model", daemon=True).start()
    yield
    if studio.trainer:
        await to_thread.run_sync(studio.trainer.cancel)      # no training left behind without the app


app = FastAPI(title="TuanKiet x VieNeu", lifespan=_lifespan, docs_url=None, redoc_url=None)


@app.middleware("http")
async def _own_page_only(request: Request, call_next):
    """The server has no password, so only its own page, on this computer, may use it:
    another website open in the same browser must not add voices or start readings."""
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if urlsplit(f"//{host}").hostname not in ("127.0.0.1", "localhost", "::1") or \
            (origin and urlsplit(origin).netloc != host):
        return JSONResponse({"detail": "Chỉ mở được trang này trên chính máy đang chạy app."}, 403)
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-cache")
    return response


def _ready():
    if studio.state != "ready":
        raise HTTPException(503, "Giọng đọc chưa sẵn sàng, hãy đợi một chút.")
    return studio.tts


def _known_voice(tts, name: str) -> str:
    if tts.resolve_voice_name(name) is None:
        raise HTTPException(404, "Không tìm thấy giọng này. Hãy chọn giọng khác.")
    return name


@app.get("/api/status")
def status():
    return {"app": APP_ID, "state": studio.state, "first_run": studio.first_run, "progress": studio.progress()}


def _region(voice: dict) -> str:
    """Bắc / Trung / Nam. The SDK keeps it only in the description: "Nữ · Trung · …"."""
    parts = [p.strip() for p in voice.get("description", "").split("·")]
    return parts[1] if len(parts) > 2 else ""


@app.get("/api/voices")
def voices():
    tts, trainer = _ready(), studio.trainer
    return [{"name": name, "gender": v.get("gender", ""), "region": _region(v), "mine": bool(v.get(USER_MARK)),
             "trained": bool(trainer and trainer.adapter_of(name)), "recorded": bool(trainer and trainer.of_voice(name))}
            for name, v in tts._preset_voices.items()]


@app.get("/api/voices/{name}/sample")
def voice_sample(name: str):
    tts = _ready()
    _known_voice(tts, name)
    if name not in studio.samples:
        with studio.lock:
            *_, audio = _read(tts, SAMPLE_TEXT, name)
        studio.samples[name] = _mp3(audio, tts.sample_rate)
    return Response(studio.samples[name], media_type="audio/mpeg")


@app.post("/api/voices")
def add_voice(name: str = Form(...), file: UploadFile = File(...)):
    """Save a new voice from a WAV clip (the page converts every other format)."""
    tts = _ready()
    data = file.file.read(MAX_CLIP_BYTES + 1)
    if len(data) > MAX_CLIP_BYTES:
        raise HTTPException(413, "Đoạn ghi âm quá lớn. Hãy chọn đoạn ngắn hơn.")
    if name.strip() in tts._preset_voices or (studio.trainer and studio.trainer.has_name(name.strip())):
        raise HTTPException(409, f"Đã có giọng tên “{name.strip()}”. Hãy đặt tên khác.")
    fd, path = tempfile.mkstemp(suffix=".wav")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        with studio.lock:
            saved = save_user_voice(tts, name, path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        log.exception("adding a voice failed")
        raise HTTPException(400, "Không dùng được đoạn ghi âm này. Hãy thử đoạn khác, rõ tiếng hơn.")
    finally:
        os.unlink(path)
    studio.samples.pop(saved, None)
    return {"name": saved}


@app.delete("/api/voices/{name}")
def remove_voice(name: str):
    try:
        with studio.lock:
            delete_user_voice(_ready(), name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    studio.samples.pop(name, None)
    trained = studio.trainer and studio.trainer.of_voice(name)
    if trained:                                # its recordings and weights go with it
        studio.trainer.delete(trained)
    return {"ok": True}


# ── a voice from many sentences, trained where there is an NVIDIA GPU ───────────────────────────────────────

def _project(pid: str) -> tuple[Trainer, Project]:
    _ready()
    try:
        return studio.trainer, studio.trainer.get(pid)
    except KeyError:
        raise HTTPException(404, "Không tìm thấy giọng đang luyện này.")


def _or_400(action, *args):
    try:
        return action(*args)
    except ValueError as e:
        raise HTTPException(400, str(e))


class NewTraining(BaseModel):
    name: str


class Keep(BaseModel):
    trained: bool


@app.get("/api/training")
def training():
    _ready()
    t = studio.trainer
    return {"can_train": t.can_train, "clone_takes": CLONE_TAKES, "min_takes": MIN_TAKES,
            "sentences": SENTENCES if t.can_train else SENTENCES[:CLONE_TAKES],
            "projects": [t.view(p) for p in t.projects.values() if p.data["state"] != "done"]}


@app.post("/api/training")
def new_training(req: NewTraining):
    _ready()
    return studio.trainer.view(_or_400(studio.trainer.create, req.name))


@app.get("/api/training/{pid}")
def training_state(pid: str):
    t, p = _project(pid)
    return t.view(p)


@app.delete("/api/training/{pid}")
def delete_training(pid: str):
    t, p = _project(pid)
    if p.data["state"] == "done":
        raise HTTPException(400, "Hãy xoá giọng này trong danh sách giọng.")
    _or_400(t.delete, p)
    return {"ok": True}


@app.put("/api/training/{pid}/takes/{n}")
async def save_take(pid: str, n: int, request: Request):
    t, p = _project(pid)
    if int(request.headers.get("content-length") or MAX_CLIP_BYTES + 1) > MAX_CLIP_BYTES:
        raise HTTPException(413, "Đoạn ghi âm quá lớn. Hãy ghi lại câu này.")
    wav = await request.body()
    await to_thread.run_sync(_or_400, t.save_take, p, n, wav)
    return t.view(p)


@app.get("/api/training/{pid}/takes/{n}")
def take(pid: str, n: int):
    _, p = _project(pid)
    if str(n) not in p.data["takes"]:
        raise HTTPException(404, "Câu này chưa ghi.")
    return FileResponse(p.take(n), media_type="audio/wav")


@app.post("/api/training/{pid}/clone")
def save_clone(pid: str):
    """Use the recordings now, without training."""
    t, p = _project(pid)
    name = _or_400(t.save_clone, p)
    studio.samples.pop(name, None)
    return {"name": name}


@app.post("/api/training/{pid}/start")
def start_training(pid: str):
    t, p = _project(pid)
    _or_400(t.start, p)
    return t.view(p)


@app.post("/api/training/{pid}/stop")
def stop_training(pid: str):
    t, p = _project(pid)
    if p.data["state"] in ("preparing", "training"):
        t.cancel()
    return t.view(p)


@app.get("/api/training/{pid}/sample")
def training_sample(pid: str, trained: bool):
    """The same sentence, read by the trained voice or by a plain clone of the recordings."""
    t, p = _project(pid)
    if p.data["state"] != "compare":
        raise HTTPException(400, "Giọng này chưa luyện xong.")
    key = f"{pid}/{p.data['started']}/{trained}"
    if key not in studio.samples:
        emb, codes = t.voice(p, trained)
        with studio.lock:
            *_, audio = _read(studio.tts, COMPARE_TEXT, {"speaker_emb": emb, "codes": codes}, p.adapter if trained else None)
        studio.samples[key] = _mp3(audio, studio.tts.sample_rate)
    return Response(studio.samples[key], media_type="audio/mpeg")


@app.post("/api/training/{pid}/keep")
def keep_training(pid: str, req: Keep):
    t, p = _project(pid)
    name = _or_400(t.keep, p, req.trained)
    studio.samples.pop(name, None)             # the clone saved earlier may have had this name
    return {"name": name}


class ClipRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    voice: str


@app.post("/api/clips")
async def create_clip(req: ClipRequest):
    """Read a text. Answers one JSON object per line: ``{done, total}`` while reading,
    then ``{id, seconds, peaks}`` or ``{error}``. Leaving the page stops the reading."""
    tts = _ready()
    _known_voice(tts, req.voice)
    steps = _read(tts, req.text, req.voice)

    def step():
        with studio.lock:
            out = next(steps)
        if isinstance(out, tuple):
            return {"done": out[0], "total": out[1]}
        return {"id": _store(out, tts.sample_rate), "seconds": round(len(out) / tts.sample_rate, 2),
                "peaks": _peaks(out)}

    async def lines() -> AsyncIterator[str]:
        try:
            while True:
                msg = await to_thread.run_sync(step)
                yield json.dumps(msg) + "\n"
                if "id" in msg:
                    return
        except ValueError as e:
            yield json.dumps({"error": str(e)}) + "\n"
        except Exception:
            log.exception("reading failed")
            yield json.dumps({"error": "Không đọc được văn bản này. Hãy thử lại."}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


@app.get("/api/clips/{clip_id}.mp3")
def clip(clip_id: str):
    path = _clips_dir() / f"{clip_id}.mp3"
    if not re.fullmatch(r"[0-9a-f]{32}", clip_id) or not path.is_file():
        raise HTTPException(404, "Bản đọc này không còn trên máy.")
    return FileResponse(path, media_type="audio/mpeg")


app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


# ── start ────────────────────────────────────────────────────────────────────

def _running_at(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=2) as r:
            return json.load(r).get("app") == APP_ID
    except Exception:
        return False


def _free(port: int) -> bool:
    with socket.socket() as s:
        if os.name != "nt":      # on Windows this option would let two servers share the port
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _open_browser(url: str) -> None:
    if os.environ.get("VIENEU_NO_BROWSER"):
        return
    if "microsoft" in platform.release().lower():      # WSL: use the Windows browser
        try:
            subprocess.Popen(["explorer.exe", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            pass
    webbrowser.open(url)


def _open_when_up(port: int) -> None:
    for _ in range(100):
        if _running_at(port):
            return _open_browser(f"http://localhost:{port}")
        time.sleep(0.1)


def _stop_with(parent: int) -> None:
    """Windows: the app has no window of its own, so it ends when the one that started it does."""
    import ctypes
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x00100000, False, parent)          # SYNCHRONIZE
    if handle:
        kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0xFFFFFFFF)
        os._exit(0)


def main() -> None:
    import uvicorn
    if os.name == "nt" and os.environ.get("VIENEU_PARENT_PID"):
        threading.Thread(target=_stop_with, args=(int(os.environ["VIENEU_PARENT_PID"]),), daemon=True).start()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    first = int(os.environ.get("PORT", "7860"))
    for port in range(first, first + 10):
        if _running_at(port):          # opened twice: show the one already running
            print(f"App đang chạy sẵn tại http://localhost:{port}", flush=True)
            return _open_browser(f"http://localhost:{port}")
        if _free(port):
            break
    else:
        raise SystemExit("Không tìm được cổng trống để chạy app.")
    print(f"\n  TuanKiet x VieNeu đang chạy tại http://localhost:{port}\n"
          "  Giữ cửa sổ này mở khi dùng. Đóng cửa sổ để tắt app.\n", flush=True)
    threading.Thread(target=_open_when_up, args=(port,), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
