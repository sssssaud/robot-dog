#!/usr/bin/env python3
"""
teleop.py  -  drive the continuous gait from a laptop browser.

Run:    ./.venv/bin/python teleop.py
        ./.venv/bin/python teleop.py test    # no hardware, just the page
Open:   http://<pi-ip>:8002

WASD or the on-screen pad steers; the sliders retune speed / stride / lift /
clearance LIVE, mid-stride, because gait.pose_at() reads gait.G on every sample.
SAVE writes the sliders into gait.json so the next run starts there.

Safety, in the order it matters:
  * Nothing moves on page load. The dog eases to its stance and holds.
  * No input for IDLE_RELAX seconds -> PWM is cut and THE LEGS DROP. These
    servos report nothing back, so a joint held at an angle it has no torque for
    draws stall current the whole time it is energised; that is what cooked ch8
    and ch11. The page shows the countdown so it is never a surprise.
  * LIMP cuts PWM immediately. STOP returns to stance and holds.
  * estop.py still wins: every write goes through main.set_servo, which refuses
    while the flag file exists.
  * The bench PSU switch is still the only real e-stop.
"""

import json
import sys
import threading
import time

try:
    from fastapi import FastAPI, WebSocket, WebSocketDisconnect
    from fastapi.responses import HTMLResponse
    import uvicorn
except ImportError:
    raise SystemExit("Run: uv add fastapi 'uvicorn[standard]'")

import gait

TEST_MODE = "test" in sys.argv[1:]
PORT = 8002
IDLE_RELAX = 60.0        # seconds of standing still before PWM is cut

# Sliders the page is allowed to touch. Anything else stays a gait.json edit.
TUNABLE = {
    "cycleHz":     (0.1, 2.0),
    "swingWindow": (4.0, 79.0),
    "lift":        (5.0, 80.0),
    "duty":        (0.60, 0.92),
}

CTL = gait.CTL           # {"hz", "dir", "turn", "stop"} - the driver reads this
STATE = {"phase": 0.0, "limp": True, "driving": False, "msg": "idle",
         "last_move": 0.0, "pose": [0.0] * 12}

dog = None
_driver = None
_lock = threading.Lock()


# ------------------------------------------------------------------ hardware

class _Mock:
    """Enough of main.py to exercise the page with no PCA9685 on the bus."""
    current_angle = [90.0] * 12
    estop_active = staticmethod(lambda: False)

    def setup(self, center=True):
        print("TEST MODE - no hardware")

    def set_servo(self, ch, angle):
        self.current_angle[ch] = angle

    def move_to_pose(self, target, duration_s=1.0, steps=30):
        time.sleep(min(duration_s, 0.2))
        self.current_angle[:] = list(target)

    def relax(self):
        print("TEST MODE - relax")


def _boot():
    global dog
    if TEST_MODE:
        dog = _Mock()
        return
    import main
    # center=False: the dog is already in a pose we care about, and setup()'s
    # default centering drives all 12 servos to 90 and scrambles it.
    main.setup(center=False)
    dog = main


# ------------------------------------------------------------------- driving

def _log(*a):
    STATE["msg"] = " ".join(str(x) for x in a)
    print("[teleop]", *a)


def _sample(phase, limp):
    STATE["phase"] = phase
    STATE["limp"] = limp
    STATE["pose"] = list(dog.current_angle)


WHY = {
    "done":        "driver idle - press a direction to restart",
    "aborted":     "aborted - press a direction to restart",
    "interrupted": "interrupted - press a direction to restart",
    "estop":       "ESTOP latched - clear it with estop.py, then drive again",
    "bus":         "I2C BUS DOWN - check the Pi's own 5V supply "
                   "(vcgencmd get_throttled must read 0x0)",
}


def _run_driver():
    STATE["driving"] = True
    reason = "done"
    try:
        reason = gait.stream(dog, CTL, log=_log, idle_relax=IDLE_RELAX,
                             on_sample=_sample) or "done"
    except Exception as e:
        reason = f"driver crashed: {e}"
    finally:
        STATE["driving"] = False
        STATE["limp"] = True
        # Say WHY it stopped. The old message overwrote the real cause, which is
        # how an undervoltage fault spent a session looking like a code bug.
        _log(WHY.get(reason, reason))


