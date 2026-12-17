#!/usr/bin/env bash
# Send a Telegram message straight through the Bot API, with no session involved.
#   notify.sh "text"             — text plus a native voice message (ElevenLabs)
#   notify.sh --no-voice "text"  — text only (rare: bare link lists, mostly code)
#   notify.sh --voice-only "text"— voice only, no text part
#   notify.sh --quiet "text"     — delivered without a notification ping
#   notify.sh --voice-as <name> "text"
#                                — speak in a named voice from `voice.voices`
#                                  (config.local.json): noos, oren, sergey, lili, …
#   notify.sh --voice-profile <role|profile> "text"
#                                — speak with a whole profile: voice + model + settings
#                                  (`voice.roles` / `voice.profiles`), which is what audio
#                                  tags need — see docs/voice-emotion.md
#   notify.sh --voice-text "spoken" "text"
#                                — the text goes out as written, the voice reads "spoken"
#                                  instead (a long report with a short spoken digest)
#   notify.sh --kind <name> "text"   (or the NOOS_SENT_KIND environment variable, which is
#                                  how the four headless senders label themselves)
#                                — label this message in the Sent log (status/state/
#                                  chat-log.jsonl); without it the log records the calling
#                                  script's own name
#   notify.sh --no-stamp "text"   — send exactly what was given: every message is otherwise
#                                  prefixed with the moment it was sent, written for the eye
#                                  and spoken for the ear (status/tools/timestamp.py)
#   notify.sh --bot <kind> "text"
#                                — send through a named bot from `telegram.bots`
#                                  (config.json): mood, youtube. One-way channels: the
#                                  horoscope and the video picks stop burying the
#                                  conversation in the main chat.
# Voice is the default: the user listens to Telegram rather than reading it, so a
# text-only message is a message they cannot take. Flags may be combined.
set -euo pipefail
cd "$HOME/claude-home"
cfg="$HOME/claude-home/.env.telegram"
[ -f "$cfg" ] || { echo "немає $cfg" >&2; exit 1; }
# Parsed literally, never sourced (t1303) — through the shared loader, so a quoted value
# means the same thing here as in commands.sh and the voice scripts: a divergent inline
# parser kept the quotes and a quoted token 404'd every delivery silently (t1348).
. "$HOME/claude-home/voice/envload.sh" "$cfg"

voice=1; text_only=1; silent=""; quiet=0; vtext=""; vname=""; vprof=""; bot=""; stamp=1
kind="${NOOS_SENT_KIND:-}"; text_code=""; voice_code=""; send_error=""
bot_used="main"; bot_asked=""
while true; do
  case "${1:-}" in
    --quiet)      quiet=1; silent="-d disable_notification=true"; shift ;;  # no ping
    --voice)      voice=1; shift ;;                # the default, kept for callers
    --voice-only) voice=1; text_only=0; shift ;;   # voice only, no text part
    --no-voice)   voice=0; shift ;;                # text only
    --voice-text) vtext="${2:-}"; shift 2 ;;       # synthesize this instead of the text
    --voice-as)   vname="${2:-}"; shift 2 ;;       # a named voice from voice.voices
    --voice-profile) vprof="${2:-}"; shift 2 ;;    # a role or profile: voice + model + settings
    --bot)        bot="${2:-}"; shift 2 ;;         # a named bot from telegram.bots
    --kind)       kind="${2:-}"; shift 2 ;;        # what kind of message, for the Sent log
    --no-stamp)   stamp=0; shift ;;                # send exactly what was given, no moment
    --help|-h)    awk 'NR>1 && !/^#/{exit} NR>1{sub(/^# ?/,""); print}' "$0"; exit 0 ;;
    --)           shift; break ;;                  # end of flags: what follows is text
    # an unknown --flag is a caller's mistake, never a message — «--help» went out voiced
    # three mornings before this guard (t1202); single-dash text («-5 градусів») still passes
    --*)          echo "невідомий прапорець: $1 — нічого не надіслано" >&2; exit 2 ;;
    *) break ;;
  esac
done
text="$*"
vsrc="${vtext:-$text}"

