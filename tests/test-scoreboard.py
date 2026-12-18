#!/usr/bin/env python3
"""Authenticated camera scoreboard report / overlay tests without opening a server."""
import ast
import hashlib
import hmac
import json
import re
import threading
import time
import unittest
from pathlib import Path
src=(Path(__file__).resolve().parents[1]/"tableau.py").read_text()
names={"scoreboard_report","scoreboard_live","overlay_score_values","overlay_validate_layout","overlay_default_layout","emitter_poll"}
tree=ast.parse(src)
scope={"time":time,"re":re,"LOCK":threading.Lock(),"EMITTER_REPORTS":{},"hmac":hmac,"sha256":hashlib.sha256,"emitter_keys":lambda:{"camera-test":"aa"*32},"emitter_update_view":lambda *args:None}
exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names],type_ignores=[]),"tableau.py","exec"),scope)

class ScoreboardTests(unittest.TestCase):
    def test_authenticated_ingestion(self):
        message={"host":"CAMERA-TEST","timestamp":int(time.time()),"diagnostic":{"scoreboard":{"enabled":True,"home":23,"away":19,"clock":1245,"period":2}}}
        payload=json.dumps(message).encode()
        good=hmac.new(bytes.fromhex("aa"*32),payload,hashlib.sha256).hexdigest()
        poll=scope["emitter_poll"]
        self.assertEqual(poll(message,payload,"bad","127.0.0.1")[0],403)
        self.assertEqual(poll(message,payload,good,"127.0.0.1")[0],200)
        self.assertEqual(scope["scoreboard_live"]()["camera-test"]["home"],"23")
    def test_validate(self):
        report=scope["scoreboard_report"]
        self.assertIsNone(report({"enabled":False,"home":23}))
        self.assertEqual(report({"enabled":True,"home":23,"away":True,"clock":1259,"period":-1}),{"home":23,"away":None,"clock":1259,"period":None})
        self.assertIsNone(report({"enabled":True,"clock":1260})["clock"])
    def test_stale_and_format(self):
        report=scope["scoreboard_report"]({"enabled":True,"home":23,"away":19,"clock":1245,"period":2})
        scope["EMITTER_REPORTS"]["cam-01"]={"seen":100,"metrics":{"scoreboard":report}}
        live=scope["scoreboard_live"]
        self.assertEqual(live(101)["cam-01"]["clock"],"12:45")
        self.assertEqual(live(103),{})
        layers=[{"kind":"scoreboard","id":"home","score_host":"cam-01","score_field":"home"},
                {"kind":"scoreboard","id":"unknown","score_host":"cam-02","score_field":"clock"},
                {"kind":"text","id":"static"}]
        self.assertEqual(scope["overlay_score_values"](layers,live(101)),{"home":"23","unknown":"—"})
        self.assertEqual(scope["overlay_score_values"](layers,live(103)),{"home":"—","unknown":"—"})
    def test_layout_validation(self):
        layers=scope["overlay_default_layout"]({"logo_size":180})
        base={"id":"e0000000000000000","kind":"scoreboard","name":"Score","x":0,"y":0,"w":300,"h":100,"opacity":100,"transition":"none","font":"Arial","align":"center","locked":False,"bold":True,"italic":False,"visible":True,"fill":False,"foreground":"#ffffff","background":"#000000","size":48,"speed":130,"text":"","image":"","score_host":"CAM-01","score_field":"clock"}
        got=scope["overlay_validate_layout"](layers+[base],{})[-1]
        self.assertEqual((got["score_host"],got["score_field"]),("cam-01","clock"))
        with self.assertRaises(ValueError):
            scope["overlay_validate_layout"](layers+[{**base,"score_field":"bad"}],{})
if __name__=="__main__":unittest.main()
