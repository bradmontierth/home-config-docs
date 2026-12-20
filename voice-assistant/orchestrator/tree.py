"""Christmas tree + star colors — "set the star to red", "make the tree green".

The tree is one WLED controller ("Tree Audio Reactive", 409 LEDs) with the
body on LEDs 0-299 and the star on 300-408. Node-RED's Christmas Tree tab
loads random presets from Pico / TV events, and those presets do NOT keep a
stable segment id for the star (it is id 1 in most, id 2 in Meteor/Off/White,
id 19 in TV). So this module reads the live segment layout and classifies by
position: a segment starting at or past STAR_START is star, the rest is tree.
Only the asked-for part changes; the other keeps whatever it was doing.

Same shape as chaos.py: a closed grammar, colors from chaos_colors.json, one
direct call to the device (the orchestrator container reaches the IoT VLAN).
"""
from __future__ import annotations

import colorsys
import logging
import os
import re

import httpx

from . import color_sound
from .chaos import COLORS, _LOOKUP

log = logging.getLogger("orchestrator.tree")

WLED_URL = os.environ.get("TREE_WLED_URL", "http://192.168.30.11")
STAR_START = 300

_PARTS = r"(?:the\s+)?(?:christmas\s+)?(?:tree|star)"
_REQUEST = re.compile(
    r"^(?:(?:please|can you|could you|hey)\s+)?"
    r"(?:set|make|turn|change|switch|color|colour|paint)\s+"
    r"(?P<body>.*?)\s*(?:please)?[.!?]*$")
# One clause: "the star to red", "the tree green", "the color of the star to
# gold", "the star's color to blue", "the tree lights to white".
_CLAUSE = re.compile(
    r"^(?:the\s+)?(?:colou?r\s+of\s+(?:the\s+)?)?(?:christmas\s+)?"
    r"(?:tree\s+(?=star\b))?"                       # "christmas tree star"
    r"(?P<part>tree|star)(?:'s|s)?"
    r"(?:(?<=star)\s+(?:on|of)\s+(?:the\s+)?(?:christmas\s+)?tree)?"
    r"(?:\s+(?:lights?|colou?r))?"
    r"(?:\s+(?:to|into)(?:\s+be)?)?(?:\s+(?:the\s+)?colou?r)?"
    r"(?:\s+(?P<color>.+))?$")
_NOT_COLORS = {"on", "off", "up", "down", "brighter", "dimmer", "back"}
_SPLIT = re.compile(rf"\s+and\s+(?={_PARTS}\b)")


_EVERYDAY = set(color_sound.EVERYDAY)
_CORRECTION = re.compile(r"\b(?:no|i mean|actually|wait|sorry|make (?:it|that))\b")


def _color(phrase: str) -> tuple[str | None, bool]:
    """(color, sure) for the words after "to".

    A known color said first wins and trailing talk is ignored ("red link
    second", "pink uh pink is not my favorite color"), unless another color
    follows: "red no blue" takes the correction, "red and green" is unclear.
    A color said later ("and set the free to red") is only a guess, and so is
    one that merely sounds close, unless it is very close.
    """
    words = re.sub(r"[^a-z' ]", " ", phrase.replace("-", " ")).split()
    if words[:1] == ["the"]:
        words = words[1:]
    if not words:
        return None, False
    for n in range(min(4, len(words)), 0, -1):
        name = _LOOKUP.get("".join(words[:n]))
        if name is None:
            continue
        rest = words[n:]
        others = [w for w in rest if w in _EVERYDAY and w != name]
        if not others:
            return name, True
        if _CORRECTION.search(" ".join(rest[:rest.index(others[0]) + 1])):
            return others[-1], True
        return None, False
    named = {w for w in words if w in _EVERYDAY}
    if named:
        return (named.pop(), False) if len(named) == 1 else (None, False)
    return color_sound.match(words[0])


def parse(command: str) -> dict[str, str | None] | None:
    """{"tree": color, "star": color} for the parts named, or None if unrelated.

    A named part with an unknown color maps to None: suggest() may have a
    guess worth asking about, otherwise the caller asks again.
    "the tree and star to red" — a clause with no color takes the next one's.
    """
    heard = _hear(command)
    if heard is None:
        return None
    return {part: name if sure else None for part, (name, sure) in heard.items()}


