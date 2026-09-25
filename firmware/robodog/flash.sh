#!/usr/bin/env bash
# Compile + upload robodog.ino to the Arduino Mega. Auto-finds the port.
set -euo pipefail
cd "$(dirname "$0")"
CLI="${CLI:-$HOME/.local/bin/arduino-cli}"
FQBN=arduino:avr:mega

PORT="${1:-$(ls /dev/ttyACM* /dev/ttyUSB* 2>/dev/null | head -1 || true)}"
if [ -z "$PORT" ]; then
  echo "ERROR: koi serial port nahi mila. Mega ko USB se connect karo." >&2
  exit 1
fi
echo ">> port: $PORT"

if [ ! -r "$PORT" ] || [ ! -w "$PORT" ]; then
  echo "ERROR: $PORT pe permission nahi. Ye chalao, phir logout/login:" >&2
  echo "  sudo usermod -aG $(stat -c %G "$PORT") $USER" >&2
  exit 1
fi

"$CLI" compile --fqbn "$FQBN" . 
"$CLI" upload  --fqbn "$FQBN" -p "$PORT" .
echo
echo ">> uploaded. Serial monitor kholo @115200 :"
echo "   $CLI monitor -p $PORT --config baudrate=115200"
