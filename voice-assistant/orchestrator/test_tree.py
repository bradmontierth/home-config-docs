import json
from unittest.mock import AsyncMock, patch

import httpx

from . import app, tree
from .test_clarify import _SlotTestBase

# Live layout 2026-11-03 (Pride 2015): tree id 0, star id 1.
_STATE = {"on": True, "bri": 255, "seg": [
    {"id": 0, "start": 0, "stop": 300, "fx": 63},
    {"id": 1, "start": 300, "stop": 409, "fx": 0}]}
# Meteor / Off / White presets: the tree is two segments and the star is id 2.
_METEOR = {"on": True, "bri": 200, "seg": [
    {"id": 0, "start": 0, "stop": 225, "fx": 77},
    {"id": 1, "start": 225, "stop": 300, "fx": 77},
    {"id": 2, "start": 300, "stop": 409, "fx": 0}]}


class TreeParseTest(_SlotTestBase):
    def test_phrases(self):
        for phrase, want in [
            ("set the star to red", {"star": "red"}),
            ("Set the star to red.", {"star": "red"}),
            ("make the star gold", {"star": "gold"}),
            ("turn the tree green please", {"tree": "green"}),
            ("change the christmas tree to blue", {"tree": "blue"}),
            ("set the color of the star to hot pink", {"star": "hot pink"}),
            ("set the star's color to white", {"star": "white"}),
            ("set the tree lights to the color purple", {"tree": "purple"}),
            ("can you make the tree red and the star gold",
             {"tree": "red", "star": "gold"}),
            ("set the tree and the star to blue", {"tree": "blue", "star": "blue"}),
            ("set the tree and star to blue", {"tree": "blue", "star": "blue"}),
            ("set the star to plaid", {"star": None}),
        ]:
            with self.subTest(phrase=phrase):
                self.assertEqual(tree.parse(phrase), want)

    def test_unrelated(self):
        for phrase in ["play twinkle twinkle little star", "set the star",
                       "turn on the tree", "give me chaos in red",
                       "set the lights to blue", "what color is the star",
                       "set a timer for the tree", "turn the tree off"]:
            with self.subTest(phrase=phrase):
                self.assertIsNone(tree.parse(phrase))


class TreePayloadTest(_SlotTestBase):
    def test_star_only_touches_star_segment(self):
        body = tree.payload(_STATE, {"star": "red"})
        self.assertEqual(body, {"seg": [
            {"id": 1, "on": True, "fx": 0, "col": [[255, 0, 0, 0]]}]})

    def test_star_found_by_position_not_id(self):
        body = tree.payload(_METEOR, {"star": "red"})
        self.assertEqual([s["id"] for s in body["seg"]], [2])
        body = tree.payload(_METEOR, {"tree": "green"})
        self.assertEqual([s["id"] for s in body["seg"]], [0, 1])

    def test_white_uses_white_channel(self):
        self.assertEqual(tree.rgbw("white"), [0, 0, 0, 255])

    def test_tree_off_lights_only_the_asked_part(self):
        off = dict(_STATE, on=False)
        body = tree.payload(off, {"star": "red"})
        self.assertTrue(body["on"])
        self.assertEqual(body["seg"][0], {"id": 0, "on": False})
        self.assertEqual(body["seg"][1]["id"], 1)


class TreeDispatchTest(_SlotTestBase):
    def _client(self, respond):
        original = httpx.AsyncClient
        return patch.object(tree.httpx, "AsyncClient", side_effect=lambda **kw:
                            original(transport=httpx.MockTransport(respond), **kw))

    def test_voice_turn_bypasses_classifier_and_posts(self):
        posts = []

        def respond(request):
            if request.method == "GET":
                return httpx.Response(200, json=_STATE)
            posts.append(json.loads(request.content))
            return httpx.Response(200, json={"success": True})

        with self._client(respond), \
                patch.object(app.broadcast_mod, "send", AsyncMock()), \
                patch.object(app.intent_mod, "parse", AsyncMock()) as parse:
            result = self._run("set the star to red")
        parse.assert_not_awaited()
        self.assertTrue(result["ok"])
        self.assertEqual(result["intent"], "home_control")
        self.assertEqual(result["response"], "Setting the star to red.")
        self.assertEqual(posts, [{"seg": [
            {"id": 1, "on": True, "fx": 0, "col": [[255, 0, 0, 0]]}]}])

    def test_unreachable_tree_refuses(self):
        def respond(request):
            raise httpx.ConnectError("no route")

        with self._client(respond), \
                patch.object(app.broadcast_mod, "send", AsyncMock()), \
                patch.object(app.intent_mod, "parse", AsyncMock()):
            result = self._run("make the tree green")
        self.assertFalse(result["ok"])
        self.assertIn("isn't answering", result["response"])

    def test_unknown_color_asks_without_actuation(self):
        with patch.object(tree.httpx, "AsyncClient") as client, \
                patch.object(app.broadcast_mod, "send", AsyncMock()), \
                patch.object(app.intent_mod, "parse", AsyncMock()):
            result = self._run("set the star to tuesday")
            # Something that resembles a color may be asked about, never set.
            asked = self._run("set the star to plaid")
        client.assert_not_called()
        self.assertTrue(asked["response"].startswith("Did you mean "))
        self.assertFalse(result["ok"])


