/*  robodog.ino  --  Pavlov-Mini style quadruped, Arduino Mega, 12x MG996R
 *
 *  Serial @115200.  Send one character:
 *    s  stand              j  joint test  (find out which servo is which)
 *    w  crawl one cycle    W  crawl until keypress     <-- use this to walk
 *    f  trot one cycle     F  trot until keypress      (faster, less stable)
 *    b  back one cycle     t  turn in place
 *    c  calibrate trims    g  tune gait live           r  relax   ?  config
 *
 *  ORDER OF WORK:  j  (map the joints)  ->  c  (calibrate zeros)  ->  g  (tune)  ->  W
 */
#include <Servo.h>
#include <EEPROM.h>

// ============================================================ WIRING
// slot index = leg*3 + s   where leg: 0=FL 1=FR 2=BL 3=BR,  s = 0,1,2
const uint8_t PIN[12] = { 2, 3, 4,   5, 6, 7,   8, 9,10,  11,12,13 };

// Right-side legs are mirrored, so a positive angle must drive them the other way.
// Use 'j' to check each leg, then flip a sign here if a leg goes the wrong way.
int8_t DIR[12]        = {+1,+1,+1,  -1,-1,-1,  +1,+1,+1,  -1,-1,-1 };

// MG996R: full travel is roughly 500-2500us. Staying inside avoids buzzing on the stop.
const uint16_t US_MIN = 600, US_MAX = 2400, US_MID = 1500;
const float US_PER_DEG = (US_MAX - US_MIN) / 180.0f;     // ~10 us/deg

// ============================================================ ROLES
// Which slot inside a leg drives which motion. Set this with 'j' before walking.
//   ROLL  = swings the leg sideways (abduction) -> used to shift body weight
//   PITCH = swings the whole leg forward/back   -> this is what takes a step
//   KNEE  = folds the leg to pick the foot up
enum { ROLL = 0, PITCH = 1, KNEE = 2 };
uint8_t ROLE[3] = { 0, 1, 2 };                           // role -> slot

// ============================================================ STORAGE
struct Gait {
  int16_t stepLen;     // deg the pitch joint swings forward
  int16_t lift;        // deg the knee folds to clear the ground
  int16_t roll;        // deg of body weight shift before a leg lifts
  int16_t tPhase;      // ms per gait phase (bigger = slower = more stable)
  int16_t standPitch;  // standing pitch offset  (leg angled fwd/back)
  int16_t standKnee;   // standing knee offset   (ride height / crouch)
};
Gait G = { 18, 28, 10, 220, 0, 10 };                     // sane starting values

const uint8_t EE_MAGIC = 0xB2;
const int     EE_TRIM = 1, EE_GAIT = EE_TRIM + 24, EE_ROLE = EE_GAIT + sizeof(Gait);
const int     EE_DIR  = EE_ROLE + 3;

int16_t trim[12];                                        // per-servo zero offset, us

// ============================================================ STATE
Servo sv[12];
float cur[12];
bool  attached = false;

// ============================================================ LOW LEVEL
uint16_t angleToUs(uint8_t i, float deg) {
  float us = US_MID + DIR[i] * (deg - 90.0f) * US_PER_DEG + trim[i];
  return (uint16_t) constrain(us, (float)US_MIN, (float)US_MAX);
}

void attachAll() {
  if (attached) return;
  for (uint8_t i = 0; i < 12; i++) sv[i].attach(PIN[i], US_MIN, US_MAX);
  attached = true;
}

void relax() {
  for (uint8_t i = 0; i < 12; i++) sv[i].detach();
  attached = false;
  Serial.println(F("relaxed - legs are limp, hold the robot"));
}

void writeNow(uint8_t i, float deg) {
  cur[i] = deg;
  sv[i].writeMicroseconds(angleToUs(i, deg));
}

