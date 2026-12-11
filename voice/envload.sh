# Literal KEY=value loader for an env file — sourced with the file as its argument:
#   . "$HOME/claude-home/voice/envload.sh" "$cfg"
# Parsed literally, never sourced as code: a malformed line costs that line, not the
# channel (2026-10-30 a sourced line with angle brackets took down the telegram env;
# the voice scripts kept the same hazard until t1339), and a $(…) in a value is data,
# not a command (t1303). An optional `export ` prefix and one pair of matching
# surrounding quotes are tolerated — the shapes sourcing used to accept, and what
# status/tools/voice_api.py already reads from the same file.
while IFS= read -r _el_line || [ -n "$_el_line" ]; do
  _el_line="${_el_line#"${_el_line%%[![:space:]]*}"}"
  _el_line="${_el_line#export }"
  if [[ "$_el_line" =~ ^([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=(.*)$ ]]; then
    _el_v="${BASH_REMATCH[2]}"
    _el_v="${_el_v#"${_el_v%%[![:space:]]*}"}"; _el_v="${_el_v%"${_el_v##*[![:space:]]}"}"
    if [ "${#_el_v}" -ge 2 ] && { [[ "$_el_v" == \"*\" ]] || [[ "$_el_v" == \'*\' ]]; }; then
      _el_v="${_el_v:1:${#_el_v}-2}"
    fi
    export "${BASH_REMATCH[1]}=$_el_v"
  fi
done < "$1"
unset _el_line _el_v
