"""Environment-driven configuration for the voice orchestrator.

All service URLs default to the live homelab endpoints (see
voice-assistant-plan.md "Existing Components"). Override via env for testing.
"""

from __future__ import annotations

import os


# --- downstream services ---------------------------------------------------
# Parakeet ASR (GX10): batch transcribe, raw WAV body, ?chunk/context params.
ASR_URL = os.getenv("ASR_URL", "http://192.168.10.187:8090/parakeet/transcribe")
# Named bias profile on the GX10 (per-client phrase biasing); the server falls
# back to its "default" profile if the name doesn't exist.
ASR_CLIENT = os.getenv("ASR_CLIENT", "kitchen")
# Final-pass ASR for the /command/audio decode (2026-09-04): Cohere Transcribe
# on the GX10, same request/response contract as ASR_URL. When set, the final
# decode is HEDGED -- the clip goes to this URL and to Parakeet at the same
# time, and Parakeet's answer is used whenever this one misses the deadline,
# errors, or fails the sanity checks (clients.transcribe_final). Unset =
# Parakeet only, exactly as before. Partials and wake verify never use it.
FINAL_ASR_URL = os.getenv("FINAL_ASR_URL", "")
# The primary is accepted if it returns within this OR before Parakeet's
# result, whichever is later (the GX10 slows ~3x for both while the local LLM
# is generating, so a fixed deadline alone would fall back on every busy
# turn). Cohere p90 89 ms against Parakeet's 177, GPU idle.
FINAL_ASR_DEADLINE_MS = int(os.getenv("FINAL_ASR_DEADLINE_MS", "250"))
# Past this the primary is treated as wedged even if Parakeet is also late:
# fall back and trip the breaker.
FINAL_ASR_HARD_CAP_MS = int(os.getenv("FINAL_ASR_HARD_CAP_MS", "1500"))
# A word repeated more than this many times in a row marks a decoder loop
# (the "ding loop": an in-time result that is garbage) -> use Parakeet.
FINAL_ASR_MAX_REPEAT = int(os.getenv("FINAL_ASR_MAX_REPEAT", "4"))
# Length sanity: primary is rejected when it has more than 3x Parakeet's word
# count AND at least this many words. The floor keeps a legitimately fuller
# decode ("set a timer for five minutes" against a Parakeet "timer" whose head
# was clipped by the chime) from being thrown away as a loop.
FINAL_ASR_LENGTH_MIN_WORDS = int(os.getenv("FINAL_ASR_LENGTH_MIN_WORDS", "8"))
# The Parakeet leg retries once after this pause on a 429 (its API rejects,
# not queues, past two in-flight interactive decodes; a partial can still be
# decoding when the final clip arrives).
FINAL_ASR_RETRY_429_S = float(os.getenv("FINAL_ASR_RETRY_429_S", "0.15"))
# After a primary timeout/error, go Parakeet-only for this long, then retry.
FINAL_ASR_BREAKER_S = float(os.getenv("FINAL_ASR_BREAKER_S", "30"))
# Label recorded as asr_model for a Parakeet result (its API has no model
# field). The primary's own `model` field is recorded verbatim.
ASR_FALLBACK_LABEL = os.getenv("ASR_FALLBACK_LABEL", "parakeet")
# qwen3-next LLM (GX10), OpenAI-compatible; respects enable_thinking=false.
LLM_URL = os.getenv("LLM_URL", "http://192.168.10.187:8095/v1/chat/completions")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3-next")
# Ceiling on the intent parse. The pretty-printed field skeleton alone costs
# ~160 tokens on a six-word command, so the old 200 left only ~40 for the
# "query" echo — a 59-word ozone question needed 214 and truncated mid-JSON,
# 500ing the turn (2026-08-06). Local model, so headroom is free; the parse
# stops at the closing brace long before this bites.
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "600"))
# Reload the ~6.7k-token intent prompt into the GX10's prefix cache the moment
# a wake is verified, while the user is still talking (intent.prewarm). Any
# three other requests to that server evict it, and a cold prompt costs ~2.9 s.
# Off by default so tests never reach the live model; compose turns it on.
# Every recording the orchestrator receives, kept forever (audio_archive.py).
# Empty = off, which is the default so tests never write outside a temp dir.
AUDIO_ARCHIVE_DIR = os.getenv("AUDIO_ARCHIVE_DIR", "")
INTENT_PREWARM = os.getenv("INTENT_PREWARM", "0") == "1"
INTENT_PREWARM_TIMEOUT_S = float(os.getenv("INTENT_PREWARM_TIMEOUT_S", "10"))
# TTS router (Beelink) → Kokoro fast path. OpenAI /audio/speech shape.
TTS_URL = os.getenv("TTS_URL", "http://192.168.10.217:8891/v1/audio/speech")
TTS_VOICE = os.getenv("TTS_VOICE", "fast:doorbell")

