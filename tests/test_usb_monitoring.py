"""USB counter regressions with synthetic headers only; no physical USB capture."""
import ast
import re
import struct
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def functions(path, *names):
    source = (ROOT / path).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=path)
    selected = ast.Module(body=[node for node in tree.body
        if isinstance(node, (ast.FunctionDef,ast.ClassDef)) and node.name in names], type_ignores=[])
    scope = {"struct": struct, "re":re, "sys":sys, "threading":threading, "time":time}
    exec(compile(selected, path, "exec"), scope)
    return scope

agent = functions("agent-emetteur.py", "usbmon_header", "usbpcap_header", "usbpcap_devices", "usbpcap_root_instance", "USBMonitor")
regie = functions("tableau.py", "usb_agent_report")

def linux_header(event=b"C", transfer=3, endpoint=0x81, status=0, length=1000, iso_errors=0):
    data = bytearray(48)
    data[8:12] = bytes([event[0], transfer, endpoint, 7])
    struct.pack_into("=H", data, 12, 2)
    struct.pack_into("=iI", data, 28, status, length)
    struct.pack_into("=i", data, 40, iso_errors)
    return bytes(data)

def windows_header(info=1, endpoint=0x81, status=0, transfer=3, length=1000):
    return struct.pack("<HQIHBHHBBI", 27, 0, status, 0, info, 2, 7, endpoint, transfer, length)

class USBTests(unittest.TestCase):
    def test_linux_completion(self):
        parse = agent["usbmon_header"]
        self.assertEqual(parse(linux_header()), (2, 7, True, 1000, 0))
        self.assertEqual(parse(linux_header(endpoint=2)), (2, 7, False, 1000, 0))
        self.assertIsNone(parse(linux_header(event=b"S")))
        self.assertIsNone(parse(linux_header(transfer=1)))
        self.assertEqual(parse(linux_header(status=-71)), (2, 7, True, 0, 1))
        self.assertEqual(parse(linux_header(transfer=0, iso_errors=3)), (2, 7, True, 1000, 1))

    def test_windows_direction(self):
        parse = agent["usbpcap_header"]
        self.assertEqual(parse(windows_header()), (2, 7, True, 1000, 0))
        self.assertEqual(parse(windows_header(info=0)), (2, 7, True, 0, 0))
        self.assertEqual(parse(windows_header(info=0, endpoint=2)), (2, 7, False, 1000, 0))
        self.assertEqual(parse(windows_header(endpoint=2)), (2, 7, False, 0, 0))
        self.assertEqual(parse(windows_header(status=0xC0000001)), (2, 7, True, 0, 1))
        self.assertIsNone(parse(windows_header(transfer=1)))
        self.assertIsNone(parse(b""))

    def test_usbpcap_names(self):
        parse = agent["usbpcap_devices"]
        result=parse("\n".join([
            "value {arg=99}{value=7}{display=[7] USB Composite Device}{enabled=true}",
            "value {arg=99}{value=7_1}{display=Cam Link 4K}{enabled=false}{parent=7}",
            "value {arg=99}{value=8}{display=[8] Cam Link 4K}{enabled=true}",
            "value {arg=99}{value=128}{display=Invalid}{enabled=true}",
            "value {arg=99}{value=9_1}{display=Orphan}{enabled=false}"]))
        self.assertEqual(result,{7:"USB Composite Device / Cam Link 4K",8:"Cam Link 4K"})

    def test_usbpcap_root(self):
        self.assertEqual(agent["usbpcap_root_instance"](r"\??\USB#ROOT_HUB30#4&ABC&0&0#{f18a0e88-c30c-11d0-8815-00a0c906bed8}"),
                         r"usb\root_hub30\4&abc&0&0")
        self.assertEqual(agent["usbpcap_root_instance"]("unknown"),"")

    def test_windows_idle_bus_and_devices(self):
        cls=agent["USBMonitor"]
        monitor=object.__new__(cls)
        monitor.lock=threading.Lock()
        monitor.last=10
        monitor.controllers=[]
        monitor.measure_state=monitor.inventory_state="ready"
        monitor.buses={"USBPcap1":"ready","USBPcap2":"ready","USBPcap3":"unavailable"}
        monitor.bus_numbers={"USBPcap1":1}
        monitor.capture_devices={"USBPcap1":{7:"Cam Link",8:"Cam Link"}}
        monitor.counters={("USBPcap1",1,7):[375000000,0,1]}
        monitor.dropped=0
        with patch.dict(agent,{"sys":SimpleNamespace(platform="win32"),"time":SimpleNamespace(monotonic=lambda:13)}):
            report=monitor.sample()["usb"]
        buses={b["source"]:b for b in report["buses"]}
        self.assertEqual(buses["USBPcap1"]["rx"],1000)
        self.assertEqual(buses["USBPcap1"]["devices"][0]["name"],"Cam Link")
        self.assertEqual(buses["USBPcap1"]["devices"][1]["rx"],0)
        self.assertIsNone(buses["USBPcap2"]["bus"])
        self.assertEqual(buses["USBPcap2"]["rx"],0)
        self.assertNotIn("USBPcap3",buses)

    def test_report_limits(self):
        parse = regie["usb_agent_report"]
        data = parse({"method": "usbmon", "state": "ready", "buses": [
            {"bus": 1, "rx": 800.25, "tx": float("nan"), "errors": -1,
             "devices": [{"address": 5, "name":"Cam Link", "rx": 800.25}]}],
             "controllers": [{"name": "x" * 200, "capture_sources":["USBPcap1"], "buses": [{"bus": 1, "speed": 5000}]}]})
        self.assertEqual(data["buses"][0]["rx"], 800.25)
        self.assertIsNone(data["buses"][0]["tx"])
        self.assertIsNone(data["buses"][0]["errors"])
        self.assertEqual(len(data["controllers"][0]["name"]), 128)
        self.assertEqual(data["controllers"][0]["buses"][0]["speed"], 5000)
        self.assertEqual(data["controllers"][0]["capture_sources"],["USBPcap1"])
        self.assertEqual(data["buses"][0]["devices"][0]["name"],"Cam Link")

if __name__ == "__main__":
    unittest.main()
