# Xiaomi Mi Smart Standing Fan P5 — Domoticz plugin design

Date: 2026-12-12

## Intent

The owner has a Xiaomi Wi-Fi fan, model `dmaker.fan.p5` (shows on the network as
`dmaker-fan-p5_mi…`, local IP `192.168.0.15`), and wants to control it fully from Domoticz:
power, and every setting python-miio exposes for this model. It goes in this repo, which
the owner uses only for this fan. It follows the conventions of the repo's former
`PhilipsBulb/` plugin (IP + token parameters, python-miio, one Domoticz device per control);
that plugin was removed because the owner has no bulb.

Success: every control below works from the Domoticz dashboard, scenes and timers, and the
dashboard shows changes made with the fan's buttons, its remote, or Mi Home within about a minute.

## Goals

- One Domoticz plugin, `FanP5/`, exposing all controls of the fan (table below).
- Domoticz never freezes or slows down because of the fan, including when the fan is
  unplugged or unreachable.
- Easy to troubleshoot: the IP/token can be checked outside Domoticz with one command.

## Non-goals

- Other fan models (1C, P9, P10, …). The code should not prevent adding them later, but no
  model switch or abstraction is built now.
- Any other Xiaomi device (the `PhilipsBulb/` plugin was removed from the repo).
- Sensor devices (the P5 has none).

## Anti-goals

- Calling python-miio inside the Domoticz plugin process (see Constraints).
- Any code path where a slow or offline fan blocks a Domoticz callback.

## Constraints

- Domoticz runs each Python plugin in a sub-interpreter. Recent `cryptography` releases
  (a python-miio dependency, built with PyO3) refuse to load in sub-interpreters, and any
  blocking network call inside a callback stalls the plugin system (see repo README,
  "Troubleshooting"). So python-miio must run in a separate, ordinary Python process.
