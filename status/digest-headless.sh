#!/usr/bin/env bash
# Digest produced by a separate headless Claude Code session.
# Disable ONLY the telegram plugin (status/digest-settings.json), not MCP as a whole:
# otherwise the second session hijacks getUpdates and the main one loses incoming
# messages (2026-10-17). The claude.ai connectors stay, and that is how the digest
# sees Gmail and Calendar.
set -uo pipefail
cd "$HOME/claude-home"
. "$HOME/claude-home/status/tools/claude-auth.sh"   # t1188: year token only if the login is dead
# Label this session's messages in the Sent log: the sender here is a model, so notify.sh
# cannot read a script name out of the process tree (t1121).
export NOOS_SENT_KIND="digest-headless.sh"
# The timer fires at 08:03 and 20:03 with no argument, so the part comes from the clock —
# the unit used to hardcode вечірній and the designed morning digest never ran (t1203).
# An explicit argument still wins: the /digest command passes the part by hand.
# NOOS_DIGEST_HOUR pins the hour in tests.
part="${1:-}"
if [ -z "$part" ]; then
  . "$HOME/claude-home/config.sh"
  until_h=$(NOOS_PYTHON="$HOME/claude-home/.venv-voice/bin/python" conf digest.morning_until_hour)
  hour=$((10#${NOOS_DIGEST_HOUR:-$(date +%H)}))
  if [ "$hour" -lt "${until_h:-14}" ]; then part="ранковий"; else part="вечірній"; fi
fi
# Bash rules name command prefixes, never bare "Bash": this session reads inbound mail —
# text anyone on the internet can write — and an allowlist of everything turns a prompt
# injection into arbitrary command execution (t1186). Only what the prompt prescribes;
# no bare python (-c would be arbitrary code again). No cat/head/tail — they reach the
# .env files — and no Write/Edit: acceptEdits reopened the same injection one step
# removed, through a file a trusted session later obeys (t1207).
# The prompt is rendered by status/tools/digest_prompt.py: the part of the day plus the
# probe and section lists from the config, so a source is muted in config.local.json rather
# than by editing a committed prompt (t1260).
if ! prompt=$(.venv-voice/bin/python status/tools/digest_prompt.py "$part"); then
  ./notify.sh "⚠️ Дайджест ($part) не вийшов — не вдалося зібрати промпт."
  exit 1
fi
# The date arrives as data computed here, not as an allowlisted `date` the injected
# session could point at a file: `date -f .env.telegram` prints every secret line
# verbatim, the same hole cat/head/tail were removed for (t1376, t1207).
prompt="Сьогодні $(date +%F)."$'\n'"$prompt"
# The unit's TimeoutStartSec kill SIGTERMs the whole cgroup, and a trap-less bash died
# before reaching the guard below — the exact mode t1316's comment promised to cover
# (t1317). claude runs in the background so `wait` is interruptible and the trap can
# still notify; TimeoutStopSec (90 s) leaves it time.
on_term() {
  kill "${claude_pid:-}" 2>/dev/null
  ./notify.sh "⚠️ Дайджест ($part) не вийшов — headless-сесію зупинено ззовні (таймаут юніта або зупинка)."
  exit 143
}
trap on_term TERM INT
claude -p "$prompt" \
  --settings "$HOME/claude-home/status/digest-settings.json" \
  --allowedTools "Bash(./status/run.sh:*)" "Bash(./notify.sh:*)" \
                 "Bash(.venv-voice/bin/python status/candidates.py:*)" \
                 "Bash(.venv-voice/bin/python status/tools/news_seen.py:*)" \
                 "Bash(.venv-voice/bin/python tasks/store.py list:*)" \
                 "mcp__claude_ai_Gmail__search_threads" \
                 "mcp__claude_ai_Google_Calendar__list_events" \
                 "mcp__claude_ai_Google_Calendar__list_calendars" \
  --disallowedTools "Write" "Edit" "MultiEdit" "NotebookEdit" &
claude_pid=$!
wait "$claude_pid"
status=$?
trap - TERM INT
# As `exec`, a session that died — API overload, a dead login, the unit's timeout kill —
# left only a systemd status nobody watches, and the digest simply never arrived (t1316;
# the same silent-failure class as changes-send t1234 and send.sh t1294).
if [ "$status" -ne 0 ]; then
  ./notify.sh "⚠️ Дайджест ($part) не вийшов — headless-сесія завершилась із кодом $status."
fi
exit "$status"