# Every message says when it was sent — written for the eye, spoken for the ear (t1149).
# He listens to Telegram hours after the fact, and Telegram's own timestamp is on the screen,
# not in the audio. Computed once here, so timers, digests, probes and conversation all carry
# it without a single sender knowing about it.
if [ "$stamp" = 1 ] && { [ -n "$text" ] || [ -n "$vtext" ]; }; then
  mapfile -t stamp_parts < <("$HOME/claude-home/.venv-voice/bin/python" \
    "$HOME/claude-home/status/tools/timestamp.py" 2>/dev/null)
  if [ -n "${stamp_parts[0]:-}" ] && [ -n "${stamp_parts[1]:-}" ]; then
    [ -n "$text" ] && text="${stamp_parts[0]}"$'\n\n'"$text"
    vsrc="${stamp_parts[1]}"$'\n'"$vsrc"
  fi
fi

# A named bot swaps the token for this message only. Resolved before the first send,
# because the text part goes out before the voice part. A missing token is not fatal:
# the message falls back to the main bot rather than disappearing.
# The Sent log records the bot the message actually went through, not the one that was
# asked for: on the fallback below the record used to name a chat the message never reached,
# and the chat id is deliberately absent on the strength of that field (t1121).
if [ -n "$bot" ]; then
  bot_asked="$bot"
  . "$HOME/claude-home/config.sh"
  suffix=$(NOOS_PYTHON="$HOME/claude-home/.venv-voice/bin/python" conf "telegram.bots.$bot")
  suffix="${suffix//-/_}"
  if [ -z "$suffix" ]; then
    echo "невідомий бот: $bot — шлю через головного" >&2
  else
    tkey="TELEGRAM_BOT_TOKEN_${suffix^^}"; ckey="TELEGRAM_CHAT_ID_${suffix^^}"
    if [ -n "${!tkey:-}" ]; then
      TELEGRAM_BOT_TOKEN="${!tkey}"
      TELEGRAM_CHAT_ID="${!ckey:-$TELEGRAM_CHAT_ID}"
      bot_used="$bot"
    else
      echo "немає $tkey у .env.telegram — шлю через головного" >&2
    fi
  fi
fi