// Every joint reaches its target together over ms, eased at both ends.
// This is what prevents 12 servos slamming at once and browning out the rail.
void moveTo(const float target[12], uint16_t ms) {
  attachAll();
  float from[12];
  for (uint8_t i = 0; i < 12; i++) from[i] = cur[i];
  const uint8_t STEPS = 16;
  uint16_t dt = ms / STEPS; if (dt < 1) dt = 1;
  for (uint8_t k = 1; k <= STEPS; k++) {
    float t = (float)k / STEPS;
    t = t * t * (3.0f - 2.0f * t);                       // smoothstep
    for (uint8_t i = 0; i < 12; i++)
      writeNow(i, from[i] + (target[i] - from[i]) * t);
    delay(dt);
  }
}

// ============================================================ POSE
// Write one leg in role space. pose[] is a 12-slot joint array.
void setLeg(float pose[12], uint8_t leg, float roll, float pitch, float knee) {
  pose[leg * 3 + ROLE[ROLL] ] = 90.0f + roll;
  pose[leg * 3 + ROLE[PITCH]] = 90.0f + pitch;
  pose[leg * 3 + ROLE[KNEE] ] = 90.0f + knee;
}

void poseStand(float p[12]) {
  for (uint8_t leg = 0; leg < 4; leg++)
    setLeg(p, leg, 0, G.standPitch, G.standKnee);
}

void stand() { float p[12]; poseStand(p); moveTo(p, 450); Serial.println(F("stand")); }

// ============================================================ CRAWL GAIT
/*  Static walk: only ever ONE foot off the ground, so three feet always form a
 *  support triangle. Slow, but it does not need balance feedback -- which is the
 *  whole point, because these servos give us none.
 *
 *  Per leg:  shift weight off it -> lift -> swing forward -> place down
 *  Then once all four have advanced, all four pitches sweep back together,
 *  which is what actually drags the body forward.
 */
const uint8_t CRAWL_ORDER[4] = { 0, 3, 1, 2 };           // FL, BR, FR, BL

// Which way to lean so the lifting leg is unloaded. Left legs (0,2) lean right.
int8_t leanFor(uint8_t leg) { return (leg == 0 || leg == 2) ? -1 : +1; }

void crawlCycle(int8_t dir) {                            // dir +1 fwd, -1 back
  float p[12];
  for (uint8_t i = 0; i < 12; i++) p[i] = cur[i];
  float step = G.stepLen * dir;

  for (uint8_t n = 0; n < 4; n++) {
    uint8_t leg = CRAWL_ORDER[n];
    int8_t  lean = leanFor(leg);

    // 1. shift the body off the leg we are about to pick up
    for (uint8_t L = 0; L < 4; L++)
      p[L * 3 + ROLE[ROLL]] = 90.0f + lean * G.roll;
    moveTo(p, G.tPhase);

    // 2. lift  3. swing forward  4. place down
    setLeg(p, leg, lean * G.roll, G.standPitch,        G.standKnee - G.lift);
    moveTo(p, G.tPhase);
    setLeg(p, leg, lean * G.roll, G.standPitch + step, G.standKnee - G.lift);
    moveTo(p, G.tPhase);
    setLeg(p, leg, lean * G.roll, G.standPitch + step, G.standKnee);
    moveTo(p, G.tPhase);
  }

  // 5. all four feet planted: sweep them back together -> body moves forward
  for (uint8_t L = 0; L < 4; L++)
    setLeg(p, L, 0, G.standPitch, G.standKnee);
  moveTo(p, G.tPhase * 2);
}

