"""apps/voice_training.py with stand-in model and training: recordings, progress, keeping a voice."""
import io
import json
import threading
import time

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from apps import studio as st
from apps import voice_training as vt
from tests.test_studio import FakeTTS


class VoiceTTS(FakeTTS):
    def encode_reference(self, path):
        audio, _ = sf.read(path)
        return np.full(192, 1 + float(np.abs(audio).max()), np.float32), np.ones((50, 16), np.int64)


@pytest.fixture
def tts(monkeypatch, tmp_path):
    monkeypatch.setenv("VIENEU_HOME", str(tmp_path))
    s = st.Studio()
    monkeypatch.setattr(s, "load", lambda: None)
    s.tts, s.state = VoiceTTS(), "ready"
    s.trainer = vt.Trainer(s.tts, s.lock)
    monkeypatch.setattr(st, "studio", s)
    return s.tts


@pytest.fixture
def client(tts):
    with TestClient(st.app, base_url="http://localhost") as c:
        yield c


def wav(seconds=4.0, level=0.3, silence=0.0):
    t = np.arange(int(seconds * 48_000)) / 48_000
    quiet = np.zeros(int(silence * 48_000))
    buf = io.BytesIO()
    sf.write(buf, np.concatenate([quiet, level * np.sin(2 * np.pi * 200 * t), quiet]), 48_000, format="WAV")
    return buf.getvalue()


def record(client, n, name="Giọng Mẹ"):
    p = client.post("/api/training", json={"name": name}).json()
    for i in range(n):
        assert client.put(f"/api/training/{p['id']}/takes/{i}", content=wav()).status_code == 200
    return p["id"]


def wait(client, pid):
    for _ in range(200):
        v = client.get(f"/api/training/{pid}").json()
        if v["state"] not in vt.BUSY:
            return v
        time.sleep(0.02)
    raise AssertionError("still busy")


def test_sentences_can_be_read_in_time():
    assert len(vt.SENTENCES) == len(set(vt.SENTENCES)) >= vt.MIN_TAKES
    assert all(40 <= len(s) <= 90 for s in vt.SENTENCES)


def test_recordings_are_trimmed_and_survive_a_restart(client, tts):
    pid = record(client, 1)
    client.put(f"/api/training/{pid}/takes/1", content=wav(3, silence=2))
    again = vt.Trainer(tts, threading.Lock()).get(pid)
    assert set(again.data["takes"]) == {"0", "1"}
    assert again.data["takes"]["1"] == pytest.approx(3.3, abs=0.1)
    assert client.get(f"/api/training/{pid}/takes/1").headers["content-type"] == "audio/wav"


@pytest.mark.parametrize("bad, says", [(wav(0.5), "ngắn"), (wav(17), "15 giây"), (wav(level=0.005), "rõ tiếng"),
                                       (wav(level=3), "rè"), (b"not audio", "Không mở được")])
def test_bad_recordings_are_refused(client, bad, says):
    pid = record(client, 0)
    r = client.put(f"/api/training/{pid}/takes/0", content=bad)
    assert r.status_code == 400 and says in r.json()["detail"]
    assert client.get(f"/api/training/{pid}").json()["takes"] == {}


def test_five_sentences_make_a_voice_without_a_gpu(client, tts):
    pid = record(client, vt.CLONE_TAKES - 1)
    assert client.post(f"/api/training/{pid}/clone").status_code == 400
    client.put(f"/api/training/{pid}/takes/9", content=wav())
    assert client.post(f"/api/training/{pid}/clone").json() == {"name": "Giọng Mẹ"}
    assert tts._preset_voices["Giọng Mẹ"]["codes"].shape == (50, 16)
    voice = client.get("/api/voices").json()[-1]
    assert voice["mine"] and voice["recorded"] and not voice["trained"]
    assert client.get("/api/training").json()["projects"] == []
    assert client.post(f"/api/training/{pid}/start").status_code == 400
    assert client.post("/api/training", json={"name": "Giọng Mẹ"}).status_code == 400


def test_deleting_the_voice_deletes_its_recordings(client, tts):
    pid = record(client, vt.CLONE_TAKES)
    client.post(f"/api/training/{pid}/clone")
    folder = st.studio.trainer.get(pid).folder
    assert client.delete("/api/voices/Giọng Mẹ").status_code == 200
    assert not folder.exists()


