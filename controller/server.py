"""
Morpheus controller server.

Runs on the Raspberry Pi. It does two jobs:
  1. Serves the app (index.html in the repo root) so a phone on the
     Pi's WiFi can open it at http://10.42.0.1
  2. Accepts dispense requests from the app and drives the Arduino.

A run goes in this order:
  AM pills (purple, then yellow) -> bottle turns to PM -> PM pills
  -> wait RETURN_DELAY seconds -> bottle turns back to AM
The bottle always turns to PM and back, even if AM or PM has no pills,
so pills never land in the wrong half.

Endpoints
  GET  /          the app
  POST /dispense  body: {"am": [{"slot": 1, "count": 2}, ...],
                         "pm": [{"slot": 2, "count": 1}, ...]}
                  starts the run in the background; 409 if already busy
  GET  /status    current progress, polled by the app while dispensing
  POST /reset     clears a finished or failed run

Status LEDs on the Arduino:
  connected   on while the app is open (it checks in every few seconds)
              and the Pi can reach the Arduino; the Pi sends a heartbeat
  dispensing  on from the start of a run until the last PM pill
  complete    on from the last PM pill until the bottle is back at AM

Run by hand for testing:   sudo python3 controller/server.py
On the Pi it runs as a systemd service; see docs/pi-setup.md
"""

import threading
import time
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

import motors

ROOT = Path(__file__).resolve().parent.parent  # repo root, where index.html lives
PORT = 80
MAX_PER_SLOT = 10       # per slot, per half (AM or PM)
SLOTS = (1, 2)          # 1 = purple, 2 = yellow
PHASES = ("am", "pm")
RETURN_DELAY = 7.0      # seconds after the last PM pill before the bottle turns back
APP_TIMEOUT = 10.0      # app counts as connected if it checked in this recently
HEARTBEAT_EVERY = 2.0   # seconds between heartbeats to the Arduino

app = Flask(__name__, static_folder=None)


def empty_counts():
    return {p: {s: 0 for s in SLOTS} for p in PHASES}


# Shared progress record. Only the worker thread writes it while a run is going.
# phase: None | "am" | "to_pm" | "pm" | "waiting" | "returning"
# bottle: which half is under the chutes: "am" | "pm" | "unknown"
state = {
    "state": "idle",          # idle | dispensing | done | error
    "phase": None,
    "bottle": "am",
    "job": {"am": [], "pm": []},
    "dispensed": empty_counts(),
    "current_slot": None,
    "return_at": None,
    "error": None,
    "updated": time.time(),
}
lock = threading.Lock()
last_app_contact = 0.0   # when the app last made any request


def touch(**changes):
    with lock:
        state.update(changes)
        state["updated"] = time.time()


def snapshot():
    with lock:
        snap = {k: v for k, v in state.items() if k != "return_at"}
        snap["dispensed"] = {
            p: {str(s): n for s, n in counts.items()}
            for p, counts in state["dispensed"].items()
        }
        # Seconds left before the bottle turns back. Sent as a duration, not a
        # clock time, so the phone's clock does not need to match the Pi's.
        ra = state["return_at"]
        snap["return_in"] = max(0.0, round(ra - time.time(), 1)) if ra else None
        return snap


def dispense_phase(phase, items):
    touch(phase=phase)
    for item in items:
        slot = item["slot"]
        for _ in range(item["count"]):
            touch(current_slot=slot)
            motors.dispense_one(slot)
            with lock:
                state["dispensed"][phase][slot] += 1
                state["updated"] = time.time()
    touch(current_slot=None)


