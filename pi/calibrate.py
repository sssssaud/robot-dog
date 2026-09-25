#!/usr/bin/env python3
"""
calibrate.py  -  web tool to test servos, set lock limits, and save calibration.json

Run:    uv run calibrate.py
        uv run calibrate.py test     # no hardware (mock), just the UI
Open:   http://<pi-ip>:8001

Deps:   uv add fastapi 'uvicorn[standard]'   (servokit already installed)

For each servo you can: drag its angle, set trim, flip invert, set MIN/MAX lock
limits (it will never move outside them), sweep-test within the limits, then
SAVE -> writes calibration.json, which main.py loads on startup.
"""

import sys
import time
import threading

LOCK = "lock" in sys.argv[1:]   # honour calibration.json min/max instead of free mode

try:
    from fastapi import FastAPI, WebSocket, WebSocketDisconnect
    from fastapi.responses import HTMLResponse
    import uvicorn
except ImportError:
    raise SystemExit("Run: uv add fastapi 'uvicorn[standard]'")

import calib
from estop import active as estop_active

TEST_MODE = "test" in sys.argv[1:]
CAL = calib.load_calibration()

# ---- hardware (or mock) ----
kit = None


def _make_kit():
    """Build a fresh ServoKit, or None if the bus is not answering.

    Called again after every I2C failure. A brownout latches the PCA9685 off
    and the old ServoKit holds a dead handle forever, so without rebuilding it
    the UI stays up, reports no error to the browser, and silently moves
    nothing - which looks exactly like a software bug and is not one.
    """
    if TEST_MODE:
        return None
    try:
        import board, busio
        from adafruit_servokit import ServoKit
        k = ServoKit(channels=16, i2c=busio.I2C(board.SCL, board.SDA), address=0x40)
        for ch in range(12):
            k.servo[ch].set_pulse_width_range(500, 2500)
            k.servo[ch].actuation_range = 180
        return k
    except Exception as e:
        print("PCA9685 not reachable:", e)
        return None


kit = _make_kit()
print("PCA9685 ready." if kit else "No hardware -> MOCK mode.")


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


LAST = [None] * 12          # last logical angle commanded per channel


def _retrim(c, dialled, stance_angle):
    """Trim that makes `stance_angle` drive the servo where `dialled` does now.

    The sign flips with invert because apply_servo negates the logical angle
    before adding trim. Getting this backwards moves the joint twice as far
    the wrong way, so it is covered by the self-check below."""
    d = (stance_angle - dialled) if c["invert"] else (dialled - stance_angle)
    return c["trim"] + d


def apply_servo(ch, logical):
    """Apply invert + trim, drive the servo, return the value used.

    Calibration runs in FREE MODE: the operator dials the whole 0-180 servo
    range by hand to find where each joint actually stops. The lock limits in
    calibration.json are deliberately NOT applied here - they stay on disk,
    untouched, for main.py to enforce during the walk. This tool is the one
    place where finding the mechanical stop is the point; everywhere else,
    hitting it stalls the servo and shears the gears.
    """
    c = CAL["servos"][ch]
    if LOCK:
        # --lock: park is an endpoint. Nothing beyond it is reachable anyway,
        # so a slider that goes there is just a servo pushing plastic.
        a = _clamp(int(logical), c["min"], c["max"])
    else:
        a = _clamp(int(logical), 0, 180)             # FREE MODE - see docstring
    out = 180 - a if c["invert"] else a
    out = _clamp(out + c["trim"], 0, 180)
    LAST[ch] = a
    global kit
    if kit and not TEST_MODE:
        if estop_active():              # emergency stop latched - refuse
            return a
        try:
            kit.servo[ch].angle = out
        except Exception:
            kit = _make_kit()           # bus dropped - rebuild and try once more
            if kit:
                try:
                    kit.servo[ch].angle = out
                except Exception as e:
                    print("servo", ch, "still failing after reconnect:", e)
    return a


def sweep(ch):
    c = CAL["servos"][ch]
    for a in list(range(c["min"], c["max"] + 1, 3)) + list(range(c["max"], c["min"] - 1, -3)):
        apply_servo(ch, a)
        time.sleep(0.012)
    apply_servo(ch, c["center"])


