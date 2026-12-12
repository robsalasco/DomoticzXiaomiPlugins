import enum
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "FanP5"))
import fanp5  # noqa: E402


class Mode(enum.Enum):
    Normal = "normal"
    Nature = "nature"


class Dir(enum.Enum):
    Left = "left"
    Right = "right"


class FakeStatus:
    def __init__(self, **kw):
        self.is_on = True
        self.mode = Mode.Normal
        self.speed = 60
        self.oscillate = False
        self.angle = 120
        self.led = True
        self.buzzer = False
        self.child_lock = False
        self.delay_off_countdown = 0
        self.__dict__.update(kw)


class FakeFanP5:
    calls = []
    status_kwargs = {}
    status_error = None

    def __init__(self, ip, token):
        self.ip = ip
        self.token = token

    def status(self):
        if FakeFanP5.status_error:
            raise FakeFanP5.status_error
        return FakeStatus(**FakeFanP5.status_kwargs)

    def _rec(name):
        def f(self, *args):
            FakeFanP5.calls.append((name, args))
            return ["ok"]
        return f

    on = _rec("on")
    off = _rec("off")
    set_mode = _rec("set_mode")
    set_speed = _rec("set_speed")
    set_oscillate = _rec("set_oscillate")
    set_led = _rec("set_led")
    set_buzzer = _rec("set_buzzer")
    set_child_lock = _rec("set_child_lock")
    set_angle = _rec("set_angle")
    set_rotate = _rec("set_rotate")
    delay_off = _rec("delay_off")


def fake_loader():
    return FakeFanP5, Mode, Dir


ENV = {"MIIO_TOKEN": "t"}


def run(*args, env=ENV):
    return fanp5.run(["--ip", "1.2.3.4"] + list(args), env, fake_loader)


class HelperTests(unittest.TestCase):
    def setUp(self):
        FakeFanP5.calls = []
        FakeFanP5.status_kwargs = {}
        FakeFanP5.status_error = None

    def test_status_returns_dict(self):
        self.assertEqual(
            run("status"),
            {"ok": True, "status": {
                "power": True, "mode": "normal", "speed": 60,
                "oscillate": False, "angle": 120, "led": True,
                "buzzer": False, "child_lock": False, "delay_off_minutes": 0}},
        )

    def test_delay_off_seconds_round_up(self):
        for secs, mins in ((61, 2), (60, 1), (0, 0), (1, 1)):
            FakeFanP5.status_kwargs = {"delay_off_countdown": secs}
            self.assertEqual(run("status")["status"]["delay_off_minutes"], mins)

    def test_set_mode_calls_enum(self):
        r = run("set", "mode", "nature")
        self.assertTrue(r["ok"])
        self.assertIn(("set_mode", (Mode.Nature,)), FakeFanP5.calls)

    def test_set_speed_turns_on_when_off(self):
        FakeFanP5.status_kwargs = {"is_on": False}
        run("set", "speed", "40")
        names = [c[0] for c in FakeFanP5.calls]
        self.assertEqual(FakeFanP5.calls[0], ("set_speed", (40,)))
        self.assertEqual(names, ["set_speed", "on"])

    def test_set_speed_no_on_when_already_on(self):
        FakeFanP5.status_kwargs = {"is_on": True}
        run("set", "speed", "40")
        self.assertEqual([c[0] for c in FakeFanP5.calls], ["set_speed"])

    def test_set_rotate(self):
        run("set", "rotate", "left")
        self.assertIn(("set_rotate", (Dir.Left,)), FakeFanP5.calls)

    def test_set_bool_props(self):
        for prop, name in (("oscillate", "set_oscillate"), ("led", "set_led"),
                           ("buzzer", "set_buzzer"), ("child_lock", "set_child_lock")):
            FakeFanP5.calls = []
            self.assertTrue(run("set", prop, "off")["ok"])
            self.assertEqual(FakeFanP5.calls, [(name, (False,))])
            FakeFanP5.calls = []
            run("set", prop, "on")
            self.assertEqual(FakeFanP5.calls, [(name, (True,))])

    def test_set_angle(self):
        run("set", "angle", "90")
        self.assertEqual(FakeFanP5.calls, [("set_angle", (90,))])

    def test_set_delay_off(self):
        run("set", "delay_off", "120")
        self.assertEqual(FakeFanP5.calls, [("delay_off", (120,))])

    def test_set_power_off(self):
        run("set", "power", "off")
        self.assertEqual(FakeFanP5.calls, [("off", ())])
        FakeFanP5.calls = []
        run("set", "power", "on")
        self.assertEqual(FakeFanP5.calls, [("on", ())])

    def test_invalid_values_rejected(self):
        bad = [("speed", "0"), ("speed", "101"), ("speed", "abc"), ("angle", "45"),
               ("mode", "sleep"), ("led", "maybe"), ("delay_off", "481"),
               ("delay_off", "-1"), ("rotate", "up"), ("color", "red")]
        for prop, val in bad:
            r = run("set", prop, val)
            self.assertFalse(r["ok"], (prop, val))
            self.assertTrue(r["error"], (prop, val))
        self.assertEqual(FakeFanP5.calls, [])

    def test_missing_token(self):
        r = run("status", env={})
        self.assertFalse(r["ok"])
        self.assertIn("MIIO_TOKEN", r["error"])
        r = fanp5.run(["--ip", "1.2.3.4", "--token", "t", "status"], {}, fake_loader)
        self.assertTrue(r["ok"])

    def test_bad_cli_args_do_not_exit(self):
        self.assertFalse(fanp5.run([], ENV, fake_loader)["ok"])
        self.assertFalse(fanp5.run(["--ip", "x", "bogus"], ENV, fake_loader)["ok"])

    def test_device_error_reported(self):
        FakeFanP5.status_error = Exception("timeout")
        r = run("status")
        self.assertFalse(r["ok"])
        self.assertIn("timeout", r["error"])

    def test_miio_missing(self):
        def loader():
            raise ImportError("No module named 'miio'")
        r = fanp5.run(["--ip", "x", "status"], ENV, loader)
        self.assertFalse(r["ok"])
        self.assertIn("python-miio", r["error"])

    def test_main_prints_one_json_line(self):
        out = io.StringIO()
        with mock.patch("sys.stdout", out), \
                mock.patch.object(fanp5, "load_miio", fake_loader), \
                mock.patch.dict(os.environ, ENV):
            rc = fanp5.main(["--ip", "1.2.3.4", "status"])
        self.assertEqual(rc, 0)
        lines = out.getvalue().strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(json.loads(lines[0])["ok"])


if __name__ == "__main__":
    unittest.main()
