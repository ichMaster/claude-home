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
# The unit's TimeoutStartSec kill SIGTERMs the whole cgroup, and a trap-less bash died
# before the guard — worse here, because a drained probe dies with it (t1317).
on_term() {
  kill "${claude_pid:-}" 2>/dev/null
  ./notify.sh "⚠️ Відео за день не вийшли — headless-сесію зупинено ззовні (таймаут юніта або зупинка)."
  exit 143
}
trap on_term TERM INT
# The date is injected as data, never allowlisted as a tool: `date -f` reads the secret
# files line by line (t1376, the t1207 hole one entry over).
claude -p "Сьогодні $(date +%F)."$'\n'"$(cat status/youtube-prompt.md)" \
  --settings "$HOME/claude-home/status/digest-settings.json" \
  --allowedTools "Bash(./notify.sh:*)" \
                 "Bash(.venv-voice/bin/python status/probes/youtube.py:*)" \
  --disallowedTools "Write" "Edit" "MultiEdit" "NotebookEdit" &
claude_pid=$!
wait "$claude_pid"
status=$?
trap - TERM INT
# As `exec`, a session that died left only a systemd status nobody watches, and the day's
# picks never arrived — worse here, because the session drains the probe first, so a death
# between the drain and the notify also loses what accumulated (t1316).
if [ "$status" -ne 0 ]; then
  ./notify.sh "⚠️ Відео за день не вийшли — headless-сесія завершилась із кодом $status."
fi
exit "$status"