# Dashboard fan-out: the kiosk connects to dashboard_webapp's /api/live; we POST
# assistant events to this endpoint which re-broadcasts them (jukebox pattern).
DASHBOARD_EVENT_URL = os.getenv(
    "DASHBOARD_EVENT_URL", "http://192.168.10.217:8777/api/assistant/event"
)
DASHBOARD_EVENT_TOKEN = os.getenv("DASHBOARD_EVENT_TOKEN", "")

# The kitchen display's VLC helper (display-pi), which owns the camera views.
# This is the one place the orchestrator talks to the display Pi directly:
# camera video is a fullscreen VLC window over the kiosk, not a dashboard card,
# so it cannot ride the /api/assistant/event fan-out like every other view.
CAMERA_HELPER_URL = os.getenv("CAMERA_HELPER_URL", "http://192.168.10.92:8778")
# Lookout (Optiplex): today's naps for the nap_status intent. Bearer token from a file
# holding only Lookout's automation token (cecret_lake/lookout/voice_token).
LOOKOUT_URL = os.getenv("LOOKOUT_URL", "http://192.168.10.49:8805")
LOOKOUT_TOKEN_FILE = os.getenv("LOOKOUT_TOKEN_FILE", "/secrets/lookout_token")
CAMERA_HTTP_TIMEOUT = float(os.getenv("CAMERA_HTTP_TIMEOUT", "6"))
# Camera audio and our spoken confirmation share the kitchen big speakers, so
# the audio start is held back until the reply has been said. Tuned to the
# reply, not the stream: "Showing Simon" is about a second.
CAMERA_AUDIO_DELAY_S = float(os.getenv("CAMERA_AUDIO_DELAY_S", "2.5"))

# Satellite alarm playback (kitchen-speaker). Not built yet in this slice; the
# orchestrator POSTs best-effort and logs on failure. Contract documented in
# README. Empty string disables the call.
# Legacy single-satellite alarm target. Per-satellite hosts now come from the
# zones table (zones.host_for); this remains the fallback for a satellite the
# table has never heard of, so an unlisted box still rings.
SATELLITE_ALARM_URL = os.getenv(
    "SATELLITE_ALARM_URL", "http://192.168.10.251:8781/alarm"
)
# Which room an un-attributed request belongs to — the kitchen touchscreen's
# stop button, and timers created before the sat column existed.
DEFAULT_SAT = os.getenv("DEFAULT_SAT", "kitchen")
# Which room the kitchen touchscreen is standing in, and therefore whose
# timers it shows. Not the same question as DEFAULT_SAT even though they
# answer the same today: move the display and only this one changes.
DASHBOARD_SAT = os.getenv("DASHBOARD_SAT", DEFAULT_SAT)

# Music Assistant's JSON API, used to ring a timer through a whole-home audio
# zone (see zone_alarm.py). Same endpoint the Node-RED amp pre-wake uses.
MA_API_URL = os.getenv("MA_API_URL", "http://192.168.10.217:8095/api")
# How MA reaches back to us for the ring audio: it fetches the URL itself, so
# this must be an address valid from the MA container, not localhost.
PUBLIC_BASE = os.getenv("PUBLIC_BASE", "http://192.168.10.217:8785")
# The whole-home snapserver MA drives (its provider is configured with
# snapcast_use_external_server). Source of truth for zone volumes: MA's own
# cached volume_level for these players goes stale (see zone_alarm._snap_volume).
SNAPSERVER_HOST = os.getenv("SNAPSERVER_HOST", "192.168.10.140")
SNAPSERVER_PORT = int(os.getenv("SNAPSERVER_PORT", "1705"))
# Silence a ringing satellite alarm. Derived from the alarm URL so a single
# env var moves both when the satellite box changes address.
SATELLITE_ALARM_DISMISS_URL = os.getenv(
    "SATELLITE_ALARM_DISMISS_URL",
    SATELLITE_ALARM_URL + "/dismiss" if SATELLITE_ALARM_URL else "",
)

# Forward target for the family-room satellite's playback relay: that box
# lives on the 40.x VLAN, which can reach this orchestrator but NOT the
# kitchen satellite directly (inter-VLAN firewall), so it POSTs
# /satellite/play here and we forward. Derived from SATELLITE_ALARM_URL so
# one env var moves the whole kitchen box.
SATELLITE_PLAY_URL = os.getenv(
    "SATELLITE_PLAY_URL",
    SATELLITE_ALARM_URL[: -len("/alarm")] + "/play"
    if SATELLITE_ALARM_URL.endswith("/alarm") else "",
)

# Voice Notes companion (Beelink :8768) — fans a push notification to every
# registered household phone. Used for unattended-timer escalation. Empty
# string disables the call.
COMPANION_ALERT_URL = os.getenv(
    "COMPANION_ALERT_URL", "http://127.0.0.1:8768/api/alert"
)

# --- weather (Home Assistant REST) -----------------------------------------
# HA runs on this same host; network_mode host makes 127.0.0.1 work in-container.
HA_URL = os.getenv("HA_URL", "http://127.0.0.1:8123").rstrip("/")
# Long-lived token file (raw, or dotenv HA_TOKEN=…) — mount from cecret_lake.
HA_TOKEN_FILE = os.getenv("HA_TOKEN_FILE", "/secrets/ha_token")

