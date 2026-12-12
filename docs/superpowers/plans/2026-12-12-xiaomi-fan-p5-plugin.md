# Xiaomi Fan P5 Domoticz Plugin Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Domoticz plugin `FanP5/` that controls a Xiaomi `dmaker.fan.p5` fan (10 devices) without ever running python-miio inside Domoticz.

**Architecture:** `FanP5/fanp5.py` is a CLI that runs python-miio in its own process and prints one JSON object per run. `FanP5/plugin.py` launches it with `subprocess.Popen` (one at a time, never waiting), reads the result on later heartbeats, and maps fan status to Domoticz devices.

**Tech Stack:** Python 3 standard library, Domoticz Python plugin API, python-miio 0.5.12 (helper only), `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-12-xiaomi-fan-p5-plugin-design.md`

## Global Constraints

- `plugin.py` imports only the standard library and `Domoticz`. Only `fanp5.py` imports `miio`, and only inside a function (so tests run without miio installed).
- Code runs on Python 3.7+: no `match`, no `X | Y` unions, no builtin generics (`list[str]`) in annotations.
- Domoticz `Devices[u].Update(...)` is always called with explicit keyword arguments (`nValue=`, `sValue=`, `TimedOut=`).
- `Domoticz.Heartbeat(2)`; status poll at start-up and every 30 heartbeats; helper job timeout 15 s.
- The token reaches the helper only through the `MIIO_TOKEN` environment variable, never on the command line.
- Parameters: `Address` (IP, default `192.168.0.15`), `Password` (token), `Mode1` (Python interpreter, default `/usr/bin/python3`), `Mode6` (`Debug` / `Normal`).
- Tests: `python3 -m unittest discover tests -v` from the repo root.

## Review Focus

1. **Wrong Python interpreter path** (`Mode1`): `Popen` raises `FileNotFoundError`. Expect the failure path (error logged once, devices `TimedOut`), never an exception escaping a callback. Test in Task 3.
2. **Missing or wrong token:** the helper returns `{"ok": false, "error": ...}` with a clear message, never a traceback. Test in Task 1.
3. **Helper output polluted** (warnings on stdout, empty output, crash): the plugin parses the last non-empty stdout line, and anything unparsable counts as a failure that includes the stderr tail. Test in Task 3.
4. **Commands while a job is running:** they are queued and run in order after it, and polls never pile up. Test in Task 3.
5. **Fan offline for many polls:** one error at the start of the outage, one message on recovery. Test in Task 3.

---

### Task 1: Helper CLI `FanP5/fanp5.py`

**Files:**
- Create: `FanP5/fanp5.py`
- Test: `tests/test_fanp5_helper.py`

**Interfaces:**
- Produces (CLI contract used by Task 3): `python3 fanp5.py --ip IP [--token T] status` and `python3 fanp5.py --ip IP [--token T] set PROP VALUE`. It always prints one JSON line and exits 0. Success: `{"ok": true, "status": {...}}`. Failure: `{"ok": false, "error": "<msg>"}`.
- Status keys: `power` (bool), `mode` (`"normal"`/`"nature"`), `speed` (int), `oscillate` (bool), `angle` (int), `led`, `buzzer`, `child_lock` (bool), `delay_off_minutes` (int, `ceil(seconds / 60)`).
- Python functions:
  - `load_miio() -> tuple` returns `(FanP5, OperationMode, MoveDirection)`. Import `FanP5` from `miio`, then take both enums from `sys.modules[FanP5.__module__]` (0.5.12 keeps them in `miio.fan_common`; master moved them).
  - `status_to_dict(status) -> dict`
  - `run(argv, env, loader=load_miio) -> dict`. It never raises.
  - `main(argv=None) -> int` prints `json.dumps(run(argv, os.environ))` and returns 0.

`set` props and values. Validate them before contacting the fan; an invalid value returns `ok: false`:

| prop | value | device call |
|---|---|---|
| power | on/off | `on()` / `off()` |
| speed | int 1–100 | `set_speed(n)`, then `on()` if `not status().is_on` |
| mode | normal/nature | `set_mode(OperationMode(value))` |
| oscillate, led, buzzer, child_lock | on/off | `set_oscillate` / `set_led` / `set_buzzer` / `set_child_lock(bool)` |
| angle | 30/60/90/120/140 | `set_angle(n)` |
| rotate | left/right | `set_rotate(MoveDirection(value))` |
| delay_off | int 0–480 | `delay_off(n)` |

After any `set`, call `status()` once more and return it.

