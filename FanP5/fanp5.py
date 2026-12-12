#!/usr/bin/env python3
"""Helper CLI for the Domoticz FanP5 plugin.

Talks to a Xiaomi dmaker.fan.p5 through python-miio, in its own process, and prints
exactly one JSON object on stdout:

    {"ok": true, "status": {...}}   or   {"ok": false, "error": "..."}

Usage:
    MIIO_TOKEN=<token> python3 fanp5.py --ip 192.168.0.15 status
    MIIO_TOKEN=<token> python3 fanp5.py --ip 192.168.0.15 set speed 60
"""
import argparse
import json
import math
import os
import sys

ANGLES = (30, 60, 90, 120, 140)
BOOL_SETTERS = {
    "oscillate": "set_oscillate",
    "led": "set_led",
    "buzzer": "set_buzzer",
    "child_lock": "set_child_lock",
}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def load_miio():
    """Return (FanP5, OperationMode, MoveDirection); imports miio lazily."""
    from miio import FanP5  # imported here so tests run without python-miio

    module = sys.modules[FanP5.__module__]
    # 0.5.12 keeps the enums in miio.fan_common, newer releases in the fan module itself.
    OperationMode = getattr(module, "OperationMode", None)
    MoveDirection = getattr(module, "MoveDirection", None)
    if OperationMode is None or MoveDirection is None:
        from miio import fan_common
        OperationMode = OperationMode or fan_common.OperationMode
        MoveDirection = MoveDirection or fan_common.MoveDirection
    return FanP5, OperationMode, MoveDirection


def status_to_dict(status):
    return {
        "power": bool(status.is_on),
        "mode": status.mode.value,
        "speed": status.speed,
        "oscillate": bool(status.oscillate),
        "angle": status.angle,
        "led": bool(status.led),
        "buzzer": bool(status.buzzer),
        "child_lock": bool(status.child_lock),
        "delay_off_minutes": int(math.ceil(status.delay_off_countdown / 60.0)),
    }


def _parse_args(argv, env):
    p = _Parser(prog="fanp5.py")
    p.add_argument("--ip", required=True)
    p.add_argument("--token")
    sub = p.add_subparsers(dest="command", parser_class=_Parser)
    sub.required = True
    sub.add_parser("status")
    s = sub.add_parser("set")
    s.add_argument("prop")
    s.add_argument("value")
    args = p.parse_args(argv)
    args.token = args.token or env.get("MIIO_TOKEN")
    if not args.token:
        raise ValueError("no token: set the MIIO_TOKEN environment variable or pass --token")
    return args


def _on_off(value):
    if value == "on":
        return True
    if value == "off":
        return False
    raise ValueError("expected on or off, got %r" % value)


def _int_in(value, low, high, what):
    try:
        n = int(value)
    except ValueError:
        raise ValueError("%s must be a whole number, got %r" % (what, value))
    if not low <= n <= high:
        raise ValueError("%s must be between %d and %d, got %d" % (what, low, high, n))
    return n


def _validate(prop, value, OperationMode, MoveDirection):
    """Return (method name, argument tuple); raises ValueError on bad input."""
    if prop == "power":
        return ("on", ()) if _on_off(value) else ("off", ())
    if prop == "speed":
        return "set_speed", (_int_in(value, 1, 100, "speed"),)
    if prop == "mode":
        try:
            return "set_mode", (OperationMode(value),)
        except ValueError:
            raise ValueError("mode must be normal or nature, got %r" % value)
    if prop in BOOL_SETTERS:
        return BOOL_SETTERS[prop], (_on_off(value),)
    if prop == "angle":
        n = _int_in(value, 0, 360, "angle")
        if n not in ANGLES:
            raise ValueError("angle must be one of %s, got %d" % (list(ANGLES), n))
        return "set_angle", (n,)
    if prop == "rotate":
        try:
            return "set_rotate", (MoveDirection(value),)
        except ValueError:
            raise ValueError("rotate must be left or right, got %r" % value)
    if prop == "delay_off":
        return "delay_off", (_int_in(value, 0, 480, "delay_off"),)
    raise ValueError("unknown property %r" % prop)


def run(argv, env, loader=None):
    """Execute one CLI invocation. Never raises; returns the JSON-able result."""
    loader = loader or load_miio
    try:
        args = _parse_args(argv, env)
        action = None
        if args.command == "set":
            # Validate before contacting the fan. Enums need miio, so load it first.
            FanP5, OperationMode, MoveDirection = loader()
            action = _validate(args.prop, args.value, OperationMode, MoveDirection)
        else:
            FanP5, _, _ = loader()
        fan = FanP5(args.ip, args.token)
        if action is not None:
            method, margs = action
            getattr(fan, method)(*margs)
            if args.prop == "speed" and not fan.status().is_on:
                fan.on()
        return {"ok": True, "status": status_to_dict(fan.status())}
    except ImportError as e:
        return {"ok": False, "error": "python-miio is not installed for this Python (%s)" % e}
    except Exception as e:  # noqa: BLE001 - the plugin needs a JSON answer for any failure
        return {"ok": False, "error": str(e) or type(e).__name__}


def main(argv=None):
    result = run(sys.argv[1:] if argv is None else argv, os.environ)
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