# --- home control (curated voice buttons) ----------------------------------
# Alias table for the home_control intent; bind-mounted over the baked-in
# copy so alias edits go live on the next command (mtime hot-reload).
HOME_COMMANDS_FILE = os.getenv(
    "HOME_COMMANDS_FILE",
    os.path.join(os.path.dirname(__file__), "home_commands.json"))

# --- broadcast (whole-home audio intercom via Node-RED) ---------------------
# Published through HA mqtt.publish; the "Voice Broadcast" Node-RED tab
# subscribes and drives the Amp Speakers subflow (padding + amp wake).
BROADCAST_TOPIC = os.getenv("BROADCAST_TOPIC", "voice/broadcast")
# Amp pre-wake, published at stage-2 verify for zone-routed satellites so the
# ~3s amp wake elapses under ASR+intent+TTS rather than in front of the reply.
# Node-RED decides whether a wake is actually needed.
AMP_WAKE_TOPIC = os.getenv("AMP_WAKE_TOPIC", "voice/amp_wake")
# Target alias table, hot-reloaded on mtime like HOME_COMMANDS_FILE.
BROADCAST_ROOMS_FILE = os.getenv(
    "BROADCAST_ROOMS_FILE",
    os.path.join(os.path.dirname(__file__), "broadcast_rooms.json"))
# Per-satellite reply routing (see zones.py): satellites listed here answer
# out of a whole-home audio zone instead of their own speaker. Hot-reloaded
# on mtime like the tables above.
SATELLITE_ZONES_FILE = os.getenv(
    "SATELLITE_ZONES_FILE",
    os.path.join(os.path.dirname(__file__), "satellite_zones.json"))

# Per-satellite quiet hours and optional HA sleep/guard entities. The policy is
# enforced before wake verification and command ASR, and exposed to bridges so
# they can no-op before lighting/chiming too.
SATELLITE_POLICIES_FILE = os.getenv(
    "SATELLITE_POLICIES_FILE",
    os.path.join(os.path.dirname(__file__), "satellite_policies.json"))
SATELLITE_POLICY_CACHE_S = float(os.getenv("SATELLITE_POLICY_CACHE_S", "3"))

# How long a zone-routed satellite should ignore its mic after a reply, so the
# follow-up listener doesn't transcribe the answer coming back off the room
# speakers. Answering locally never needed this: play_wav_bytes() blocks until
# the audio finishes, so the mic was already busy. Zone routing removed that
# natural barrier and the closet satellite fed two of its own weather answers
# back as follow-up commands on 2026-08-07.
#
# LEAD ONLY -- deliberately does not cover the speech. An earlier version
# estimated the spoken length from the text (12 chars/sec) and muted through
# it, which over-muted badly: a 62-char reply speaks for ~4.4s but was muting
# 8.0s, i.e. 3.6s of pointless deafness, and it made barge-in impossible.
#
# Instead the mic reopens as the reply starts, hears it, and the ECHO check
# below throws it away. That is self-timing rather than estimated: the
# follow-up window effectively begins when the reply actually ends, and the
# user can talk over the answer. Costs one extra ASR round trip per zone turn.
#
# This value only needs to cover isolate + MA announcement start + snapclient
# buffer, so the capture does not open on silence and endpoint immediately.
ZONE_MUTE_LEAD_MS = int(os.getenv("ZONE_MUTE_LEAD_MS", "2000"))

# Own-reply echo rejection. A zone-routed satellite hears its own answer off
# the room speakers; without this it dispatches that answer as a follow-up
# command (observed twice on 2026-08-07, transcribed verbatim).
#
# Plain fuzz.ratio on the whole string, NOT partial_ratio: partial matching
# would score 100 whenever a short utterance happens to appear inside the
# reply text ("yes", "stop"), silently eating real commands. Full-string
# matching is safe because the mic opens at the start of the reply, so an echo
# capture is the whole thing.
ZONE_ECHO_THRESHOLD = float(os.getenv("ZONE_ECHO_THRESHOLD", "80"))
# Only compare against a reply this recent, so a stale one cannot eat a
# genuine later command that happens to resemble it.
ZONE_ECHO_WINDOW_S = float(os.getenv("ZONE_ECHO_WINDOW_S", "45"))
# The mic is reopened DURING the reply on purpose (barge-in), so the capture
# can be reply + command run together, not just the reply: live 2026-08-31
# Simon re-woke over "Playing the album Piano Man." and the turn arrived as
# "play the album piano man give me pac man" -> the classifier took the
# first clause and played Piano Man again. strip_echo() aligns the reply
# against the FRONT of the transcript (never a substring search, so a short
# real command can't be eaten) and keeps whatever follows it. That applies to
# cold wakes too -- a Voice PE room has no follow-up capture, so the re-wake
# over a reply IS a wake turn -- under a tighter window, since a wake that
# overlaps the reply lands within seconds of it.
ZONE_ECHO_WAKE_WINDOW_S = float(os.getenv("ZONE_ECHO_WAKE_WINDOW_S", "20"))
# A reply shorter than this is not distinctive enough to strip off the front
# of a command ("Done." vs "done turn on the fan").
ZONE_ECHO_MIN_WORDS = int(os.getenv("ZONE_ECHO_MIN_WORDS", "3"))
# Announcement volume 0-100; unset/empty -> the subflow's own default
# (global defaultSpeakerVolume in Node-RED).
_bv = os.getenv("BROADCAST_VOLUME", "").strip()
BROADCAST_VOLUME = int(_bv) if _bv else None