class TreeMisheardTest(_SlotTestBase):
    _client = TreeDispatchTest._client

    def test_color_in_the_words(self):
        for phrase, want in [
            ("set the christmas tree star to red", {"star": "red"}),
            ("make the star on the christmas tree red", {"star": "red"}),
            ("set the star to red link second", {"star": "red"}),
            ("set the tree to pink uh pink is not my favorite color",
             {"tree": "pink"}),
            ("set the tree to red no blue", {"tree": "blue"}),
            ("set the tree to hot pink", {"tree": "hot pink"}),
            ("set the tree to dark red please", {"tree": "dark red"}),
            # Two colors for one part: do not silently drop one.
            ("set the tree to red and green", {"tree": None}),
        ]:
            with self.subTest(phrase=phrase):
                self.assertEqual(tree.parse(phrase), want)

    def test_color_by_sound(self):
        for phrase, want in [("set the tree to siam", {"tree": "cyan"}),
                             ("set the tree to bloom", {"tree": "blue"})]:
            with self.subTest(phrase=phrase):
                self.assertEqual(tree.parse(phrase), want)

    def test_unsure_is_a_question(self):
        for phrase, want in [
            ("set the star to redeem", {"star": "red"}),
            ("set the star to lag", {"star": "red"}),
            ("set the star and set the free to red", {"star": "red"}),
        ]:
            with self.subTest(phrase=phrase):
                self.assertIn(None, tree.parse(phrase).values())
                self.assertEqual(tree.suggest(phrase), want)

    def test_no_guess(self):
        for phrase in ["set the star to zzyzx",
                       "set the star to tuesday", "set the tree to red and green",
                       "set the star to red", "play some jazz", ""]:
            with self.subTest(phrase=phrase):
                self.assertIsNone(tree.suggest(phrase))

    def _ask_then(self, reply, followup=True, parsed="none"):
        posts = []

        def respond(request):
            if request.method == "GET":
                return httpx.Response(200, json=_STATE)
            posts.append(json.loads(request.content))
            return httpx.Response(200, json={"success": True})

        with self._client(respond), \
                patch.object(app.broadcast_mod, "send", AsyncMock()), \
                patch.object(app.intent_mod, "parse", AsyncMock(
                    return_value=app.intent_mod.validate({"intent": parsed}))):
            asked = self._run("set the star to lag")
            self.assertEqual(asked["response"], "Did you mean red?")
            self.assertTrue(asked["awaiting_slot"])
            self.assertNotIn("_tree_guess", asked)
            self.assertEqual(posts, [])
            answer = self._run(reply, followup=followup)
        self.assertIsNone(app.session_pending())
        return answer, posts

    def test_yes_sets_the_guess(self):
        answer, posts = self._ask_then("Yes.")
        self.assertEqual(answer["response"], "Setting the star to red.")
        self.assertEqual(len(posts), 1)

    def test_another_color_replaces_the_guess(self):
        for reply in ("No, blue.", "blue"):
            with self.subTest(reply=reply):
                answer, posts = self._ask_then(reply)
                self.assertEqual(answer["response"], "Setting the star to blue.")
                self.assertEqual(posts[0]["seg"][0]["col"], [[0, 0, 255, 0]])

    def test_no_and_chatter_change_nothing(self):
        for reply in ("no", "they went outside"):
            with self.subTest(reply=reply):
                self.assertEqual(self._ask_then(reply)[1], [])

    def test_yes_after_a_fresh_wake_is_not_an_answer(self):
        self.assertEqual(self._ask_then("yes", followup=False)[1], [])
