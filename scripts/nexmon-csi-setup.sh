#!/usr/bin/env bash
set -euo pipefail
export PATH="/usr/sbin:/usr/local/sbin:$PATH"

if [ -r /etc/default/nexmon-csi-forward ]; then
  set -a
  . /etc/default/nexmon-csi-forward
  set +a
fi

NEXMON_ROOT=/home/rpi/nexmon
NEXMON_CSI=/home/rpi/nexmon/patches/bcm43455c0/7_45_189/nexmon_csi
MAKECSIPARAMS="$NEXMON_CSI/utils/makecsiparams/makecsiparams"

CHANNEL="${NEXMON_CSI_CHANNEL:-6/20}"
TX_MAC="${NEXMON_CSI_TX_MAC:-}"
FRAME_FILTER="${NEXMON_CSI_FRAME_FILTER:-}"



pkill wpa_supplicant 2>/dev/null || true
systemctl stop wpa_supplicant.service 2>/dev/null || true

if [ -f "$NEXMON_CSI/Makefile.rpi" ]; then
  nmcli dev disconnect "$IFACE" 2>/dev/null || true
  nmcli dev set "$IFACE" managed no 2>/dev/null || true
  nmcli radio wifi off 2>/dev/null || true
  rfkill unblock wifi 2>/dev/null || true
  export GIT_CONFIG_COUNT=2
  export GIT_CONFIG_KEY_0=safe.directory
  export GIT_CONFIG_VALUE_0="$NEXMON_CSI"
  export GIT_CONFIG_KEY_1=safe.directory
  export GIT_CONFIG_VALUE_1="$NEXMON_ROOT"
  (
    cd "$NEXMON_ROOT" && set +u && . ./setup_env.sh && set -u && cd "$NEXMON_CSI" \
      && make -f Makefile.rpi reload-full
  )
  unset GIT_CONFIG_COUNT GIT_CONFIG_KEY_0 GIT_CONFIG_VALUE_0 GIT_CONFIG_KEY_1 GIT_CONFIG_VALUE_1
else
  modprobe -r brcmfmac_wcc 2>/dev/null || true
  sleep 1
  modprobe brcmfmac_wcc 2>/dev/null || true
  sleep 2
  ifconfig "$IFACE" up
  iw dev "$IFACE" set power_save off
  nexutil -I"$IFACE" -s86 -i -v0
fi

rfkill unblock wifi 2>/dev/null || true
nmcli radio wifi on 2>/dev/null || true
nmcli dev set "$IFACE" managed yes 2>/dev/null || true
sleep 1

MCSP_ARGS="-c $CHANNEL -C 1 -N 1"
if [ -n "$TX_MAC" ]; then
  MCSP_ARGS="$MCSP_ARGS -m $TX_MAC"
fi
if [ -n "${FRAME_FILTER:-}" ]; then
  MCSP_ARGS="$MCSP_ARGS -b $FRAME_FILTER"
fi
PARAMS=$("$MAKECSIPARAMS" $MCSP_ARGS)

nexutil -I"$IFACE" -s500 -b -l34 -v"$PARAMS"

PHY=$(iw dev "$IFACE" info | awk '/wiphy/ {print "phy" $2}')
iw dev mon0 del 2>/dev/null || true
iw phy "$PHY" interface add mon0 type monitor 2>/dev/null || true
ip link set mon0 up 2>/dev/null || ifconfig mon0 up 2>/dev/null || true

nexutil -I"$IFACE" -m1
nexutil -I"$IFACE" -c1

ip addr add 10.10.10.11/24 dev "$IFACE" 2>/dev/null || true