# --- find phone (ring via HA companion app) ---------------------------------
# Owner alias table -> notify.mobile_app_* service, hot-reloaded on mtime
# like the tables above.
PHONES_FILE = os.getenv(
    "PHONES_FILE",
    os.path.join(os.path.dirname(__file__), "phones.json"))
# Ring window: the same-tagged notification is re-posted every INTERVAL
# (each re-post RESTARTS the channel sound from the top) REPEATS times
# total, then the notification auto-times-out. Stopped early by voice
# ("found it") or the notification's Found It / swipe (Node-RED tab "Find
# Phone" -> /phone/found).
# INTERVAL must EXCEED the phone's ringtone length or each re-post cuts the
# previous one off mid-phrase — Brad heard exactly that at 5s against a
# ~20-30s alarm tone ("kept building then abruptly restarting"). 4 x 30s
# keeps the 2-minute window (30s was too short: his first live tap landed
# at +29s, after the ring had ended).
FIND_PHONE_REPEATS = int(os.getenv("FIND_PHONE_REPEATS", "4"))
FIND_PHONE_INTERVAL_S = float(os.getenv("FIND_PHONE_INTERVAL_S", "30"))
# Peg the alarm stream to full for the ring window, then put it back.
# Regular notifications ignore `alarm_stream_max` (TTS-only), so volume has
# to be set with command_volume_level — and the app does NOT restore it
# (setStreamVolume persists), which would leave real morning alarms at max.
# So pegging only happens when the phone's alarm-volume sensor is readable
# (phones.json "volume_sensor"; enable "Volume Levels" in the companion
# app's sensor list, one-time per phone) — no sensor, no peg, because
# guessing a restore level would silently change their alarm setting.
FIND_PHONE_PEG_VOLUME = os.getenv("FIND_PHONE_PEG_VOLUME", "1") not in (
    "0", "false", "no", "")
# Clamped by the app to the alarm stream's real max (Brad's pixel 8 pro
# reports min 1 / max 7, and read 3 before the first pegged ring).
FIND_PHONE_MAX_VOLUME = int(os.getenv("FIND_PHONE_MAX_VOLUME", "255"))
# Crash/restart insurance: the pegged level is journalled here so a deploy
# or crash mid-ring can't strand the alarm at max (restored on startup).
# (DB_PATH itself is defined further down — re-read the same env default so
# this doesn't depend on definition order.)
FIND_PHONE_VOLUME_STATE_FILE = os.getenv(
    "FIND_PHONE_VOLUME_STATE_FILE",
    os.path.join(os.path.dirname(os.getenv(
        "ORCH_DB_PATH", "/home/pi/voice-orchestrator/data/orchestrator.db")),
        "find_phone_volume.json"))
# Local weather-station sensors (accurate on-site readings) + the met.no
# entity that backs the dashboard's condition + forecast strip.
WEATHER_ENTITY = os.getenv("WEATHER_ENTITY", "weather.forecast_home_2")
OUTDOOR_TEMP_ENTITY = os.getenv(
    "OUTDOOR_TEMP_ENTITY", "sensor.weather_station_outdoor_temperature")
WIND_SPEED_ENTITY = os.getenv(
    "WIND_SPEED_ENTITY", "sensor.weather_station_wind_speed")

# Named-location weather is intentionally separate from the home sensors above:
# geocode the spoken city, then fetch that coordinate's One Call forecast.
OPENWEATHER_KEY_FILE = os.getenv("OPENWEATHER_KEY_FILE", "")
OPENWEATHER_GEOCODE_URL = os.getenv(
    "OPENWEATHER_GEOCODE_URL", "https://api.openweathermap.org/geo/1.0/direct")
OPENWEATHER_ONECALL_URL = os.getenv(
    "OPENWEATHER_ONECALL_URL", "https://api.openweathermap.org/data/3.0/onecall")
OPENWEATHER_GEOCODE_TTL_S = float(os.getenv(
    "OPENWEATHER_GEOCODE_TTL_S", str(30 * 86400)))
OPENWEATHER_FORECAST_TTL_S = float(os.getenv(
    "OPENWEATHER_FORECAST_TTL_S", "600"))

