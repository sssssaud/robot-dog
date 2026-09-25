#!/usr/bin/env python3
"""
web_ui.py  –  Kawaii web control panel for RoboDog

Run (normal):  uv run web_ui.py
Run (test):    uv run web_ui.py test   ← skips hardware, uses mock data
Opens:         http://<pi-ip>:8000

Extra deps:    uv add 'fastapi' 'uvicorn[standard]'
"""

import asyncio
import json
import math
import sys
import time
import threading
from pathlib import Path
from typing import Set

try:
    from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles
    import uvicorn
except ImportError:
    raise SystemExit("Run: uv add 'fastapi' 'uvicorn[standard]'")

TEST_MODE = "test" in sys.argv[1:]
TEMPLATES  = Path(__file__).parent / "templates"
STATIC     = Path(__file__).parent / "static"
LOGS       = Path(__file__).parent / "logs"


# ── Hardware or mock ──────────────────────────────────────────────────────────
if TEST_MODE:
    print("🧪  TEST MODE — no hardware attached, using mock dog")

    from display import DisplayManager

    class _Dog:
        current_angle: list = [90] * 12
        imu_ready: bool = False
        current_pose: str = "idle"
        display = DisplayManager(state_fn=lambda: {})  # mode only; never .start()ed

        @staticmethod
        def read_roll_pitch():
            return None                           # test mode fakes IMU in the loop

        @staticmethod
        def set_pose(name: str) -> None:
            _Dog.current_pose = name
            _Dog.display.cheer()

        @staticmethod
        def set_servo(ch: int, angle: int) -> None:
            _Dog.current_angle[ch] = max(0, min(180, angle))

        @staticmethod
        def _animate(target: list, steps: int = 30, delay: float = 0.035) -> None:
            start = list(_Dog.current_angle)
            for s in range(1, steps + 1):
                t = s / steps
                for i in range(12):
                    _Dog.current_angle[i] = int(start[i] + (target[i] - start[i]) * t)
                time.sleep(delay)

        @staticmethod
        def stand_up() -> None:
            _Dog._animate([90] * 12)

        @staticmethod
        def sit_down() -> None:
            t = [90] * 12
            t[1], t[4] = 80, 80      # front uppers
            t[7], t[10] = 140, 140   # back uppers
            _Dog._animate(t)

        @staticmethod
        def move_to_pose(target: list, duration_s: float = 2.0, steps: int = 60) -> None:
            _Dog._animate(target, steps=steps, delay=duration_s / steps)

        @staticmethod
        def _gait(direction: int = +1, turn: bool = False, steps: int = 2) -> None:
            import gait
            gait.walk(_Dog, steps, direction, turn, settle=0.5, log=lambda *a: None)

        @staticmethod
        def walk_forward() -> None: _Dog._gait(+1)

        @staticmethod
        def walk_back() -> None: _Dog._gait(-1)

        @staticmethod
        def turn_left() -> None: _Dog._gait(+1, turn=True)

        @staticmethod
        def turn_right() -> None: _Dog._gait(-1, turn=True)

        @staticmethod
        def forward_pose() -> None:
            t = [90] * 12
            t[0] = t[3] = t[6] = t[9] = 110
            _Dog._animate(t)

        @staticmethod
        def stay() -> None:
            pass

        @staticmethod
        def center_all() -> None:
            _Dog._animate([90] * 12)

        @staticmethod
        def relax() -> None:
            _Dog.current_pose = "relaxed"

        @staticmethod
        def sync_from_hardware() -> list:
            return list(_Dog.current_angle)

        @staticmethod
        def reload_calibration() -> dict:
            import calib
            return calib.load_calibration()

        @staticmethod
        def _gait(direction: int = 1, turn: bool = False, steps: int = 1) -> None:
            import gait
            gait.walk(_Dog, steps, direction, turn, log=lambda *a: None)

        @staticmethod
        def test_all() -> None:
            for ch in range(12):
                for a in list(range(90, 181, 4)) + list(range(180, -1, -4)) + list(range(0, 91, 4)):
                    _Dog.current_angle[ch] = a
                    time.sleep(0.008)
                _Dog.current_angle[ch] = 90

        @staticmethod
        def balance_loop() -> None:
            pass  # no-op in test mode

    dog = _Dog()

