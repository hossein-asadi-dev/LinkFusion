#!/bin/sh
set -eu
if [ "$#" -gt 0 ]; then
  [ "$#" -eq 1 ] && [ "${#1}" -eq 64 ] || exit 2
  case "$1" in *[!0-9a-f]*) exit 2 ;; esac
  export LINKFUSION_KEY_ID="$1"
fi
case "${SSH_ORIGINAL_COMMAND-}" in
  [1-8]) set -- "$SSH_ORIGINAL_COMMAND" ;;
  [1-8]' --relay-test') set -- "${SSH_ORIGINAL_COMMAND%% *}" --relay-test ;;
  *) exit 2 ;;
esac
export LINKFUSION_ALLOW_TEST=1 LINKFUSION_UDP_PORT="${LINKFUSION_UDP_PORT:-42002}" LINKFUSION_BENCH=0
exec nice -n 12 /opt/linkfusion/venv/bin/python -Bu /opt/linkfusion/udp.py "$@"
