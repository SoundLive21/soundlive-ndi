"""USB counter regressions with synthetic headers only; no physical USB capture."""
import ast
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def functions(path, *names):
    source = (ROOT / path).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=path)
    selected = ast.Module(body=[node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names], type_ignores=[])
    scope = {"struct": struct}
    exec(compile(selected, path, "exec"), scope)
    return scope

agent = functions("agent-emetteur.py", "usbmon_header", "usbpcap_header")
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

    def test_report_limits(self):
        parse = regie["usb_agent_report"]
        data = parse({"method": "usbmon", "state": "ready", "buses": [
            {"bus": 1, "rx": 800.25, "tx": float("nan"), "errors": -1,
             "devices": [{"address": 5, "rx": 800.25}]}],
             "controllers": [{"name": "x" * 200, "buses": [{"bus": 1, "speed": 5000}]}]})
        self.assertEqual(data["buses"][0]["rx"], 800.25)
        self.assertIsNone(data["buses"][0]["tx"])
        self.assertIsNone(data["buses"][0]["errors"])
        self.assertEqual(len(data["controllers"][0]["name"]), 128)
        self.assertEqual(data["controllers"][0]["buses"][0]["speed"], 5000)

if __name__ == "__main__":
    unittest.main()
