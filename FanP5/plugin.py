# Python Plugin for the Xiaomi Mi Smart Standing Fan P5 (dmaker.fan.p5)
#
# python-miio is never imported here: it runs in a separate process (fanp5.py),
# because it cannot be loaded reliably inside Domoticz's plugin interpreter and
# a blocking network call would freeze Domoticz.
#
"""
<plugin key="FanP5" name="Xiaomi Mi Smart Standing Fan P5" author="Shainny" version="0.1.0" wikilink="https://github.com/Shainny/DomoticzXiaomiPlugins">
    <description>
        <h2>Xiaomi Mi Smart Standing Fan P5 (dmaker.fan.p5)</h2>
        Controls the fan through python-miio, run in a separate Python process.
    </description>
    <params>
        <param field="Address" label="IP Address" width="200px" required="true" default="192.168.0.15"/>
        <param field="Password" label="Token" width="400px" required="true" default="ffffffffffffffffffffffffffffffff"/>
        <param field="Mode1" label="Python interpreter" width="300px" required="true" default="/usr/bin/python3"/>
        <param field="Mode6" label="Debug" width="75px">
            <options>
                <option label="True" value="Debug"/>
                <option label="False" value="Normal" default="true"/>
            </options>
        </param>
    </params>
</plugin>
"""

import json
import os
import subprocess
import time

import Domoticz

# Domoticz units (fixed so dashboards and scenes survive restarts)
FAN = 1
MODE = 2
OSCILLATION = 3
ANGLE = 4
TURN_LEFT = 5
TURN_RIGHT = 6
LED = 7
BUZZER = 8
CHILD_LOCK = 9
OFF_TIMER = 10

TIMER_MINUTES = {0: 0, 10: 30, 20: 60, 30: 120, 40: 240, 50: 480}
ANGLE_LEVELS = {30: 10, 60: 20, 90: 30, 120: 40, 140: 50}
MODE_LEVELS = {"normal": 10, "nature": 20}

_LEVEL_TO_MODE = dict((v, k) for k, v in MODE_LEVELS.items())
_LEVEL_TO_ANGLE = dict((v, k) for k, v in ANGLE_LEVELS.items())
_SWITCH_PROPS = {OSCILLATION: "oscillate", LED: "led", BUZZER: "buzzer", CHILD_LOCK: "child_lock"}

DEVICE_TYPE = 244
SUBTYPE_SWITCH = 73
SUBTYPE_SELECTOR = 62


def _selector_options(names, off_hidden):
    return {
        "LevelActions": "|" * (len(names.split("|")) - 1),
        "LevelNames": names,
        "LevelOffHidden": "true" if off_hidden else "false",
        "SelectorStyle": "0",
    }


def create_devices():
    """Create any missing Domoticz device; existing ones are left untouched."""
    specs = [
        (FAN, "Fan", SUBTYPE_SWITCH, 7, None),
        (MODE, "Mode", SUBTYPE_SELECTOR, 18, _selector_options("Off|Straight|Natural", True)),
        (OSCILLATION, "Oscillation", SUBTYPE_SWITCH, 0, None),
        (ANGLE, "Oscillation angle", SUBTYPE_SELECTOR, 18,
         _selector_options(u"Off|30\u00b0|60\u00b0|90\u00b0|120\u00b0|140\u00b0", True)),
        (TURN_LEFT, "Turn left", SUBTYPE_SWITCH, 9, None),
        (TURN_RIGHT, "Turn right", SUBTYPE_SWITCH, 9, None),
        (LED, "LED", SUBTYPE_SWITCH, 0, None),
        (BUZZER, "Buzzer", SUBTYPE_SWITCH, 0, None),
        (CHILD_LOCK, "Child lock", SUBTYPE_SWITCH, 0, None),
        (OFF_TIMER, "Off timer", SUBTYPE_SELECTOR, 18,
         _selector_options("Off|30 min|1 h|2 h|4 h|8 h", False)),
    ]
    for unit, name, subtype, switchtype, options in specs:
        if unit in Devices:
            continue
        kwargs = dict(Name=name, Unit=unit, Type=DEVICE_TYPE, Subtype=subtype, Switchtype=switchtype)
        if options is not None:
            kwargs["Options"] = options
        Domoticz.Device(**kwargs).Create()


