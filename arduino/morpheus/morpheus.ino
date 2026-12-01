/*
  Morpheus pill dispenser: reference Arduino sketch (AM/PM version).

  The team has its own sketch; this one is the fallback. It handles
  the commands the Pi sends, with the motor moves left as placeholders.
  See docs/arduino-sketch-changes.md for the full rules.

      Pi -> Arduino    D1 / D2      dispense one purple / yellow pill
      Arduino -> Pi    OK 1 / OK 2  done
      Pi -> Arduino    R            turn the bottle 180 degrees to the PM half
      Arduino -> Pi    OK R         done
      Pi -> Arduino    H            turn the bottle 180 degrees back to the AM half
      Arduino -> Pi    OK H         done
      Arduino -> Pi    ERR ...      failed, with a short reason
      Pi -> Arduino    S1 / S2 / S0 status LEDs: dispensing / complete / off
      Arduino -> Pi    OK S1 (etc.) done
      Pi -> Arduino    P            heartbeat while the app is open (no reply)

  Test without the Pi: open the Serial Monitor at 9600 baud, line
  ending set to "Newline", and type D1, D2, R, H.

  TO CONNECT YOUR MOTOR CODE: fill in the four functions at the bottom.
  Nothing else needs to change.
*/

const long BAUD = 9600;          // must match BAUD in controller/motors.py

// One pill = this many 90 degree turns of a dispenser.
const int TURNS_PER_PILL = 1;

// Which dispensers have a motor connected. Set to false to have the
// Arduino answer "not wired" instead of moving.
//                              slot:   1 purple  2 yellow
const bool SLOT_WIRED[2] =          {   true,     true   };

// Status LEDs (each through a 220 to 330 ohm resistor to GND). Change pins to suit.
const int LED_CONNECTED  = A2;  // green: app, Pi and Arduino all talking
const int LED_DISPENSING = A3;  // yellow: a run is dispensing pills
const int LED_COMPLETE   = A4;  // blue: all pills in, until the bottle is back at AM

// The Pi sends a heartbeat every 2 s while the app is open. If nothing
// arrives for this long, the connected LED goes off.
const unsigned long LINK_TIMEOUT_MS = 6000;
unsigned long lastHeard = 0;
bool heardAny = false;

String line = "";

void setup() {
  Serial.begin(BAUD);
  pinMode(LED_BUILTIN, OUTPUT);
  pinMode(LED_CONNECTED, OUTPUT);
  pinMode(LED_DISPENSING, OUTPUT);
  pinMode(LED_COMPLETE, OUTPUT);
  setupMotors();
  Serial.println("READY");
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') {
      handle(line);
      line = "";
      // Count the end of a command as contact too, so a long motor move
      // does not make the connected LED blink off.
      lastHeard = millis();
    } else if (c != '\r' && line.length() < 16) {
      line += c;
    }
  }
  bool connected = heardAny && (millis() - lastHeard < LINK_TIMEOUT_MS);
  digitalWrite(LED_CONNECTED, connected ? HIGH : LOW);
}

void setStatusLeds(bool dispensing, bool complete) {
  digitalWrite(LED_DISPENSING, dispensing ? HIGH : LOW);
  digitalWrite(LED_COMPLETE, complete ? HIGH : LOW);
}

void handle(String cmd) {
  cmd.trim();
  if (cmd.length() == 0) return;
  lastHeard = millis();
  heardAny = true;

  if (cmd == "P") {          // heartbeat: no reply
    return;
  }

  if (cmd == "S1") { setStatusLeds(true, false);  Serial.println("OK S1"); return; }
  if (cmd == "S2") { setStatusLeds(false, true);  Serial.println("OK S2"); return; }
  if (cmd == "S0") { setStatusLeds(false, false); Serial.println("OK S0"); return; }

  if (cmd == "PING") {
    Serial.println("READY");
    return;
  }

  if (cmd == "R") {
    rotateBottleToPM();
    Serial.println("OK R");
    return;
  }

  if (cmd == "H") {
    rotateBottleToAM();
    Serial.println("OK H");
    return;
  }

  if (cmd.length() == 2 && cmd[0] == 'D' && (cmd[1] == '1' || cmd[1] == '2')) {
    int slot = cmd[1] - '0';
    if (!SLOT_WIRED[slot - 1]) {
      Serial.print("ERR ");
      Serial.print(slot);
      Serial.println(" not wired");
      return;
    }
    for (int i = 0; i < TURNS_PER_PILL; i++) {
      rotate90(slot);
    }
    Serial.print("OK ");
    Serial.println(slot);
    return;
  }

  Serial.println("ERR unknown command");
}

/* ------------------------------------------------------------------
   Motor code. This is the part the hardware side owns.
   Every function must return only after its motor has stopped,
   because the reply to the Pi is sent as soon as it returns.
   ------------------------------------------------------------------ */

// Runs once at power-up. Set pin modes or create stepper objects here.
void setupMotors() {
}

// Turn the given dispenser 90 degrees: slot 1 = purple, slot 2 = yellow.
// PLACEHOLDER: flashes the on-board LED once.
void rotate90(int slot) {
  blink(1);
}

// Turn the bottle 180 degrees so the PM half is under the chutes.
// PLACEHOLDER: flashes the on-board LED twice.
void rotateBottleToPM() {
  blink(2);
}

// Turn the bottle 180 degrees back (the opposite direction to
// rotateBottleToPM) so the AM half is under the chutes again.
// PLACEHOLDER: flashes the on-board LED three times.
void rotateBottleToAM() {
  blink(3);
}

void blink(int times) {
  for (int i = 0; i < times; i++) {
    digitalWrite(LED_BUILTIN, HIGH);
    delay(250);
    digitalWrite(LED_BUILTIN, LOW);
    delay(200);
  }
}
