#!/usr/bin/env bash
# RoCE v2 point-to-point bandwidth / latency check with perftest.
#
# Usage:
#   server: DEV=rocep3s0 GID=3 bash code/bench_roce.sh server
#   client: DEV=rocep3s0 GID=3 HOST=192.168.20.11 bash code/bench_roce.sh client
#
# Env:
#   MODE=bw|lat     bw = ib_write_bw (default), lat = ib_write_lat
#   DURATION=300    seconds; only for MODE=bw (perftest -D)
#   DEV             RDMA device name (ls /sys/class/infiniband)
#   GID             RoCE v2 GID index (3 in this lab)
#   HOST            server address, client only
set -euo pipefail

role="${1:-}"
DEV="${DEV:-rocep3s0}"
GID="${GID:-3}"
MODE="${MODE:-bw}"
DURATION="${DURATION:-}"

case "$MODE" in
  bw)  cmd=(ib_write_bw -d "$DEV" -x "$GID" -F --report_gbits) ;;
  lat) cmd=(ib_write_lat -d "$DEV" -x "$GID" -F) ;;
  *)   echo "MODEL must be bw or lat" >&2; exit 2 ;;
esac
if [[ "$MODE" == "bw" && -n "$DURATION" ]]; then
  cmd+=(-D "$DURATION")
fi

case "$role" in
  server)
    echo "+ ${cmd[*]}" >&2
    exec "${cmd[@]}"
    ;;
  client)
    HOST="${HOST:-192.168.20.11}"
    echo "+ ${cmd[*]} $HOST" >&2
    exec "${cmd[@]}" "$HOST"
    ;;
  *)
    echo "usage: $0 server|client" >&2
    exit 2
    ;;
esac