def command_to_args(unit, command, level):
    """Translate a Domoticz command into helper CLI args, or None if unsupported."""
    if unit == FAN:
        if command == "On":
            return ["set", "power", "on"]
        if command == "Off":
            return ["set", "power", "off"]
        if command == "Set Level":
            if level <= 0:
                return ["set", "power", "off"]
            return ["set", "speed", str(min(int(level), 100))]
        return None
    if unit == MODE:
        if command == "Set Level" and level in _LEVEL_TO_MODE:
            return ["set", "mode", _LEVEL_TO_MODE[level]]
        return None
    if unit == ANGLE:
        if command == "Set Level" and level in _LEVEL_TO_ANGLE:
            return ["set", "angle", str(_LEVEL_TO_ANGLE[level])]
        return None
    if unit in _SWITCH_PROPS:
        if command in ("On", "Off"):
            return ["set", _SWITCH_PROPS[unit], command.lower()]
        return None
    if unit == TURN_LEFT:
        return ["set", "rotate", "left"]
    if unit == TURN_RIGHT:
        return ["set", "rotate", "right"]
    if unit == OFF_TIMER:
        if command == "Off":
            return ["set", "delay_off", "0"]
        if command == "Set Level" and level in TIMER_MINUTES:
            return ["set", "delay_off", str(TIMER_MINUTES[level])]
        return None
    return None


def timer_level_for(minutes, current_level):
    """Pick the Off timer selector level for the fan's remaining minutes."""
    if minutes <= 0:
        return 0
    if current_level > 0 and TIMER_MINUTES.get(current_level, 0) >= minutes:
        return current_level
    for level in sorted(TIMER_MINUTES):
        if level > 0 and TIMER_MINUTES[level] >= minutes:
            return level
    return 50


def _switch(value):
    return (1, "On") if value else (0, "Off")


def _selector(level):
    return (1 if level > 0 else 0, str(level))


def status_to_updates(status, current_timer_level):
    """Map a helper status dict to {unit: (nValue, sValue)} for the stateful units."""
    updates = {
        FAN: (1 if status["power"] else 0, str(status["speed"])),
        OSCILLATION: _switch(status["oscillate"]),
        LED: _switch(status["led"]),
        BUZZER: _switch(status["buzzer"]),
        CHILD_LOCK: _switch(status["child_lock"]),
        OFF_TIMER: _selector(timer_level_for(status["delay_off_minutes"], current_timer_level)),
    }
    if status["mode"] in MODE_LEVELS:
        updates[MODE] = _selector(MODE_LEVELS[status["mode"]])
    else:
        Domoticz.Debug("Unknown mode reported by the fan: %r" % (status["mode"],))
    if status["angle"] in ANGLE_LEVELS:
        updates[ANGLE] = _selector(ANGLE_LEVELS[status["angle"]])
    else:
        Domoticz.Debug("Unsupported angle reported by the fan: %r" % (status["angle"],))
    return updates


HEARTBEAT_SECONDS = 2
POLL_EVERY_HEARTBEATS = 30   # ~60 s
JOB_TIMEOUT_SECONDS = 15
ALL_UNITS = list(range(1, 11))


def update_device(unit, nValue, sValue, timed_out=0):
    """Update a device only if something changed (explicit keywords: see README)."""
    if unit not in Devices:
        return
    d = Devices[unit]
    if d.nValue != nValue or d.sValue != sValue or d.TimedOut != timed_out:
        Domoticz.Debug("Update '%s': %s - %s" % (d.Name, nValue, sValue))
        d.Update(nValue=nValue, sValue=str(sValue), TimedOut=timed_out)


def _set_timed_out(unit, timed_out):
    if unit in Devices:
        d = Devices[unit]
        update_device(unit, d.nValue, d.sValue, timed_out)


