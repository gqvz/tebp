#!/usr/bin/env bash
# Nexmon CSI on Raspberry Pi — aligned with:
#   - https://github.com/seemoo-lab/nexmon_csi/blob/master/README.md (bcm43455c0: mon0 + wlan0 capture)
#   - https://github.com/seemoo-lab/nexmon_csi/discussions/395 (Makefile.rpi: unmanage, reload-full; nexutil USE_VENDOR_CMD=1)
#
# Prerequisites on the Pi (once):
#   cd ~/nexmon/utilities/nexutil && sudo make install USE_VENDOR_CMD=1
#   sudo setcap cap_net_admin+ep /usr/bin/nexutil
#
# CSI UDP is still received on wlan0 (FAQ); mon0 is required by upstream for bcm43455c0 extraction path.
set -euo pipefail
export PATH="/usr/sbin:/usr/local/sbin:$PATH"

if [ -r /etc/default/nexmon-csi-forward ]; then
  set -a
  # shellcheck disable=SC1091
  . /etc/default/nexmon-csi-forward
  set +a
fi

NEXMON_ROOT=/home/rpi/nexmon
NEXMON_CSI=/home/rpi/nexmon/patches/bcm43455c0/7_45_189/nexmon_csi
MAKECSIPARAMS="$NEXMON_CSI/utils/makecsiparams/makecsiparams"

CHANNEL="${NEXMON_CSI_CHANNEL:-6/20}"
TX_MAC="${NEXMON_CSI_TX_MAC:-}"
FRAME_FILTER="${NEXMON_CSI_FRAME_FILTER:-}"

NEXMON_CSI_JOIN_AP="${NEXMON_CSI_JOIN_AP:-1}"
NEXMON_CSI_AP_SSID="${NEXMON_CSI_AP_SSID:-tebp-csi-tx}"
NEXMON_CSI_AP_PASS="${NEXMON_CSI_AP_PASS:-tebp12345}"
NEXMON_CSI_AP_BSSID="${NEXMON_CSI_AP_BSSID:-78:42:1c:6c:eb:e5}"
# After joining ESP32 SoftAP, flood small ICMP to AP to generate continuous frames (README: "traffic is required").
NEXMON_CSI_PING_TARGET="${NEXMON_CSI_PING_TARGET:-192.168.4.1}"
NEXMON_CSI_PING_INTERVAL="${NEXMON_CSI_PING_INTERVAL:-0.05}"

IFACE=wlan0

stop_ping() {
  if [ -f /run/nexmon-csi-ping.pid ]; then
    kill "$(cat /run/nexmon-csi-ping.pid)" 2>/dev/null || true
    rm -f /run/nexmon-csi-ping.pid
  fi
}
stop_ping

echo "[nexmon-csi] Stopping wpa_supplicant (README bcm43455c0)..."
pkill wpa_supplicant 2>/dev/null || true
systemctl stop wpa_supplicant.service 2>/dev/null || true

if [ -f "$NEXMON_CSI/Makefile.rpi" ]; then
  echo "[nexmon-csi] NM unmanage (discussion #395) + make reload-full..."
  # Makefile `unmanage` fails if wlan0 is already down — mirror its intent with `|| true`.
  nmcli dev disconnect "$IFACE" 2>/dev/null || true
  nmcli dev set "$IFACE" managed no 2>/dev/null || true
  nmcli radio wifi off 2>/dev/null || true
  rfkill unblock wifi 2>/dev/null || true
  # systemd runs as root; Makefile invokes git — avoid "dubious ownership" without relying on /root/.gitconfig.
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
  echo "[nexmon-csi] WARN: Makefile.rpi missing — modprobe fallback"
  modprobe -r brcmfmac_wcc 2>/dev/null || true
  sleep 1
  modprobe brcmfmac_wcc 2>/dev/null || true
  sleep 2
  ifconfig "$IFACE" up
  iw dev "$IFACE" set power_save off
  nexutil -I"$IFACE" -s86 -i -v0
fi

