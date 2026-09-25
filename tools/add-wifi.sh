#!/usr/bin/env bash
# Add a wifi network to the Pi's SD card, the way Pi OS Bookworm/Trixie
# actually reads it: a NetworkManager keyfile.
#
# bootfs/wpa_supplicant.conf is NOT read any more - that was Bullseye and
# earlier. Editing it looks like it worked and silently does nothing, which
# is exactly how you end up at a demo with a Pi that never joins the network.
#
#   sudo tools/add-wifi.sh "HotspotName" "hotspot-password"
set -euo pipefail

# Find the card by its mountpoint, not by whose name is in the path: under
# pkexec there is no SUDO_USER and $USER is root, so a hardcoded /run/media/$USER
# path resolves to nothing and the script dies claiming the card is missing.
ROOT=$(findmnt -rno TARGET /dev/sda2 2>/dev/null || true)
[[ -n ${ROOT:-} ]] || ROOT=$(compgen -G "/run/media/*/rootfs" | head -1 || true)
[[ -n ${ROOT:-} ]] || ROOT=$(compgen -G "/media/*/rootfs" | head -1 || true)
SSID=${1:-}
PSK=${2:-}

die() { echo "ERROR: $*" >&2; exit 1; }

[[ $EUID -eq 0 ]]      || die "run me with sudo."
[[ -n $SSID ]]         || die 'usage: sudo tools/add-wifi.sh "SSID" "password"'
[[ -n $PSK ]]          || die 'usage: sudo tools/add-wifi.sh "SSID" "password"'
(( ${#PSK} >= 8 ))     || die "a WPA password is at least 8 characters; got ${#PSK}."
[[ -d ${ROOT:-}/etc ]] || die "SD card rootfs not mounted (looked for a mounted *rootfs*). Plug the card in first."

DIR=$ROOT/etc/NetworkManager/system-connections
[[ -d $DIR ]] || die "$DIR missing - is this really a Pi OS card?"

# One file per SSID, named after it. Re-running replaces cleanly instead of
# leaving two connections fighting over the same network.
SAFE=${SSID//[^A-Za-z0-9._-]/_}
FILE=$DIR/$SAFE.nmconnection

cat > "$FILE" <<CONF
[connection]
id=$SSID
uuid=$(cat /proc/sys/kernel/random/uuid)
type=wifi
autoconnect=true
autoconnect-priority=100

[wifi]
mode=infrastructure
ssid=$SSID

[wifi-security]
key-mgmt=wpa-psk
psk=$PSK

[ipv4]
method=auto

[ipv6]
addr-gen-mode=default
method=auto

[proxy]
CONF

# NetworkManager REFUSES to load a keyfile that anyone but root can read,
# and says so only in the journal. Wrong mode here = silent no-network.
chown root:root "$FILE"
chmod 600 "$FILE"

touch "$(dirname "$ROOT")/bootfs/ssh" 2>/dev/null || true   # harmless if ssh is already on

echo "OK: wrote $FILE (root:root 600)"
echo "    priority 100, so it wins over the college wifi."
echo
echo "now: umount the card, put it back in the Pi, power on,"
echo "     join the SAME hotspot from this laptop, then:  ssh senpai@robodawg.local"