// ============================================================ TROT GAIT
// Diagonal pairs. Faster, but balances on two legs -- expect it to be wobbly.
void trotCycle() {
  const uint8_t PAIR[2][2] = { {0, 3}, {1, 2} };
  float p[12];
  for (uint8_t i = 0; i < 12; i++) p[i] = cur[i];

  for (uint8_t ph = 0; ph < 2; ph++) {
    uint8_t a = PAIR[ph][0], b = PAIR[ph][1];
    uint8_t c = PAIR[1 - ph][0], d = PAIR[1 - ph][1];

    setLeg(p, a, 0, G.standPitch, G.standKnee - G.lift);
    setLeg(p, b, 0, G.standPitch, G.standKnee - G.lift);
    moveTo(p, G.tPhase);
    setLeg(p, a, 0, G.standPitch + G.stepLen, G.standKnee - G.lift);
    setLeg(p, b, 0, G.standPitch + G.stepLen, G.standKnee - G.lift);
    moveTo(p, G.tPhase);
    setLeg(p, a, 0, G.standPitch + G.stepLen, G.standKnee);
    setLeg(p, b, 0, G.standPitch + G.stepLen, G.standKnee);
    setLeg(p, c, 0, G.standPitch - G.stepLen, G.standKnee);
    setLeg(p, d, 0, G.standPitch - G.stepLen, G.standKnee);
    moveTo(p, G.tPhase);
  }
}

// Turn in place: one side steps forward, the other steps back.
void turnCycle(int8_t dir) {
  float p[12];
  for (uint8_t i = 0; i < 12; i++) p[i] = cur[i];
  for (uint8_t n = 0; n < 4; n++) {
    uint8_t leg = CRAWL_ORDER[n];
    int8_t  lean = leanFor(leg);
    int8_t  sign = (leg == 0 || leg == 2) ? dir : -dir;   // left legs vs right legs
    for (uint8_t L = 0; L < 4; L++) p[L * 3 + ROLE[ROLL]] = 90.0f + lean * G.roll;
    moveTo(p, G.tPhase);
    setLeg(p, leg, lean * G.roll, G.standPitch, G.standKnee - G.lift);
    moveTo(p, G.tPhase);
    setLeg(p, leg, lean * G.roll, G.standPitch + sign * G.stepLen, G.standKnee - G.lift);
    moveTo(p, G.tPhase);
    setLeg(p, leg, lean * G.roll, G.standPitch + sign * G.stepLen, G.standKnee);
    moveTo(p, G.tPhase);
  }
  for (uint8_t L = 0; L < 4; L++) setLeg(p, L, 0, G.standPitch, G.standKnee);
  moveTo(p, G.tPhase * 2);
}

// ============================================================ EEPROM
void loadAll() {
  if (EEPROM.read(0) != EE_MAGIC) {
    for (uint8_t i = 0; i < 12; i++) trim[i] = 0;
    Serial.println(F("! nothing saved yet - run 'j' then 'c'"));
    return;
  }
  for (uint8_t i = 0; i < 12; i++) EEPROM.get(EE_TRIM + i * 2, trim[i]);
  EEPROM.get(EE_GAIT, G);
  for (uint8_t i = 0; i < 3;  i++) ROLE[i] = EEPROM.read(EE_ROLE + i);
  for (uint8_t i = 0; i < 12; i++) DIR[i]  = (int8_t)EEPROM.read(EE_DIR + i);
  Serial.println(F("config loaded"));
}

void saveAll() {
  EEPROM.update(0, EE_MAGIC);
  for (uint8_t i = 0; i < 12; i++) EEPROM.put(EE_TRIM + i * 2, trim[i]);
  EEPROM.put(EE_GAIT, G);
  for (uint8_t i = 0; i < 3;  i++) EEPROM.update(EE_ROLE + i, ROLE[i]);
  for (uint8_t i = 0; i < 12; i++) EEPROM.update(EE_DIR + i, (uint8_t)DIR[i]);
  Serial.println(F("saved"));
}

