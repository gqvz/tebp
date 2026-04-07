#!/usr/bin/env bash
set -euo pipefail
export PATH="/usr/sbin:/usr/local/sbin:/usr/bin:/bin:$PATH"

if [ -r /etc/default/nexmon-csi-forward ]; then
  set -a
  . /etc/default/nexmon-csi-forward
  set +a
fi

IFACE="${NEXMON_CSI_IFACE:-wlan0}"
CHANNEL="${NEXMON_CSI_CHANNEL:-6/20}"
TX_MAC="${NEXMON_CSI_TX_MAC:-}"
FRAME_FILTER="${NEXMON_CSI_FRAME_FILTER:-}"

if [ ! -e "/sys/class/net/${IFACE}" ]; then
  exit 0
fi

sleep "${NEXMON_CSI_REAPPLY_DELAY:-2}"

MCSP_ARGS=(-c "$CHANNEL" -C 1 -N 1)
if [ -n "$TX_MAC" ]; then
  MCSP_ARGS+=(-m $TX_MAC)
fi
if [ -n "${FRAME_FILTER:-}" ]; then
  MCSP_ARGS+=(-b "$FRAME_FILTER")
fi

if ! command -v makecsiparams >/dev/null 2>&1 || ! command -v nexutil >/dev/null 2>&1; then
  exit 1
fi

PARAMS=$(makecsiparams "${MCSP_ARGS[@]}")
nexutil -I"$IFACE" -s500 -b -l34 -v"$PARAMS"
nexutil -I"$IFACE" -c1
nexutil -I"$IFACE" -m1

PHY=$(iw dev "$IFACE" info | awk '/wiphy/ {print "phy" $2}')
iw dev mon0 del 2>/dev/null || true
iw phy "$PHY" interface add mon0 type monitor 2>/dev/null || true
ip link set mon0 up 2>/dev/null || true
ip link set "$IFACE" up 2>/dev/null || true