def worker(job):
    try:
        motors.set_status_leds(motors.LED_DISPENSING)
        dispense_phase("am", job["am"])

        touch(phase="to_pm", bottle="unknown")
        motors.rotate_to_pm()
        touch(bottle="pm")

        dispense_phase("pm", job["pm"])
        motors.set_status_leds(motors.LED_COMPLETE)

        touch(phase="waiting", return_at=time.time() + RETURN_DELAY)
        time.sleep(RETURN_DELAY)

        touch(phase="returning", return_at=None, bottle="unknown")
        motors.return_to_am()
        motors.set_status_leds(motors.LED_IDLE)
        touch(bottle="am", phase=None, state="done")
    except Exception as e:
        message = str(e) if isinstance(e, motors.DispenseError) else f"Controller fault: {e}"
        with lock:
            where = state["bottle"]
        if where == "pm":
            message += " The bottle was left at the PM half; turn it back to AM by hand."
        elif where == "unknown":
            message += " The bottle stopped mid-turn; set it back to AM by hand."
        touch(state="error", error=message, current_slot=None, return_at=None)
        motors.set_status_leds(motors.LED_IDLE)


def parse_items(items, phase):
    if items is None:
        return []
    if not isinstance(items, list):
        raise ValueError(f'"{phase}" must be a list')
    out, seen = [], set()
    for item in items:
        try:
            slot, count = int(item["slot"]), int(item["count"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"Each {phase.upper()} item needs an integer slot and count")
        if slot not in SLOTS:
            raise ValueError(f"Slot must be 1 or 2, got {slot}")
        if slot in seen:
            raise ValueError(f"Slot {slot} listed twice in {phase.upper()}")
        if not 0 <= count <= MAX_PER_SLOT:
            raise ValueError(f"{phase.upper()} count for slot {slot} must be 0 to {MAX_PER_SLOT}")
        seen.add(slot)
        if count:
            out.append({"slot": slot, "count": count})
    out.sort(key=lambda i: i["slot"])  # purple first, then yellow
    return out


def parse_job(body):
    """Validate the request body and return a clean job, or raise ValueError."""
    if not isinstance(body, dict) or not ("am" in body or "pm" in body):
        raise ValueError('Body must be {"am": [...], "pm": [...]}')
    job = {p: parse_items(body.get(p), p) for p in PHASES}
    if not job["am"] and not job["pm"]:
        raise ValueError("Nothing to dispense")
    return job


def heartbeat_loop():
    """Keep the Arduino's connected LED on while the app is open."""
    while True:
        if time.time() - last_app_contact < APP_TIMEOUT:
            motors.heartbeat()
        time.sleep(HEARTBEAT_EVERY)


@app.before_request
def note_app_contact():
    global last_app_contact
    last_app_contact = time.time()


@app.get("/")
def index():
    return send_from_directory(ROOT, "index.html")


@app.get("/status")
def status():
    return jsonify(snapshot())


@app.post("/dispense")
def dispense():
    try:
        job = parse_job(request.get_json(silent=True))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    with lock:
        if state["state"] == "dispensing":
            return jsonify({"error": "Already dispensing"}), 409
        state.update(
            state="dispensing",
            phase="am",
            job=job,
            dispensed=empty_counts(),
            current_slot=None,
            return_at=None,
            error=None,
            updated=time.time(),
        )
    threading.Thread(target=worker, args=(job,), daemon=True).start()
    return jsonify(snapshot()), 202


@app.post("/reset")
def reset():
    """Clear a finished or failed run. Call after setting the bottle back to AM by hand."""
    with lock:
        if state["state"] == "dispensing":
            return jsonify({"error": "Cannot reset while dispensing"}), 409
        state.update(state="idle", phase=None, bottle="am", job={"am": [], "pm": []},
                     dispensed=empty_counts(), current_slot=None, return_at=None,
                     error=None, updated=time.time())
    return jsonify(snapshot())


@app.after_request
def no_cache(resp):
    # The phone should always load the newest index.html after a git pull.
    resp.headers["Cache-Control"] = "no-store"
    return resp


if __name__ == "__main__":
    motors.setup()
    threading.Thread(target=heartbeat_loop, daemon=True).start()
    try:
        app.run(host="0.0.0.0", port=PORT, threaded=True)
    finally:
        motors.shutdown()
