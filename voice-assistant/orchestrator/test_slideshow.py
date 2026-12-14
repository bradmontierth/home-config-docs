import unittest
from unittest.mock import AsyncMock, patch
from . import app, intent
from .test_clarify import _SlotTestBase


class SlideshowParseTest(unittest.TestCase):
    def test_play_phrases(self):
        for text in ["Play the video.", "play the picture", "can you play the video please",
                     "can we watch the video in the corner", "make the picture big",
                     "play that video", "show me the picture", "full screen the photo",
                     "let's watch the video", "start the video"]:
            got = intent.fast_parse(text)
            self.assertIsNotNone(got, text)
            self.assertEqual((got["intent"], got["query"]), ("slideshow_play", "play"), text)

    def test_small_phrases(self):
        for text in ["make the picture small", "shrink the video", "put the picture back"]:
            got = intent.fast_parse(text)
            self.assertEqual((got["intent"], got["query"]), ("slideshow_play", "small"), text)

    def test_does_not_steal_other_commands(self):
        for text in ["close the video", "stop the video", "play some music", "play the beatles",
                     "show me simon", "what sound does a lion make"]:
            got = intent.fast_parse(text)
            self.assertNotEqual((got or {}).get("intent"), "slideshow_play", text)


class SlideshowDispatchTest(_SlotTestBase):
    @patch.object(app.camera_mod, "is_open", AsyncMock(return_value=False))
    def test_kitchen_plays_silently(self):
        with patch.object(intent, "parse", AsyncMock(side_effect=AssertionError("classifier called"))), \
             patch.object(app, "_speak_reply", AsyncMock()) as tts:
            result = self._run("play the video")
        self.assertTrue(result["ok"])
        self.assertTrue(result["end_session"])
        tts.assert_not_called()
        app.events.emit.assert_any_await("slideshow_play", action="play")

    @patch.object(app.camera_mod, "is_open", AsyncMock(return_value=True))
    def test_open_camera_is_closed_first(self):
        with patch.object(app.camera_mod, "handle_close", AsyncMock(return_value={"ok": True})) as close:
            self._run("play the picture")
        close.assert_awaited_once()

    def test_other_rooms_refused(self):
        with patch.object(app.events, "on_dashboard", return_value=False):
            result = self._run("play the video")
        self.assertFalse(result["ok"])
        for call in app.events.emit.await_args_list:
            self.assertNotEqual(call.args[:1], ("slideshow_play",))
