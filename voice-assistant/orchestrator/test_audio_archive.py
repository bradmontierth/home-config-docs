"""Every received recording lands on disk with its turn id, and the archive
can never break or slow a turn. No network: ASR and events are mocked."""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from . import app, audio_archive, config, test_turn_wiring

_Wiring = test_turn_wiring.TurnWiringTest
_WAV = test_turn_wiring._wav()


class AudioArchiveTest(unittest.IsolatedAsyncioTestCase):
    setUp = _Wiring.setUp
    tearDown = _Wiring.tearDown
    _verify = _Wiring._verify

    async def asyncSetUp(self) -> None:
        self._audio = tempfile.TemporaryDirectory()
        self.addCleanup(self._audio.cleanup)
        p = patch.object(config, "AUDIO_ARCHIVE_DIR", self._audio.name)
        p.start()
        self.addCleanup(p.stop)

    async def _settle(self) -> list[dict]:
        await asyncio.gather(*list(audio_archive._tasks))
        rows = []
        for index in Path(self._audio.name).glob("*/index.jsonl"):
            rows += [json.loads(line) for line in index.read_text().splitlines()]
        return rows

    async def test_verify_kept_with_its_turn_and_verdict(self):
        resp = await self._verify("okay computer", sat="claire")
        (row,) = await self._settle()
        self.assertEqual(row["kind"], "verify")
        self.assertEqual(row["sat"], "claire")
        self.assertEqual(row["turn_id"], resp["turn_id"])
        self.assertTrue(row["reply"]["verified"])
        wav = Path(self._audio.name, row["file"])
        self.assertEqual(wav.read_bytes(), _WAV)
        self.assertIn(resp["turn_id"], wav.name)
        self.assertEqual(wav.parent.name, "claire")

    async def test_rejects_are_kept_too(self):
        resp = await self._verify("they were talking")
        (row,) = await self._settle()
        self.assertFalse(row["reply"]["verified"])
        self.assertEqual(row["turn_id"], resp["turn_id"])

    async def test_off_writes_nothing(self):
        with patch.object(config, "AUDIO_ARCHIVE_DIR", ""):
            await self._verify("okay computer")
        self.assertEqual(await self._settle(), [])
        self.assertEqual(os.listdir(self._audio.name), [])

    async def test_broken_disk_never_reaches_the_turn(self):
        with patch.object(audio_archive, "_write", side_effect=OSError("full")):
            resp = await self._verify("okay computer")
            await asyncio.sleep(0.05)
        self.assertTrue(resp["verified"])

    async def test_failed_request_is_still_kept(self):
        async def boom(request, sat="x"):
            raise RuntimeError("handler bug")

        wrapped = audio_archive.archived("command")(boom)
        with self.assertRaises(RuntimeError):
            await wrapped(test_turn_wiring._Req(_WAV), sat="kitchen")
        (row,) = await self._settle()
        self.assertEqual(row["error"], "RuntimeError")

    async def test_same_millisecond_does_not_overwrite(self):
        root = Path(self._audio.name)
        fixed = audio_archive.datetime(2026, 12, 20, 1, 2, 3, 4000,
                                       tzinfo=audio_archive.timezone.utc)

        class Frozen(audio_archive.datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed

        with patch.object(audio_archive, "datetime", Frozen):
            a = audio_archive._write(root, b"a", "kitchen", "verify", None, {}, None, None)
            b = audio_archive._write(root, b"b", "kitchen", "verify", None, {}, None, None)
        self.assertNotEqual(a, b)
        self.assertEqual((a.read_bytes(), b.read_bytes()), (b"a", b"b"))


class EndpointSignatureTest(unittest.TestCase):
    """Through FastAPI itself: the decorator must keep each route's signature,
    or the query parameters stop arriving and the body is not a Request."""

    def setUp(self):
        _Wiring.setUp(self)
        self._audio = tempfile.TemporaryDirectory()
        self.addCleanup(self._audio.cleanup)
        for target, attr, new in (
                (config, "AUDIO_ARCHIVE_DIR", self._audio.name),
                (app.clients, "transcribe", AsyncMock(return_value="okay computer")),
                (app, "_turn_event", AsyncMock()),
                (app.policy_mod, "evaluate", AsyncMock(return_value={"allowed": True}))):
            p = patch.object(target, attr, new)
            p.start()
            self.addCleanup(p.stop)

    tearDown = _Wiring.tearDown

    def test_real_verify_route(self):
        client = TestClient(app.app)          # no lifespan: no startup jobs
        r = client.post("/verify?sat=claire&peak=0.9", content=_WAV,
                        headers={"Content-Type": "audio/wav"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["verified"])
        (index,) = Path(self._audio.name).glob("*/index.jsonl")
        row = json.loads(index.read_text())
        self.assertEqual((row["sat"], row["kind"], row["turn_id"]),
                         ("claire", "verify", r.json()["turn_id"]))
        self.assertEqual(row["params"]["peak"], 0.9)

    def test_every_archived_route_keeps_its_parameters(self):
        for path, want in (("/verify", {"request", "sat", "peak"}),
                           ("/command/audio", {"request", "followup", "stitched",
                                               "sat", "turn_id"})):
            with self.subTest(path=path):
                (route,) = [r for r in app.app.routes
                            if getattr(r, "path", "") == path]
                self.assertEqual(set(route.dependant.query_params and
                                     [q.name for q in route.dependant.query_params])
                                 | {"request"}, want)