# --- knowledge / ask mode (smart model via OpenRouter) --------------------
# Streaming, short-first (===MORE=== sentinel). Only the `ask` intent hits this.
OPENROUTER_BASE_URL = os.getenv(
    "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"
)
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openai/gpt-5.4")
# Path to a file holding the key (raw, or a dotenv line OPENROUTER_KEY=...).
OPENROUTER_KEY_FILE = os.getenv("OPENROUTER_API_KEY_FILE", "")
# Ceiling on generated tokens. Also keeps OpenRouter's pre-auth cost check happy
# when the account balance is low (unbounded max_tokens can trip a 402).
# NOTE: on reasoning models this cap covers reasoning AND the answer — 700 was
# starving deliberation entirely (~69 reasoning tokens, one-glance search reads).
OPENROUTER_MAX_TOKENS = int(os.getenv("OPENROUTER_MAX_TOKENS", "4000"))
# Reasoning effort for the smart model (empty string disables the param).
# "medium" lets it think about search results and re-search.
OPENROUTER_REASONING_EFFORT = os.getenv("OPENROUTER_REASONING_EFFORT", "medium")
# Sentinel separating the short spoken answer from the full dashboard answer.
ASK_SENTINEL = os.getenv("ASK_SENTINEL", "===MORE===")
# Which engine answers `ask` (2026-11-20). "claude" = the host-side knowledge
# service (voice-assistant/knowledge-service: claude CLI on the household
# subscription, Fable 5.2 low with Opus 5.5 low behind it); OpenRouter is then
# only the fallback when that service fails before producing any text.
# "openrouter" = the old direct path.
ASK_BACKEND = os.getenv("ASK_BACKEND", "openrouter").strip().lower()
CLAUDE_KNOWLEDGE_URL = os.getenv(
    "CLAUDE_KNOWLEDGE_URL", "http://127.0.0.1:8816").rstrip("/")
CLAUDE_KNOWLEDGE_READ_TIMEOUT_S = float(
    os.getenv("CLAUDE_KNOWLEDGE_READ_TIMEOUT_S", "100"))
# A follow-up right after a knowledge answer skips the local intent classifier
# and goes to Claude, which also rules on whether the words were for us at all
# (2026-11-20: the classifier dropped "what about with the skin on" as
# not-for-us). Claude backend only. 0 = follow-ups use the classifier again.
ASK_FOLLOWUP_DIRECT = os.getenv("ASK_FOLLOWUP_DIRECT", "1") not in ("0", "false", "no", "")
# Web search via OpenRouter's web plugin. "native" passes through to the
# provider's own search tool (OpenAI: model decides per-query whether to
# search, so no-search questions stay fast). Set OPENROUTER_WEB_SEARCH=0 to
# disable. "exa" would search on EVERY request — don't use it here.
OPENROUTER_WEB_SEARCH = os.getenv("OPENROUTER_WEB_SEARCH", "1") not in (
    "0", "false", "no", ""
)
OPENROUTER_WEB_ENGINE = os.getenv("OPENROUTER_WEB_ENGINE", "native")
# Household timezone, stamped into the ask system prompt so the model can
# resolve "today" / "last night" (the container itself runs UTC).
ASK_TIMEZONE = os.getenv("ASK_TIMEZONE", "America/Denver")
# How much page content each search returns to the model (low/medium/high).
# high costs a cent or two more per search but thin results made the model
# confidently report "no game yesterday" on a day with two matches.
OPENROUTER_WEB_CONTEXT = os.getenv("OPENROUTER_WEB_CONTEXT", "high")

# --- business hours (Google Places API (New)) ------------------------------
# Server-side key file (raw key, or GOOGLE_PLACES_KEY=...) mounted read-only
# from cecret_lake. HOME_LAT/LON bias a Text Search to nearby locations.
GOOGLE_PLACES_KEY_FILE = os.getenv("GOOGLE_PLACES_KEY_FILE", "")
HOME_LAT = float(os.getenv("HOME_LAT", "0"))
HOME_LON = float(os.getenv("HOME_LON", "0"))
PLACES_LOCATION_RADIUS_M = float(os.getenv("PLACES_LOCATION_RADIUS_M", "16093.44"))
PLACES_MAX_RESULTS = int(os.getenv("PLACES_MAX_RESULTS", "8"))
# Google Cloud is hard-capped at 25 SearchText calls/day. Stay below that here
# too, while leaving five calls of headroom for tests and enforcement lag.
PLACES_DAILY_LIMIT = int(os.getenv("PLACES_DAILY_LIMIT", "20"))
PLACES_CACHE_TTL_S = float(os.getenv("PLACES_CACHE_TTL_S", "86400"))
# Legacy spoken filler is opt-in. By default, speak only the actual answer.
ASK_FILLER = os.getenv("ASK_FILLER", "0") not in ("0", "false", "no", "")
SATELLITE_SPEAK_URL = os.getenv(
    "SATELLITE_SPEAK_URL", "http://192.168.10.251:8781/speak"
)
# Follow-up context: recent ask Q+A pairs replayed to the smart model so
# "but who's playing in it?" works. Turns kept / freshness window.
ASK_HISTORY_TURNS = int(os.getenv("ASK_HISTORY_TURNS", "4"))
ASK_HISTORY_TTL_S = int(os.getenv("ASK_HISTORY_TTL_S", "300"))
# How long "show that answer again" can recall the last answer after the
# popup auto-hides (deliberately much longer than the follow-up history TTL).
ASK_RECALL_TTL_S = int(os.getenv("ASK_RECALL_TTL_S", "1800"))