def ensure_driver():
    """Start the gait thread if it is not running.

    stream() returns on its own when the e-stop latches, so a restart is a
    deliberate act: pressing a direction again, never an automatic retry loop
    that would fight a latched stop.
    """
    global _driver
    with _lock:
        if _driver and _driver.is_alive():
            return False
        gait.ABORT.clear()
        CTL["stop"] = False
        _driver = threading.Thread(target=_run_driver, daemon=True)
        _driver.start()
        return True


def idle_left():
    """Seconds until PWM is cut, or None when it does not apply."""
    if STATE["limp"] or not STATE["driving"]:
        return None
    if CTL["dir"] or CTL["turn"]:
        return None
    return max(0.0, IDLE_RELAX - (time.monotonic() - STATE["last_move"]))


# ---------------------------------------------------------------- websocket

app = FastAPI(title="RoboDog Teleop")


def _status():
    W, room = gait.usable_window()
    bases, shift = gait.thigh_bases()
    return {
        "type": "status",
        "phase": STATE["phase"],
        "legs": [{"name": gait.NAME[L], "p": p, "air": air,
                  "base": round(bases[L], 1), "shift": round(shift[L], 1)}
                 for L, (p, air) in enumerate(gait.leg_phase(STATE["phase"]))],
        "pose": [round(a, 1) for a in STATE["pose"]],
        "limits": [list(gait.LIMIT[ch]) for ch in range(12)],
        "dir": CTL["dir"], "turn": CTL["turn"],
        "limp": STATE["limp"], "driving": STATE["driving"],
        "idle": idle_left(),
        "window": W, "room": room,
        "cfg": {k: gait.G[k] for k in TUNABLE},
        "estop": bool(getattr(dog, "estop_active", bool)()),
        "msg": STATE["msg"],
    }


def _dispatch(msg):
    t = msg.get("type")

    if t == "drive":
        d, tn = int(msg.get("dir", 0)), int(msg.get("turn", 0))
        CTL["dir"], CTL["turn"] = max(-1, min(1, d)), max(-1, min(1, tn))
        if CTL["dir"] or CTL["turn"]:
            STATE["last_move"] = time.monotonic()
            ensure_driver()
        return {"type": "ok", "msg": f"dir {CTL['dir']} turn {CTL['turn']}"}

    if t == "stop":
        CTL["dir"] = CTL["turn"] = 0
        STATE["last_move"] = time.monotonic()
        return {"type": "ok", "msg": "stopping - easing to stance"}

    if t == "limp":
        CTL["dir"] = CTL["turn"] = 0
        CTL["stop"] = True
        gait.ABORT.set()
        try:
            dog.relax()
            STATE["limp"] = True
        except Exception as e:
            return {"type": "ok", "msg": f"relax FAILED - CUT THE PSU: {e}"}
        return {"type": "ok", "msg": "limp - PWM off"}

    if t == "cfg":
        k = msg.get("key")
        if k not in TUNABLE:
            return {"type": "ok", "msg": f"{k} is not a slider - edit gait.json"}
        lo, hi = TUNABLE[k]
        v = max(lo, min(hi, float(msg.get("value", gait.G[k]))))
        gait.G[k] = v
        if k == "cycleHz":
            CTL["hz"] = v
        return {"type": "ok", "msg": f"{k} = {v:g}"}

    if t == "save":
        cfg = json.loads(gait._cfg.read_text()) if gait._cfg.exists() else {}
        cfg.update({k: gait.G[k] for k in TUNABLE})
        gait._cfg.write_text(json.dumps(cfg, indent=2) + "\n")
        return {"type": "ok", "msg": f"saved {gait._cfg.name}"}

    return {"type": "ok", "msg": f"ignored {t!r}"}