# NM back: unmanage leaves wlan0 unmanaged / radio toggled; need radio on + managed for optional WPA join.
echo "[nexmon-csi] Re-enabling NetworkManager on $IFACE..."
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
echo "[nexmon-csi] makecsiparams ($CHANNEL, mac=${TX_MAC:-none})..."
PARAMS=$("$MAKECSIPARAMS" $MCSP_ARGS)
echo "[nexmon-csi] PARAMS=$PARAMS"

echo "[nexmon-csi] nexutil iovar 500 (CSI extractor)..."
nexutil -I"$IFACE" -s500 -b -l34 -v"$PARAMS"

# Official README bcm43455c0: create mon0 type monitor (CSI still read on wlan0 UDP 5500).
echo "[nexmon-csi] Creating mon0 (README bcm43455c0)..."
PHY=$(iw dev "$IFACE" info | awk '/wiphy/ {print "phy" $2}')
iw dev mon0 del 2>/dev/null || true
iw phy "$PHY" interface add mon0 type monitor 2>/dev/null || true
ip link set mon0 up 2>/dev/null || ifconfig mon0 up 2>/dev/null || true

echo "[nexmon-csi] Monitor + scan suppress (NM scans destroy rate; see project notes)..."
nexutil -I"$IFACE" -m1
nexutil -I"$IFACE" -c1
echo "[nexmon-csi] monitor=$(nexutil -I"$IFACE" -m) scansuppress=$(nexutil -I"$IFACE" -c)"

ip addr add 10.10.10.11/24 dev "$IFACE" 2>/dev/null || true
echo "[nexmon-csi] chanspec $(nexutil -I"$IFACE" -k)"

if [ "$NEXMON_CSI_JOIN_AP" = "1" ]; then
  echo "[nexmon-csi] Joining WPA2 AP '$NEXMON_CSI_AP_SSID' for dense bidirectional traffic..."
  nmcli connection delete tebp-csi-sta 2>/dev/null || true
  _join_out=""
  _joined=0
  for _try in 1 2 3 4 5 6; do
    nmcli dev wifi rescan 2>/dev/null || true
    sleep 2
    if _join_out=$(nmcli -w 45 device wifi connect "$NEXMON_CSI_AP_SSID" password "$NEXMON_CSI_AP_PASS" \
      ifname "$IFACE" name tebp-csi-sta bssid "$NEXMON_CSI_AP_BSSID" 2>&1); then
      _joined=1
      break
    fi
    echo "[nexmon-csi] join attempt $_try: ${_join_out:-<no output>}"
  done
  if [ "$_joined" = 1 ]; then
    sleep 2
    echo "[nexmon-csi] Joined. wlan0: $(nmcli -t -f GENERAL.STATE,GENERAL.CONNECTION device show "$IFACE" 2>/dev/null | tr '\n' ' ')"
    # Re-assert CSI + suppress after association (stack-dependent).
    nexutil -I"$IFACE" -s500 -b -l34 -v"$PARAMS"
    nexutil -I"$IFACE" -m1
    nexutil -I"$IFACE" -c1
    echo "[nexmon-csi] Background ping $NEXMON_CSI_PING_TARGET interval ${NEXMON_CSI_PING_INTERVAL}s"
    ping -n -q -i "$NEXMON_CSI_PING_INTERVAL" "$NEXMON_CSI_PING_TARGET" >/dev/null 2>&1 &
    echo $! >/run/nexmon-csi-ping.pid
  else
    echo "[nexmon-csi] WARN: join failed (ESP32 off or wrong BSSID/PSK). CSI still works if other Wi-Fi traffic exists on $CHANNEL."
    echo "[nexmon-csi] nmcli (last): ${_join_out:-<no output>}"
    echo "[nexmon-csi] nmcli dev wifi (first 12):"
    nmcli -t -f SSID,BSSID,CHAN,SIGNAL dev wifi 2>/dev/null | head -12 || true
  fi
fi

echo "[nexmon-csi] Done. Capture: tcpdump -i $IFACE dst port 5500 (see nexmon_csi README)."
