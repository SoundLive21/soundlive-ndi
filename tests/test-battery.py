#!/usr/bin/env python3
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import ctypes
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from diagnostic import linux_battery_info, windows_battery_info

with TemporaryDirectory() as tmp:
    root=Path(tmp)
    def device(name, **fields):
        path=root/name
        path.mkdir(exist_ok=True)
        for k,v in fields.items():
            (path/k).write_text(str(v))
    assert linux_battery_info(root)=={}
    device("mouse",type="Battery",scope="Device",capacity=70)
    assert linux_battery_info(root)=={}
    device("BAT0",type="Battery",present=1,status="Discharging",energy_now=30,energy_full=60)
    device("AC",type="Mains",online=0)
    assert linux_battery_info(root)==dict(battery_present=True,charging=False,plugged=False,battery_pct=50.0)
    device("BAT0",status="Not charging")
    device("AC",online=1)
    assert linux_battery_info(root)["plugged"] and not linux_battery_info(root)["charging"]
    device("BAT1",type="Battery",present=1,status="Charging",energy_now=10,energy_full=40)
    assert linux_battery_info(root)["battery_pct"]==40
    assert linux_battery_info(root)["charging"]
    device("BAT0",present=0)
    device("BAT1",present=0)
    assert linux_battery_info(root)=={}

class Kernel:
    def __init__(self, ac, flags, percent):
        self.ac,self.flags,self.percent=ac,flags,percent
    def GetSystemPowerStatus(self, ptr):
        ptr._obj.ac=self.ac
        ptr._obj.flags=self.flags
        ptr._obj.percent=self.percent
        return 1
from types import SimpleNamespace
for ac,flags,pct,expected in [(1,8,42,dict(battery_present=True,charging=True,plugged=True,battery_pct=42)),(1,1,100,dict(battery_present=True,charging=False,plugged=True,battery_pct=100)),(1,128,255,{}),(255,255,255,{})]:
    with patch.object(ctypes,"windll",SimpleNamespace(kernel32=Kernel(ac,flags,pct)),create=True):
        assert windows_battery_info()==expected
print("OK : batteries Linux et Windows (simulations), secteur, absence de batterie, batteries multiples.")
