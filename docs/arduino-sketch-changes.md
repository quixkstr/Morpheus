# Changes your Arduino sketch needs (AM/PM version)

For the team's own Arduino sketch. The Pi server now runs an AM/PM sequence and expects the Arduino to understand the commands below. Make these changes in your sketch, or use the reference sketch in `arduino/morpheus/morpheus.ino` if that's easier.

## What the Pi sends, in order

For a run with 2 purple and 1 yellow in AM, and 1 yellow in PM, the Arduino receives exactly this, one line at a time. The Pi waits for the reply to each line before sending the next.

```
D1   ->  OK 1      purple pill into the AM half
D1   ->  OK 1      purple pill into the AM half
D2   ->  OK 2      yellow pill into the AM half
R    ->  OK R      bottle turns 180 degrees, PM half now under the chutes
D2   ->  OK 2      yellow pill into the PM half
        (the Pi waits 7 seconds; the Arduino does nothing)
H    ->  OK H      bottle turns 180 degrees back, AM half under the chutes again
```

`R` and `H` are always sent, even when AM or PM has no pills. The 7 second wait is handled by the Pi, so the Arduino does not need a timer.

## The commands your sketch must handle

| Received | Do this | Then reply |
|---|---|---|
| `D1` | Release one **purple** pill (one 90 degree turn of the purple dispenser) | `OK 1` |
| `D2` | Release one **yellow** pill (one 90 degree turn of the yellow dispenser) | `OK 2` |
| `R` | Turn the bottle stepper 180 degrees, AM to PM | `OK R` |
| `H` | Turn the bottle stepper 180 degrees back, PM to AM | `OK H` |
| anything else | Nothing | `ERR unknown command` |

## Optional: status LED commands

If your sketch drives the three status LEDs, it also needs these. A sketch without them still works; the Pi ignores the `ERR unknown command` replies.

| Received | Do this | Then reply |
|---|---|---|
| `S1` | Dispensing LED on, complete LED off | `OK S1` |
| `S2` | Dispensing LED off, complete LED on | `OK S2` |
| `S0` | Both off | `OK S0` |
| `P` | Note the time (heartbeat). Connected LED on if one arrived in the last 6 s. | Nothing |

The full sequence for a run becomes `S1`, AM pills, `R`, PM pills, `S2`, 7 s pause, `H`, `S0`. `P` lines can arrive at any time between commands.

## Rules the Pi relies on

1. **Serial at 9600 baud.** `Serial.begin(9600);` in `setup()`.
2. **One command per line.** Each command ends with a newline (`\n`). Read characters until the newline, then act on the whole line. Ignore `\r` if it appears.
3. **Reply only when the motor has finished moving.** The Pi treats the reply as "done" and sends the next command straight away. If you reply before the move ends, the next move starts on top of it.
4. **Reply with exactly the text in the table,** followed by a newline. `Serial.println("OK 1");` does both. Spelling and the single space matter.
5. **Reply within the time limit,** or the Pi reports that the Arduino did not answer:
   - `D1`, `D2`: 10 seconds
   - `R`, `H`: 20 seconds
   If a 180 degree bottle turn takes longer than 20 s with your motor speed, tell whoever maintains the Pi code to raise `ROTATE_TIMEOUT` in `controller/motors.py`.
6. **Don't print anything else** on Serial while a command is running. Debug `Serial.print` lines get read as the reply and the Pi rejects them as unexpected. A single `READY` line printed in `setup()` is fine, because the Pi discards anything sent while the board boots.
7. **To report a problem,** reply `ERR` followed by the command and a short reason, for example `ERR 2 empty` or `ERR R jammed`. The reason is shown in the app.

## Direction of the bottle turns

`H` should turn the bottle **back the opposite way** from `R`, so it returns along the same path. With a 28BYJ-48 style stepper and the Stepper library, that means the same number of steps with the opposite sign:

```cpp
const int STEPS_PER_HALF_TURN = 1024;   // 2048 steps per full turn on a 28BYJ-48; check yours

void rotateBottleToPM() { bottleStepper.step(STEPS_PER_HALF_TURN); }
void rotateBottleToAM() { bottleStepper.step(-STEPS_PER_HALF_TURN); }
```

If the bottle ends up slightly off after many runs, the step count is a little wrong for your motor. Adjust `STEPS_PER_HALF_TURN` until a full `R` then `H` lands exactly where it started.

## Starting position

The Arduino can't know where the bottle is when it powers on, because the stepper has no position sensor. The rule is: **before each run, the bottle sits with the AM half under the chutes.** The `H` at the end of every run puts it back there. If a run stops partway (power cut, jam), the app says where the bottle was left, and someone turns it back to AM by hand.

## Minimal example of the command handling

If your sketch already has working motor functions, this is the part to add. Replace the four function names with yours.

```cpp
String line = "";

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') { handle(line); line = ""; }
    else if (c != '\r' && line.length() < 16) line += c;
  }
}

void handle(String cmd) {
  cmd.trim();
  if (cmd.length() == 0) return;
  if (cmd == "D1")      { dispensePurple();    Serial.println("OK 1"); }
  else if (cmd == "D2") { dispenseYellow();    Serial.println("OK 2"); }
  else if (cmd == "R")  { rotateBottleToPM();  Serial.println("OK R"); }
  else if (cmd == "H")  { rotateBottleToAM();  Serial.println("OK H"); }
  else                  { Serial.println("ERR unknown command"); }
}
```

## Testing without the Pi

Open the Arduino IDE's Serial Monitor at 9600 baud with the line ending set to **Newline**, and type the commands by hand:

1. `D1`: purple dispenser turns once, `OK 1` appears.
2. `D2`: yellow dispenser turns once, `OK 2` appears.
3. `R`: bottle turns half a turn, `OK R` appears.
4. `H`: bottle turns back to where it started, `OK H` appears.

If all four work, the Pi will work with it. Close the Serial Monitor before plugging the Uno into the Pi; only one program can use the port at a time.
