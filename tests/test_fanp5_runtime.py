import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "FanP5"))

import fake_domoticz  # noqa: E402

fake = fake_domoticz.install()
import plugin  # noqa: E402

SAMPLE = {
    "power": True, "mode": "normal", "speed": 60, "oscillate": False,
    "angle": 120, "led": True, "buzzer": False, "child_lock": False,
    "delay_off_minutes": 0,
}
OK = json.dumps({"ok": True, "status": SAMPLE}).encode()


class FakeProc:
    def __init__(self, returncode=None, stdout=b"", stderr=b""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.killed = False

    def poll(self):
        return self.returncode

    def communicate(self, timeout=None):
        return self.stdout, self.stderr

    def kill(self):
        self.killed = True
        self.returncode = -9

    def finish(self, stdout=OK, stderr=b"", returncode=0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


class FakePopen:
    def __init__(self):
        self.calls = []
        self.procs = []
        self.error = None

    def __call__(self, args, **kwargs):
        if self.error:
            raise self.error
        self.calls.append((args, kwargs))
        proc = FakeProc()
        self.procs.append(proc)
        return proc


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        fake.reset()
        plugin.Devices = fake.devices
        plugin.Parameters = {
            "Address": "192.168.0.15", "Password": "abc",
            "Mode1": "/usr/bin/python3", "Mode6": "Normal",
            "HomeFolder": "/plugins/FanP5/",
        }
        self.now = [0]
        self.popen = FakePopen()
        self.p = plugin.FanP5Plugin()
        self.p.popen = self.popen
        self.p.clock = lambda: self.now[0]

    def started(self):
        self.p.onStart()
        return self.p

    def errors(self):
        return fake.calls_named("Error")

    def test_start_creates_devices_and_polls(self):
        self.started()
        self.assertEqual(len(fake.devices), 10)
        self.assertIn(("Heartbeat", (2,)), fake.calls)
        self.assertEqual(len(self.popen.calls), 1)
        args, kwargs = self.popen.calls[0]
        self.assertEqual(args, ["/usr/bin/python3", "/plugins/FanP5/fanp5.py",
                                "--ip", "192.168.0.15", "status"])
        self.assertEqual(kwargs["env"]["MIIO_TOKEN"], "abc")
        self.assertNotIn("abc", args)

    def test_debug_mode_enables_debugging(self):
        plugin.Parameters["Mode6"] = "Debug"
        self.started()
        self.assertEqual(len(fake.calls_named("Debugging")), 1)

    def test_success_updates_devices(self):
        self.started()
        self.popen.procs[0].finish()
        self.p.onHeartbeat()
        self.assertEqual((fake.devices[1].nValue, fake.devices[1].sValue), (1, "60"))
        self.assertEqual(fake.devices[4].sValue, "40")
        self.assertEqual(fake.devices[5].updates, [])
        self.assertEqual(fake.devices[6].updates, [])

    def test_command_runs_after_current_job(self):
        self.started()
        self.p.onCommand(1, "Set Level", 40, 0)
        self.p.onCommand(7, "Off", 0, 0)
        self.assertEqual(len(self.popen.calls), 1)
        self.popen.procs[0].finish()
        self.p.onHeartbeat()
        self.assertEqual(len(self.popen.calls), 2)
        self.assertEqual(self.popen.calls[1][0][-3:], ["set", "speed", "40"])
        self.popen.procs[1].finish()
        self.p.onHeartbeat()
        self.assertEqual(len(self.popen.calls), 3)
        self.assertEqual(self.popen.calls[2][0][-3:], ["set", "led", "off"])

    def test_poll_dropped_when_command_queued(self):
        self.started()
        self.p.enqueue_poll()
        self.assertEqual(self.p.queue, [["status"]])
        self.p.enqueue_command(["set", "led", "off"])
        self.assertEqual(self.p.queue, [["set", "led", "off"]])
        self.p.enqueue_poll()
        self.assertEqual(self.p.queue, [["set", "led", "off"]])

    def test_poll_every_30_heartbeats(self):
        self.started()
        self.popen.procs[0].finish()
        for _ in range(29):
            self.p.onHeartbeat()
        self.assertEqual(len(self.popen.calls), 1)
        self.p.onHeartbeat()
        self.assertEqual(len(self.popen.calls), 2)
        self.assertEqual(self.popen.calls[1][0][-1], "status")

    def test_timeout_kills_helper(self):
        self.started()
        self.now[0] = 16
        self.p.onHeartbeat()
        self.assertTrue(self.popen.procs[0].killed)
        self.assertIn("timed out", self.errors()[0][1][0])
        self.assertTrue(all(d.TimedOut == 1 for d in fake.devices.values()))

    def test_not_killed_before_timeout(self):
        self.started()
        self.now[0] = 10
        self.p.onHeartbeat()
        self.assertFalse(self.popen.procs[0].killed)

    def test_outage_logged_once_and_recovery(self):
        self.started()
        for _ in range(3):
            self.p.apply_result({"ok": False, "error": "no route"})
        self.assertEqual(len(self.errors()), 1)
        self.p.apply_result({"ok": True, "status": SAMPLE})
        self.assertEqual(len(fake.calls_named("Status")), 1)
        self.assertTrue(all(d.TimedOut == 0 for d in fake.devices.values()))

    def test_failure_keeps_values(self):
        self.started()
        self.p.apply_result({"ok": True, "status": SAMPLE})
        self.p.apply_result({"ok": False, "error": "x"})
        d = fake.devices[1]
        self.assertEqual((d.nValue, d.sValue, d.TimedOut), (1, "60", 1))

    def test_bad_interpreter_path(self):
        self.popen.error = FileNotFoundError("/usr/bin/nope")
        self.started()
        self.assertEqual(len(self.errors()), 1)
        self.assertIn("nope", self.errors()[0][1][0])
        self.assertTrue(all(d.TimedOut == 1 for d in fake.devices.values()))

    def test_polluted_output(self):
        self.started()
        self.popen.procs[0].finish(stdout=b"warning: x\n" + OK + b"\n")
        self.p.onHeartbeat()
        self.assertEqual(fake.devices[1].sValue, "60")
        self.assertEqual(self.errors(), [])

    def test_empty_output_reports_stderr(self):
        self.started()
        self.popen.procs[0].finish(stdout=b"", stderr=b"Traceback ... boom", returncode=1)
        self.p.onHeartbeat()
        self.assertEqual(len(self.errors()), 1)
        self.assertIn("boom", self.errors()[0][1][0])

    def test_update_device_skips_unchanged(self):
        plugin.create_devices()
        plugin.update_device(1, 1, "60")
        plugin.update_device(1, 1, "60")
        self.assertEqual(len(fake.devices[1].updates), 1)

    def test_timer_keeps_user_level(self):
        self.started()
        fake.devices[10].nValue, fake.devices[10].sValue = 1, "30"
        self.p.apply_result({"ok": True, "status": dict(SAMPLE, delay_off_minutes=100)})
        self.assertEqual(fake.devices[10].sValue, "30")
        self.p.apply_result({"ok": True, "status": dict(SAMPLE, delay_off_minutes=0)})
        self.assertEqual(fake.devices[10].sValue, "0")

    def test_unknown_command_logged(self):
        self.started()
        self.p.onCommand(2, "Set Level", 35, 0)
        self.assertEqual(len(self.errors()), 1)
        self.assertEqual(self.p.queue, [])
        self.assertEqual(len(self.popen.calls), 1)

    def test_stop_kills_running_job(self):
        self.started()
        self.p.onStop()
        self.assertTrue(self.popen.procs[0].killed)


if __name__ == "__main__":
    unittest.main()
