"""Both-channel command clips: run the real capture_command/save_duo against a
fake live stereo mic. Needs numpy; no ALSA or models (same AST trick as
test_vad_overlap.py)."""
import ast, json, os, tempfile, threading, time, unittest, wave
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np

SOURCE = Path(__file__).with_name("assistant.py")
WANT = {"capture_command", "save_duo", "_persist_duo", "StereoDemux", "LAST_CAPTURE"}


def load(clip_dir):
    nodes = []
    for n in ast.parse(SOURCE.read_text()).body:
        names = {getattr(n, "name", None)}
        if isinstance(n, ast.Assign):
            names |= {getattr(t, "id", None) for t in n.targets}
        if isinstance(n, ast.AnnAssign):
            names.add(n.target.id)
        if names & WANT:
            nodes.append(n)
    ns = dict(np=np, time=time, threading=threading, json=json, wave=wave, os=os,
              datetime=datetime, CLIP_DIR=clip_dir, SAMPLE_RATE=16000, VAD_FRAME_MS=32,
              SileroVad=SimpleNamespace(CHUNK=512), MIN_CAPTURE_MS=300, SILENCE_MS=300,
              MIN_VOICED_MS=200, MIN_COMMAND_VOICED_MS=500, SPURIOUS_ONSET_WINDOW_MS=0,
              ENDPOINT_LAG_SPURIOUS_MS=10**9, MAX_COMMAND_S=8, SILERO_THRESHOLD=.4,
              REWAKE_ENABLED=False, PARTIALS=None, CMD_CHANNEL_GAIN=1.0, DUO_CLIPS_KEEP=2,
              STATE=SimpleNamespace(current_alarm=None, alarm_queue=[]), log=lambda m: None)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), "exec"), ns)
    return ns


class Mic:
    """Stereo pipe that has been filling since `t0`; blocks until data is due."""
    def __init__(self, audio, t0):
        self.b, self.t0, self.pos = audio.tobytes(), t0, 0

    def read(self, n):
        self.pos += n
        time.sleep(max(0, self.t0 + self.pos / 4 / 16000 - time.time()))
        return self.b[self.pos - n:self.pos]


class Vad:
    def reset(self): pass
    def is_speech(self, b): return abs(np.frombuffer(b, np.int16)).max() > 1000


class DuoTest(unittest.TestCase):
    def test_channels_and_chime_position(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            ns = load(d)
            for i in range(3):
                (d / f"duo-2020010{i}-000000.wav").write_bytes(b"x")
                (d / f"duo-2020010{i}-000000.json").write_text("{}")
            a = np.zeros((16000 * 3, 2), np.int16)
            a[8000:20000] = (5000, 700)          # 0.5-1.25 s speech
            now = time.time()
            mic = ns["StereoDemux"](Mic(a, now - .8), side=1)   # 0.8 s backlog
            cmd = ns["capture_command"](mic, Vad(), min_capture_ms=300)
            pre = np.full(16000, 9, np.int16).tobytes()
            before = set(threading.enumerate())
            # chime ran 0.2 s -> 0.7 s into the buffer
            ns["save_duo"]("wake", pre, cmd, [now - .6, now - .1], "t1")
            for t in set(threading.enumerate()) - before:
                t.join()
            wavs = sorted(d.glob("duo-*.wav"))
            self.assertEqual(len(wavs), 2)       # pruned with their json
            self.assertEqual(len(list(d.glob("duo-*.json"))), 2)
            with wave.open(str(wavs[-1])) as w:
                self.assertEqual(w.getnchannels(), 2)
                x = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, 2)
            self.assertEqual(x[:, 1].tobytes(), pre + cmd)     # R = ASR input
            self.assertEqual(x[16000 + 9000].tolist(), [5000, 700])
            m = json.loads(wavs[-1].with_suffix(".json").read_text())
            self.assertEqual(m["preroll_ms"], 1000)
            self.assertAlmostEqual(m["chime_start_ms"], 1200, delta=40)
            self.assertAlmostEqual(m["chime_end_ms"], 1700, delta=40)

    def test_mono_is_a_noop(self):
        with tempfile.TemporaryDirectory() as d:
            ns = load(Path(d))
            ns["save_duo"]("wake", b"", b"\0\0" * 100, [1, 2])
            self.assertEqual(os.listdir(d), [])


if __name__ == "__main__":
    unittest.main()
