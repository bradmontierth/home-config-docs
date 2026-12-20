"""Closest everyday color by SOUND, for a color word the ASR misheard.

Live misses on the tree grammar: "bloom" (blue), "siam" (cyan), "redeem" and
"lag" (red). Spelling distance is useless on these, so both sides become
ARPAbet phonemes (CMU Pronouncing Dictionary) and an edit distance charges less
for sounds made alike (M/N, K/G) than for unrelated ones.

Only everyday colors are candidates. The full chaos list has 141 names, and
"bisque" or "puce" would sit close to a lot of ordinary speech.
"""
from __future__ import annotations

import functools
import re

import cmudict

EVERYDAY = ("red", "orange", "yellow", "green", "blue", "purple", "pink",
            "white", "gold", "teal", "cyan", "lime", "magenta", "violet",
            "turquoise")

# Act alone at ACT with MARGIN over the runner-up; ask "did you mean" from ASK.
# Set from a handful of live misses plus a sweep of words said in this house;
# revisit when there are more.
ACT, MARGIN, ASK = 0.75, 0.15, 0.60
_INDEL = 0.7

# (openness, backness) and (place, manner, voiced): enough to rank neighbours.
_VOWELS = {"IY": (0, 0), "IH": (1, 0), "EY": (1.5, 0), "EH": (2, 0),
           "AE": (3, 0), "AA": (3, 1.5), "AY": (3, .5), "AW": (3, 1),
           "AH": (2, 1), "ER": (1.5, 1), "AO": (2.5, 2), "OY": (2, 1.5),
           "OW": (1.5, 2), "UH": (1, 2), "UW": (0, 2)}
_STOP, _FRIC, _AFFR, _NASAL, _GLIDE = range(5)
_CONS = {"P": (0, _STOP, 0), "B": (0, _STOP, 1), "M": (0, _NASAL, 1),
         "W": (0, _GLIDE, 1), "F": (.5, _FRIC, 0), "V": (.5, _FRIC, 1),
         "TH": (1, _FRIC, 0), "DH": (1, _FRIC, 1), "T": (2, _STOP, 0),
         "D": (2, _STOP, 1), "S": (2, _FRIC, 0), "Z": (2, _FRIC, 1),
         "N": (2, _NASAL, 1), "L": (2, _GLIDE, 1), "R": (2.5, _GLIDE, 1),
         "SH": (3, _FRIC, 0), "ZH": (3, _FRIC, 1), "CH": (3, _AFFR, 0),
         "JH": (3, _AFFR, 1), "Y": (4, _GLIDE, 1), "K": (5, _STOP, 0),
         "G": (5, _STOP, 1), "NG": (5, _NASAL, 1), "HH": (6, _FRIC, 0)}


def _sub(a: str, b: str) -> float:
    if a == b:
        return 0.0
    if a in _VOWELS and b in _VOWELS:
        gap = sum(abs(x - y) for x, y in zip(_VOWELS[a], _VOWELS[b]))
        return min(1.0, 0.2 + gap / 5)
    if a in _CONS and b in _CONS:
        p, q = _CONS[a], _CONS[b]
        return min(1.0, 0.15 + abs(p[0] - q[0]) / 8
                   + (0.35 if p[1] != q[1] else 0)
                   + (0.15 if p[2] != q[2] else 0))
    return 1.2


def _similarity(a: tuple[str, ...], b: tuple[str, ...]) -> float:
    row = [_INDEL * j for j in range(len(b) + 1)]
    for i, x in enumerate(a, 1):
        prev, row = row, [_INDEL * i]
        for j, y in enumerate(b, 1):
            row.append(min(prev[j] + _INDEL, row[j - 1] + _INDEL,
                           prev[j - 1] + _sub(x, y)))
    return 1 - row[-1] / max(len(a), len(b))


@functools.lru_cache(maxsize=256)
def _phones(word: str) -> tuple[tuple[str, ...], ...]:
    """Every listed pronunciation, stress dropped; () if the word is unknown.
    Scans the file rather than holding 126k parsed entries for a rare miss."""
    if not re.fullmatch(r"[a-z']+", word):
        return ()
    found = re.findall(rb"^" + re.escape(word).encode() + rb"(?:\(\d+\))? (.+)$",
                       _dictionary(), re.M)
    return tuple(tuple(re.sub(r"\d", "", p) for p in
                       line.decode().split("#")[0].split()) for line in found)


@functools.lru_cache(maxsize=1)
def _dictionary() -> bytes:
    with cmudict.dict_stream() as stream:
        return stream.read()


# Read at import: fifteen scans (~0.4 s) must not land on somebody's command.
_COLOR_PHONES = {name: _phones(name) for name in EVERYDAY}


def rank(word: str) -> list[tuple[float, str]]:
    """Everyday colors by how close they sound to `word`, best first."""
    heard = _phones(word.lower())
    if not heard:
        return []
    return sorted(((max(_similarity(h, c) for h in heard for c in phones),
                    name) for name, phones in _COLOR_PHONES.items()), reverse=True)


def match(word: str) -> tuple[str | None, bool]:
    """(color, sure). sure=False means ask first; (None, False) is no idea."""
    ranked = rank(word)
    if not ranked or ranked[0][0] < ASK:
        return None, False
    best, name = ranked[0]
    return name, best >= ACT and best - ranked[1][0] >= MARGIN