void printConfig() {
  Serial.print(F("roles roll/pitch/knee = slots "));
  for (uint8_t i = 0; i < 3; i++) { Serial.print(ROLE[i]); Serial.print(' '); }
  Serial.print(F("\ndir  "));
  for (uint8_t i = 0; i < 12; i++) { Serial.print((int)DIR[i]); Serial.print(' '); }
  Serial.print(F("\ntrim "));
  for (uint8_t i = 0; i < 12; i++) { Serial.print(trim[i]); Serial.print(' '); }
  Serial.print(F("\ngait step=")); Serial.print(G.stepLen);
  Serial.print(F(" lift="));       Serial.print(G.lift);
  Serial.print(F(" roll="));       Serial.print(G.roll);
  Serial.print(F(" tPhase="));     Serial.print(G.tPhase);
  Serial.print(F(" standPitch=")); Serial.print(G.standPitch);
  Serial.print(F(" standKnee="));  Serial.println(G.standKnee);
}

// ============================================================ SERIAL HELPERS
char waitKey() { while (!Serial.available()) {} char k = Serial.read();
                 return (k == '\n' || k == '\r') ? waitKey() : k; }

// ============================================================ JOINT TEST
/* Moves ONE joint at a time so you can see with your eyes which servo does what,
   then record it. Do this before calibrating -- everything else depends on it. */
void jointTest() {
  attachAll();
  float p[12]; poseStand(p); moveTo(p, 500);
  uint8_t i = 0;
  Serial.println(F("\n--- JOINT TEST ---"));
  Serial.println(F("n/p next/prev joint   a/d sweep -/+ 15deg   0 back to 90"));
  Serial.println(F("R/P/K  mark this slot as Roll / Pitch / Knee   v flip direction"));
  Serial.println(F("w save & exit   x exit"));
  for (;;) {
    Serial.print(F("slot ")); Serial.print(i);
    Serial.print(F("  leg ")); Serial.print(i / 3);
    Serial.print(F(" (")); Serial.print((const __FlashStringHelper*)
      (i/3==0?PSTR("FL"):i/3==1?PSTR("FR"):i/3==2?PSTR("BL"):PSTR("BR")));
    Serial.print(F(")  sub ")); Serial.print(i % 3);
    Serial.print(F("  dir ")); Serial.print((int)DIR[i]);
    Serial.print(F("  angle ")); Serial.println(cur[i], 0);

    switch (waitKey()) {
      case 'n': i = (i + 1) % 12; break;
      case 'p': i = (i + 11) % 12; break;
      case 'a': writeNow(i, constrain(cur[i] - 15.0f, 20.0f, 160.0f)); break;
      case 'd': writeNow(i, constrain(cur[i] + 15.0f, 20.0f, 160.0f)); break;
      case '0': writeNow(i, 90.0f); break;
      case 'v': DIR[i] = -DIR[i]; writeNow(i, cur[i]);
                Serial.println(F("  direction flipped")); break;
      case 'R': ROLE[ROLL ] = i % 3; Serial.println(F("  -> ROLL"));  break;
      case 'P': ROLE[PITCH] = i % 3; Serial.println(F("  -> PITCH")); break;
      case 'K': ROLE[KNEE ] = i % 3; Serial.println(F("  -> KNEE"));  break;
      case 'w': saveAll(); return;
      case 'x': loadAll(); Serial.println(F("discarded")); return;
    }
  }
}

// ============================================================ CALIBRATION
/* Set every joint to a TRUE neutral: legs straight down, body level and square. */
void calibrate() {
  attachAll();
  float p[12]; poseStand(p); moveTo(p, 500);
  uint8_t i = 0;
  Serial.println(F("\n--- CALIBRATION ---"));
  Serial.println(F("n/p joint   -/+ nudge 5us   [/] nudge 25us   0 reset"));
  Serial.println(F("w save & exit   x exit"));
  for (;;) {
    Serial.print(F("slot ")); Serial.print(i);
    Serial.print(F(" leg ")); Serial.print(i / 3);
    Serial.print(F(" sub ")); Serial.print(i % 3);
    Serial.print(F("  trim ")); Serial.println(trim[i]);
    switch (waitKey()) {
      case 'n': i = (i + 1) % 12; break;
      case 'p': i = (i + 11) % 12; break;
      case '+': trim[i] += 5;  break;
      case '-': trim[i] -= 5;  break;
      case ']': trim[i] += 25; break;
      case '[': trim[i] -= 25; break;
      case '0': trim[i] = 0;   break;
      case 'w': saveAll(); return;
      case 'x': loadAll(); Serial.println(F("discarded")); return;
      default : continue;
    }
    trim[i] = constrain(trim[i], -400, 400);
    writeNow(i, cur[i]);
  }
}

