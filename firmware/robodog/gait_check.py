"""Host-side port of crawlCycle/turnCycle to assert the static-walk invariant."""
ROLL,PITCH,KNEE = 0,1,2
ROLE = [0,1,2]
G = dict(stepLen=18, lift=28, roll=10, standPitch=0, standKnee=10)
CRAWL_ORDER = [0,3,1,2]
lean_for = lambda leg: -1 if leg in (0,2) else +1

def set_leg(p, leg, roll, pitch, knee):
    p[leg*3+ROLE[ROLL]]  = 90.0+roll
    p[leg*3+ROLE[PITCH]] = 90.0+pitch
    p[leg*3+ROLE[KNEE]]  = 90.0+knee

def stance():
    p=[90.0]*12
    for L in range(4): set_leg(p,L,0,G['standPitch'],G['standKnee'])
    return p

def lifted(p):
    return [L for L in range(4)
            if p[L*3+ROLE[KNEE]] < 90.0+G['standKnee']-1e-9]

frames=[]
def emit(p,tag): frames.append((tag,list(p)))

def crawl(p, d=+1):
    step=G['stepLen']*d
    for leg in CRAWL_ORDER:
        ln=lean_for(leg)
        for L in range(4): p[L*3+ROLE[ROLL]]=90.0+ln*G['roll']
        emit(p,f"leg{leg}-shift")
        set_leg(p,leg,ln*G['roll'],G['standPitch'],       G['standKnee']-G['lift']); emit(p,f"leg{leg}-lift")
        set_leg(p,leg,ln*G['roll'],G['standPitch']+step,  G['standKnee']-G['lift']); emit(p,f"leg{leg}-swing")
        set_leg(p,leg,ln*G['roll'],G['standPitch']+step,  G['standKnee']);           emit(p,f"leg{leg}-place")
    for L in range(4): set_leg(p,L,0,G['standPitch'],G['standKnee'])
    emit(p,"body-pull")
    return p

def turn(p, d=+1):
    for leg in CRAWL_ORDER:
        ln=lean_for(leg); sg = d if leg in (0,2) else -d
        for L in range(4): p[L*3+ROLE[ROLL]]=90.0+ln*G['roll']
        emit(p,f"t-leg{leg}-shift")
        set_leg(p,leg,ln*G['roll'],G['standPitch'],                 G['standKnee']-G['lift']); emit(p,f"t-leg{leg}-lift")
        set_leg(p,leg,ln*G['roll'],G['standPitch']+sg*G['stepLen'], G['standKnee']-G['lift']); emit(p,f"t-leg{leg}-swing")
        set_leg(p,leg,ln*G['roll'],G['standPitch']+sg*G['stepLen'], G['standKnee']);           emit(p,f"t-leg{leg}-place")
    for L in range(4): set_leg(p,L,0,G['standPitch'],G['standKnee'])
    emit(p,"t-body-pull")
    return p

fails=0
for name, fn in (("crawl fwd", lambda: crawl(stance(),+1)),
                 ("crawl back",lambda: crawl(stance(),-1)),
                 ("turn",      lambda: turn(stance(),+1))):
    frames.clear()
    end = fn()
    # INVARIANT 1: never more than one foot off the ground
    for tag,p in frames:
        up = lifted(p)
        if len(up) > 1:
            print(f"FAIL {name}: {len(up)} feet up at {tag} -> legs {up}"); fails+=1
    # INVARIANT 2: every angle physically reachable
    for tag,p in frames:
        bad=[(i,round(v,1)) for i,v in enumerate(p) if not 20.0 <= v <= 160.0]
        if bad: print(f"FAIL {name}: out-of-range at {tag}: {bad}"); fails+=1
    # INVARIANT 3: cycle closes -- ends exactly back in stance
    if [round(v,6) for v in end] != [round(v,6) for v in stance()]:
        print(f"FAIL {name}: does not return to stance"); fails+=1
    # INVARIANT 4: each leg actually got picked up exactly once
    ups=[t for t,p in frames if len(lifted(p))==1]
    legs_seen={int(t.split('leg')[1][0]) for t in ups}
    if legs_seen != {0,1,2,3}:
        print(f"FAIL {name}: legs lifted = {legs_seen}, expected all 4"); fails+=1
    print(f"{'ok  ' if not fails else 'FAIL'} {name:11s} frames={len(frames)}  "
          f"max_feet_up={max(len(lifted(p)) for _,p in frames)}  legs_stepped={sorted(legs_seen)}")

# INVARIANT 5: a full cycle must make net forward progress at the hips
frames.clear(); p=stance()
before=[p[L*3+ROLE[PITCH]] for L in range(4)]
crawl(p,+1)
mid=[fr for t,fr in frames if t=="leg2-place"][0]
adv=[mid[L*3+ROLE[PITCH]] for L in range(4)]
print(f"\nhip pitch: stance={before} -> all-advanced={adv}")
assert all(a > b for a,b in zip(adv,before)), "no forward progress"
print("ok   all four hips advanced before the body-pull stroke")
print("\nFAILURES:", fails)
raise SystemExit(1 if fails else 0)