- [ ] **Step 1: Write the failing tests.** Load the module with `sys.path.insert(0, "<repo>/FanP5")` and `import fanp5`. Use a `FakeFanP5(ip, token)` that records `(method, args)` in a class-level `calls` list and returns a fake status from `status()`. The fake status has `is_on`, `mode` (a local `enum.Enum` `Mode` with `Normal="normal"`, `Nature="nature"`), `speed`, `oscillate`, `angle`, `led`, `buzzer`, `child_lock`, `delay_off_countdown`. `fake_loader` returns `(FakeFanP5, Mode, Dir)`, where `Dir` has `Left="left"` and `Right="right"`. Tests:
  - `test_status_returns_dict`: `run(["--ip","1.2.3.4","status"], {"MIIO_TOKEN":"t"}, fake_loader)` equals `{"ok": True, "status": {"power": True, "mode": "normal", "speed": 60, "oscillate": False, "angle": 120, "led": True, "buzzer": False, "child_lock": False, "delay_off_minutes": 0}}`.
  - `test_delay_off_seconds_round_up`: `delay_off_countdown` = 61 → `delay_off_minutes == 2`, 60 → 1, 0 → 0.
  - `test_set_mode_calls_enum`: `set mode nature` → `("set_mode", (Mode.Nature,))` in calls, and the result has `ok` True.
  - `test_set_speed_turns_on_when_off`: fake status `is_on=False` and `set speed 40` → calls contain `set_speed(40)` followed by `on()`. With `is_on=True`, there is no `on()`.
  - `test_set_rotate`, `test_set_bool_props` (each of oscillate/led/buzzer/child_lock with `off` → called with `False`), `test_set_angle`, `test_set_delay_off`, `test_set_power_off`.
  - `test_invalid_values_rejected`: `speed 0`, `speed 101`, `speed abc`, `angle 45`, `mode sleep`, `led maybe`, `delay_off 481`, `rotate up`, unknown prop `color red` → `ok` False with a non-empty `error`, and `FakeFanP5.calls` stays empty.
  - `test_missing_token`: env `{}` without `--token` → `ok` False, and the error mentions `MIIO_TOKEN`. With `--token t` it succeeds.
  - `test_bad_cli_args_do_not_exit`: `[]` and `["--ip","x","bogus"]` → `ok` False (no `SystemExit`).
  - `test_device_error_reported`: the fake `status()` raises `Exception("timeout")` → `{"ok": False, "error": "timeout"}`. The message must contain the text.
  - `test_miio_missing`: a loader that raises `ImportError("No module named 'miio'")` → `ok` False, and the error mentions `python-miio`.
  - `test_main_prints_one_json_line`: patch `sys.stdout` and `fanp5.load_miio` → exactly one line, valid JSON, `main` returns 0.

- [ ] **Step 2: Run** `python3 -m unittest tests.test_fanp5_helper -v`. Expected: it fails (`ModuleNotFoundError: fanp5`).

- [ ] **Step 3: Implement `FanP5/fanp5.py`.** Use `argparse` with a subclass whose `error()` raises `ValueError` instead of exiting. Wrap the whole of `run` in `try/except Exception` so it returns `{"ok": False, "error": str(e) or type(e).__name__}`. Add `if __name__ == "__main__": sys.exit(main())`.

- [ ] **Step 4: Run** `python3 -m unittest tests.test_fanp5_helper -v`. Expected: all pass.

- [ ] **Step 5: Commit** `git add FanP5/fanp5.py tests/test_fanp5_helper.py && git commit -m "Add FanP5 helper CLI"`

---

### Task 2: Plugin mappings and device creation

**Files:**
- Create: `FanP5/plugin.py` (module docstring with the `<plugin key="FanP5" name="Xiaomi Mi Smart Standing Fan P5" ...>` XML and the 4 params from Global Constraints, the mapping functions, `create_devices()`)
- Create: `tests/fake_domoticz.py`
- Test: `tests/test_fanp5_plugin.py`

