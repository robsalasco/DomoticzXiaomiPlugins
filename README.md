# DomoticzXiaomiPlugins

This project is an attempt to make Python plugins for Xiaomi devices in Domoticz, using the python-miio library.

Plugins: [FanP5](#fanp5-dmakerfanp5)

# See

- Domoticz : https://github.com/domoticz/domoticz
- python-miio : https://github.com/rytilahti/python-miio

# Troubleshooting

- Device[X].Update() crash domoticz if called whith implicit parameters. See https://github.com/domoticz/domoticz/issues/2092
- Calling python-miio seems to freeze domoticz's plugin system. Don't know why but similar project faced the same issue. See https://github.com/mrin/domoticz-mirobot-plugin

# Help

- Domoticz device types : https://github.com/domoticz/domoticz/blob/development/hardware/hardwaretypes.h

# FanP5 (dmaker.fan.p5)

Controls a Xiaomi Mi Smart Standing Fan P5. python-miio never runs inside Domoticz: the plugin
starts the helper `FanP5/fanp5.py` in a separate Python process and reads its JSON answer, so an
unreachable fan cannot freeze Domoticz.

## Install

1. Copy the `FanP5/` folder to `domoticz/plugins/FanP5` and restart Domoticz.
2. Install python-miio for the Python that will run the helper:
   `<python> -m pip install python-miio==0.5.12`
   (if that fails on your Python version: `pip install git+https://github.com/rytilahti/python-miio`).
3. Check the IP and token outside Domoticz:
   `MIIO_TOKEN=<token> <python> FanP5/fanp5.py --ip 192.168.0.15 status`
   It prints one JSON line, `{"ok": true, "status": {...}}` when it works.
4. In Domoticz, add hardware "Xiaomi Mi Smart Standing Fan P5".

## Parameters

| Field | Meaning |
|---|---|
| IP Address | The fan's local IP (e.g. `192.168.0.15`) |
| Token | The fan's 32-character miIO token |
| Python interpreter | The Python that has python-miio installed (default `/usr/bin/python3`) |
| Debug | Verbose logging |

## Devices

Fan (on/off + speed 1-100 %), Mode (Straight / Natural), Oscillation, Oscillation angle
(30-140°), Turn left / Turn right (5° push buttons), LED, Buzzer, Child lock, Off timer
(Off / 30 min / 1 h / 2 h / 4 h / 8 h). The fan is polled every ~60 s, and a command shows up in
Domoticz about 1-2 s after the fan confirms it.

## Troubleshooting

- All devices red: the fan is unreachable or the token/interpreter is wrong. Check the Domoticz
  log (one error per outage) and run the helper by hand as in step 3.
- "python-miio is not installed": install it for the interpreter set in *Python interpreter*.

## Tests

`python3 -m unittest discover tests -v`
