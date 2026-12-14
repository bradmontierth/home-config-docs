"""Voice control of the kitchen display's family slideshow (2026-12-14).

The kids see a video or photo in the slideshow corner and want it played
without anyone walking over to tap it. "Play the video" / "play the picture"
expands whatever is showing to full screen (a video also starts playing, with
its audio on the kitchen speaker like a tapped clip); "make it small" puts it
back in the corner.

The orchestrator never knows what the slideshow is showing — the viewer
decides (video = play, photo = expand). We just emit one dashboard event;
the picture is the reply, so the turn is silent.
"""
import re

from . import events

_THING = r"(?:picture|photo|pic|video|movie|slideshow|slide show|clip)"
_WHICH = r"(?:the |that |this |the family )?"
_WHERE = r"(?: in the corner| on the screen| on the display)?"

_PLAY = re.compile(
    rf"(?:play|start|show me|open|watch|let's watch|lets watch|can we watch|"
    rf"can we see|let me see) {_WHICH}{_THING}{_WHERE}"
    rf"|(?:make|put) {_WHICH}{_THING}{_WHERE} (?:big|bigger|full screen|fullscreen)"
    rf"|(?:make|put) {_WHICH}{_THING} on (?:the )?big screen"
    rf"|full screen {_WHICH}{_THING}"
)
_SMALL = re.compile(
    rf"(?:make|put) {_WHICH}{_THING} (?:small|smaller|little|back)"
    rf"|(?:shrink|minimize) {_WHICH}{_THING}"
)


def parse(text: str) -> dict | None:
    """Raw-intent dict for a cleaned utterance, or None. `query` carries the
    action ("play" or "small")."""
    if _PLAY.fullmatch(text):
        return {"intent": "slideshow_play", "query": "play"}
    if _SMALL.fullmatch(text):
        return {"intent": "slideshow_play", "query": "small"}
    return None


async def handle(action: str | None) -> dict:
    action = "small" if action == "small" else "play"
    await events.emit("slideshow_play", action=action)
    return {"ok": True, "response": "", "skip_tts": True,
            "end_session": True, "slideshow_action": action}
