# Xiaomi Mi Smart Fan 1C — Domoticz plugin design

Date: 2026-12-12

## Intent

The owner has a Xiaomi Mi Smart Standing Fan 1C (`dmaker.fan.1c`) on Wi-Fi and wants to
control it fully from Domoticz: power, and every setting python-miio exposes for this model.
It goes in this repo next to `PhilipsBulb/`, which serves as the style reference (IP + token
parameters, python-miio, one Domoticz device per control).

Success: every control below works from the Domoticz dashboard, scenes and timers, and the
dashboard shows changes made with the fan's buttons, its remote, or Mi Home within about a minute.

## Goals

- One Domoticz plugin, `Fan1C/`, exposing all 8 controls of the fan (table below).
- Domoticz never freezes or slows down because of the fan, including when the fan is
  unplugged or unreachable.
- Easy to troubleshoot: the IP/token can be checked outside Domoticz with one command.

## Non-goals

- Other fan models (P5, P9, P10, …). The code should not prevent adding them later, but no
  model switch or abstraction is built now.
- Changing `PhilipsBulb/`.
- Energy, temperature or any sensor devices (the 1C has none).

## Anti-goals

- Calling python-miio inside the Domoticz plugin process (see Constraints).
- Any code path where a slow or offline fan blocks a Domoticz callback.

## Constraints

- Domoticz runs each Python plugin in a sub-interpreter. Recent `cryptography` releases
  (a python-miio dependency, built with PyO3) refuse to load in sub-interpreters, and any
  blocking network call inside a callback stalls the plugin system (see repo README,
  "Troubleshooting"). So python-miio must run in a separate, ordinary Python process.
- python-miio API used (current release 0.5.12, `from miio import Fan1C`):
  - `Fan1C(ip, token)`; `status()` → `FanStatus1C` with `is_on`, `mode`
    (`OperationMode.Normal` / `OperationMode.Nature`), `speed` (1–3), `oscillate`, `led`,
    `buzzer`, `child_lock`, `delay_off_countdown` (minutes).
  - `on()`, `off()`, `set_mode(OperationMode)`, `set_speed(1|2|3)`, `set_oscillate(bool)`,
    `set_led(bool)`, `set_buzzer(bool)`, `set_child_lock(bool)`, `delay_off(0..480)`.
- No third-party dependency inside the plugin itself: standard library + `Domoticz` only.

## Approaches considered

1. **Call python-miio directly from the plugin** (as `PhilipsBulb` does). Least code, but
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
Fan1C/
  plugin.py      # Domoticz plugin (no python-miio import)
  fan1c.py       # helper CLI, the only code that imports miio
tests/
  test_fan1c_helper.py
  test_fan1c_plugin.py
README.md        # add a Fan1C section: install, parameters, troubleshooting
```

### Domoticz devices

Created in `onStart` if missing. Units are fixed so the user's dashboard/scenes survive restarts.

| Unit | Name | Domoticz type | Values → helper command |
|---|---|---|---|
| 1 | Fan | Switch (244/73, Switchtype 0) | On/Off → `power on|off` |
| 2 | Mode | Selector (244/62, Switchtype 18) | 10 Straight, 20 Natural → `mode normal|nature` |
| 3 | Speed | Selector | 10 = 1, 20 = 2, 30 = 3 → `speed 1|2|3` |
| 4 | Oscillation | Switch | `oscillate on|off` |
| 5 | LED | Switch | `led on|off` |
| 6 | Buzzer | Switch | `buzzer on|off` |
| 7 | Child lock | Switch | `child_lock on|off` |
| 8 | Off timer | Selector | 0 Off, 10 = 30 min, 20 = 1 h, 30 = 2 h, 40 = 4 h, 50 = 8 h → `delay_off <minutes>` |

Mode and Speed selectors hide their "Off" level (`LevelOffHidden: true`); Off timer shows it.
Selector updates use `nValue = 1 if level > 0 else 0`, `sValue = str(level)`. Device names
are defaults; users may rename them in Domoticz.

### Plugin parameters

| Field | Label | Default |
|---|---|---|
| Address | IP Address | `192.168.0.0` |
| Password | Token | (32 hex chars) |
| Mode1 | Python interpreter | `/usr/bin/python3` — the Python that has python-miio installed |
| Mode6 | Debug | Normal / Debug |

### Helper CLI (`Fan1C/fan1c.py`)

```
python3 fan1c.py --ip 192.168.1.50 status
python3 fan1c.py --ip 192.168.1.50 set speed 2
```

- Token is read from the `MIIO_TOKEN` environment variable (or `--token` for manual use),
  so it doesn't appear in the process list when launched by the plugin.
- Every invocation prints exactly one JSON object on stdout and exits 0:
  - success: `{"ok": true, "status": {"power": true, "mode": "normal", "speed": 2,
    "oscillate": false, "led": true, "buzzer": false, "child_lock": false,
    "delay_off_minutes": 0}}`
  - failure: `{"ok": false, "error": "<message>"}` (unreachable fan, bad token, bad
    argument, miio not installed).
- After a `set`, it reads status again and returns it, so one round-trip refreshes all
  8 devices.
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
- On success: update all 8 devices from `status` (only when values changed, using explicit
  keyword arguments per the README note), and clear `TimedOut`.
- On failure: log the error (once per outage, not every minute) and mark all devices
  `TimedOut=1` so the dashboard shows the fan as unreachable. Recovery logs once.
- `onCommand`: map Unit + Command/Level to a helper command (table above) and queue it. No
  optimistic update; the device changes when the fan confirms (~1–2 s).
- Off timer sync: the fan reports a counting-down minute value. The selector stays on the
  level the user picked while the countdown is > 0, and returns to Off when the fan
  reports 0. If a countdown is found running that wasn't set from Domoticz (e.g. set in Mi
  Home), show the smallest level ≥ the remaining minutes.
- `onStop`: kill any running helper process.

### Testing

- Standard-library `unittest`, run with `python3 -m unittest discover tests`.
- Helper: argument parsing, validation, JSON output for success/failure, using a fake
  `Fan1C`.
- Plugin: load `plugin.py` with a fake `Domoticz` module and fake `Devices`/`Parameters`;
  check device creation, command → helper-argument mapping, status → device updates, the
  off-timer mapping, timeout/kill, and failure → `TimedOut`. Fake `subprocess.Popen`.
- Manual check against the real fan, done by the owner: run the helper `status` and each
  `set`, then install the plugin in Domoticz and use every device.

## Left to the builder

- Internal structure of `plugin.py` beyond the behaviour above.
- Exact log wording.
- README install instructions: `pip install python-miio` for the chosen interpreter; note
  the Mode1 parameter and the `status` command for checking the token. If python-miio
  0.5.12 doesn't install on the owner's Python version, document installing from the
  python-miio git repo instead.