def suggest(command: str) -> dict[str, str] | None:
    """The full request with its guesses filled in, when parse() left a part
    unsure and every part has at least a guess. For "Did you mean red?"."""
    heard = _hear(command) or {}
    if all(sure for _, sure in heard.values()) or not all(
            name for name, _ in heard.values()):
        return None
    return {part: name for part, (name, _) in heard.items()}


def _hear(command: str) -> dict[str, tuple[str | None, bool]] | None:
    """{part: (color, sure)}, or None if the command is unrelated."""
    text = " ".join((command or "").lower().replace(",", " ").split())
    m = _REQUEST.fullmatch(text)
    if not m:
        return None
    clauses = _SPLIT.split(m["body"])
    parsed = []
    for clause in clauses:
        c = _CLAUSE.fullmatch(clause.strip())
        if not c:
            return None
        parsed.append([c["part"], c["color"]])
    if parsed[-1][1] is None:
        return None  # "turn the tree" / "set the star" — no color at all
    if any(c and c.split()[0] in _NOT_COLORS for _, c in parsed):
        return None  # "turn the tree off" is power, not a color
    for i in range(len(parsed) - 2, -1, -1):
        if parsed[i][1] is None:
            parsed[i][1] = parsed[i + 1][1]
    return {part: _color(color) for part, color in parsed}


def reply_color(reply: str) -> str | None:
    """A color given in answer to "Did you mean red?" ("no, blue", "blue")."""
    text = " ".join(re.sub(r"[^a-z' ]", " ", (reply or "").lower()).split())
    text = re.sub(r"^(?:(?:no|nope|nah|yes|yeah|yep|i (?:said|meant))\s+)+", "", text)
    return _LOOKUP.get(re.sub(r"^the |\s", "", text))


def ask(guess: dict[str, str]) -> dict:
    """Read the guess back; app.py holds it until a yes, a no or a color."""
    names = " and ".join(dict.fromkeys(guess.values()))
    return {"ok": True, "response": f"Did you mean {names}?",
            "awaiting_slot": True, "_tree_guess": guess}


def rgbw(name: str) -> list[int]:
    hue, sat, val = COLORS[name]
    if sat == 0:  # white: use the strip's real white emitter
        return [0, 0, 0, round(255 * val / 100)]
    r, g, b = colorsys.hsv_to_rgb(hue / 360, sat / 100, val / 100)
    return [round(r * 255), round(g * 255), round(b * 255), 0]


def payload(state: dict, colors: dict[str, str]) -> dict:
    """The /json/state body for the asked-for parts, given the live state."""
    master_on = bool(state.get("on")) and state.get("bri", 0) > 0
    segs = []
    for seg in state.get("seg") or []:
        part = "star" if seg.get("start", 0) >= STAR_START else "tree"
        if part in colors:
            segs.append({"id": seg["id"], "on": True, "fx": 0,
                         "col": [rgbw(colors[part])]})
        elif not master_on:
            # The tree was off: light only what was asked for.
            segs.append({"id": seg["id"], "on": False})
    body: dict = {"seg": segs}
    if not master_on:
        body.update({"on": True, "bri": max(int(state.get("bri") or 0), 128)})
    return body


def _spoken(colors: dict[str, str]) -> str:
    if len(colors) == 2 and colors["tree"] == colors["star"]:
        return f"Setting the tree and star to {colors['tree']}."
    bits = [f"the {p} to {colors[p]}" for p in ("tree", "star") if p in colors]
    return "Setting " + " and ".join(bits) + "."


async def handle(colors: dict[str, str | None]) -> dict:
    if not colors or None in colors.values():
        return {"ok": False,
                "response": "I didn't catch the color. Try set the star to red."}
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(f"{WLED_URL}/json/state")
            r.raise_for_status()
            body = payload(r.json(), colors)
            r = await client.post(f"{WLED_URL}/json/state", json=body)
            r.raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("tree color failed: %s", exc)
        return {"ok": False,
                "response": "The tree isn't answering. Is it plugged in?"}
    log.info("tree color %s -> %s", colors, body)
    return {"ok": True, "response": _spoken(colors)}