@pytest.fixture
def gpu(client, monkeypatch):
    """A computer that can train, with the two heavy steps replaced."""
    t = st.studio.trainer
    t.can_train = True

    def prepare(p):
        np.savez(p.folder / "voice.npz", trained=np.ones(192), clone=np.zeros(192), codes=np.ones((50, 16), np.int64))
    monkeypatch.setattr(t, "_prepare", prepare)
    monkeypatch.setattr(t, "_train", lambda p: p.save(state="training"))
    used = []
    monkeypatch.setattr(st.studio.weights, "use", lambda tts, adapter: used.append(adapter))
    return t, used


def test_train_compare_keep(client, gpu, tts):
    t, used = gpu
    pid = record(client, vt.MIN_TAKES - 1)
    assert client.post(f"/api/training/{pid}/start").status_code == 400
    client.put(f"/api/training/{pid}/takes/70", content=wav())
    assert client.post(f"/api/training/{pid}/start").status_code == 200
    assert wait(client, pid)["state"] == "compare"
    assert client.get(f"/api/training/{pid}/sample?trained=true").status_code == 200
    assert used.pop() == t.get(pid).adapter
    assert client.get(f"/api/training/{pid}/sample?trained=false").status_code == 200
    assert used.pop() is None
    assert client.post(f"/api/training/{pid}/keep", json={"trained": True}).json() == {"name": "Giọng Mẹ"}
    assert tts._preset_voices["Giọng Mẹ"]["codes"] is None

    client.get("/api/voices/Giọng Mẹ/sample")
    assert used.pop() == t.get(pid).adapter          # the trained voice reads with its own weights
    client.get("/api/voices/Hải Đăng/sample")
    assert used.pop() is None                        # and nobody else does
    assert vt.Trainer(tts, threading.Lock()).adapter_of("Giọng Mẹ") == t.get(pid).adapter


def test_a_failed_training_keeps_the_recordings(client, gpu, monkeypatch):
    def fail(p):
        raise RuntimeError("boom")
    monkeypatch.setattr(gpu[0], "_train", fail)
    pid = record(client, vt.MIN_TAKES)
    client.post(f"/api/training/{pid}/start")
    v = wait(client, pid)
    assert v["state"] == "stopped" and "vẫn còn" in v["message"] and len(v["takes"]) == vt.MIN_TAKES


def test_app_closed_during_training(client, gpu, tts):
    pid = record(client, 1)
    gpu[0].get(pid).save(state="training")
    p = vt.Trainer(tts, threading.Lock()).get(pid)
    assert p.data["state"] == "stopped" and "luyện lại" in p.data["message"]


def test_progress_from_the_training_log(tmp_path):
    log = tmp_path / "train_log.jsonl"
    d = {"state": "training", "takes": {str(i): 4 for i in range(120)}}
    assert vt.progress(log, d)["percent"] == 12
    lines = [{"step": s, "loss": 4.5, "elapsed_s": 2 * s} for s in range(1, 21)] + [{"step": 20, "eval_loss": 4.3}]
    log.write_text("\n".join(map(json.dumps, lines)) + '\n{"step": 21, "lo', encoding="utf-8")
    p = vt.progress(log, d)
    assert (p["done"], p["total"], p["left"], p["curve"]) == (20, 100, 160, [[20, 4.3]])
    assert p["percent"] == 31


def test_adapter_goes_in_and_comes_out(tmp_path):
    torch = pytest.importorskip("torch")
    from safetensors.torch import save_file

    class Net(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.a, self.b = torch.nn.Linear(6, 4, bias=False), torch.nn.Linear(6, 4, bias=False)

    net = Net()
    tts = type("T", (), {"engine": type("E", (), {"model": net})()})()
    before, spot = {k: v.clone() for k, v in net.state_dict().items()}, net.a.weight.data_ptr()
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "adapter_config.json").write_text('{"lora_alpha": 4, "r": 2}')
        layer = "a" if name == "one" else "b"
        save_file({f"base_model.model.{layer}.lora_A.weight": torch.ones(2, 6),
                   f"base_model.model.{layer}.lora_B.weight": torch.ones(4, 2)}, str(tmp_path / name / "adapter_model.safetensors"))
    w = vt.VoiceWeights()
    w.use(tts, tmp_path / "one")
    assert torch.allclose(net.a.weight, before["a.weight"] + 4) and torch.equal(net.b.weight, before["b.weight"])
    w.use(tts, tmp_path / "two")
    assert torch.equal(net.a.weight, before["a.weight"]) and torch.allclose(net.b.weight, before["b.weight"] + 4)
    w.use(tts, None)
    assert all(torch.equal(v, before[k]) for k, v in net.state_dict().items())
    assert net.a.weight.data_ptr() == spot           # CUDA graphs read this memory
