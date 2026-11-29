#!/usr/bin/env bash
# Run on the Pi (via deploy_i2c_server.sh) to (re)start i2c_net_server.py.
# Kept as its own file, invoked as `bash start_i2c_server.sh`, so the pkill
# below never sees its own invocation's command line — pkill -f matches
# against every process's full argv, and a one-liner SSH command embeds the
# entire script text (including the nohup line) into its own argv, causing
# self-kills.
set -e
cd ~/robodog

python3 -c "import smbus" 2>/dev/null || python3 -c "import smbus2" 2>/dev/null || sudo apt-get install -y python3-smbus

pkill -f "i2c_net_server.py" 2>/dev/null || true
sleep 0.3

nohup python3 i2c_net_server.py --token "$1" --port "$2" > i2c_net_server.log 2>&1 &
sleep 1
cat i2c_net_server.log