**Interfaces:**
- Produces (used by Task 3):
  - Unit constants: `FAN=1, MODE=2, OSCILLATION=3, ANGLE=4, TURN_LEFT=5, TURN_RIGHT=6, LED=7, BUZZER=8, CHILD_LOCK=9, OFF_TIMER=10`.
  - `TIMER_MINUTES = {0: 0, 10: 30, 20: 60, 30: 120, 40: 240, 50: 480}`, `ANGLE_LEVELS = {30: 10, 60: 20, 90: 30, 120: 40, 140: 50}`, `MODE_LEVELS = {"normal": 10, "nature": 20}`.
  - `create_devices() -> None` creates any missing unit, using the spec's device table (types 244/73 with Switchtype 7 for Fan, 0 for the switches, 9 for the push buttons; 244/62 with Switchtype 18 for selectors). Selector `Options`: `LevelNames` `"Off|Straight|Natural"`, `"Off|30°|60°|90°|120°|140°"`, `"Off|30 min|1 h|2 h|4 h|8 h"`; `LevelOffHidden` `"true"` for Mode/Angle and `"false"` for Off timer; `LevelActions` one empty action per level (`"||"` for 3 levels, `"|||||"` for 6), `SelectorStyle` `"0"`. Names: Fan, Mode, Oscillation, Oscillation angle, Turn left, Turn right, LED, Buzzer, Child lock, Off timer.
  - `command_to_args(unit: int, command: str, level: int) -> list or None` returns helper args such as `["set", "speed", "40"]`, or `None` if unsupported.
  - `timer_level_for(minutes: int, current_level: int) -> int`
  - `status_to_updates(status: dict, current_timer_level: int) -> dict` maps `{unit: (nValue, sValue)}` for units 1,2,3,4,7,8,9,10 only.
- `tests/fake_domoticz.py` produces `install() -> types.ModuleType`. It puts a fake `Domoticz` module in `sys.modules` with recorders `Log/Status/Error/Debug/Debugging/Heartbeat` (each call appended to `module.calls` as `(name, args)`), `module.devices` (a dict), and `Device(Name, Unit, Type, Subtype, Switchtype=0, Options=None, Image=0)`. Its `.Create()` stores itself in `module.devices[Unit]`, and its `.Update(nValue, sValue, TimedOut=0)` sets the attributes and appends to `.updates`. Devices start with `nValue=0, sValue="", TimedOut=0`. Tests set `plugin.Devices = fake.devices` and `plugin.Parameters = {...}`.

Algorithm `timer_level_for`: if `minutes <= 0`, return 0. If `current_level > 0` and `TIMER_MINUTES[current_level] >= minutes`, return `current_level`. Otherwise return the smallest level whose minutes ≥ `minutes`, or 50 if none.

`command_to_args` rules: Fan `On`/`Off` → `power on|off`. Fan `Set Level` → `speed min(level,100)`, or `power off` if level ≤ 0. Mode level 10/20 → `mode normal|nature`. Angle level → `angle <deg>`. Switch units `On`/`Off` → `set oscillate|led|buzzer|child_lock on|off`. Units 5/6 with any command → `rotate left|right`. Off timer `Set Level` L in `TIMER_MINUTES` → `delay_off <minutes>`, and `Off` → `delay_off 0`. Anything else → `None`.

`status_to_updates` rules: Fan → `(1 if power else 0, str(speed))`. Switches → `(1, "On")` / `(0, "Off")`. Selectors → `(1 if level > 0 else 0, str(level))`. Leave Angle out if the reported angle is not in `ANGLE_LEVELS`. Leave Mode out if the mode is unknown. Off timer → `timer_level_for(delay_off_minutes, current_timer_level)`.

