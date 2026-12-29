"""A voice from many short recordings, for apps/studio.py.

Five sentences are enough for a closer clone (the average voice print of all of them,
with the most typical one as the reference) on any computer. With an NVIDIA GPU, more
sentences can also train the model on that voice.

One folder per voice under ``~/.vieneu/trained/<id>/``:

    project.json     name, recorded sentences, state
    takes/012.wav    the recording of sentence 12
    train.parquet    what finetune/train_lora.py reads
    run/adapter/     the result, about 12 MB
    run/train_log.jsonl, train.log

Training is ``finetune/train_lora.py`` in its own process, so leaving the page does
not stop it. The page asks for ``Trainer.view`` to draw the progress. The result is a
LoRA adapter: ``VoiceWeights`` folds it into the loaded model just before that voice
reads, and takes it out again for every other voice.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

import numpy as np

from apps.user_voices import add_voice_entry, voices_home

log = logging.getLogger("vieneu.studio")

ROOT = Path(__file__).resolve().parents[1]
TRAIN_SCRIPT = ROOT / "finetune" / "train_lora.py"
SENTENCES: list[str] = json.loads((Path(__file__).with_name("studio_web") / "sentences.json").read_text(encoding="utf-8"))
CLONE_TAKES = 5                 # enough for the averaged clone
MIN_TAKES = 40                  # enough to train
TAKE_SECONDS = (1.5, 15.0)      # train_lora's sequences hold at most about 15 s
# Measured on one speaker (similarity by an unrelated speaker model; real recordings 0.85,
# clone 0.77): 100 steps give 0.82 from 38 sentences, 0.83 from 75, 0.82 from 150, while
# 30 to 36 steps stay at the clone's level whatever the number of sentences.
STEPS = 100
EVAL_RATIO = 0.05
BUSY = ("preparing", "training")


def available(tts) -> bool:
    return getattr(tts, "backend", "") == "pytorch" and TRAIN_SCRIPT.is_file() and \
        all(importlib.util.find_spec(m) for m in ("peft", "pyarrow"))


class Project:
    def __init__(self, folder: Path):
        self.folder, self.id = folder, folder.name
        self.data: dict[str, Any] = json.loads((folder / "project.json").read_text(encoding="utf-8"))

    @property
    def adapter(self) -> Path:
        return self.folder / "run" / "adapter"

    def take(self, n: int) -> Path:
        return self.folder / "takes" / f"{n:03d}.wav"

    def save(self, **changes) -> None:
        self.data.update(changes)
        tmp = self.folder / "project.json.tmp"
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.folder / "project.json")


class Stopped(Exception):
    pass


class Trainer:
    """The recordings of every voice, and the one training that can run at a time."""

    def __init__(self, tts, gpu_lock: threading.Lock):
        self.tts, self.gpu_lock = tts, gpu_lock
        self.home = voices_home() / "trained"
        self.can_train = available(tts)
        self.projects: dict[str, Project] = {}
        self.job: Optional[threading.Thread] = None
        self.process: Optional[subprocess.Popen] = None
        self.stop = threading.Event()
        self.lock = threading.RLock()
        for f in sorted(self.home.glob("*/project.json")):
            try:
                p = Project(f.parent)
            except (OSError, ValueError):
                log.warning("unreadable project %s", f)
                continue
            if p.data["state"] in BUSY:         # the app was closed during a training
                p.save(state="stopped", message="App đã tắt khi đang luyện. Các câu đã ghi vẫn còn, hãy bấm luyện lại.")
            self.projects[p.id] = p

    # ── recordings ───────────────────────────────────────────────────────────
    def get(self, pid: str) -> Project:
        if pid not in self.projects:
            raise KeyError(pid)
        return self.projects[pid]

    def has_name(self, name: str) -> bool:
        return any(p.data["name"] == name for p in self.projects.values())

    def create(self, name: str) -> Project:
        name = name.strip()
        if not name or len(name) > 40 or "—" in name:
            raise ValueError("Hãy đặt tên giọng, tối đa 40 ký tự.")
        with self.lock:
            if name in self.tts._preset_voices or self.has_name(name):
                raise ValueError(f"Đã có giọng tên “{name}”. Hãy đặt tên khác.")
            folder = self.home / uuid.uuid4().hex[:12]
            (folder / "takes").mkdir(parents=True)
            (folder / "project.json").write_text(json.dumps(
                {"name": name, "created": time.time(), "takes": {}, "state": "recording", "message": ""},
                ensure_ascii=False), encoding="utf-8")
            p = self.projects[folder.name] = Project(folder)
            return p

    def save_take(self, p: Project, n: int, wav: bytes) -> None:
        import io

        import soundfile as sf
        if not 0 <= n < len(SENTENCES):
            raise ValueError("Không có câu này.")
        if p.data["state"] in BUSY:
            raise ValueError("Đang luyện giọng, hãy đợi xong rồi ghi thêm.")
        try:
            audio, rate = sf.read(io.BytesIO(wav), dtype="float32", always_2d=True)
        except Exception:
            raise ValueError("Không mở được đoạn ghi âm này. Hãy ghi lại câu này.")
        audio = _trim(audio.mean(axis=1), rate)
        seconds, peak = len(audio) / rate, float(np.abs(audio).max(initial=0.0))
        if peak < 0.02:
            raise ValueError("Không nghe rõ tiếng. Hãy ngồi gần micro hơn rồi ghi lại câu này.")
        if np.mean(np.abs(audio) > 0.99) > 0.002:
            raise ValueError("Tiếng bị rè vì quá to. Hãy ngồi xa micro hơn một chút rồi ghi lại câu này.")
        if seconds < max(TAKE_SECONDS[0], len(SENTENCES[n]) / 30):
            raise ValueError("Đoạn ghi ngắn hơn câu cần đọc. Hãy đọc hết câu rồi mới bấm dừng.")
        if seconds > TAKE_SECONDS[1]:
            raise ValueError("Đoạn ghi dài quá 15 giây. Hãy đọc liền mạch hơn rồi ghi lại câu này.")
        with self.lock:
            sf.write(str(p.take(n)), audio, rate, subtype="PCM_16")
            p.data["takes"][str(n)] = round(seconds, 2)
            p.save()

    def delete(self, p: Project) -> None:
        if p.data["state"] in BUSY:
            raise ValueError("Đang luyện giọng này. Hãy dừng luyện trước khi xoá.")
        with self.lock:
            self.projects.pop(p.id, None)
            shutil.rmtree(p.folder, ignore_errors=True)

    # ── training ─────────────────────────────────────────────────────────────
    def start(self, p: Project) -> None:
        with self.lock:
            if not self.can_train:
                raise ValueError("Máy này không luyện giọng được: cần card đồ hoạ NVIDIA.")
            if self.job and self.job.is_alive():
                raise ValueError("Đang luyện một giọng rồi. Hãy đợi xong giọng đó.")
            if len(p.data["takes"]) < MIN_TAKES:
                raise ValueError(f"Cần ghi ít nhất {MIN_TAKES} câu trước khi luyện.")
            if p.data["state"] == "done":
                raise ValueError("Giọng này đã luyện xong.")
            self.stop.clear()
            p.save(state="preparing", message="", done=0, started=time.time())
            self.job = threading.Thread(target=self._run, args=(p,), name="train-voice", daemon=True)
            self.job.start()

    def cancel(self) -> None:
        self.stop.set()
        proc = self.process
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self.job:
            self.job.join(20)

    def _run(self, p: Project) -> None:
        try:
            self._prepare(p)
            self._train(p)
            p.save(state="compare", message="", seconds=round(time.time() - p.data["started"]))
        except Stopped:
            p.save(state="stopped", message="Đã dừng luyện. Các câu đã ghi vẫn còn.")
        except Exception as e:
            log.exception("training failed")
            p.save(state="stopped", message=str(e) if isinstance(e, ValueError) else
                   "Luyện giọng bị lỗi giữa chừng. Các câu đã ghi vẫn còn, hãy thử lại.")

    def _encode(self, path: Path) -> tuple[np.ndarray, np.ndarray, float]:
        """A recording as finetune/prepare_dataset.py encodes it, with the model already loaded."""
        import soundfile as sf
        import torch
        audio, rate = sf.read(str(path), dtype="float32")
        engine, wav = self.tts.engine, torch.from_numpy(audio)[None]
        with self.gpu_lock:
            codes = np.asarray(engine._encode_ref_wav(wav, rate), dtype=np.int64)
            emb = np.asarray(engine.speaker_encoder.embed(wav, rate), dtype=np.float32).reshape(-1)
        return codes, emb, len(audio) / rate

    def _clone(self, p: Project) -> tuple[np.ndarray, np.ndarray]:
        """Voice print averaged over the recordings, and the most typical one as reference."""
        refs = []
        for n in sorted(map(int, p.data["takes"]))[:12]:
            with self.gpu_lock:
                refs.append(self.tts.encode_reference(str(p.take(n))))
        emb, best = common_voice(np.array([np.ravel(r[0]) for r in refs], dtype=np.float32))
        return emb, np.asarray(refs[best][1], dtype=np.int64)

    def save_clone(self, p: Project) -> str:
        """Add the voice to the list right away, without training."""
        with self.lock:
            if p.data["state"] in BUSY:
                raise ValueError("Đang luyện giọng này, hãy đợi xong.")
            if len(p.data["takes"]) < CLONE_TAKES:
                raise ValueError(f"Cần ghi ít nhất {CLONE_TAKES} câu.")
            add_voice_entry(self.tts, p.data["name"], *self._clone(p))
            # Where training is possible the recordings stay open for more sentences.
            p.save(saved=True, trained=False, **({} if self.can_train else {"state": "done"}))
            return p.data["name"]

    def _prepare(self, p: Project) -> None:
        import pyarrow as pa
        import pyarrow.parquet as pq
        rows = []
        for i, n in enumerate(sorted(map(int, p.data["takes"])), 1):
            if self.stop.is_set():
                raise Stopped
            codes, emb, seconds = self._encode(p.take(n))
            rows.append({"file_name": p.take(n).name, "text": SENTENCES[n], "phones": phonemes(SENTENCES[n]),
                         "codes": codes.tolist(), "speaker_embedding": emb.tolist(), "duration": seconds})
            p.data["done"] = i
        pq.write_table(pa.Table.from_pylist(rows), str(p.folder / "train.parquet"))
        emb, _ = common_voice(np.array([r["speaker_embedding"] for r in rows], dtype=np.float32))
        clone_emb, clone_codes = self._clone(p)
        np.savez(p.folder / "voice.npz", trained=emb, clone=clone_emb, codes=clone_codes)

    def _train(self, p: Project) -> None:
        shutil.rmtree(p.folder / "run", ignore_errors=True)      # train_log.jsonl is appended to
        p.save(state="training")
        with self.gpu_lock:                                      # hand unused memory to the training
            import torch
            torch.cuda.empty_cache()
        env = {**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
        with open(p.folder / "train.log", "w", encoding="utf-8") as out:
            self.process = subprocess.Popen(
                [sys.executable, str(TRAIN_SCRIPT), "--data", "train.parquet", "--output-dir", ".", "--run", "run",
                 "--max-steps", str(STEPS),
                 "--eval-ratio", str(EVAL_RATIO), "--log-every", "1", "--eval-every", "8",
                 "--save-every", "1000000", "--num-workers", "0"],
                cwd=p.folder, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
            if self.stop.is_set():
                self.process.terminate()
            code = self.process.wait()
        self.process = None
        if self.stop.is_set():
            raise Stopped
        if code or not (p.adapter / "adapter_model.safetensors").is_file():
            tail = (p.folder / "train.log").read_text(encoding="utf-8", errors="replace")[-4000:]
            log.error("train_lora.py exited with %s\n%s", code, tail)
            if "out of memory" in tail.lower():
                raise ValueError("Card đồ hoạ không đủ bộ nhớ. Hãy đóng game, trình duyệt hoặc phần mềm dựng phim rồi luyện lại.")
            raise RuntimeError("train_lora.py failed")

    def keep(self, p: Project, trained: bool) -> str:
        """Finish: add the voice to the list, read by the trained or by the plain model."""
        if p.data["state"] != "compare":
            raise ValueError("Giọng này chưa luyện xong.")
        emb, codes = self.voice(p, trained)
        add_voice_entry(self.tts, p.data["name"], emb, codes)
        p.save(state="done", saved=True, trained=trained)
        return p.data["name"]

    def voice(self, p: Project, trained: bool) -> tuple[np.ndarray, Optional[np.ndarray]]:
        """Training never shows the model a reference clip, so a trained voice reads without one."""
        with np.load(p.folder / "voice.npz") as z:
            return (z["trained"], None) if trained else (z["clone"], z["codes"])

    def of_voice(self, name: Optional[str]) -> Optional[Project]:
        return next((p for p in self.projects.values() if p.data.get("saved") and p.data["name"] == name), None)

    def adapter_of(self, name: Optional[str]) -> Optional[Path]:
        p = self.of_voice(name)
        return p.adapter if p and p.data.get("trained") else None

    # ── what the page shows ──────────────────────────────────────────────────
    def view(self, p: Project) -> dict:
        d = p.data
        out = {"id": p.id, "name": d["name"], "saved": bool(d.get("saved")), "state": d["state"], "message": d["message"],
               "takes": d["takes"], "minutes": round(sum(d["takes"].values()) / 60, 1)}
        if d["state"] in BUSY:
            out.update(progress(p.folder / "run" / "train_log.jsonl", d))
        elif d["state"] == "compare":
            out.update(seconds=d.get("seconds"), curve=progress(p.folder / "run" / "train_log.jsonl", d)["curve"])
        return out


def progress(log_file: Path, d: dict) -> dict:
    """Overall percent, the current step and the time left, from train_lora.py's log."""
    takes, steps = len(d["takes"]), STEPS
    if d["state"] == "preparing":
        done = d.get("done", 0)
        return {"percent": round(10 * done / max(takes, 1)), "done": done, "total": takes, "left": None, "curve": []}
    step, elapsed, curve = 0, 0.0, []
    try:
        for line in log_file.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:                 # the last line is still being written
                continue
            if "eval_loss" in rec:
                curve.append([rec["step"], rec["eval_loss"]])
            else:
                step, elapsed = rec["step"], rec["elapsed_s"]
    except OSError:
        pass
    left = round(elapsed / step * (steps - step)) if step >= 3 else None
    return {"percent": min(99, 14 + round(85 * step / steps)) if step else 12, "done": step, "total": steps,
            "left": left, "curve": curve}