else:
    import main as dog
    # Do NOT move the legs just because a web server started. Pass "center" on
    # the command line if you actually want the startup sweep to 90.
    dog.setup(center="center" in sys.argv[1:])


# ── FastAPI app ───────────────────────────────────────────────────────────────
app = FastAPI(title="RoboDog")
_clients: Set[WebSocket] = set()


async def _broadcast(msg: dict) -> None:
    dead = set()
    # snapshot: a client disconnecting during the await below mutates _clients
    # (the /ws finally discards it), which used to kill _telemetry_loop outright
    for ws in list(_clients):
        try:
            await ws.send_json(msg)
        except Exception:
            dead.add(ws)
    _clients.difference_update(dead)


async def _telemetry_loop() -> None:
    t0 = asyncio.get_event_loop().time()
    while True:
        imu = None
        if TEST_MODE:
            t = asyncio.get_event_loop().time() - t0
            imu = {
                "roll":  round(math.sin(t * 0.4) * 20, 1),
                "pitch": round(math.cos(t * 0.25) * 12, 1),
            }
        else:
            try:
                rp = dog.read_roll_pitch()
            except Exception:
                rp = None                 # a flaky I2C read is not fatal
            if rp:
                imu = {"roll": round(rp[0], 1), "pitch": round(rp[1], 1)}

        try:
            await _broadcast({
                "type":     "status",
                "angles":   list(dog.current_angle),
                "imu":      imu,
                "busy":     _busy.is_set(),
                "testMode": TEST_MODE,
            })
        except Exception as exc:          # one bad frame must not end telemetry
            print(f"!! telemetry broadcast skipped: {exc!r}")
        await asyncio.sleep(0.05)


@app.on_event("startup")
async def _startup() -> None:
    asyncio.create_task(_telemetry_loop())


@app.websocket("/ws")
async def _ws(ws: WebSocket) -> None:
    await ws.accept()
    _clients.add(ws)
    try:
        while True:
            msg = await ws.receive_json()
            _dispatch(msg)
    except WebSocketDisconnect:
        pass
    finally:
        _clients.discard(ws)


_CMDS = {
    "walk":    dog.walk_forward,
    "back":    dog.walk_back,
    "turnl":   dog.turn_left,
    "turnr":   dog.turn_right,
    "stand":   dog.stand_up,
    "sit":     dog.sit_down,
    "forward": dog.forward_pose,
    "stay":    dog.stay,
    "center":  dog.center_all,
    "relax":   dog.relax,
    "sync":    dog.sync_from_hardware,
    "test":    dog.test_all,
    "balance": dog.balance_loop,
}


_GAIT = {"walk": (+1, False), "back": (-1, False),
         "turnl": (+1, True), "turnr": (-1, True)}
_busy = threading.Event()


def _abort() -> None:
    """Cut a running gait short. walk() still eases back to stance on its way
    out, so the dog never stops with a foot in the air."""
    try:
        import gait
        gait.ABORT.set()
    except Exception as exc:
        print(f"!! could not abort gait: {exc!r}")


def _run(fn) -> bool:
    """Run one motion at a time. Two threads interpolating different poses to
    the same 12 servos would interleave writes and fight the linkages."""
    if _busy.is_set():
        return False
    _busy.set()

    def body():
        try:
            fn()
        except Exception as exc:
            print(f"!! motion failed: {exc!r}")
        finally:
            _busy.clear()

    threading.Thread(target=body, daemon=True).start()
    return True


