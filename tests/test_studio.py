"""apps/studio.py with a stand-in model: loading, reading, saved voices, own-page rule."""
import json

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from apps import studio as st


class FakeTTS:
    backend = "onnx"
    sample_rate = 48_000
    default_style = "tu_nhien"

    def __init__(self):
        self._preset_voices = {"Hải Đăng": {"gender": "male", "description": "Nam · Bắc · Phong cách tự nhiên"}}
        self.pieces_read = 0

    def resolve_voice_name(self, name):
        return name if name in self._preset_voices else None

    def _resolve_ref(self, voice, ref_audio, denoise, use_ref_codes):
        return np.zeros(192), None

    def _infer_chunks(self, chunks, *_):
        self.pieces_read += len(chunks)
        t = np.arange(24_000) / 48_000
        return [1.3 * np.sin(2 * np.pi * 220 * t).astype(np.float32) for _ in chunks]   # too loud on purpose

    def _apply_watermark(self, wav):
        return wav

    def encode_reference(self, path):
        sf.read(path)

    def add_voice(self, name, path, **kw):
        sf.read(path)
        self._preset_voices[name] = {"speaker_emb": np.zeros(192, np.float32), "codes": None,
                                     "description": kw.get("description", "")}

    def remove_voice(self, name):
        del self._preset_voices[name]


@pytest.fixture
def tts(monkeypatch, tmp_path):
    monkeypatch.setenv("VIENEU_HOME", str(tmp_path))
    fake, s = FakeTTS(), st.Studio()
    monkeypatch.setattr(s, "load", lambda: None)
    s.tts, s.state = fake, "ready"
    monkeypatch.setattr(st, "studio", s)
    return fake


@pytest.fixture
def client(tts):
    with TestClient(st.app, base_url="http://localhost") as c:
        yield c


def _read(client, text="Xin chào các bạn.", voice="Hải Đăng"):
    r = client.post("/api/clips", json={"text": text, "voice": voice})
    return r, [json.loads(line) for line in r.text.splitlines()] if r.status_code == 200 else None


def _wav(tmp_path):
    path = tmp_path / "me.wav"
    sf.write(path, np.zeros(48_000, np.float32), 16_000)
    return path.read_bytes()


def test_reading_reports_progress_then_gives_an_unclipped_mp3(client, tts, tmp_path):
    _, msgs = _read(client, "Câu này khá dài để tách riêng. " * 30)
    assert msgs[0]["done"] == 0 and msgs[-2]["done"] == msgs[-2]["total"] == tts.pieces_read > 1
    made = msgs[-1]
    assert len(made["peaks"]) == st.PEAK_BARS
    r = client.get(f"/api/clips/{made['id']}.mp3")
    assert r.headers["content-type"] == "audio/mpeg"
    (tmp_path / "x.mp3").write_bytes(r.content)
    audio, rate = sf.read(tmp_path / "x.mp3")
    assert rate == 48_000 and abs(len(audio) / rate - made["seconds"]) < 0.1
    # A sine scaled to full level keeps its shape; clipped at 1.3x it would be ~0.79.
    assert np.sqrt(np.mean(audio[5000:20000] ** 2)) == pytest.approx(0.707, abs=0.03)


def test_text_without_words_gets_a_plain_message(client):
    _, msgs = _read(client, "   ")
    assert "Văn bản" in msgs[-1]["error"]


def test_unknown_voice_and_clip(client):
    assert _read(client, voice="Không có")[0].status_code == 404
    assert client.get("/api/clips/..%2F..%2Fsecret.mp3").status_code == 404
    assert client.get(f"/api/clips/{'0' * 32}.mp3").status_code == 404


def test_only_the_newest_clips_are_kept(client, monkeypatch):
    monkeypatch.setattr(st, "KEEP_CLIPS", 2)
    for _ in range(4):
        _read(client)
    assert len(list(st._clips_dir().glob("*.mp3"))) == 2


def test_new_voice_survives_a_restart_and_can_be_deleted(client, tts, tmp_path):
    r = client.post("/api/voices", data={"name": "Giọng mẹ"}, files={"file": ("a.wav", _wav(tmp_path))})
    assert r.json() == {"name": "Giọng mẹ"}
    again = FakeTTS()
    assert st.load_user_voices(again) == ["Giọng mẹ"]
    assert client.delete("/api/voices/Giọng mẹ").status_code == 200
    assert st.load_user_voices(FakeTTS()) == []


def test_new_voice_refusals(client, tmp_path):
    taken = client.post("/api/voices", data={"name": "Hải Đăng"}, files={"file": ("a.wav", _wav(tmp_path))})
    assert taken.status_code == 409
    broken = client.post("/api/voices", data={"name": "Mới"}, files={"file": ("a.wav", b"not audio")})
    assert broken.status_code == 400 and "đoạn ghi âm" in broken.json()["detail"]
    assert client.delete("/api/voices/Hải Đăng").status_code == 400      # built in


def test_voice_list_names_the_region(client):
    assert client.get("/api/voices").json() == [{"name": "Hải Đăng", "gender": "male", "region": "Bắc", "mine": False,
                                                "trained": False, "recorded": False}]


def test_page_opens_while_the_model_is_loading(client):
    st.studio.state = "loading"
    assert client.get("/").status_code == 200
    assert client.get("/api/status").json()["state"] == "loading"
    assert client.get("/api/voices").status_code == 503


def test_other_websites_are_refused(client):
    assert client.get("/api/voices", headers={"origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/voices", headers={"host": "evil.example"}).status_code == 403
    assert client.get("/api/voices", headers={"origin": "http://localhost"}).status_code == 200


def test_failed_load_forgets_the_offline_marker(monkeypatch, tmp_path):
    monkeypatch.setenv("VIENEU_HOME", str(tmp_path))
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    import vieneu
    monkeypatch.setattr(vieneu, "Vieneu", lambda **kw: (_ for _ in ()).throw(OSError("missing file")))
    s = st.Studio()
    s.load()                                    # finds out which marker applies
    marker = tmp_path / f"downloaded-{s.kind}"
    marker.touch()
    s.load()
    assert s.state == "error" and not marker.exists()


def test_download_progress_counts_files_wherever_the_system_keeps_them(monkeypatch, tmp_path):
    import huggingface_hub.constants as hub
    monkeypatch.setattr(hub, "HF_HUB_CACHE", str(tmp_path))
    monkeypatch.setitem(st.DOWNLOAD_MB, "fp32", 4)
    s = st.Studio()
    s.kind, s.first_run = "fp32", True
    assert s.progress() == 0
    for folder, name in (("snapshots/abc", "a.onnx"), ("blobs", "b.incomplete")):     # Windows / while downloading
        d = tmp_path / "models--pnnbao-ump--VieNeu-TTS-v3-Turbo" / folder
        d.mkdir(parents=True)
        (d / name).write_bytes(b"0" * 1_000_000)
    assert s.progress() == 50
    s.state = "ready"
    assert s.progress() is None