// ============================================================ LIVE GAIT TUNING
/* The important one for a deadline: change the gait and see it immediately,
   no recompile, no re-upload. Take one step, adjust, take another. */
void tuneGait() {
  int16_t* f[6] = { &G.stepLen, &G.lift, &G.roll, &G.tPhase, &G.standPitch, &G.standKnee };
  const char* nm[6] = { "stepLen", "lift", "roll", "tPhase", "standPitch", "standKnee" };
  uint8_t k = 0;
  Serial.println(F("\n--- GAIT TUNE ---"));
  Serial.println(F("n/p field   -/+ by 1   [/] by 5   SPACE take one crawl step"));
  Serial.println(F("s stand   w save & exit   x exit"));
  for (;;) {
    Serial.print(nm[k]); Serial.print(F(" = ")); Serial.println(*f[k]);
    switch (waitKey()) {
      case 'n': k = (k + 1) % 6; break;
      case 'p': k = (k + 5) % 6; break;
      case '+': *f[k] += 1;  break;
      case '-': *f[k] -= 1;  break;
      case ']': *f[k] += 5;  break;
      case '[': *f[k] -= 5;  break;
      case ' ': crawlCycle(+1); break;
      case 's': stand(); break;
      case 'w': saveAll(); return;
      case 'x': loadAll(); Serial.println(F("discarded")); return;
    }
    G.tPhase    = constrain(G.tPhase, 60, 1200);
    G.stepLen   = constrain(G.stepLen, 0, 45);
    G.lift      = constrain(G.lift, 0, 60);
    G.roll      = constrain(G.roll, 0, 35);
    G.standKnee = constrain(G.standKnee, -40, 40);
    G.standPitch= constrain(G.standPitch, -40, 40);
  }
}

// ============================================================ MAIN
void setup() {
  Serial.begin(115200);
  while (!Serial && millis() < 2000) {}
  loadAll();
  for (uint8_t i = 0; i < 12; i++) cur[i] = 90.0f;
  attachAll();
  { float p[12]; poseStand(p);                  // ease into the stand, don't slam
    for (uint8_t i = 0; i < 12; i++) writeNow(i, 90.0f);
    moveTo(p, 700); }
  printConfig();
  Serial.println(F("ready.  j=map c=calib g=tune | s=stand W=walk F=trot t=turn r=relax"));
}

void loop() {
  if (!Serial.available()) return;
  switch (Serial.read()) {
    case 's': stand(); break;
    case 'w': crawlCycle(+1); Serial.println(F("crawl step")); break;
    case 'b': crawlCycle(-1); Serial.println(F("back step"));  break;
    case 'W': Serial.println(F("crawling - any key stops"));
              while (!Serial.available()) crawlCycle(+1);
              Serial.read(); stand(); break;
    case 'f': trotCycle(); Serial.println(F("trot step")); break;
    case 'F': Serial.println(F("trotting - any key stops"));
              while (!Serial.available()) trotCycle();
              Serial.read(); stand(); break;
    case 't': turnCycle(+1); Serial.println(F("turn")); break;
    case 'r': relax(); break;
    case 'j': jointTest(); break;
    case 'c': calibrate(); break;
    case 'g': tuneGait(); break;
    case '?': printConfig(); break;
  }
}
