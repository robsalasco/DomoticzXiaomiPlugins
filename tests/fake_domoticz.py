"""A fake `Domoticz` module so plugin code can be tested outside Domoticz."""
import sys
import types


class FakeDevice:
    def __init__(self, Name, Unit, Type, Subtype, Switchtype=0, Options=None, Image=0):
        self.Name = Name
        self.Unit = Unit
        self.Type = Type
        self.Subtype = Subtype
        self.Switchtype = Switchtype
        self.Options = Options
        self.Image = Image
        self.nValue = 0
        self.sValue = ""
        self.TimedOut = 0
        self.updates = []
        self._registry = None

    def Create(self):
        self._registry[self.Unit] = self

    def Update(self, nValue, sValue, TimedOut=0):
        self.nValue = nValue
        self.sValue = sValue
        self.TimedOut = TimedOut
        self.updates.append((nValue, sValue, TimedOut))


def install():
    """Install (once) and return the fake module. Call `module.reset()` between tests."""
    existing = sys.modules.get("Domoticz")
    if existing is not None and getattr(existing, "_is_fake", False):
        return existing

    module = types.ModuleType("Domoticz")
    module._is_fake = True
    module.calls = []
    module.devices = {}

    def recorder(name):
        def record(*args, **kwargs):
            module.calls.append((name, args))
        return record

    for name in ("Log", "Status", "Error", "Debug", "Debugging", "Heartbeat"):
        setattr(module, name, recorder(name))

    def Device(*args, **kwargs):
        device = FakeDevice(*args, **kwargs)
        device._registry = module.devices
        return device

    module.Device = Device

    def reset():
        module.calls.clear()
        module.devices.clear()

    module.reset = reset
    module.calls_named = lambda name: [c for c in module.calls if c[0] == name]
    sys.modules["Domoticz"] = module
    return module
