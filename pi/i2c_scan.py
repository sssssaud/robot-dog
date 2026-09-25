#!/usr/bin/env python3
"""
i2c_scan.py  -  scan the I2C bus and report what's connected.

Run once:     uv run python i2c_scan.py
Watch live:   uv run python i2c_scan.py --watch   (rescans every second; Ctrl+C to stop)

Uses the same board + busio stack as main.py, so if main.py works, this works.
"""

import sys
import time

try:
    import board
    import busio
except ImportError:
    raise SystemExit(
        "Hardware libraries not found.\n"
        "Run:  uv add adafruit-circuitpython-servokit adafruit-circuitpython-bno08x"
    )

# Addresses we expect on THIS robot, plus a few common extras for reference.
KNOWN = {
    0x3C: "SSD1306 OLED #1",
    0x3D: "SSD1306 OLED #2",
    0x40: "PCA9685 servo driver",
    0x41: "PCA9685 (alt address)",
    0x4A: "BNO080 / BNO085 IMU (alt)",
    0x4B: "BNO080 / BNO085 IMU",
    0x68: "MPU-6050 / common IMU / RTC",
    0x70: "TCA9548A I2C multiplexer",
    0x76: "BMP / BME280 sensor",
    0x77: "BMP / BME280 sensor (alt)",
    0x28: "BNO055" 
}

# What the robot needs to function.
REQUIRED = {0x40: "PCA9685 (servos)"}


def open_bus():
    try:
        return busio.I2C(board.SCL, board.SDA)
    except Exception as e:
        raise SystemExit(
            f"Could not open the I2C bus: {e}\n"
            "  - Enable I2C:  sudo raspi-config  ->  Interface Options  ->  I2C\n"
            "  - Add yourself to the group:  sudo usermod -aG i2c $USER   (then log out/in)"
        )


def scan(i2c):
    while not i2c.try_lock():
        pass
    try:
        return i2c.scan()
    finally:
        i2c.unlock()


def report(addrs):
    if not addrs:
        print("No devices found.")
        print("  Check: SDA/SCL not swapped, 3.3V to VCC, shared ground,")
        print("         pull-ups present, and each board actually powered.")
        return

    print(f"Found {len(addrs)} device(s):\n")
    print(f"  {'ADDR':<6}{'DEC':<5}LIKELY DEVICE")
    print(f"  {'-' * 4}  {'-' * 3}  {'-' * 22}")
    for a in addrs:
        print(f"  0x{a:02X}  {a:<4} {KNOWN.get(a, 'unknown device')}")

    print()
    for addr, label in REQUIRED.items():
        print(f"  {label}: {'OK' if addr in addrs else 'MISSING — robot will not move'}")


def main():
    watch = "--watch" in sys.argv or "-w" in sys.argv
    i2c = open_bus()
    print("Scanning I2C bus (SDA = pin 3, SCL = pin 5)...\n")

    if not watch:
        report(scan(i2c))
        return

    print("Watch mode — rescanning every second. Plug a device in to see it appear.")
    print("Press Ctrl+C to stop.\n")
    try:
        while True:
            print("=" * 40)
            report(scan(i2c))
            print()
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nstopped.")


if __name__ == "__main__":
    main()