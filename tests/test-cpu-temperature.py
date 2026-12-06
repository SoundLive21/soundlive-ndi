#!/usr/bin/env python3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sys
import json
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from diagnostic import linux_cpu_temperature, windows_cpu_temperature, temperature_reading
with TemporaryDirectory() as tmp:
    root=Path(tmp)
    hw=root/"hwmon"; hw.mkdir()
    tz=root/"thermal"; tz.mkdir()
    def chip(parent,name,**fields):
        p=parent/name;p.mkdir(exist_ok=True)
        for k,v in fields.items(): (p/k).write_text(str(v))
    chip(hw,"hwmon0",name_unused="ignored")
    (hw/"hwmon0"/"name").write_text("nvme")
    (hw/"hwmon0"/"temp1_input").write_text("99000")
    assert linux_cpu_temperature(hw,tz)=={}
    chip(hw,"hwmon1",temp1_input=70000,temp1_label="Tctl",temp2_input=60000,temp2_label="Tdie")
    (hw/"hwmon1"/"name").write_text("k10temp")
    assert linux_cpu_temperature(hw,tz)["cpu_temp_c"]==60
    chip(hw,"hwmon2",temp1_input=75000,temp1_label="Package id 0",temp2_input=999999)
    (hw/"hwmon2"/"name").write_text("coretemp")
    assert linux_cpu_temperature(hw,tz)["cpu_temp_c"]==75
    chip(root,"unused")
    chip(tz,"thermal_zone0",type="acpitz",temp=99000)
    assert linux_cpu_temperature(root/"missing",tz)=={}
    chip(tz,"thermal_zone1",type="x86_pkg_temp",temp=55000)
    assert linux_cpu_temperature(root/"missing",tz)["cpu_temp_c"]==55
for value in (None,"nan","inf",-1,131,"unknown"): assert temperature_reading(value) is None
with patch("diagnostic.subprocess.run",return_value=SimpleNamespace(stdout=json.dumps({"cpu_temp_c":76.2,"cpu_temp_kind":"cpu","cpu_temp_source":"LibreHardwareMonitor / CPU Package"}))):
    assert windows_cpu_temperature()["cpu_temp_c"]==76.2
with patch("diagnostic.subprocess.run",return_value=SimpleNamespace(stdout="{}")):
    assert windows_cpu_temperature()=={"temperature_status":"unavailable"}
with patch("diagnostic.subprocess.run",return_value=SimpleNamespace(stdout=json.dumps({"cpu_temp_c":48.5,"cpu_temp_kind":"zone","cpu_temp_source":"ACPI / TZ00","zone_critical_c":100}))):
    assert windows_cpu_temperature()=={"cpu_temp_c":48.5,"cpu_temp_kind":"zone","cpu_temp_source":"ACPI / TZ00","zone_critical_c":100.0}
print("OK : capteurs Linux, CPU Windows, zones thermiques Windows distinctes et capteurs indisponibles.")