def _trim(audio: np.ndarray, rate: int, keep: float = 0.15) -> np.ndarray:
    """Cut the silence before and after the sentence, leaving a short breath."""
    size = max(1, rate // 50)
    level = np.array([np.sqrt(np.mean(audio[i:i + size] ** 2)) for i in range(0, len(audio), size)] or [0.0])
    loud = np.flatnonzero(level > max(0.004, float(level.max()) * 0.04))
    if not loud.size:
        return audio
    pad = int(keep * rate)
    return audio[max(0, loud[0] * size - pad):(loud[-1] + 1) * size + pad]


def phonemes(text: str) -> str:
    """As finetune/prepare_dataset.py does it."""
    from vieneu_utils.phonemize_text import normalize_to_chunks_v3_with_gaps, phonemize_text_with_emotions
    chunks, _ = normalize_to_chunks_v3_with_gaps(text, max_chars=1_000_000)
    return " ".join(phonemize_text_with_emotions(c) for c in chunks).strip()


def common_voice(embs: np.ndarray) -> tuple[np.ndarray, int]:
    """The average voice print, and which recording is closest to it."""
    size = np.linalg.norm(embs, axis=1)
    unit = embs / size[:, None]
    mean = unit.mean(axis=0)
    return (mean / np.linalg.norm(mean) * size.mean()).astype(np.float32), int(np.argmax(unit @ mean))


class VoiceWeights:
    """Folds one adapter at a time into the running model, in place (its CUDA graphs keep
    pointing at the same memory). Call ``use`` while holding the GPU lock."""

    def __init__(self) -> None:
        self.current: Optional[Path] = None
        self.base: dict[str, Any] = {}

    def use(self, tts, adapter: Optional[Path]) -> None:
        if adapter == self.current:
            return
        import torch
        params = dict(tts.engine.model.named_parameters())
        with torch.no_grad():
            if self.current is not None:
                for name, weight in self.base.items():
                    params[name].copy_(weight)
                self.current = None
            if adapter is None:
                return
            from safetensors.torch import load_file
            cfg = json.loads((adapter / "adapter_config.json").read_text(encoding="utf-8"))
            scale, lora = cfg["lora_alpha"] / cfg["r"], load_file(str(adapter / "adapter_model.safetensors"))
            new = {}
            for key, down in lora.items():
                m = re.fullmatch(r"base_model\.model\.(.+)\.lora_A\.weight", key)
                if not m:
                    continue
                name = m[1] + ".weight"
                if name not in self.base:
                    self.base[name] = params[name].detach().to("cpu", copy=True)
                up = lora[key.replace("lora_A", "lora_B")]
                dev = params[name].device
                new[name] = params[name].float() + scale * (up.to(dev).float() @ down.to(dev).float())
            self.current = adapter             # from here on the base must be put back
            for name, weight in new.items():
                params[name].copy_(weight)
