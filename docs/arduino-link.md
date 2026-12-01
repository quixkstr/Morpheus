# Pi to Arduino link

The Arduino Uno R3 drives the stepper motors: one dispenser each for the purple and yellow pills, and one under the split pill bottle that turns it between its AM and PM halves. The Pi tells it what to do over the USB cable that connects them.

If you are adapting the team's own sketch, `arduino-sketch-changes.md` lists exactly what it must handle.

```
phone (app)  --WiFi-->  Pi (controller/server.py)  --USB-->  Arduino (arduino/morpheus)  -->  motors
```

The Pi side has been tested against a simulated Arduino only. It has not yet been run against the real board.

## Messages

Plain text, one message per line, 9600 baud. The Pi sends one command at a time and waits for the reply before sending the next, so the app's progress display follows the real mechanism.

| Direction | Message | Meaning |
|---|---|---|
| Pi to Arduino | `D1` | Dispense one purple pill |
| Pi to Arduino | `D2` | Dispense one yellow pill |
| Arduino to Pi | `OK 1` / `OK 2` | Done |
| Pi to Arduino | `R` | Turn the bottle 180 degrees so the PM half is under the chutes |
| Arduino to Pi | `OK R` | Done |
| Pi to Arduino | `H` | Turn the bottle 180 degrees back so the AM half is under the chutes |
| Arduino to Pi | `OK H` | Done |
| Arduino to Pi | `ERR 2 not wired` | Failed. The reason is shown in the app. |
| Pi to Arduino | `S1` | Status LEDs: dispensing on, complete off |
| Pi to Arduino | `S2` | Status LEDs: dispensing off, complete on |
| Pi to Arduino | `S0` | Status LEDs: both off |
| Arduino to Pi | `OK S1` / `OK S2` / `OK S0` | Done |
| Pi to Arduino | `P` | Heartbeat, every 2 s while the app is open. No reply. |
| Pi to Arduino | `PING` | Arduino answers `READY` (for testing) |

A run always goes: `S1`, AM pills (purple, then yellow), `R`, PM pills, `S2`, a 7 second pause, `H`, `S0`. If a run fails, the Pi sends `S0`. The bottle turns even when AM or PM has no pills, so pills never land in the wrong half. The 7 second pause is timed by the Pi.

If the Arduino does not answer within 10 seconds for a pill, or 20 seconds for a bottle turn, the Pi reports a fault to the app.

## Status LEDs

Three LEDs on the Arduino, each through a 220 to 330 ohm resistor to GND. The reference sketch uses pins A2, A3 and A4 (the analog pins work as ordinary on/off outputs); change them at the top of the sketch.

| LED | On when |
|---|---|
| Connected (green, A2) | The app is open on a phone and the Pi can reach the Arduino. The app checks in with the Pi every 3 s and the Pi sends `P` every 2 s while it hears from the app. The LED goes off about 15 s after the app is closed, the phone leaves the WiFi, the Pi stops, or the USB cable is pulled. |
| Dispensing (yellow, A3) | From the start of a run until the last PM pill |
| Complete (blue, A4) | From the last PM pill until the bottle is back at AM |

The LED commands are optional for the Arduino: if a sketch answers them with `ERR unknown command`, the Pi ignores that and keeps dispensing.

## Arduino: add the motor code and upload

1. Open `arduino/morpheus/morpheus.ino` in the Arduino IDE (or your own sketch, after the changes in `arduino-sketch-changes.md`).
2. Fill in the motor functions at the bottom: `rotate90(slot)` for the dispensers, `rotateBottleToPM()` and `rotateBottleToAM()` for the bottle, and any pin setup in `setupMotors()`. As uploaded, they only flash the on-board LED (once for a pill, twice for `R`, three times for `H`), so the link can be tested with no motors.
3. Check the settings at the top:
   - `TURNS_PER_PILL`: how many 90 degree turns release one pill (1 by default).
   - `SLOT_WIRED`: set a dispenser to `false` if its motor is not connected yet.
4. Upload to the Uno.
5. Test from the IDE before involving the Pi: open the Serial Monitor at 9600 baud with line ending "Newline" and type `D1`, `D2`, `R`, `H`. Each should move its motor and print `OK 1`, `OK 2`, `OK R`, `OK H`.

Close the Serial Monitor before plugging the Uno into the Pi. Only one program can use the port at a time.

## Pi: install and connect

```bash
sudo apt install -y python3-serial
cd ~/Morpheus && git pull
sudo systemctl restart morpheus
```

Plug the Uno into any USB port on the Pi. Check the Pi sees it:

```bash
ls /dev/ttyACM* /dev/ttyUSB*
sudo journalctl -u morpheus -n 20
```

A genuine Uno appears as `/dev/ttyACM0`; most clones appear as `/dev/ttyUSB0`. The log should say `Arduino connected on ...`. The server finds the port by itself. To force one, add this line under `[Service]` in `/etc/systemd/system/morpheus.service`, then run `sudo systemctl daemon-reload && sudo systemctl restart morpheus`:

```
Environment=MORPHEUS_PORT=/dev/ttyACM0
```

Then put the bottle with its AM half under the chutes, open the app, set purple to 1 in AM and yellow to 1 in PM, and dispense. Purple dispenses, the bottle turns, yellow dispenses, and 7 seconds later the bottle turns back.

## Things to know

- **Power the motors separately.** Do not run stepper motors from the Uno's 5V pin or from USB power. Give the driver board its own supply and connect that supply's ground to an Arduino GND pin. Otherwise the Uno can reset mid-dispense, which shows up in the app as "The Arduino did not answer".
- **The Uno restarts when the Pi opens the port.** The Pi waits two seconds for it to boot and then keeps the port open, so this only happens once when the server starts.
- **Plugging in later is fine.** The server starts without an Arduino and tries to connect on each dispense.
- **The motor functions must not return until the motor has stopped,** because `OK` is sent as soon as they return.
- **The bottle must start with its AM half under the chutes.** The stepper has no position sensor, so the Arduino can't check. Every run ends by turning it back there. If a run stops partway, the app says where the bottle was left; turn it back to AM by hand.