# --- lists (todo / shopping / reminders via voice-notes companion) --------
# The companion is note-centric: sync a note then analyze it to extract typed
# items. GET /api/items lists; /complete + DELETE mutate. See lists.py.
COMPANION_URL = os.getenv("COMPANION_URL", "http://192.168.10.217:8768")
# Lists are SHARED (the kitchen is one household) — reads span every companion
# user. But the companion requires a valid owner on write, so newly added items
# are filed under this account. It's attribution only; display never filters by
# it. Must be a known companion user (brad/adrienne).
LIST_OWNER = os.getenv("LIST_OWNER", "brad")
# rapidfuzz score (0-100) an item must clear to be matched for completion.
LIST_MATCH_THRESHOLD = float(os.getenv("LIST_MATCH_THRESHOLD", "70"))

# --- reminder display pop ---------------------------------------------------
# When a reminder comes due the companion pushes it to the owner's phone and
# calls our /reminder/due. Whether it ALSO lands on the kitchen screen is
# decided by provenance, not by reading the text: a reminder created by voice
# was already spoken aloud in that room, so showing it there leaks nothing new,
# while one typed quietly in the phone app was never uttered in shared space
# and stays phone-only. The signal is the mode of the note it came from (see
# lists.add_from_text) — "assistant" for spoken, "assistant_private" for
# "remind me privately to…", anything else for phone-typed.
REMINDER_DISPLAY_SOURCES = tuple(
    s.strip() for s in os.getenv("REMINDER_DISPLAY_SOURCES", "assistant").split(",")
    if s.strip())
# Short chime played on the satellite when a reminder pops, served from
# orchestrator/sounds. Speech is deliberately NOT used: the text is on screen,
# and audio is what actually carries a personal reminder to a room of guests.
# Empty disables the sound and leaves the card silent.
REMINDER_CHIME_PATH = os.getenv("REMINDER_CHIME_PATH", "/sounds/reminder.wav")

# --- music (Music Assistant) ------------------------------------------------
# MA server (Beelink). API is WebSocket JSON-RPC at /ws via the official
# music-assistant-client package — there is no REST search. See music.py.
MA_URL = os.getenv("MA_URL", "http://192.168.10.217:8095")
# The kitchen jukebox player/queue (squeezelite Kitchen-Big-Speakers) — same
# queue the NFC reader drives, so voice and cards share one player.
MA_QUEUE_ID = os.getenv("MA_QUEUE_ID", "e4:5f:01:67:1e:56")
# The NFC jukebox drives the SAME queue and pause-toggles a re-scan of the
# card it thinks is playing. When voice replaces the queue content, ping this
# so it drops that marker — otherwise scanning the last card pause-toggles the
# voice-chosen music instead of playing the card. Empty disables.
JUKEBOX_EXTERNAL_PLAY_URL = os.getenv(
    "JUKEBOX_EXTERNAL_PLAY_URL", "http://192.168.10.217:8769/api/external-play"
)
# An explicit kitchen volume command arms the NFC jukebox's temporary session
# level here. Scans keep that level alive instead of reasserting the normal
# baseline in the middle of a party. Empty disables the coordination.
JUKEBOX_VOLUME_HOLD_URL = os.getenv(
    "JUKEBOX_VOLUME_HOLD_URL", "http://192.168.10.217:8769/api/volume-hold"
)
# Before voice starts kitchen music it asks the jukebox what level to start
# at (the party hold while one is active, the normal baseline otherwise) —
# the same rule an NFC scan applies. Empty disables: plays then inherit
# whatever the player was last left at.
JUKEBOX_VOLUME_URL = os.getenv(
    "JUKEBOX_VOLUME_URL", "http://192.168.10.217:8769/api/volume"
)
# Ducking: on a wake trigger / alarm, music volume drops to cur*FACTOR (but at
# least MIN). TTL is the watchdog that restores volume if the satellite dies
# mid-turn and its unduck never arrives.
MUSIC_DUCK_FACTOR = float(os.getenv("MUSIC_DUCK_FACTOR", "0.25"))
MUSIC_DUCK_MIN = int(os.getenv("MUSIC_DUCK_MIN", "5"))
MUSIC_DUCK_TTL_S = float(os.getenv("MUSIC_DUCK_TTL_S", "240"))
# In-memory library-name index for the ASR-robust fuzzy resolver (music.py);
# refreshed in the background when older than this.
MUSIC_INDEX_TTL_S = float(os.getenv("MUSIC_INDEX_TTL_S", "900"))
# Play ONLY music we own. The kids ask for songs by name all day and a miss
# used to fall through to MA's online search, which answers anything with
# something — a stranger's track with a matching title. Owned-only drops the
# search fallthrough entirely and ignores library entries backed only by an
# online provider, so an unowned request gets "I couldn't find that" instead.
# ("builtin" counts as owned: those playlists are drawn from the library.)
MUSIC_OWNED_ONLY = os.getenv("MUSIC_OWNED_ONLY", "1") != "0"