def dispatch(msg):
    """_dispatch, but the reply also lands in STATE so the 0.12s status pump
    carries it instead of overwriting it a moment later."""
    reply = _dispatch(msg)
    if reply.get("msg"):
        STATE["msg"] = reply["msg"]
    return reply


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    await sock.send_json(_status())
    pump = None
    try:
        import asyncio

        async def _pump():
            while True:
                await sock.send_json(_status())
                await asyncio.sleep(0.12)

        pump = asyncio.create_task(_pump())
        while True:
            await sock.send_json(dispatch(await sock.receive_json()))
    except (WebSocketDisconnect, Exception):
        # A dropped browser must not leave the dog walking into a wall.
        CTL["dir"] = CTL["turn"] = 0
        STATE["last_move"] = time.monotonic()
    finally:
        if pump:
            pump.cancel()


@app.get("/")
def index():
    return HTMLResponse(PAGE)


# --------------------------------------------------------------------- page

PAGE = r"""<!doctype html>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RoboDog Teleop</title>
<style>
:root{--bg:#0e1116;--card:#171c24;--line:#283040;--fg:#e8edf5;--dim:#8a95a8;
      --go:#35c28a;--warn:#e8b23a;--bad:#e2524d;--air:#5aa9ff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
     font:14px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace}
.wrap{max-width:960px;margin:0 auto;padding:16px}
h1{font-size:16px;margin:0 0 12px;letter-spacing:.08em;text-transform:uppercase}
h1 span{color:var(--dim);text-transform:none;letter-spacing:0}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
@media(max-width:720px){.grid{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}
.card h2{font-size:11px;color:var(--dim);margin:0 0 10px;letter-spacing:.1em;
         text-transform:uppercase;font-weight:600}
.pad{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;max-width:260px;margin:0 auto}
button{font:inherit;color:var(--fg);background:#20262f;border:1px solid var(--line);
       border-radius:8px;padding:14px 0;cursor:pointer}
button:hover{border-color:#3c475c}
button.on{background:var(--go);border-color:var(--go);color:#07130d;font-weight:700}
button.wide{grid-column:1/4;padding:11px 0}
button.stop{background:#2a2017;border-color:#50401f;color:var(--warn)}
button.limp{background:#2a1818;border-color:#5a2b28;color:var(--bad)}
.row{display:flex;align-items:center;gap:10px;margin:9px 0}
.row label{width:84px;color:var(--dim);font-size:12px}
.row input[type=range]{flex:1;accent-color:var(--go)}
.row b{width:54px;text-align:right;font-variant-numeric:tabular-nums}
.pill{display:inline-block;padding:2px 8px;border-radius:99px;font-size:11px;
      border:1px solid var(--line);color:var(--dim)}
.pill.go{background:#10301f;border-color:#1d5c3b;color:var(--go)}
.pill.bad{background:#2d1514;border-color:#5a2b28;color:var(--bad)}
.pill.warn{background:#2d2411;border-color:#5a4a1f;color:var(--warn)}
canvas{width:100%;height:auto;display:block}
table{width:100%;border-collapse:collapse;font-size:12px}
td,th{padding:3px 4px;text-align:right;color:var(--fg)}
th{color:var(--dim);font-weight:600;font-size:11px}
td:first-child,th:first-child{text-align:left}
.bar{height:7px;background:#20262f;border-radius:4px;overflow:hidden}
.bar i{display:block;height:100%;background:var(--go)}
.msg{color:var(--dim);font-size:12px;min-height:1.4em;margin-top:10px}
kbd{background:#20262f;border:1px solid var(--line);border-radius:4px;
    padding:1px 5px;font-size:11px}
</style>
<div class="wrap">
<h1>RoboDog Teleop <span id="pills"></span></h1>

<div class="grid">
  <div class="card">
    <h2>Drive &mdash; <kbd>W</kbd><kbd>A</kbd><kbd>S</kbd><kbd>D</kbd>
        hold &middot; <kbd>space</kbd> stop &middot; <kbd>X</kbd> limp</h2>
    <div class="pad">
      <span></span><button id="bW">W<br>fwd</button><span></span>
      <button id="bA">A<br>left</button>
      <button id="bS">S<br>back</button>
      <button id="bD">D<br>right</button>
      <button class="wide stop" id="bStop">STOP &mdash; hold stance</button>
      <button class="wide limp" id="bLimp">LIMP &mdash; cut PWM, legs drop</button>
    </div>
    <div class="msg" id="msg"></div>
  </div>

  <div class="card">
    <h2>Tune &mdash; applies live, mid-stride</h2>
    <div class="row"><label>speed</label>
      <input type=range id="sHz" min="0.1" max="2" step="0.05"><b id="vHz"></b></div>
    <div class="row"><label>stride</label>
      <input type=range id="sWin" min="4" max="79" step="1"><b id="vWin"></b></div>
    <div class="row"><label>lift</label>
      <input type=range id="sLift" min="5" max="80" step="1"><b id="vLift"></b></div>
    <div class="row"><label>duty</label>
      <input type=range id="sDuty" min="0.6" max="0.92" step="0.01"><b id="vDuty"></b></div>
    <button class="wide" id="bSave" style="margin-top:6px">SAVE to gait.json</button>
    <div class="msg" id="cap"></div>
  </div>

  <div class="card">
    <h2>Gait cycle &mdash; blue = foot in the air</h2>
    <canvas id="cv" width="560" height="190"></canvas>
  </div>

  <div class="card">
    <h2>Channels</h2>
    <table id="tbl"></table>
  </div>
</div>
</div>

<script>
const $ = id => document.getElementById(id);
const NAMES = ["FL_HIP","FL_UPP","FL_LOW","FR_HIP","FR_UPP","FR_LOW",
               "BL_HIP","BL_UPP","BL_LOW","BR_HIP","BR_UPP","BR_LOW"];
let ws, S = null, held = null, dragging = null;

function connect(){
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.type === "status"){ S = m; render(); }
    else if (m.msg) $("msg").textContent = m.msg;
  };
  ws.onclose = () => { $("msg").textContent = "disconnected - retrying"; setTimeout(connect, 1200); };
}
const send = o => ws && ws.readyState === 1 && ws.send(JSON.stringify(o));

// ---- drive: hold-to-go. Releasing a key stops, so a dropped keypress or a
// lost focus cannot leave the dog walking.
function drive(dir, turn){ send({type:"drive", dir, turn}); }
const KEYS = {w:[1,0], s:[-1,0], a:[0,1], d:[0,-1]};
addEventListener("keydown", e => {
  if (e.repeat) return;
  const k = e.key.toLowerCase();
  if (k === " "){ e.preventDefault(); send({type:"stop"}); held = null; return; }
  if (k === "x"){ send({type:"limp"}); held = null; return; }
  if (KEYS[k]){ held = k; drive(...KEYS[k]); }
});
addEventListener("keyup", e => {
  const k = e.key.toLowerCase();
  if (KEYS[k] && held === k){ held = null; drive(0, 0); }
});
addEventListener("blur", () => { if (held){ held = null; drive(0, 0); } });

for (const [id, k] of [["bW","w"],["bS","s"],["bA","a"],["bD","d"]]){
  const b = $(id), go = e => { e.preventDefault(); held = k; drive(...KEYS[k]); };
  const no = () => { if (held === k){ held = null; drive(0, 0); } };
  b.addEventListener("pointerdown", go);
  b.addEventListener("pointerup", no);
  b.addEventListener("pointerleave", no);
}
$("bStop").onclick = () => send({type:"stop"});
$("bLimp").onclick = () => send({type:"limp"});
$("bSave").onclick = () => send({type:"save"});

for (const [id, key] of [["sHz","cycleHz"],["sWin","swingWindow"],
                         ["sLift","lift"],["sDuty","duty"]]){
  const el = $(id);
  el.addEventListener("pointerdown", () => dragging = id);
  el.addEventListener("pointerup",   () => dragging = null);
  el.addEventListener("input", () => send({type:"cfg", key, value:+el.value}));
}

function pill(txt, cls){ return `<span class="pill ${cls||''}">${txt}</span> `; }

function render(){
  let p = "";
  if (S.estop)        p += pill("ESTOP LATCHED", "bad");
  if (S.limp)         p += pill("limp", "warn");
  else if (S.dir||S.turn) p += pill("walking", "go");
  else                p += pill("standing");
  if (!S.driving)     p += pill("driver stopped", "warn");
  if (S.idle !== null && S.idle !== undefined)
    p += pill(`PWM cut in ${S.idle.toFixed(0)}s`, S.idle < 15 ? "bad" : "warn");
  $("pills").innerHTML = p;
  $("msg").textContent = S.msg || "";

  if (dragging !== "sHz")   { $("sHz").value   = S.cfg.cycleHz; }
  if (dragging !== "sWin")  { $("sWin").value  = S.cfg.swingWindow; }
  if (dragging !== "sLift") { $("sLift").value = S.cfg.lift; }
  if (dragging !== "sDuty") { $("sDuty").value = S.cfg.duty; }
  $("vHz").textContent   = (+$("sHz").value).toFixed(2) + " Hz";
  $("vWin").textContent  = (+$("sWin").value).toFixed(0) + "°";
  $("vLift").textContent = (+$("sLift").value).toFixed(0) + "°";
  $("vDuty").textContent = (+$("sDuty").value).toFixed(2);

  const asked = +$("sWin").value;
  $("cap").textContent = asked > S.room
    ? `stride clamped to ${S.window}° - the tightest thigh only has ${S.room}° of travel`
    : `stride ${S.window}° of a possible ${S.room}° · stand shift ` +
      S.legs.map(l => `${l.name}${l.shift >= 0 ? "+" : ""}${l.shift}`).join(" ");

  drawCycle();
  drawTable();
}

function drawCycle(){
  const cv = $("cv"), g = cv.getContext("2d");
  const W = cv.width, H = cv.height, L = 52, R = 14, rowH = 30, top = 24;
  g.clearRect(0, 0, W, H);
  const duty = S.cfg.duty, trackW = W - L - R;

  g.font = "11px ui-monospace,monospace";
  g.fillStyle = "#8a95a8";
  g.fillText("stance", L + 2, 14);
  g.fillText("swing", L + trackW * duty + 4, 14);

  S.legs.forEach((leg, i) => {
    const y = top + i * rowH;
    g.fillStyle = leg.air ? "#5aa9ff" : "#8a95a8";
    g.fillText(leg.name, 8, y + 14);

    g.fillStyle = "#20262f";
    g.fillRect(L, y, trackW, 18);
    // the part of this leg's own cycle where its foot is off the ground
    g.fillStyle = leg.air ? "#5aa9ff" : "#2c3f5c";
    g.fillRect(L + trackW * duty, y, trackW * (1 - duty), 18);

    const x = L + trackW * leg.p;
    g.fillStyle = leg.air ? "#ffffff" : "#35c28a";
    g.fillRect(x - 1.5, y - 3, 3, 24);
  });

  // shared phase ruler
  const yb = top + 4 * rowH + 6;
  g.strokeStyle = "#283040"; g.beginPath();
  for (let k = 0; k <= 4; k++){
    const x = L + trackW * k / 4;
    g.moveTo(x, yb); g.lineTo(x, yb + 5);
  }
  g.stroke();
  g.fillStyle = "#8a95a8";
  g.fillText("cycle phase " + S.phase.toFixed(2), L, yb + 18);
}

function drawTable(){
  let h = "<tr><th>ch</th><th>angle</th><th>range</th><th></th></tr>";
  S.pose.forEach((a, ch) => {
    const [lo, hi] = S.limits[ch];
    const f = hi > lo ? (a - lo) / (hi - lo) * 100 : 0;
    const edge = f < 4 || f > 96;
    h += `<tr><td>${NAMES[ch]}</td><td>${a.toFixed(0)}</td>` +
         `<td style="color:#8a95a8">${lo}-${hi}</td>` +
         `<td style="width:38%"><div class="bar"><i style="width:${f.toFixed(1)}%;` +
         `background:${edge ? "#e2524d" : "#35c28a"}"></i></div></td></tr>`;
  });
  $("tbl").innerHTML = h;
}
connect();
</script>
"""


def main():
    _boot()
    print(f"teleop on http://0.0.0.0:{PORT}  (idle relax {IDLE_RELAX:.0f}s)")
    print("nothing moves until you press a direction")
    try:
        uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")
    finally:
        # Whatever killed the server, do not leave 12 servos energised.
        CTL["stop"] = True
        gait.ABORT.set()
        time.sleep(0.3)
        try:
            dog.relax()
        except Exception as e:
            print("!! relax failed - CUT THE PSU:", e)


if __name__ == "__main__":
    main()
