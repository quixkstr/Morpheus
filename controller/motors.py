"""
Motor control: the Pi's side of the USB link to the Arduino Uno.

The server calls three functions:
    dispense_one(slot)   release one pill from slot 1 (purple) or 2 (yellow)
    rotate_to_pm()       turn the bottle 180 degrees so the PM half is under the chutes
    return_to_am()       turn the bottle back 180 degrees to the starting (AM) position

Each sends one command to the Arduino and waits for its reply.

Messages (plain text, one per line, 9600 baud):
    Pi -> Arduino    D1                dispense one pill from slot 1
    Arduino -> Pi    OK 1              done
    Pi -> Arduino    R                 rotate bottle to the PM half
    Arduino -> Pi    OK R              done
    Pi -> Arduino    H                 rotate bottle back to the AM half (home)
    Arduino -> Pi    OK H              done
    Arduino -> Pi    ERR <what> <why>  failed; the reason is shown in the app
    Pi -> Arduino    S1 / S2 / S0      status LEDs: dispensing / complete / off
    Arduino -> Pi    OK S1 (etc.)      done
    Pi -> Arduino    P                 heartbeat while the app is open; no reply needed

See docs/arduino-link.md for the full protocol.

The server starts even when no Arduino is plugged in. Each command
tries to connect if needed, so the Arduino can be plugged in later
without restarting anything.
"""

import glob
import os
import threading
import time

import serial  # sudo apt install python3-serial

BAUD = 9600
SLOTS = (1, 2)
PILL_TIMEOUT = 10.0    # seconds to wait for one pill
ROTATE_TIMEOUT = 20.0  # seconds to wait for a 180 degree bottle turn
BOOT_WAIT = 2.0        # an Uno restarts when its port is opened; let it boot

# Set MORPHEUS_PORT to force a port, e.g. MORPHEUS_PORT=/dev/ttyACM0
PORT_OVERRIDE = os.environ.get("MORPHEUS_PORT")

_link = None
_io = threading.Lock()  # one conversation with the Arduino at a time


class DispenseError(Exception):
    """Raised when the Arduino could not do what was asked (jam, empty slot, no Arduino)."""


def find_port():
    """Return the Arduino's serial port, or None if nothing is plugged in."""
    if PORT_OVERRIDE:
        return PORT_OVERRIDE
    # A genuine Uno appears as ttyACM*, most clones as ttyUSB*.
    for pattern in ("/dev/serial/by-id/*rduino*", "/dev/ttyACM*", "/dev/ttyUSB*"):
        found = sorted(glob.glob(pattern))
        if found:
            return found[0]
    return None


def connect():
    """Open the link to the Arduino if it is not already open."""
    global _link
    if _link is not None and _link.is_open:
        return _link
    port = find_port()
    if port is None:
        raise DispenseError("Arduino not found. Check the USB cable.")
    try:
        _link = serial.Serial(port, BAUD, timeout=PILL_TIMEOUT)
    except serial.SerialException as e:
        _link = None
        raise DispenseError(f"Could not open the Arduino on {port}: {e}")
    time.sleep(BOOT_WAIT)
    _link.reset_input_buffer()  # discard the Arduino's start-up message
    return _link


def disconnect():
    global _link
    if _link is not None:
        try:
            _link.close()
        except Exception:
            pass
    _link = None


def setup():
    """Called once when the server starts."""
    try:
        connect()
        print(f"Arduino connected on {_link.port}")
    except DispenseError as e:
        print(f"Warning: {e} The server will keep trying on each dispense.")


def _command(cmd: str, what: str, timeout: float, expected: str = None) -> None:
    """Send one command and wait for its OK reply. Raises DispenseError otherwise."""
    if expected is None:
        expected = f"OK {cmd[1:] or cmd}"   # D1 -> "OK 1", R -> "OK R", H -> "OK H"
    with _io:
        link = connect()
        try:
            link.timeout = timeout
            link.reset_input_buffer()
            link.write(f"{cmd}\n".encode("ascii"))
            link.flush()
            reply = link.readline().decode("ascii", errors="replace").strip()
        except (serial.SerialException, OSError) as e:
            disconnect()  # unplugged mid-job; reconnect on the next try
            raise DispenseError(f"Lost the connection to the Arduino: {e}")

    if not reply:
        raise DispenseError(f"The Arduino did not answer ({what}).")
    if reply == expected:
        return
    if reply.startswith("ERR"):
        reason = reply[3:].strip()
        tag = cmd[1:] or cmd
        if reason.startswith(tag):
            reason = reason[len(tag):].strip()
        raise DispenseError(f"{what.capitalize()}: {reason or 'the Arduino reported a fault'}")
    raise DispenseError(f"Unexpected reply from the Arduino: {reply!r}")


def dispense_one(slot: int) -> None:
    """Release exactly one pill from the given slot (1 or 2). Blocks until done."""
    if slot not in SLOTS:
        raise DispenseError(f"No such slot: {slot}")
    _command(f"D{slot}", f"slot {slot}", PILL_TIMEOUT)


def rotate_to_pm() -> None:
    """Turn the bottle 180 degrees so the PM half is under the chutes."""
    _command("R", "turning the bottle to PM", ROTATE_TIMEOUT)


def return_to_am() -> None:
    """Turn the bottle back 180 degrees to the starting (AM) position."""
    _command("H", "returning the bottle to AM", ROTATE_TIMEOUT)


# Status LEDs on the Arduino. Best effort: a sketch without LED support
# answers "ERR unknown command", which is ignored so dispensing still works.
LED_IDLE, LED_DISPENSING, LED_COMPLETE = 0, 1, 2


def set_status_leds(mode: int) -> None:
    """S1 = dispensing LED on, S2 = complete LED on, S0 = both off."""
    try:
        _command(f"S{mode}", "status LEDs", 2.0, expected=f"OK S{mode}")
    except DispenseError:
        pass


def heartbeat() -> None:
    """Tell the Arduino the app and Pi are still connected (turns on its connected LED).

    Skipped if a command is in progress; the Arduino counts that as contact too.
    """
    if not _io.acquire(blocking=False):
        return
    try:
        link = connect()
        link.reset_input_buffer()
        link.write(b"P\n")
        link.flush()
        link.timeout = 0.3
        link.readline()  # swallow a reply, if this sketch sends one
    except DispenseError:
        pass  # no Arduino plugged in
    except (serial.SerialException, OSError):
        disconnect()
    finally:
        _io.release()


def shutdown():
    """Called when the server stops."""
    disconnect()