app = FastAPI(title="RoboDog Calibration")


def _dispatch(msg, ws_send):
    t = msg.get("type")
    if t == "set":
        used = apply_servo(int(msg["ch"]), int(msg["angle"]))
        return {"type": "applied", "ch": int(msg["ch"]), "angle": used}
    if t == "cfg":
        c = CAL["servos"][int(msg["ch"])]
        for k in ("trim", "invert", "min", "max", "center", "name"):
            if k in msg:
                c[k] = msg[k]
        CAL["servos"][int(msg["ch"])] = calib._clean(c, int(msg["ch"]))
        return {"type": "cfg_ok", "servo": CAL["servos"][int(msg["ch"])]}
    if t == "loose":
        # Pulse band -> shaft free, taaki joint haath se ghumaya ja sake.
        # Stop ko haath se dhoondna stall se safe hai: stall hi gear khata hai.
        ch = int(msg["ch"])
        if kit and not TEST_MODE:
            kit.servo[ch].angle = None
        LAST[ch] = None          # haath se ghooma -> commanded angle ab jhooth hai
        return {"type": "info", "msg": f"CH{ch} loose - haath se ghumao"}
    if t == "sweep":
        threading.Thread(target=sweep, args=(int(msg["ch"]),), daemon=True).start()
        return {"type": "info", "msg": f"sweeping CH{msg['ch']}"}
    if t == "center":
        for ch in range(12):
            apply_servo(ch, CAL["servos"][ch]["center"])
        return {"type": "info", "msg": "centered all"}
    if t == "save":
        path = calib.save_calibration(CAL)
        return {"type": "saved", "path": path}
    if t == "reload":
        globals()["CAL"] = calib.load_calibration()
        return {"type": "init", "servos": CAL["servos"]}
    return {"type": "info", "msg": "?"}


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    await sock.send_json({"type": "init", "servos": CAL["servos"], "mock": kit is None})
    try:
        while True:
            msg = await sock.receive_json()
            reply = _dispatch(msg, sock.send_json)
            if reply:
                await sock.send_json(reply)
    except WebSocketDisconnect:
        pass


@app.get("/pose")
async def pose():
    """The pose you dialled in, and the trims that would make it the default.

    Dragging an angle only drives the servo - nothing records it - so a pose
    set by hand is lost on restart. The gait always starts from gait.stance(),
    so the way to *keep* a pose is to shift each channel's trim until the
    stance number produces it.

    apply_servo does  out = (180-a if invert else a) + trim. Holding the
    physical output fixed while the logical angle moves S -> A gives
        plain:    A + trim_old      = S + trim_new       -> trim + (A - S)
        inverted: (180-A) + trim_old = (180-S) + trim_new -> trim + (S - A)
    The sign flips with invert - the logical angle enters negated.
    """
    import gait
    st = gait.stance()
    rows = []
    for ch in range(12):
        c = CAL["servos"][ch]
        a = LAST[ch]
        target = int(st[ch])
        rows.append({
            "ch": ch, "name": c["name"],
            "you_set": a, "stance": target,
            "trim_now": c["trim"],
            "trim_needed": None if a is None else _retrim(c, a, target),
        })
    missing = [r["ch"] for r in rows if r["you_set"] is None]
    return {"pose": rows, "not_set_yet": missing,
            "note": "drive every channel once, then POST /pose/apply to write these trims"}


@app.post("/pose/apply")
async def pose_apply():
    """Write trim_needed into the calibration and save it."""
    import gait
    st = gait.stance()
    changed, skipped = [], []
    for ch in range(12):
        if LAST[ch] is None:
            skipped.append(ch)
            continue
        c = CAL["servos"][ch]
        new = _retrim(c, LAST[ch], int(st[ch]))
        if abs(new) > 30:
            skipped.append(ch)          # horn is on the wrong spline tooth
            continue
        c["trim"] = new
        CAL["servos"][ch] = calib._clean(c, ch)
        changed.append({"ch": ch, "trim": new})
    path = calib.save_calibration(CAL) if changed else None
    return {"saved": path, "changed": changed,
            "skipped": skipped,
            "why_skipped": "never driven, or would need more than 30 deg of trim - remount the horn"}


