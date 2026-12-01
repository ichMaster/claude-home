#!/usr/bin/env bash
# Collect probes and send them to Telegram as one message:
#   status/send.sh [--title "text"] [--split] <id> [id...]
# --split sends one message per probe, each with its own voice.
set -uo pipefail
cd "$HOME/claude-home"
title=""; split=0
while true; do
  case "${1:-}" in
    --title) title="$2"; shift 2 ;;
    --split) split=1; shift ;;      # one message per probe instead of one for all
    *) break ;;
  esac
done

collect() {  # probe ids… → marked lines; non-zero when the pipeline fails (pipefail is on)
  ./status/run.sh "$@" | "$HOME/claude-home/.venv-voice/bin/python" -c "
import json,sys
marks={'alert':'🔴','warn':'🟡','info':'•','quiet':'·'}
for p in json.load(sys.stdin):
    print(marks.get(p.get('severity','info'),'•'), p.get('text',''))"
}

# a crashed pipeline or an empty body is a reported failure, never a quiet SUCCESS in
# systemctl — that is how a weather message used to disappear without a trace (t1294);
# run.sh substitutes fallback JSON for a dead probe, so a healthy run is never empty
if [ "$split" = 1 ]; then
  rc=0
  for id in "$@"; do
    if body=$(collect "$id") && [ -n "$body" ]; then
      ./notify.sh --voice "$body" || rc=1
    else
      ./notify.sh --quiet "⚠️ Стан не зібрався: проба $id не відповіла"
      rc=1
    fi
  done
  exit "$rc"
fi
if ! body=$(collect "$@") || [ -z "$body" ]; then
  ./notify.sh --quiet "⚠️ Стан не зібрався: $*"
  exit 1
fi
[ -n "$title" ] && body="$title

$body"
./notify.sh --voice "$body"