class FanP5Plugin:
    def __init__(self):
        self.queue = []
        self.proc = None
        self.started_at = 0
        self.heartbeats = 0
        self.failing = False
        self.clock = time.monotonic
        self.popen = subprocess.Popen

    # --- Domoticz callbacks -------------------------------------------------
    def onStart(self):
        if Parameters["Mode6"] == "Debug":
            Domoticz.Debugging(1)
        Domoticz.Heartbeat(HEARTBEAT_SECONDS)
        create_devices()
        self.enqueue_poll()
        self.pump()

    def onStop(self):
        if self.proc is not None:
            try:
                self.proc.kill()
            except OSError:
                pass
            self.proc = None
        self.queue = []

    def onCommand(self, Unit, Command, Level, Hue):
        Domoticz.Debug("onCommand: Unit=%s Command=%s Level=%s" % (Unit, Command, Level))
        args = command_to_args(Unit, Command, Level)
        if args is None:
            Domoticz.Error("Unsupported command '%s' (level %s) for unit %s" % (Command, Level, Unit))
            return
        self.enqueue_command(args)
        self.pump()

    def onHeartbeat(self):
        self.check_job()
        self.heartbeats += 1
        if self.heartbeats >= POLL_EVERY_HEARTBEATS:
            self.heartbeats = 0
            self.enqueue_poll()
        self.pump()

    # --- job queue ----------------------------------------------------------
    def enqueue_command(self, args):
        self.queue = [job for job in self.queue if job != ["status"]]
        self.queue.append(args)

    def enqueue_poll(self):
        if not self.queue:
            self.queue.append(["status"])

    def pump(self):
        if self.proc is not None or not self.queue:
            return
        job = self.queue.pop(0)
        helper = os.path.join(Parameters["HomeFolder"], "fanp5.py")
        cmd = [Parameters["Mode1"], helper, "--ip", Parameters["Address"]] + job
        env = dict(os.environ, MIIO_TOKEN=Parameters["Password"])
        Domoticz.Debug("Starting helper: %s" % " ".join(job))
        try:
            self.proc = self.popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, env=env)
        except OSError as e:
            self.proc = None
            self.apply_result({"ok": False, "error": "cannot start helper: %s" % e})
            return
        self.started_at = self.clock()

    def check_job(self):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            if self.clock() - self.started_at <= JOB_TIMEOUT_SECONDS:
                return
            proc, self.proc = self.proc, None
            proc.kill()
            proc.communicate()
            self.apply_result({"ok": False,
                               "error": "helper timed out after %d s" % JOB_TIMEOUT_SECONDS})
            return
        proc, self.proc = self.proc, None
        out, err = proc.communicate()
        out = out.decode("utf-8", "replace")
        lines = [l for l in out.splitlines() if l.strip()]
        try:
            result = json.loads(lines[-1])
            if not isinstance(result, dict):
                raise ValueError("not an object")
        except (IndexError, ValueError):
            tail = err.decode("utf-8", "replace").strip()[-200:]
            result = {"ok": False, "error": "helper output not JSON: %s" % tail}
        self.apply_result(result)

    # --- results ------------------------------------------------------------
    def apply_result(self, result):
        if result.get("ok"):
            if self.failing:
                Domoticz.Status("Fan is reachable again")
                self.failing = False
            timer = Devices[OFF_TIMER] if OFF_TIMER in Devices else None
            current = int(timer.sValue or 0) if timer is not None and timer.sValue.isdigit() else 0
            for unit, (n, s) in status_to_updates(result["status"], current).items():
                update_device(unit, n, s, 0)
            for unit in (TURN_LEFT, TURN_RIGHT):
                _set_timed_out(unit, 0)
            return
        if not self.failing:
            Domoticz.Error("Fan unreachable: %s" % result.get("error", "unknown error"))
            self.failing = True
        for unit in ALL_UNITS:
            _set_timed_out(unit, 1)


global _plugin
_plugin = FanP5Plugin()


def onStart():
    global _plugin
    _plugin.onStart()


def onStop():
    global _plugin
    _plugin.onStop()


def onConnect(Connection, Status, Description):
    pass


def onMessage(Connection, Data):
    pass


def onCommand(Unit, Command, Level, Hue):
    global _plugin
    _plugin.onCommand(Unit, Command, Level, Hue)


def onNotification(Name, Subject, Text, Status, Priority, Sound, ImageFile):
    pass


def onDisconnect(Connection):
    pass


def onHeartbeat():
    global _plugin
    _plugin.onHeartbeat()
