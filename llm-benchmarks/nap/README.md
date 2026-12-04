# Crib / nap vision benchmark (`nap_crib`)

Replays the exact inputs Lookout's nap detector (`lookout` repo, `app/naps.py`) sent the GX10
vision model: the same crops, prompt (`prompt_template.txt`, `{what}` = the spot's description),
JSON schema, temperature 0 and 160-token limit (`request.json`). A case is scored the way
production reads it: **child = `child_present` and not `adult_present`**.

Both production input paths are covered:

- `thumb`: the 640-px Lookout thumbnail cropped to the spot plus a 30-px margin. These answers,
  taken every 2 minutes, seed nap candidates.
- `full`: the full-resolution frame from the recording, cropped to the spot and capped at 1024 px.
  These answers confirm a nap and set its edges.

## Fixture v1 (frozen 2026-12-03, 126 cases, every frame visually reviewed)

| Group | Camera | Window | Truth | thumb | full |
|---|---|---|---|---|---|
| `empty_crib_1203` | claire (upstairs crib) | 2026-12-03 16:00–18:10 | empty: crumpled blanket only | 32 | 41 |
| `crib_nap_1202` | claire | 2026-12-02 10:45–12:20 | Claire in crib | 24 | 29 |

Truth is per frame, not per nap: each case asks only "is a child in the crib in this image?",
so nap start/end times do not enter the score. Every one of the 126 frames was reviewed visually by
Claude on 2026-12-03 (`truth_status: reviewed`). The empty crib holds only a crumpled muslin
blanket that keeps the same shape for over two hours. In the Dec 2 frames Claire's head is visible
at the bottom rail, and from 12:02 she is sitting up. Brad called the 17:35 "nap" fake and said the
Dec 2 time "sounds right", but he has not reviewed these frames. A human pass would upgrade the
status to `approved`.

Sampling: every other production thumbnail answer, plus every other full-res answer in the nap
window. The empty full-res set is **enriched**: it holds all 14 frames where production wrongly
said "child", plus every third of the rest. Its false-child rate therefore overstates the live rate
(about 15% that afternoon). Use it to compare models, not as a live estimate. These cases carry the
tag `production_false_positive`.

Images are kids' camera frames, so they are **not in git**: `/home/pi/llm-benchmarks-fixtures/nap-crib-v1/`
on the beelink (mode 700), checked by SHA-256 on every run. The extraction script is
`extract.py` (run inside the `lookout-naps` image on the Optiplex against a copy of naps.db).
Recordings age out after about 2 weeks, so new cases must be cut while their footage still exists.

## Run

```bash
python3 nap/run.py --validate-only
python3 nap/run.py --run-label "Qwen 3.8 candidate" --endpoint http://192.168.10.187:PORT/v1
```

`--pause` (default 1 s) leaves gaps between calls so live voice and nap requests on a shared
server can interleave.

## Qwen 3.6 baseline (2026-12-03, `results/nap-20261204T020945Z.json`)

Live `local-llm` (AEON Qwen3.6-27B uncensored NVFP4-MTP-XS + DFlash, alias `qwen3-next`):

- Thumbnail, empty crib: **31/32 wrongly "child"** (97%). This is why fake naps get seeded.
- Full-res, empty crib (enriched): 14/41 wrongly "child". All 14 are the production false positives.
- Missed Claire: thumb 1/24, full 2/29 (the 12:02 head-at-rail frame among them).
- 0 invalid. Latency p50 2.21 s, p95 2.82 s.
- The replay matched production on every recorded wrong answer (45/45), as expected at temperature 0.

## Acceptance gate for a replacement model

No increase in `present_missed` (thumb or full), fewer `empty_false_child` cases, no invalid
output, and no material latency regression. Basement pack-and-play and Simon's bed are not yet
covered; add them only with human-confirmed windows.
