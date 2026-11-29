#!/bin/bash
# calibrate.py ko zinda rakhta hai. Brownout, bus drop ya chup-chaap exit -
# teeno is build me ho chuke hain, aur har baar UI ka marna "control nahi
# hora" jaisa dikhta hai. Isliye mar jaye to 2 second me wapas.
cd /home/senpai/robodog
while true; do
  echo "--- starting $(date +%H:%M:%S) ---"
  ./.venv/bin/python -u calibrate.py
  echo "--- exited rc=$? at $(date +%H:%M:%S), 2s me restart ---"
  sleep 2
done
