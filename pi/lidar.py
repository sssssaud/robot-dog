#!/usr/bin/env python3
"""YDLIDAR X2 / X2L reader.  Works on the laptop and on the Pi - pure pyserial.

    python lidar.py              # 4 s health report + top-down map
    python lidar.py --seconds 10
    python lidar.py --port /dev/ttyUSB1

The scanner arrives as a CP2102 USB-UART bridge on /dev/ttyUSB*, streaming
BINARY frames at 115200. It is not text: read it with a terminal and you get
what looks exactly like line noise. The giveaway is the 0xAA 0x55 header.
Protocol per the X2 dev manual.

Packet: AA 55 | CT | LSN | FSA(2) | LSA(2) | CS(2) | Si(2) x LSN
  angle    = (FSA>>1)/64 deg, interpolated to (LSA>>1)/64 across the samples
  distance = Si/4 mm, 0 = no return
  CS       = XOR of every 16-bit field except itself (XOR, so order is moot)
"""
import math, time

def parse(buf):
    pts, st = [], {"pkts": 0, "bad_cs": 0, "starts": 0, "samples": 0, "hits": 0}
    i, n = 0, len(buf)
    while i + 10 <= n:
        if buf[i] != 0xAA or buf[i + 1] != 0x55:
            i += 1
            continue
        ct, lsn = buf[i + 2], buf[i + 3]
        fsa = buf[i + 4] | buf[i + 5] << 8
        lsa = buf[i + 6] | buf[i + 7] << 8
        cs = buf[i + 8] | buf[i + 9] << 8
        need = 10 + 2 * lsn
        if i + need > n:
            break
        sv = [buf[i + 10 + 2 * k] | buf[i + 11 + 2 * k] << 8 for k in range(lsn)]
        x = 0x55AA ^ ((lsn << 8) | ct) ^ fsa ^ lsa
        for v in sv:
            x ^= v
        st["pkts"] += 1
        st["samples"] += lsn
        if ct & 1:
            st["starts"] += 1
        if x != cs:
            st["bad_cs"] += 1
            i += need
            continue
        a0, a1 = (fsa >> 1) / 64.0, (lsa >> 1) / 64.0
        diff = (a1 - a0) % 360.0
        for k, v in enumerate(sv):
            d = v / 4.0
            a = a0 + (diff * k / (lsn - 1) if lsn > 1 else 0.0)
            if d > 0:
                a += math.degrees(math.atan(21.8 * (155.3 - d) / (155.3 * d)))
                st["hits"] += 1
            pts.append((a % 360.0, d))
        i += need
    return pts, st


def grab(port="/dev/ttyUSB0", seconds=3.0, baud=115200, dtr=False, rts=False):
    import serial
    with serial.Serial(port, baud, timeout=0.2) as s:
        s.dtr, s.rts = dtr, rts
        time.sleep(0.4)
        s.reset_input_buffer()
        buf = bytearray()
        t0 = time.monotonic()
        while time.monotonic() - t0 < seconds:
            buf += s.read(max(1, s.in_waiting))
    return bytes(buf)


# ------------------------------------------------------------------- report

def health(buf, elapsed):
    """Parse a capture and return (points, stats dict) with derived rates."""
    pts, st = parse(buf)
    st["elapsed"] = elapsed
    st["ok"] = st["pkts"] - st["bad_cs"]
    st["samples_per_s"] = st["samples"] / elapsed if elapsed else 0.0
    st["hz"] = st["starts"] / elapsed if elapsed else 0.0
    st["pts_per_rev"] = st["samples"] / st["starts"] if st["starts"] else 0.0
    return pts, st


def sectors(pts, n=36):
    """Nearest return per sector, in mm. None where nothing came back."""
    buckets = [[] for _ in range(n)]
    for a, d in pts:
        if d > 0:
            buckets[int(a / (360.0 / n)) % n].append(d)
        
    return [min(b) if b else None for b in buckets]


def ascii_map(pts, w=61, h=31, mm_per_cell=80.0):
    """Top-down view. Rows are squashed 2:1 so a terminal cell reads square."""
    g = [[" "] * w for _ in range(h)]
    for a, d in pts:
        if d <= 0:
            continue
        r = math.radians(a)
        x = int(round(w // 2 + d * math.sin(r) / mm_per_cell))
        y = int(round(h // 2 - d * math.cos(r) / mm_per_cell / 2))
        if 0 <= x < w and 0 <= y < h:
            g[y][x] = "#"
    g[h // 2][w // 2] = "L"
    bar = "  +" + "-" * w + "+"
    return "\n".join([bar] + ["  |" + "".join(r) + "|" for r in g] + [bar])


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", default="/dev/ttyUSB0")
    ap.add_argument("--seconds", type=float, default=4.0)
    a = ap.parse_args()

    t0 = time.monotonic()
    buf = grab(a.port, a.seconds)
    pts, st = health(buf, time.monotonic() - t0)
    if not st["pkts"]:
        raise SystemExit(f"no YDLIDAR frames on {a.port} - got {len(buf)} bytes. "
                         "Wrong port, or it is not powered/spinning.")

    print(f"  packets      {st['pkts']}   checksum OK {st['ok']} "
          f"({100 * st['ok'] / st['pkts']:.1f}%)")
    print(f"  samples      {st['samples']}  ({st['samples_per_s']:.0f}/s)")
    print(f"  revolutions  {st['starts']}  ({st['hz']:.1f} Hz, "
          f"{st['pts_per_rev']:.0f} pts/rev)")
    print(f"  returns      {st['hits']}/{st['samples']} "
          f"({100 * st['hits'] / st['samples']:.0f}% of beams hit something)")
    # The X2 spins at ~7 Hz. Slow means the motor is starved, and a starved
    # scanner also loses range - both show up as a scan that looks "fine".
    if st["hz"] and st["hz"] < 5.0:
        print(f"  !! {st['hz']:.1f} Hz is well under the X2's ~7 Hz. Check the 5 V "
              "supply and the adapter's M_CTR pin.")
    d = sorted(x[1] for x in pts if x[1] > 0)
    if d:
        print(f"  distance mm  min {d[0]:.0f}  median {d[len(d) // 2]:.0f}  "
              f"max {d[-1]:.0f}")
    print()
    print(ascii_map(pts))
    print(f"  L = lidar . # = a return . half-width "
          f"{61 // 2 * 80.0 / 10:.0f} cm")


if __name__ == "__main__":
    main()