# --- wake stage-2 ----------------------------------------------------------
WAKE_PHRASE = os.getenv("WAKE_PHRASE", "okay computer")
# All phrases the verifier accepts. Comma-separated.
#
# "okay google"/"hey google" were dropped 2026-08-12 with the okay_google
# stage-1 model. That model earned 22 confirmed wakes in the kitchen in 25 days
# and ZERO in the family room and master, while firing 4,568 times — two thirds
# of every stage-1 trigger in the house, and the entire reason the dashboard's
# stage-2 pass rate looked catastrophic (kitchen okay_computer alone: 10.5%).
# It also missed real wakes often enough that we had stopped using the phrase.
# With the model gone the satellite can no longer fire on it, so leaving the
# phrases here bought nothing and kept a false-accept path open: any trigger
# whose transcript happened to contain "okay google" — a TV, or someone
# addressing an actual Google device — would have verified. Re-add via the
# WAKE_PHRASES env var if the model ever comes back.
WAKE_PHRASES = [p.strip() for p in os.getenv(
    "WAKE_PHRASES", WAKE_PHRASE
).split(",") if p.strip()]
# rapidfuzz partial_ratio (0-100) the wake phrase must clear in the transcript.
WAKE_FUZZ_THRESHOLD = float(os.getenv("WAKE_FUZZ_THRESHOLD", "80"))
# Overlap rescue: if the full pre-roll decode rejects, re-decode only the last
# N seconds and accept if EITHER verifies. With two voices in the pre-roll,
# Parakeet (single-speaker ASR) transcribes the established/dominant stream and
# drops the overlapped wake phrase entirely (diagnosed 2026-07-12: rejects like
# "Joe, did you see the" while stage-1 scored 0.67 on the same audio). The tail
# decode denies the competing stream the lead-in context it latches onto. The
# phrase itself takes ~0.8-1.0s and stage-1 can fire slightly before it ends,
# so keep >= 1.5; 0 disables.
VERIFY_TAIL_S = float(os.getenv("VERIFY_TAIL_S", "1.5"))

# --- multi-satellite wake arbitration --------------------------------------
# Two mics hear the same "okay computer": the first satellite whose wake
# VERIFIES claims the turn; /verify calls from any OTHER satellite inside this
# window are answered suppressed=true (they shadow-capture instead of chiming).
# Both mics trigger within ~1s of each other, so the window only needs to
# cover verify skew plus margin — NOT the whole turn.
ARB_SUPPRESS_S = float(os.getenv("ARB_SUPPRESS_S", "3"))
# In-capture re-wake vs a peer's cold wake (2026-08-28, live double-ding /
# double-answer). A satellite mid-follow-up never posts /verify, so a peer mic
# that heard the same "okay computer" won the turn outright; the reverse
# (peer in follow-up, we cold-wake) had both answer. Now a follow-up partial
# that reports the phrase CLAIMS arbitration like a verify does, and a /verify
# from a PEER (a mic that can hear the same speaker -- the family room shares
# the kitchen's speakers) defers up to REWAKE_ARB_WAIT_S while another sat is
# in a follow-up listen, so the conversation that is already open keeps the
# turn (and its ask history). Groups of peers separated by ';'. Sats not in
# any group never wait.
ARB_PEERS = [
    {s.strip() for s in grp.split(",") if s.strip()}
    for grp in os.getenv("ARB_PEERS", "kitchen,familyroom").split(";") if grp.strip()
]
REWAKE_ARB_WAIT_S = float(os.getenv("REWAKE_ARB_WAIT_S", "0.9"))
# /command/rescue: how long a winner whose own capture came back empty waits
# for the suppressed loser's shadow take (2026-11-20). Only waited when a
# loser was actually suppressed on that turn.
RESCUE_WAIT_S = float(os.getenv("RESCUE_WAIT_S", "3"))
# Loudness hand-off (2026-08-31). The verify race is a hop race, not a
# statement about which room the speaker is in: Claire's mic won a wake at
# -41 dBFS over Simon's at -21 and answered in the wrong room. Between mics
# of the SAME hardware the wake loudness is directly comparable (no per-mic
# gain calibration), and the louder mic is the room the person is standing
# in. So when a suppressed /verify comes from a sat in the same group as the
# claim holder and is louder by the margin, the turn is handed to it: it
# verifies, chimes and captures as the primary, and the first mic's capture
# is demoted to a silent shadow when it arrives. No waiting for both mics --
# the loser's /verify lands a median 120 ms after the claim, seconds before
# either command does, so the chime path is untouched. The wrong room still
# dings once; the right room dings too and answers. Groups ';'-separated;
# sats in no group never hand off. Kitchen/family room share speakers, so
# they are deliberately NOT here. Margin ~8 dB flips the clearly-wrong
# pairs seen in the turns table (+14..+20 dB) and leaves the +-5 dB noise on
# the status quo.
ARB_LOUDNESS_GROUPS = [
    {s.strip() for s in grp.split(",") if s.strip()}
    for grp in os.getenv("ARB_LOUDNESS_GROUPS", "simon,claire").split(";")
    if grp.strip()
]
ARB_LOUDNESS_MARGIN_DB = float(os.getenv("ARB_LOUDNESS_MARGIN_DB", "8"))
# Safety cap on a follow-up listen marker whose /session/idle never arrived.
FOLLOWUP_LISTEN_MAX_S = float(os.getenv("FOLLOWUP_LISTEN_MAX_S", "30"))