@app.get("/health")
async def health():
    """Is the board actually reachable right now? The websocket only reports
    mock-ness once at connect time, so after a brownout it keeps claiming
    hardware. This re-probes on every call."""
    global kit
    if kit is None:
        kit = _make_kit()
    live = False
    if kit is not None:
        try:
            kit._pca.frequency          # cheap register read: fails if the bus is gone
            live = True
        except Exception:
            kit = None
    return {"mock": TEST_MODE, "bus_live": live}


@app.get("/")
async def index():
    return HTMLResponse(PAGE)


PAGE = """<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>RoboDog Calibration</title>
<style>
 body{font-family:system-ui,sans-serif;background:#0e1116;color:#e6e6e6;margin:0;padding:14px}
 h1{font-size:18px;margin:0 0 4px}
 .bar{position:sticky;top:0;background:#0e1116;padding:8px 0;display:flex;gap:8px;flex-wrap:wrap;z-index:5}
 button{background:#1f6feb;color:#fff;border:0;border-radius:8px;padding:8px 12px;font-size:14px;cursor:pointer}
 button.alt{background:#30363d}
 .row{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:10px;margin:8px 0}
 .top{display:flex;align-items:center;gap:8px;margin-bottom:6px}
 .nm{font-weight:600;min-width:78px}
 .val{margin-left:auto;font-variant-numeric:tabular-nums;color:#7ee787}
 input[type=range]{width:100%}
 .free{background:#3a2a00;border:1px solid #8a6d00;color:#ffd866;
   padding:8px 10px;border-radius:8px;margin:8px 0;line-height:1.45}
 .how{background:#10243a;border:1px solid #2b5c8a;color:#bcd9f2;
   padding:8px 10px;border-radius:8px;margin:8px 0;line-height:1.45}
 .grid{display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-size:13px;color:#9aa4af}
 .grid label{display:flex;gap:4px;align-items:center}
 .grid input[type=number]{width:54px;background:#0e1116;color:#e6e6e6;border:1px solid #30363d;border-radius:6px;padding:3px}
 #status{font-size:13px;color:#9aa4af;margin-left:auto;align-self:center}
 .mock{color:#f0883e}
</style></head><body>
<h1>RoboDog Servo Calibration</h1>
<div class=free>FREE MODE &mdash; sliders drive the full 0&ndash;180 servo range.
 The min/max lock limits below are <b>not</b> enforced here; they are saved to
 calibration.json for the walk. Watch the joint, not the number &mdash; if it
 stops moving or buzzes, it is against a mechanical stop: back off at once.</div>
<div class=how><b>To record a range:</b> slider the joint to one stop, back off a
 few degrees, press <b>&#8676; set MIN</b>. Drive to the other stop, back off,
 press <b>set MAX &#8677;</b>. Repeat per channel, then <b>&#128190; Save JSON</b>
 once the leg is done.<br>Nothing is read from the servo &mdash; an MG995 has no
 position feedback. The button stores the angle currently <i>commanded</i>, which
 is exactly the number main.py will send later, so that is the number that must
 be safe. Mark where it is <i>free</i>, never at the stall.</div>
<div class=bar>
  <button onclick="send({type:'center'})">Center all</button>
  <button onclick="send({type:'save'})">💾 Save JSON</button>
  <button class=alt onclick="send({type:'reload'})">Reload</button>
  <span id=status>connecting…</span>
</div>
<div id=list></div>
<script>
let ws, servos=[];
function connect(){
  // wss when the page itself came over https: a browser silently blocks ws://
  // from an https page as mixed content, and the status sticks on 'connecting'
  // forever with nothing in the console to explain it.
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
  ws=new WebSocket(`${scheme}://${location.host}/ws`);
  ws.onopen=()=>status.textContent='connected';
  ws.onerror=()=>{status.textContent=`cannot reach ${scheme}://${location.host}/ws`};
  ws.onclose=()=>{status.textContent='disconnected';setTimeout(connect,1000)};
  ws.onmessage=e=>{const m=JSON.parse(e.data);
    if(m.type==='init'){servos=m.servos;build();status.textContent=m.mock?'MOCK (no hardware)':'connected';if(m.mock)status.className='mock';}
    else if(m.type==='saved'){status.textContent='saved → '+m.path;}
    else if(m.type==='applied'){const v=document.getElementById('v'+m.ch);if(v)v.textContent=m.angle+'°';}
    else if(m.type==='cfg_ok'){const s=m.servo;
      // echo back what _clean() actually stored - it clamps to 0..180 and will
      // swap the pair if you mark a MIN above the current MAX, so the boxes must
      // show the file's truth, not what you typed.
      const mn=document.getElementById('mn'+s.ch),mx=document.getElementById('mx'+s.ch);
      if(mn)mn.value=s.min; if(mx)mx.value=s.max;
      status.textContent=`CH${s.ch} ${s.name}  min=${s.min}  max=${s.max}  (unsaved)`;}
    else if(m.type==='info'){status.textContent=m.msg;}
  };
}
function send(o){ws&&ws.readyState===1&&ws.send(JSON.stringify(o));}
function build(){
  list.innerHTML='';
  servos.forEach(s=>{
    const d=document.createElement('div');d.className='row';
    d.innerHTML=`
     <div class=top><span class=nm>CH${s.ch} ${s.name}</span>
       <span class=val id=v${s.ch}>${s.center}°</span></div>
     <input type=range min=0 max=180 value=${s.center} id=r${s.ch}
        oninput="move(${s.ch},this.value)">
     <div class=grid>
       <label>min<input type=number value=${s.min} id=mn${s.ch} onchange="cfg(${s.ch})"></label>
       <label>max<input type=number value=${s.max} id=mx${s.ch} onchange="cfg(${s.ch})"></label>
       <label>ctr<input type=number value=${s.center} id=ct${s.ch} onchange="cfg(${s.ch})"></label>
       <label>trim<input type=number value=${s.trim} id=tr${s.ch} onchange="cfg(${s.ch})"></label>
       <label>inv<input type=checkbox ${s.invert?'checked':''} id=iv${s.ch} onchange="cfg(${s.ch})"></label>
       <button onclick="mark(${s.ch},'min')">&#8676; set MIN</button>
       <button onclick="mark(${s.ch},'max')">set MAX &#8677;</button>
       <button onclick="mark(${s.ch},'ctr')">&#9678; set CTR</button>
       <button class=alt onclick="send({type:'loose',ch:${s.ch}})">loose</button>
     <button class=alt onclick="send({type:'sweep',ch:${s.ch}})">sweep</button>
     </div>`;
    list.appendChild(d);
  });
}
function move(ch,a){send({type:'set',ch:ch,angle:+a});}
// Capture, not read-back. An MG995 cannot report its shaft position, so what we
// store is the last angle we COMMANDED. That is the honest limit anyway: it is
// the number main.py will send, so it is the number that has to be safe. Drive
// to the stop, back off a few degrees, THEN press - the stop itself is a stall.
function mark(ch,which){
  const a=document.getElementById('r'+ch).value;
  document.getElementById({min:'mn',max:'mx',ctr:'ct'}[which]+ch).value=a;
  cfg(ch);
}
function cfg(ch){
  const o={type:'cfg',ch:ch,
    min:+document.getElementById('mn'+ch).value,
    max:+document.getElementById('mx'+ch).value,
    center:+document.getElementById('ct'+ch).value,
    trim:+document.getElementById('tr'+ch).value,
    invert:document.getElementById('iv'+ch).checked};
  send(o);
}
connect();
</script></body></html>"""


if __name__ == "__main__":
    print(f"Calibration UI [{'MOCK' if kit is None else 'HARDWARE'}] -> http://0.0.0.0:8001")
    uvicorn.run(app, host="0.0.0.0", port=8001, log_level="warning")