# Telegram refuses anything over 4096 characters, so split on paragraph breaks
# and send the parts in order. One long digest used to fail silently with a 400.
if [ "$text_only" = 1 ]; then
mapfile -d '' -t parts < <(printf '%s' "$text" | "$HOME/claude-home/.venv-voice/bin/python" -c '
import sys
LIMIT = 3900
text, out, cur = sys.stdin.read(), [], ""
for block in text.split("\n\n"):
    if len(cur) + len(block) + 2 > LIMIT and cur:
        out.append(cur); cur = ""
    cur += ("\n\n" if cur else "") + block
    while len(cur) > LIMIT:                       # a single oversized paragraph
        out.append(cur[:LIMIT]); cur = cur[LIMIT:]
if cur:
    out.append(cur)
sys.stdout.write("\0".join(out))')

# the splitter runs in process substitution, whose exit status `set -e` cannot see: with
# the venv python unrunnable this used to send nothing and still exit 0, so watch.py
# recorded the undelivered warn as sent and silenced it forever (t1369, the t1128 class).
# The whole text as one part is the honest fallback — an oversized one gets a 400 and a
# non-zero exit, a visible failure instead of a silent success.
if [ ${#parts[@]} -eq 0 ] && [ -n "$text" ]; then
  echo "розбивач тексту не відповів — шлю одним шматком" >&2
  parts=("$text")
fi

for part in "${parts[@]}"; do
  [ -z "$part" ] && continue
  set +e
  # the token travels on stdin (--config), never in argv: /proc/<pid>/cmdline is
  # world-readable for the whole call (t1309)
  code=$(curl -sS -m 25 -X POST --config - \
    -d "chat_id=${TELEGRAM_CHAT_ID}" $silent --data-urlencode "text=$part" -o /dev/null -w '%{http_code}' \
    <<< "url = \"https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage\"")
  rc=$?
  set -e
  if [ "$rc" != 0 ]; then code="0"; send_error="curl $rc (текст)"; fi
  echo "текст $code"
  # the worst code wins: one part refused means the message did not go out whole
  if [ -z "$text_code" ] || [ "$code" != "200" ]; then text_code="$code"; fi
done
fi

# One line per outgoing message, with Telegram's own answer rather than an assumption
# (t1119). Written exactly once, from an EXIT trap as well as from the normal path: a curl
# that cannot connect exits non-zero, and under `set -e` that used to abort the script
# before the log — so the most likely failure of all, Telegram unreachable, was the one
# failure the log could not show, and a delivered text part disappeared with it (t1121).
logged=0
sent_log() {
  [ "$logged" = 1 ] && return 0
  logged=1
  printf '%s' "${text:-${vtext:-}}" | "$HOME/claude-home/.venv-voice/bin/python" \
    "$HOME/claude-home/status/tools/sent_log.py" --bot "$bot_used" --kind "$kind" \
    --asked "$bot_asked" --text-code "$text_code" --voice-code "$voice_code" \
    --error "$send_error" 2>/dev/null || true
}
trap 'sent_log' EXIT

# The exit code is the delivery verdict: watch.py persists its "already reported" state
# only on 0 (t1046), and before t1121 an unreachable Telegram aborted this script non-zero
# under `set -e`. The t1121 rewrite kept the Sent log but exited 0 on every outcome, so an
# undelivered warn was recorded as sent and silenced forever (t1128). Delivered means: the
# text part reached the chat — or, for --voice-only, the voice part did. An empty text
# (no part attempted) keeps 0, as it always has.
finish() {
  sent_log
  if [ "$text_only" = 1 ]; then
    [ -n "$text_code" ] && [ "$text_code" != "200" ] && exit 1
  else
    [ "$voice_code" != "200" ] && exit 1
  fi
  exit 0
}

if [ "$voice" != 1 ]; then
  finish
fi

# for synthesis: strip emoji, bullets and links — they sound like garbage.
# A scrubber the venv cannot run must not abort the script here: the text part is already
# delivered, and a non-zero exit makes watch.py re-send that warn every 15 minutes (t1374,
# the t1369 state on the voiced path). Unscrubbed speech is the lesser harm.
spoken=$(printf '%s' "$vsrc" | "$HOME/claude-home/.venv-voice/bin/python" -c '
import sys, re
t = sys.stdin.read()
t = re.sub(r"https?://\S+", "", t)
t = re.sub(r"[•·🔴🟡⚡📌*_`#]", "", t)
t = re.sub(r"[ \t]+", " ", t)
print("\n".join(x.strip() for x in t.splitlines() if x.strip()))') || spoken="$vsrc"

# a profile sets voice, model and settings for this message only; tags need the v4 model,
# so the profile is the unit, not the voice alone
if [ -n "$vprof" ]; then
  while IFS= read -r line; do [ -n "$line" ] && export "$line"; done < <(
    "$HOME/claude-home/.venv-voice/bin/python" \
      "$HOME/claude-home/status/tools/voice_profile.py" "$vprof")
fi

# a named voice wins over .env.voice for this message only
if [ -n "$vname" ]; then
  . "$HOME/claude-home/config.sh"
  NOOS_PYTHON="$HOME/claude-home/.venv-voice/bin/python"
  vid=$(NOOS_PYTHON="$NOOS_PYTHON" conf "voice.voices.$vname")
  if [ -n "$vid" ]; then export ELEVENLABS_VOICE_ID="$vid"
  else echo "невідомий голос: $vname" >&2; fi
fi

mp3=$(mktemp --suffix=.mp3); ogg=$(mktemp --suffix=.ogg)
trap 'rm -f "$mp3" "$ogg"; sent_log' EXIT
set +e
./voice/el_say.sh "$mp3" "$spoken" >/dev/null
synth=$?
if [ "$synth" = 0 ]; then
  .venv-voice/bin/python voice/to_ogg.py "$mp3" "$ogg" "${NOOS_TEMPO:-1.0}" >/dev/null
  synth=$?
fi
set -e
if [ "$synth" != 0 ]; then
  # The text part may already have gone out; the record has to say so either way.
  send_error="${send_error:+$send_error; }синтез $synth"
  voice_code="0"
  echo "голос не зробився ($synth)" >&2
  finish
fi
vsilent=()
if [ "$quiet" = 1 ]; then vsilent=(-F disable_notification=true); fi
set +e
voice_code=$(curl -sS -m 60 -X POST --config - \
  -F "chat_id=${TELEGRAM_CHAT_ID}" -F "voice=@${ogg}" "${vsilent[@]}" -o /dev/null -w '%{http_code}' \
  <<< "url = \"https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendVoice\"")
rc=$?
set -e
if [ "$rc" != 0 ]; then
  voice_code="0"; send_error="${send_error:+$send_error; }curl $rc (голос)"
  echo "голос не надіслався ($rc)" >&2
else
  echo "голос $voice_code"
fi
finish
