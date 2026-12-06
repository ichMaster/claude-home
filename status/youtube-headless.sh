#!/usr/bin/env bash
# The daily YouTube digest in a separate headless session: drains what the probe
# accumulated over the day, picks a handful worth watching and sends them to Telegram.
# The telegram plugin stays disabled so this session does not steal getUpdates.
set -uo pipefail
cd "$HOME/claude-home"
. "$HOME/claude-home/status/tools/claude-auth.sh"   # t1188: year token only if the login is dead
# Label this session's messages in the Sent log: the sender here is a model, so notify.sh
# cannot read a script name out of the process tree (t1121).
export NOOS_SENT_KIND="youtube-headless.sh"
# Prefix rules, never bare "Bash": RSS titles from 600 channels are foreign text, and an
# allowlist of everything turns a prompt injection into command execution (t1186).
# No cat/head/tail (they reach the .env files) and no Write/Edit: acceptEdits reopened
# the same injection through a file a trusted session later obeys (t1207).
claude -p "$(cat status/youtube-prompt.md)" \
  --settings "$HOME/claude-home/status/digest-settings.json" \
  --allowedTools "Bash(./notify.sh:*)" \
                 "Bash(.venv-voice/bin/python status/probes/youtube.py:*)" \
                 "Bash(date:*)" \
  --disallowedTools "Write" "Edit" "MultiEdit" "NotebookEdit"
status=$?
# As `exec`, a session that died left only a systemd status nobody watches, and the day's
# picks never arrived — worse here, because the session drains the probe first, so a death
# between the drain and the notify also loses what accumulated (t1316).
if [ "$status" -ne 0 ]; then
  ./notify.sh "⚠️ Відео за день не вийшли — headless-сесія завершилась із кодом $status."
fi
exit "$status"
