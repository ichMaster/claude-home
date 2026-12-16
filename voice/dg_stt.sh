#!/usr/bin/env bash
# Recognition via Deepgram: voice/dg_stt.sh <file.oga> [language] [model]
set -euo pipefail
cfg="$HOME/claude-home/.env.voice"
[ -f "$cfg" ] || { echo "немає $cfg (потрібен DEEPGRAM_API_KEY)" >&2; exit 1; }
. "$(dirname "$0")/envload.sh" "$cfg"   # literal parse, never sourced (t1339)
f="$1"; lang="${2:-uk}"; model="${3:-${DEEPGRAM_MODEL:-nova-3}}"

# Deepgram drops the first word when speech starts immediately — pad with silence
padded="$(mktemp --suffix=.ogg)"
if "$HOME/claude-home/.venv-voice/bin/python" "$HOME/claude-home/voice/pad.py" "$f" "$padded" 0.6 >/dev/null 2>&1; then
  src="$padded"
else
  src="$f"
fi
trap 'rm -f "$padded"' EXIT
# the key travels on stdin (--config), never in argv — /proc is world-readable (t1309)
resp=$(curl -sS --connect-timeout 10 --max-time 120 -X POST \
  "https://api.deepgram.com/v1/listen?model=${model}&language=${lang}&smart_format=true&punctuate=true" \
  --config - \
  -H 'Content-Type: audio/ogg' \
  --data-binary @"$src" \
  <<< "header = \"Authorization: Token ${DEEPGRAM_API_KEY}\"") || resp=""
# an error body or a dead network must land in the empty-transcript branch below — the
# Scribe fallback is FOR a failed Deepgram, and set -e used to kill the script first (t1370)
txt=$(python3 -c '
import json,sys
d=json.loads(sys.stdin.read())
try:
    print(d["results"]["channels"][0]["alternatives"][0]["transcript"])
except Exception:
    print(json.dumps(d, ensure_ascii=False)[:500], file=sys.stderr); sys.exit(1)
' <<<"$resp") || txt=""

# Deepgram sometimes returns nothing on very short clips — fall back to ElevenLabs Scribe
if [ -z "${txt// /}" ]; then
  echo "Deepgram повернув порожньо, пробую Scribe" >&2
  "$HOME/claude-home/voice/el_stt.sh" "$f" ukr
else
  echo "$txt"
fi

# usage accounting: audio seconds per recognition, read by the `usage` probe
secs=$("$HOME/claude-home/.venv-voice/bin/python" -c '
import sys, av                      # ffprobe is not installed; PyAV already is
try:
    with av.open(sys.argv[1]) as c:
        print(round((c.duration or 0) / 1_000_000, 1))
except Exception:
    print(0)' "$src" 2>/dev/null)
printf '{"ts":"%s","kind":"stt","seconds":%s,"model":"%s"}\n' \
  "$(date -Is)" "${secs:-0}" "${model:-nova-3}" \
  >> "$HOME/claude-home/status/state/voice-usage.jsonl" 2>/dev/null || true