- python-miio API used (current release 0.5.12, `from miio import FanP5`; enums
  `OperationMode` and `MoveDirection` live in `miio.fan_common` in 0.5.12 and in
  `miio.integrations.dmaker.fan.fan` on master; load them from `FanP5`'s own module). The P5
  uses the classic miIO protocol (not MIoT).
  - `FanP5(ip, token)`; `status()` → `FanStatusP5` with `is_on`, `mode`
    (`OperationMode.Normal` = "normal" / `OperationMode.Nature` = "nature"),
    `speed` (1–100), `oscillate`, `angle` (30/60/90/120/140), `led`, `buzzer`,
    `child_lock`, `delay_off_countdown` (**seconds**).
  - `on()`, `off()`, `set_mode(OperationMode)`, `set_speed(0..100)`,
    `set_oscillate(bool)`, `set_angle(30|60|90|120|140)`, `set_rotate(MoveDirection)`
    (moves the head 5° left/right), `set_led(bool)`, `set_buzzer(bool)`,
    `set_child_lock(bool)`, `delay_off(minutes)` (**minutes**).
- No third-party dependency inside the plugin itself: standard library + `Domoticz` only.

## Approaches considered

1. **Call python-miio directly from the plugin** (as the removed `PhilipsBulb` plugin did). Least code, but
   likely fails to import on current installs and freezes Domoticz on an unreachable fan.
2. **Separate helper script run as a subprocess — chosen.** A small CLI script runs
   python-miio in its own Python process; the plugin launches it without waiting and reads
   its JSON output on later heartbeats. Avoids both problems and doubles as a debugging
   tool. Cost: a change takes ~1–2 s to show in Domoticz (process start + miio import).
3. **Speak the miIO protocol directly** via Domoticz's own UDP connections. Fastest and
   fully native, but means implementing the encrypted protocol by hand and dropping
   python-miio, which the repo is built around.

The owner picked approach 2.

## Design

### Files

```
FanP5/
  plugin.py      # Domoticz plugin (no python-miio import)
  fanp5.py       # helper CLI, the only code that imports miio
tests/
  test_fanp5_helper.py
  test_fanp5_plugin.py
README.md        # add a FanP5 section: install, parameters, troubleshooting
```

### Domoticz devices

Created in `onStart` if missing. Units are fixed so the user's dashboard/scenes survive restarts.

| Unit | Name | Domoticz type | Values → helper command |
|---|---|---|---|
| 1 | Fan | Dimmer (244/73, Switchtype 7) | On/Off → `power on|off`; Set Level 1–100 → `speed <n>` (setting a level while off also turns the fan on) |
| 2 | Mode | Selector (244/62, Switchtype 18) | 10 Straight, 20 Natural → `mode normal|nature` |
| 3 | Oscillation | Switch (244/73, Switchtype 0) | `oscillate on|off` |
| 4 | Oscillation angle | Selector | 10 = 30°, 20 = 60°, 30 = 90°, 40 = 120°, 50 = 140° → `angle <deg>` |
| 5 | Turn left | Push button (244/73, Switchtype 9) | press → `rotate left` |
| 6 | Turn right | Push button | press → `rotate right` |
| 7 | LED | Switch | `led on|off` |
| 8 | Buzzer | Switch | `buzzer on|off` |
| 9 | Child lock | Switch | `child_lock on|off` |
| 10 | Off timer | Selector | 0 Off, 10 = 30 min, 20 = 1 h, 30 = 2 h, 40 = 4 h, 50 = 8 h → `delay_off <minutes>` |

- Power and speed share one dimmer: the slider is the speed, the switch is power. When the
  fan is off, the dimmer is Off and keeps the last speed as its level.
- Mode and Oscillation angle selectors hide their "Off" level (`LevelOffHidden: true`);
  Off timer shows it.
- Selector updates use `nValue = 1 if level > 0 else 0`, `sValue = str(level)`.
- Turn left/right have no state to sync; they are never updated from status.
- Device names are defaults; users may rename them in Domoticz.

### Plugin parameters

| Field | Label | Default |
|---|---|---|
| Address | IP Address | `192.168.0.15` |
| Password | Token | (32 hex chars) |
| Mode1 | Python interpreter | `/usr/bin/python3` — the Python that has python-miio installed |
| Mode6 | Debug | Normal / Debug |

### Helper CLI (`FanP5/fanp5.py`)

```
MIIO_TOKEN=<token> python3 fanp5.py --ip 192.168.0.15 status
MIIO_TOKEN=<token> python3 fanp5.py --ip 192.168.0.15 set speed 60
```

- Commands: `status`; `set power on|off`, `set speed 1..100`, `set mode normal|nature`,
  `set oscillate on|off`, `set angle 30|60|90|120|140`, `set rotate left|right`,
  `set led on|off`, `set buzzer on|off`, `set child_lock on|off`, `set delay_off <minutes>`.
- Token is read from the `MIIO_TOKEN` environment variable (or `--token` for manual use),
  so it doesn't appear in the process list when launched by the plugin.
- Every invocation prints exactly one JSON object on stdout and exits 0:
  - success: `{"ok": true, "status": {"power": true, "mode": "normal", "speed": 60,
    "oscillate": false, "angle": 120, "led": true, "buzzer": false,
    "child_lock": false, "delay_off_minutes": 0}}` — `delay_off_minutes` is the fan's
    seconds countdown rounded up to whole minutes.
  - failure: `{"ok": false, "error": "<message>"}` (unreachable fan, bad token, bad
    argument, miio not installed).
- After a `set`, it reads status again and returns it, so one round-trip refreshes all
  devices.
- The CLI's parsing/validation and the status→dict conversion are testable without a fan
  by injecting a fake device object.

### Plugin runtime behaviour

- `Domoticz.Heartbeat(2)`. A status poll is queued every 30 heartbeats (~60 s) and once at
  start-up.
- Single job queue, one helper process at a time (avoids two processes talking to the fan
  at once). Commands go ahead of a queued status poll; a queued poll is dropped if a
  command is queued (the command's reply carries status anyway).
- Launch: `subprocess.Popen([python, helper, "--ip", ip, ...], stdout=PIPE, stderr=PIPE,
  env={..., "MIIO_TOKEN": token})`. Each heartbeat checks `poll()`; when done, read output
  with `communicate()` and apply it. A job still running after 15 s is killed and treated as
  a failure.
- On success: update all stateful devices from `status` (only when values changed, using
  explicit keyword arguments per the README note), and clear `TimedOut`.
- On failure: log the error (once per outage, not every minute) and mark all devices
  `TimedOut=1` so the dashboard shows the fan as unreachable. Recovery logs once.
- `onCommand`: map Unit + Command/Level to a helper command (table above) and queue it. No
  optimistic update; the device changes when the fan confirms (~1–2 s).
- Off timer sync: the fan reports a counting-down value. The selector stays on the level
  the user picked while the countdown is > 0, and returns to Off when the fan reports 0.
  If a countdown is found running that wasn't set from Domoticz (e.g. set in Mi Home),
  show the smallest level ≥ the remaining minutes (8 h if above 8 h).
- Angle sync: if the fan reports an angle not in the list, keep the selector unchanged and
  log at debug level.
- `onStop`: kill any running helper process.

### Testing

- Standard-library `unittest`, run with `python3 -m unittest discover tests`.
- Helper: argument parsing, validation, JSON output for success/failure, seconds→minutes
  rounding, using a fake `FanP5`.
- Plugin: load `plugin.py` with a fake `Domoticz` module and fake `Devices`/`Parameters`;
  check device creation, command → helper-argument mapping (including dimmer Set Level and
  push buttons), status → device updates, the off-timer mapping, timeout/kill, and
  failure → `TimedOut`. Fake `subprocess.Popen`.
- Manual check against the real fan, done by the owner: run the helper `status` and each
  `set`, then install the plugin in Domoticz and use every device.

## Left to the builder

- Internal structure of `plugin.py` beyond the behaviour above.
- Exact log wording.
- README install instructions: `pip install python-miio` for the chosen interpreter; note
  the Mode1 parameter and the `status` command for checking the token. If python-miio
  0.5.12 doesn't install on the owner's Python version, document installing from the
  python-miio git repo instead.