# --- timers ----------------------------------------------------------------
DB_PATH = os.getenv("ORCH_DB_PATH", "/home/pi/voice-orchestrator/data/orchestrator.db")

# --- turn telemetry --------------------------------------------------------
# Row cap for the `turns` table. Unset = keep everything, which is the intended
# setting: turn text is ~150 MB/year against 1.3 TB free, and the history is
# the whole point of the voice-ops dashboard. The knob exists so a future
# operator has a lever without a migration. See turns._prune.
TURNS_MAX_ROWS = int(os.getenv("TURNS_MAX_ROWS", "0")) or None
# Pre-rendered timer announcement WAVs (instant, GX10-independent alarm audio).
ANNOUNCE_CACHE_DIR = os.getenv(
    "ANNOUNCE_CACHE_DIR", "/home/pi/voice-orchestrator/data/announce"
)

# Valid sound themes the LLM may choose from (CC0 clips live on the satellite).
SOUND_THEMES = (
    "cluck",        # chicken / poultry
    "moo",          # beef / dairy
    "sizzle",       # frying / searing
    "steam_whistle",  # boiling / pasta / rice
    "bubbling",     # simmering / sauce
    "oven_ding",    # baking / roasting
    "marimba",      # the old neutral default; still selectable by name
    # Mixkit "Achievement bell" (sfx 600, Mixkit free license), chosen
    # 2026-10-14: the stop model scores its bare ring 0.53 on the kitchen
    # mic's ch1 residual vs marimba's 0.85, which was over the 0.80 fire bar
    # and kept the ch1 stop leg in shadow for 70% of timers.
    "achievement_bell",
)
DEFAULT_THEME = "achievement_bell"

HTTP_PORT = int(os.getenv("ORCH_HTTP_PORT", "8785"))

# --- speaker ID (backlog item 9) --------------------------------------------
# Resident titanet_large embedder on the GX10; profiles are enrollment
# centroids built by tools/speaker_enroll.py (hot-reloaded on mtime like
# HOME_COMMANDS_FILE — re-enrolling never needs a restart). Thresholds come
# from the 2026-07-27 holdout calibration: impostor max 0.248 vs same-speaker
# min 0.396, so 0.35/0.15 sit inside the gap with room on both sides.
SPEAKER_EMBED_URL = os.getenv("SPEAKER_EMBED_URL", "http://192.168.10.187:8096/embed")
SPEAKER_PROFILES_FILE = os.getenv("SPEAKER_PROFILES_FILE", "/data/speaker_profiles.json")
# shadow = score every command turn and log to SPEAKER_SHADOW_LOG, route
# nothing. active = person-dependent intents route by voice. off = disabled.
SPEAKER_MODE = os.getenv("SPEAKER_MODE", "shadow")
SPEAKER_THRESHOLD = float(os.getenv("SPEAKER_THRESHOLD", "0.35"))
SPEAKER_MARGIN = float(os.getenv("SPEAKER_MARGIN", "0.15"))
SPEAKER_SHADOW_LOG = os.getenv("SPEAKER_SHADOW_LOG", "/data/speaker_shadow.jsonl")

# The house TTS route: Home Assistant renders, the pad service adds the tail.
# This is the pipeline every spoken reply already uses, and the only rendering
# of "Your timer is done." that does not crackle out of the master bath
# speakers (A/B'd by ear 2026-08-08 — our own 24kHz mono WAV and a 48kHz
# stereo conversion of it both crackled; this was clean).
HA_TTS_ENGINE = os.getenv("HA_TTS_ENGINE", "tts.openai")
TTS_PAD_URL = os.getenv("TTS_PAD_URL", "http://192.168.10.217:8097/pad")

# Paired kitchen/family-room Cohere telemetry; selection is separately armed.
MIC_QUALITY_OBSERVE = os.getenv("MIC_QUALITY_OBSERVE", "0") == "1"

MIC_QUALITY_SELECT = os.getenv("MIC_QUALITY_SELECT", "0") == "1"
# Only contested wakes wait. Clamp configuration to a hard 300 ms ceiling.
MIC_QUALITY_WAIT_MS = min(300, max(0, int(os.getenv("MIC_QUALITY_WAIT_MS", "150"))))
MIC_QUALITY_MARGIN = max(0.0, float(os.getenv("MIC_QUALITY_MARGIN", "0.01")))