- [ ] **Step 1: Write the failing tests** in `tests/test_fanp5_plugin.py`. The import setup calls `fake_domoticz.install()`, inserts `<repo>/FanP5` into `sys.path`, imports `plugin`, and resets the fake state in `setUp`.
  - `test_create_devices_makes_ten_units`: units 1–10 exist. Unit 1 is `Type 244, Subtype 73, Switchtype 7`. Unit 10 has `Options["LevelNames"] == "Off|30 min|1 h|2 h|4 h|8 h"` and `LevelOffHidden == "false"`. Units 5/6 have Switchtype 9.
  - `test_create_devices_keeps_existing`: pre-existing unit 2 with name "Living mode" is untouched after `create_devices()`.
  - `test_command_mapping`: a table of `(unit, command, level) → expected`, including `(1,"Set Level",40)→["set","speed","40"]`, `(1,"Set Level",0)→["set","power","off"]`, `(2,"Set Level",20)→["set","mode","nature"]`, `(4,"Set Level",50)→["set","angle","140"]`, `(5,"On",0)→["set","rotate","left"]`, `(9,"Off",0)→["set","child_lock","off"]`, `(10,"Set Level",30)→["set","delay_off","120"]`, `(10,"Off",0)→["set","delay_off","0"]`, `(2,"Set Level",35)→None`, `(99,"On",0)→None`.
  - `test_timer_level_for`: `(0,30)→0`, `(100,30)→30` (keeps the user's 2 h while 100 min remain), `(25,0)→10`, `(45,0)→20`, `(600,0)→50`, `(200,20)→40`.
  - `test_status_to_updates`: for the Task 1 sample status with `delay_off_minutes 0` → `{1:(1,"60"), 2:(1,"10"), 3:(0,"Off"), 4:(1,"40"), 7:(1,"On"), 8:(0,"Off"), 9:(0,"Off"), 10:(0,"0")}`.
  - `test_status_fan_off_keeps_speed`: `power False, speed 35` → `updates[1] == (0, "35")`.
  - `test_unknown_angle_skipped`: angle 75 → `4 not in updates`.

- [ ] **Step 2: Run** `python3 -m unittest tests.test_fanp5_plugin -v`. Expected: it fails (no `plugin` module).

- [ ] **Step 3: Implement** the constants, `create_devices`, `command_to_args`, `timer_level_for` and `status_to_updates` in `FanP5/plugin.py`, plus the `tests/fake_domoticz.py` interface above.

- [ ] **Step 4: Run** `python3 -m unittest discover tests -v`. Expected: all pass.

- [ ] **Step 5: Commit** `git add FanP5/plugin.py tests/fake_domoticz.py tests/test_fanp5_plugin.py && git commit -m "Add FanP5 plugin device mappings"`

---

### Task 3: Plugin runtime, callbacks and README

**Files:**
- Modify: `FanP5/plugin.py` (add the `FanP5Plugin` class, Domoticz callback functions and `update_device`)
- Modify: `README.md` (add a FanP5 section)
- Test: `tests/test_fanp5_runtime.py`

**Interfaces:**
- Consumes: everything Task 2 produces; the CLI contract from Task 1.
- Produces:
  - `update_device(unit: int, nValue: int, sValue: str, timed_out: int = 0) -> None` calls `Update` only if `nValue`, `sValue` or `TimedOut` differs.
  - `class FanP5Plugin` with the attributes `queue` (list of arg lists), `proc`, `started_at`, `heartbeats`, `failing` (bool), `clock` (defaults to `time.monotonic`, replaceable in tests), `popen` (defaults to `subprocess.Popen`, replaceable in tests).
  - Methods: `onStart()`, `onStop()`, `onCommand(Unit, Command, Level, Hue)`, `onHeartbeat()`, `enqueue_command(args)`, `enqueue_poll()`, `pump()`, `check_job()`, `apply_result(result: dict)`.
  - Module-level `_plugin = FanP5Plugin()` and the standard `onStart/onStop/onCommand/onHeartbeat` (plus no-op `onConnect/onMessage/onNotification/onDisconnect`) delegating to it, as in `BaseTemplate.py`.

Behaviour (from the spec):
- `onStart`: enable debugging if `Mode6 == "Debug"`, `Domoticz.Heartbeat(2)`, `create_devices()`, `enqueue_poll()`, `pump()`.
- `enqueue_command(args)`: drop queued `["status"]` jobs, then append. `enqueue_poll()`: append `["status"]` only if the queue is empty.
- `pump()`: if no `proc` is running and the queue is not empty, pop the first job and start `popen([Parameters["Mode1"], os.path.join(Parameters["HomeFolder"], "fanp5.py"), "--ip", Parameters["Address"]] + job, stdin=DEVNULL, stdout=PIPE, stderr=PIPE, env=dict(os.environ, MIIO_TOKEN=Parameters["Password"]))`. Record `started_at`. An `OSError` from `popen` → `apply_result({"ok": False, "error": ...})`.
- `onHeartbeat`: `check_job()`. Then `heartbeats += 1`, and every 30 heartbeats `enqueue_poll()`. Then `pump()`.
- `check_job()`: if `proc.poll()` is not `None`, call `communicate()`, parse the last non-empty stdout line as JSON, and apply it. Unparsable output → failure `"helper output not JSON: <last 200 chars of stderr>"`. Still running after 15 s → `kill()`, `communicate()`, failure `"helper timed out after 15 s"`. Clear `proc` in every case.
- `apply_result`: on `ok`, if `failing`, log `Domoticz.Status` once and clear it. Then apply each `status_to_updates(status, int(Devices[OFF_TIMER].sValue or 0))` entry via `update_device(..., timed_out=0)`, and clear `TimedOut` on units 5/6 too. On failure, if not already `failing`, call `Domoticz.Error(error)` and set `failing`. Then set `TimedOut=1` on all 10 units, keeping their values.
- `onCommand`: `command_to_args`. `None` → `Domoticz.Error`. Otherwise `enqueue_command` + `pump()`. No optimistic device update.
- `onStop`: kill any running `proc`.

Test fakes: `FakeProc(returncode=None, stdout=b"", stderr=b"")` with `poll()`, `communicate()` returning `(stdout, stderr)`, `kill()` (sets `killed`), and a `FakePopen` recorder that stores `(args, kwargs)` and returns queued `FakeProc`s. `Parameters = {"Address": "192.168.0.15", "Password": "abc", "Mode1": "/usr/bin/python3", "Mode6": "Normal", "HomeFolder": "/plugins/FanP5/"}`.

- [ ] **Step 1: Write the failing tests** in `tests/test_fanp5_runtime.py`:
  - `test_start_creates_devices_and_polls`: after `onStart()`, there are 10 devices, Heartbeat(2) was called, and a single popen ran with args `["/usr/bin/python3", "/plugins/FanP5/fanp5.py", "--ip", "192.168.0.15", "status"]`, `env["MIIO_TOKEN"] == "abc"`, and `"abc"` not in args.
  - `test_success_updates_devices`: the proc finishes with the Task 1 sample JSON → after `onHeartbeat()`, `Devices[1]` is `(1,"60")`, `Devices[4].sValue == "40"`, and Turn left/right have no value updates.
  - `test_command_runs_after_current_job` (Review Focus 4): during a running poll, `onCommand(1,"Set Level",40,0)` and `onCommand(7,"Off",0,0)` → no new popen. Then the poll finishes, heartbeat → the second popen ends with `["set","speed","40"]`. Next finish → the third ends with `["set","led","off"]`.
  - `test_poll_dropped_when_command_queued`: queue a poll and then a command while busy → the queue is `[["set",...]]` only. `enqueue_poll()` with a non-empty queue adds nothing.
  - `test_poll_every_30_heartbeats`: with no job running, 29 heartbeats start no popen, and the 30th starts a `status` job.
  - `test_timeout_kills_helper`: `clock` returns 0 at start and 16 at the heartbeat → `proc.killed`, the error contains `timed out`, and all devices are `TimedOut == 1`.
  - `test_outage_logged_once_and_recovery` (Review Focus 5): three failing results → exactly one `Error` call. Then a success → one `Status` call, and `TimedOut == 0` on all 10 units.
  - `test_failure_keeps_values`: `Devices[1]` at `(1,"60")` then a failure → still `(1,"60")` with `TimedOut == 1`.
  - `test_bad_interpreter_path` (Review Focus 1): popen raises `FileNotFoundError("/usr/bin/nope")` → no exception, one `Error`, and devices `TimedOut`.
  - `test_polluted_output` (Review Focus 3): stdout `b"warning: x\n{\"ok\": true, \"status\": {...}}\n"` → applied. Stdout `b""` with stderr `b"Traceback ... boom"` → failure whose error contains `boom`.
  - `test_update_device_skips_unchanged`: same values twice → one `Update` call.
  - `test_timer_keeps_user_level`: the device is at level 30, and status `delay_off_minutes 100` → stays `"30"`. Then `0` → `"0"`.
  - `test_unknown_command_logged`: `onCommand(2,"Set Level",35,0)` → one `Error`, no popen.
  - `test_stop_kills_running_job`.

- [ ] **Step 2: Run** `python3 -m unittest tests.test_fanp5_runtime -v`. Expected: it fails (`FanP5Plugin` not defined).

- [ ] **Step 3: Implement** the runtime in `FanP5/plugin.py` per the behaviour above.

- [ ] **Step 4: Run** `python3 -m unittest discover tests -v`. Expected: all pass, including Tasks 1–2.

- [ ] **Step 5: Update `README.md`**: add a "FanP5 (dmaker.fan.p5)" section covering:
  - Install: copy `FanP5/` to `domoticz/plugins/FanP5`, then `<python> -m pip install python-miio==0.5.12`. If that fails on the Python version, use `pip install git+https://github.com/rytilahti/python-miio`.
  - The token check: `MIIO_TOKEN=<token> <python> fanp5.py --ip 192.168.0.15 status`.
  - The 4 parameters, with `Mode1` = the Python that has python-miio.
  - The device list.
  - Troubleshooting: devices showing red means the fan is unreachable; check the log and run the helper by hand.

- [ ] **Step 6: Smoke-test the CLI without miio:** `python3 FanP5/fanp5.py --ip 192.168.0.15 status`. Expected: one JSON line with `"ok": false` and an error mentioning python-miio (or the fan's response if miio is installed).

- [ ] **Step 7: Commit** `git add FanP5/plugin.py README.md tests/test_fanp5_runtime.py && git commit -m "Add FanP5 plugin runtime and docs"`

---

### Manual check (owner, after merge)

Install python-miio for the Domoticz Python, then run the helper's `status` with the real token. Next, install the plugin in Domoticz (IP `192.168.0.15`) and use each of the 10 devices.
