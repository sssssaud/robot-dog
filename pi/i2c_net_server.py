#!/usr/bin/env python3
"""
I2C-over-IP server.

Runs on the Pi. Opens a real I2C bus (e.g. /dev/i2c-1) and exposes it to the
network over a newline-delimited JSON protocol, so a remote machine can issue
the same read/write calls it would issue locally.

First line a client sends must be {"token": "..."} matching --token, or the
connection is closed. Every subsequent line is a request:

  {"op": "scan", "bus": 1}
  {"op": "read_byte_data", "bus": 1, "addr": 64, "reg": 0}
  {"op": "write_byte_data", "bus": 1, "addr": 64, "reg": 0, "value": 17}
  {"op": "read_i2c_block_data", "bus": 1, "addr": 64, "reg": 0, "length": 16}
  {"op": "write_i2c_block_data", "bus": 1, "addr": 64, "reg": 6, "data": [0,0,0,16]}

and the server replies with one JSON line: {"ok": true, "result": ...} or
{"ok": false, "error": "..."}.
"""
import argparse
import json
import socketserver
import threading

try:
    import smbus
except ImportError:
    import smbus2 as smbus

_bus_lock = threading.Lock()
_buses = {}


def get_bus(n):
    with _bus_lock:
        if n not in _buses:
            _buses[n] = smbus.SMBus(n)
        return _buses[n]


def handle_op(req):
    op = req["op"]
    bus = get_bus(req.get("bus", 1))

    if op == "scan":
        found = []
        for addr in range(0x03, 0x78):
            try:
                bus.read_byte(addr)
                found.append(addr)
            except OSError:
                pass
        return found

    addr = req["addr"]
    if op == "read_byte":
        return bus.read_byte(addr)
    if op == "write_byte":
        bus.write_byte(addr, req["value"])
        return None
    if op == "read_byte_data":
        return bus.read_byte_data(addr, req["reg"])
    if op == "write_byte_data":
        bus.write_byte_data(addr, req["reg"], req["value"])
        return None
    if op == "read_word_data":
        return bus.read_word_data(addr, req["reg"])
    if op == "write_word_data":
        bus.write_word_data(addr, req["reg"], req["value"])
        return None
    if op == "read_i2c_block_data":
        return bus.read_i2c_block_data(addr, req["reg"], req.get("length", 32))
    if op == "write_i2c_block_data":
        bus.write_i2c_block_data(addr, req["reg"], req["data"])
        return None
    raise ValueError(f"unknown op {op!r}")


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        auth_line = self.rfile.readline()
        try:
            auth = json.loads(auth_line)
        except Exception:
            return
        if auth.get("token") != self.server.token:
            self.wfile.write((json.dumps({"ok": False, "error": "bad token"}) + "\n").encode())
            return
        self.wfile.write((json.dumps({"ok": True, "result": "authenticated"}) + "\n").encode())

        for line in self.rfile:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
                result = handle_op(req)
                resp = {"ok": True, "result": result}
            except Exception as e:
                resp = {"ok": False, "error": str(e)}
            self.wfile.write((json.dumps(resp) + "\n").encode())
            self.wfile.flush()


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    p = argparse.ArgumentParser(description="I2C-over-IP server")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8899)
    p.add_argument("--token", required=True, help="shared secret clients must present")
    args = p.parse_args()

    srv = Server((args.host, args.port), Handler)
    srv.token = args.token
    print(f"i2c-net-server listening on {args.host}:{args.port}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
