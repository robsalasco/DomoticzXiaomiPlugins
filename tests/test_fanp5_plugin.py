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


class PluginMappingTests(unittest.TestCase):
    def setUp(self):
        fake.reset()
        plugin.Devices = fake.devices
        plugin.Parameters = {}

    def test_create_devices_makes_ten_units(self):
        plugin.create_devices()
        self.assertEqual(sorted(fake.devices), list(range(1, 11)))
        fan = fake.devices[1]
        self.assertEqual((fan.Type, fan.Subtype, fan.Switchtype), (244, 73, 7))
        self.assertEqual(fake.devices[3].Switchtype, 0)
        self.assertEqual(fake.devices[5].Switchtype, 9)
        self.assertEqual(fake.devices[6].Switchtype, 9)
        timer = fake.devices[10]
        self.assertEqual((timer.Type, timer.Subtype, timer.Switchtype), (244, 62, 18))
        self.assertEqual(timer.Options["LevelNames"], "Off|30 min|1 h|2 h|4 h|8 h")
        self.assertEqual(timer.Options["LevelOffHidden"], "false")
        self.assertEqual(timer.Options["LevelActions"], "|||||")
        self.assertEqual(fake.devices[2].Options["LevelNames"], "Off|Straight|Natural")
        self.assertEqual(fake.devices[2].Options["LevelOffHidden"], "true")
        self.assertEqual(fake.devices[4].Options["LevelNames"], "Off|30\u00b0|60\u00b0|90\u00b0|120\u00b0|140\u00b0")
        self.assertEqual(fake.devices[4].Options["LevelOffHidden"], "true")
        names = [fake.devices[u].Name for u in range(1, 11)]
        self.assertEqual(names, ["Fan", "Mode", "Oscillation", "Oscillation angle",
                                 "Turn left", "Turn right", "LED", "Buzzer",
                                 "Child lock", "Off timer"])

    def test_create_devices_keeps_existing(self):
        existing = fake_domoticz.FakeDevice("Living mode", 2, 244, 62)
        fake.devices[2] = existing
        plugin.create_devices()
        self.assertIs(fake.devices[2], existing)
        self.assertEqual(fake.devices[2].Name, "Living mode")
        self.assertEqual(len(fake.devices), 10)

    def test_command_mapping(self):
        table = [
            ((1, "Set Level", 40), ["set", "speed", "40"]),
            ((1, "Set Level", 0), ["set", "power", "off"]),
            ((1, "On", 0), ["set", "power", "on"]),
            ((1, "Off", 0), ["set", "power", "off"]),
            ((2, "Set Level", 10), ["set", "mode", "normal"]),
            ((2, "Set Level", 20), ["set", "mode", "nature"]),
            ((3, "On", 0), ["set", "oscillate", "on"]),
            ((4, "Set Level", 50), ["set", "angle", "140"]),
            ((4, "Set Level", 10), ["set", "angle", "30"]),
            ((5, "On", 0), ["set", "rotate", "left"]),
            ((6, "On", 0), ["set", "rotate", "right"]),
            ((7, "On", 0), ["set", "led", "on"]),
            ((8, "Off", 0), ["set", "buzzer", "off"]),
            ((9, "Off", 0), ["set", "child_lock", "off"]),
            ((10, "Set Level", 30), ["set", "delay_off", "120"]),
            ((10, "Set Level", 0), ["set", "delay_off", "0"]),
            ((10, "Off", 0), ["set", "delay_off", "0"]),
            ((2, "Set Level", 35), None),
            ((4, "Set Level", 35), None),
            ((10, "Set Level", 35), None),
            ((99, "On", 0), None),
        ]
        for (unit, command, level), expected in table:
            self.assertEqual(plugin.command_to_args(unit, command, level), expected,
                             (unit, command, level))

    def test_fan_level_capped_at_100(self):
        self.assertEqual(plugin.command_to_args(1, "Set Level", 150), ["set", "speed", "100"])

    def test_timer_level_for(self):
        cases = [((0, 30), 0), ((100, 30), 30), ((25, 0), 10), ((45, 0), 20),
                 ((600, 0), 50), ((200, 20), 40)]
        for (minutes, current), expected in cases:
            self.assertEqual(plugin.timer_level_for(minutes, current), expected,
                             (minutes, current))

    def test_status_to_updates(self):
        self.assertEqual(plugin.status_to_updates(SAMPLE, 0), {
            1: (1, "60"), 2: (1, "10"), 3: (0, "Off"), 4: (1, "40"),
            7: (1, "On"), 8: (0, "Off"), 9: (0, "Off"), 10: (0, "0"),
        })

    def test_status_fan_off_keeps_speed(self):
        updates = plugin.status_to_updates(dict(SAMPLE, power=False, speed=35), 0)
        self.assertEqual(updates[1], (0, "35"))

    def test_unknown_angle_skipped(self):
        updates = plugin.status_to_updates(dict(SAMPLE, angle=75), 0)
        self.assertNotIn(4, updates)

    def test_unknown_mode_skipped(self):
        updates = plugin.status_to_updates(dict(SAMPLE, mode="sleep"), 0)
        self.assertNotIn(2, updates)

    def test_nature_mode_and_timer(self):
        updates = plugin.status_to_updates(
            dict(SAMPLE, mode="nature", oscillate=True, delay_off_minutes=45), 0)
        self.assertEqual(updates[2], (1, "20"))
        self.assertEqual(updates[3], (1, "On"))
        self.assertEqual(updates[10], (1, "20"))


if __name__ == "__main__":
    unittest.main()
