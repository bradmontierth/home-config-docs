"""Intent-prompt preload: fires only on a won, verified wake, and no failure
of it can touch the turn. Nothing here reaches a network."""

import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from . import app, clients, config, intent, test_turn_wiring

# Via the module: importing the class itself would run its tests here too.
_Wiring = test_turn_wiring.TurnWiringTest


class PrewarmTest(unittest.IsolatedAsyncioTestCase):
    setUp = _Wiring.setUp
    tearDown = _Wiring.tearDown
    _verify = _Wiring._verify

    async def asyncSetUp(self) -> None:
        intent._prewarm_task = None
        on = patch.object(config, "INTENT_PREWARM", True)
        on.start()
        self.addCleanup(on.stop)

    async def _wake(self, warm, transcript="okay computer", sat="kitchen"):
        with patch.object(clients, "prewarm_prompt", new=warm):
            resp = await asyncio.wait_for(self._verify(transcript, sat), 2)
            await asyncio.sleep(0)
        return resp

    async def test_verified_wake_loads_that_rooms_prompt(self):
        warm = AsyncMock()
        self.assertTrue((await self._wake(warm))["verified"])
        warm.assert_awaited_once_with(intent._system("kitchen"))

    async def test_rejected_wake_does_not_load(self):
        warm = AsyncMock()
        self.assertFalse((await self._wake(warm, "they were talking"))["verified"])
        warm.assert_not_called()

    async def test_suppressed_mic_does_not_load_again(self):
        warm = AsyncMock()
        await self._wake(warm)
        self.assertTrue((await self._wake(warm, sat="familyroom"))["suppressed"])
        warm.assert_awaited_once()

    async def test_switch_off(self):
        warm = AsyncMock()
        with patch.object(config, "INTENT_PREWARM", False):
            await self._wake(warm)
        warm.assert_not_called()

    async def test_failure_leaves_wake_and_command_alone(self):
        for exc in (httpx.ConnectError("down"), httpx.ReadTimeout("slow"),
                    RuntimeError("bug")):
            with self.subTest(exc=exc):
                app._ARB["sat"], app._ARB["until"] = None, 0.0
                resp = await self._wake(AsyncMock(side_effect=exc))
                self.assertTrue(resp["verified"])
                await intent._prewarm_task  # must not raise
                with patch.object(clients, "parse_intent_raw", AsyncMock(
                        return_value='{"intent":"ask"}')):
                    self.assertEqual(
                        (await intent.parse("why is the sky blue"))["intent"], "ask")

    async def test_hung_load_blocks_nothing_and_is_not_stacked(self):
        gate = asyncio.Event()

        async def hang(_system):
            await gate.wait()

        warm = AsyncMock(side_effect=hang)
        self.assertTrue((await self._wake(warm))["verified"])
        app._ARB["sat"], app._ARB["until"] = None, 0.0
        self.assertTrue((await self._wake(warm))["verified"])
        self.assertEqual(warm.call_count, 1)
        gate.set()
        await intent._prewarm_task

    async def test_request_shares_the_classifier_prompt(self):
        sent = []

        def respond(req):
            sent.append(json.loads(req.content))
            return httpx.Response(200, json={"choices": [
                {"message": {"content": '{"intent":"ask"}'}}]})

        real = httpx.AsyncClient
        with patch.object(clients.httpx, "AsyncClient", side_effect=lambda **kw:
                          real(transport=httpx.MockTransport(respond), **kw)):
            await intent._prewarm("claire")
            await intent.parse("why is the sky blue", sat="claire")
        warm, live = sent
        self.assertEqual(warm["messages"][0], live["messages"][0])
        self.assertEqual(warm["chat_template_kwargs"], live["chat_template_kwargs"])
        self.assertEqual(warm["model"], live["model"])
        self.assertEqual(warm["max_tokens"], 1)