def _relax() -> None:
    """Abort, let the gait unwind, then cut PWM - relaxing while a gait thread
    is still writing would just be overwritten a frame later."""
    _abort()

    def body():
        for _ in range(80):          # ~4s, then cut anyway
            if not _busy.is_set():
                break
            time.sleep(0.05)
        dog.relax()

    threading.Thread(target=body, daemon=True).start()


def _dispatch(msg: dict) -> None:
    kind = msg.get("type")
    if kind == "servo":
        ch, angle = int(msg["channel"]), int(msg["angle"])
        dog.set_servo(ch, angle)
        dog.current_angle[ch] = angle
    elif kind == "command":
        cmd = msg.get("cmd", "")
        if cmd == "stop":                 # WASD key release / space bar
            _abort()
            return
        if cmd == "relax":
            _relax()
            return
        if cmd in _GAIT and hasattr(dog, "_gait"):
            d, turn = _GAIT[cmd]
            steps = max(1, min(int(msg.get("steps", 1)), 10))
            if hasattr(dog, "set_pose"):
                dog.set_pose(cmd)
            _run(lambda: dog._gait(d, turn, steps))
            return
        fn = _CMDS.get(cmd)
        if fn:
            if hasattr(dog, "set_pose"):
                dog.set_pose(cmd)         # update OLED pose name + happy eyes
            _run(fn)
    elif kind == "display":
        disp = getattr(dog, "display", None)
        if disp:
            mode = msg.get("mode")
            disp.set_mode(mode) if mode else disp.toggle()


@app.get("/")
async def _index() -> FileResponse:
    return FileResponse(TEMPLATES / "index.html")


@app.get("/twin")
async def _twin() -> FileResponse:
    """3D digital twin: drag a leg in the browser, the real servo follows."""
    return FileResponse(TEMPLATES / "twin.html")


@app.get("/cal")
async def _get_cal() -> dict:
    """Current servo calibration (trim / invert / lock limits) for the twin."""
    import calib
    return calib.load_calibration()


@app.post("/cal")
async def _post_cal(req: Request) -> dict:
    """Save calibration.json and apply it live - no restart, nothing moves.

    calib._clean sanitises every field, so a malformed body cannot put a
    servo outside its lock limits.
    """
    import calib
    try:
        body = await req.json()
    except Exception as exc:
        return {"saved": False, "error": f"bad json: {exc}"}
    servos = body.get("servos") if isinstance(body, dict) else None
    if not isinstance(servos, list) or len(servos) != 12:
        return {"saved": False, "error": "expected {'servos': [12 objects]}"}
    if not all(isinstance(x, dict) for x in servos):
        return {"saved": False, "error": "every servo entry must be an object"}
    try:
        calib.save_calibration({"servos": servos})
    except (OSError, ValueError, TypeError) as exc:
        return {"saved": False, "error": str(exc)}
    applied = dog.reload_calibration() if hasattr(dog, "reload_calibration") else None
    return {"saved": True, "applied": bool(applied),
            "trim": [s["trim"] for s in calib.load_calibration()["servos"]]}


@app.post("/log")
async def _log(req: Request) -> dict:
    """Persist readings captured by the twin page. One JSON file per capture."""
    try:
        body = await req.json()
    except Exception as exc:
        return {"saved": False, "error": f"bad json: {exc}"}
    if not isinstance(body, dict):
        return {"saved": False, "error": "expected a json object"}
    kind = str(body.get("kind", "capture"))[:24]
    kind = "".join(c for c in kind if c.isalnum() or c in "-_") or "capture"
    LOGS.mkdir(exist_ok=True)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{kind}.json"
    try:
        (LOGS / name).write_text(json.dumps(body, indent=1))
    except OSError as exc:
        return {"saved": False, "error": str(exc)}
    return {"saved": True, "file": name}


if STATIC.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC), name="static")


if __name__ == "__main__":
    mode = "TEST" if TEST_MODE else "HARDWARE"
    print(f"🐾  RoboDog Web UI [{mode}] → http://0.0.0.0:8000")
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
