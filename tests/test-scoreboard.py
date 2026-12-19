#!/usr/bin/env python3
"""Authenticated camera scoreboard report / overlay tests without opening a server."""
import ast
import hashlib
import hmac
import json
import re
import secrets
import tempfile
import threading
import time
import unittest
from pathlib import Path
from tempfile import NamedTemporaryFile
src=(Path(__file__).resolve().parents[1]/"tableau.py").read_text()
names={"scoreboard_report","scoreboard_live","overlay_score_values","overlay_validate_layout","overlay_default_layout","emitter_poll","emitter_key_change","emitter_keys"}
tree=ast.parse(src)
scope={"time":time,"re":re,"LOCK":threading.Lock(),"EMITTER_REPORTS":{},"EMITTER_SCOREBOARDS":{},"EMITTER_UPDATES":{},"hmac":hmac,"sha256":hashlib.sha256,"secrets":secrets,"json":json,"Path":Path,"NamedTemporaryFile":NamedTemporaryFile,"replace_preserving_permissions":lambda src,dst:src.replace(dst),"emitter_update_view":lambda *args:None}
exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names],type_ignores=[]),"tableau.py","exec"),scope)

class ScoreboardTests(unittest.TestCase):
    def setUp(self):
        for name in ("EMITTER_REPORTS","EMITTER_SCOREBOARDS","EMITTER_UPDATES"):
            scope[name].clear()
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        scope["EMITTER_KEYS"]=Path(tmp.name)/"emetteurs.json"
        scope["EMITTER_KEYS"].write_text(json.dumps({"camera-test":"aa"*32,"camera-other":"bb"*32}))

    def poll(self,scoreboard,host="CAMERA-TEST",token="aa"*32,stamp=None,valid_signature=True):
        message={"host":host,"timestamp":int(time.time()) if stamp is None else stamp,"diagnostic":{}}
        if scoreboard is not None:
            message["diagnostic"]["scoreboard"]=scoreboard
        payload=json.dumps(message).encode()
        sig=hmac.new(bytes.fromhex(token),payload,hashlib.sha256).hexdigest() if valid_signature else "bad"
        with scope["LOCK"]:
            return scope["emitter_poll"](message,payload,sig,"127.0.0.1")[0]

    def test_authenticated_ingestion(self):
        initial={"enabled":True,"home":23,"away":19,"clock":1245,"period":2}
        self.assertEqual(self.poll(initial,valid_signature=False),403)
        self.assertEqual(scope["scoreboard_live"](),{})
        self.assertEqual(self.poll(initial),200)
        self.assertEqual(scope["scoreboard_live"]()["camera-test"]["home"],"23")
        self.assertEqual(self.poll({"enabled":True,"home":900},valid_signature=False),403)
        self.assertEqual(self.poll({"enabled":True,"home":900},stamp=int(time.time())-120),400)
        self.assertEqual(scope["scoreboard_live"]()["camera-test"]["home"],"23")

    def test_validate(self):
        report=scope["scoreboard_report"]
        self.assertIsNone(report({"enabled":False,"home":23}))
        self.assertEqual(report({"enabled":True,"home":23,"away":True,"clock":1259,"period":-1}),{"home":23,"away":None,"clock":1259,"period":None})
        self.assertIsNone(report({"enabled":True,"clock":1260})["clock"])

    def test_hold_independent_fields_and_reconnect(self):
        initial={"enabled":True,"home":108,"away":139,"clock":1946,"period":0}
        self.assertEqual(self.poll(initial),200)
        live=scope["scoreboard_live"]
        expected={"home":"108","away":"139","clock":"19:46","period":"0"}
        seen=scope["EMITTER_REPORTS"]["camera-test"]["seen"]
        values,fresh=live(seen+1,with_status=True)
        self.assertEqual(values["camera-test"],expected)
        self.assertTrue(all(fresh["camera-test"].values()))
        # No reports for hours: the overlay is fixed, not extrapolated.
        values,fresh=live(seen+3600,with_status=True)
        self.assertEqual(values["camera-test"],expected)
        self.assertFalse(any(fresh["camera-test"].values()))
        # Live camera with a partial, malformed or missing OCR diagnostic.
        self.assertEqual(self.poll({"enabled":True,"home":109,"away":None,"clock":1960,"period":True}),200)
        expected["home"]="109"
        values,fresh=live(with_status=True)
        self.assertEqual(values["camera-test"],expected)
        self.assertEqual(fresh["camera-test"],{"home":True,"away":False,"clock":False,"period":False})
        report=scope["EMITTER_REPORTS"]["camera-test"]["metrics"]["scoreboard"]
        self.assertIsNone(report["away"])
        self.assertIsNone(report["clock"])
        for missing in (None,{"enabled":False},{"enabled":True}):
            self.assertEqual(self.poll(missing),200)
            values,fresh=live(with_status=True)
            self.assertEqual(values["camera-test"],expected)
            self.assertFalse(any(fresh["camera-test"].values()))
        self.assertEqual(self.poll({"enabled":True,"home":0,"away":140,"clock":5,"period":1}),200)
        self.assertEqual(live()["camera-test"],{"home":"0","away":"140","clock":"00:05","period":"1"})

    def test_unknown_host_and_revocation(self):
        self.assertEqual(self.poll({"enabled":True}),200)
        live=scope["scoreboard_live"]
        self.assertEqual(live()["camera-test"],dict.fromkeys(("home","away","clock","period"),"—"))
        self.assertEqual(self.poll({"enabled":True,"home":23,"clock":1245}),200)
        self.assertEqual(self.poll({"enabled":True,"home":99},"camera-other","bb"*32),200)
        layers=[{"kind":"scoreboard","id":"home","score_host":"camera-test","score_field":"home"},
                {"kind":"scoreboard","id":"unknown","score_host":"cam-02","score_field":"clock"},
                {"kind":"text","id":"static"}]
        self.assertEqual(scope["overlay_score_values"](layers,live(time.time()+60)),{"home":"23","unknown":"—"})
        scope["emitter_key_change"]("camera-test",revoke=True)
        self.assertNotIn("camera-test",live())
        self.assertEqual(live()["camera-other"]["home"],"99")
        self.assertEqual(self.poll({"enabled":True,"home":23}),403)
        token=scope["emitter_key_change"]("camera-test")
        self.assertEqual(self.poll({"enabled":True},token=token),200)
        self.assertEqual(live()["camera-test"]["home"],"—")
        self.assertEqual(self.poll({"enabled":True,"home":5},token=token),200)
        scope["emitter_key_change"]("camera-test")
        self.assertNotIn("camera-test",live())

    def test_layout_validation(self):
        layers=scope["overlay_default_layout"]({"logo_size":180})
        base={"id":"e0000000000000000","kind":"scoreboard","name":"Score","x":0,"y":0,"w":300,"h":100,"opacity":100,"transition":"none","font":"Arial","align":"center","locked":False,"bold":True,"italic":False,"visible":True,"fill":False,"foreground":"#ffffff","background":"#000000","size":48,"speed":130,"text":"","image":"","score_host":"CAM-01","score_field":"clock"}
        got=scope["overlay_validate_layout"](layers+[base],{})[-1]
        self.assertEqual((got["score_host"],got["score_field"]),("cam-01","clock"))
        with self.assertRaises(ValueError):
            scope["overlay_validate_layout"](layers+[{**base,"score_field":"bad"}],{})
if __name__=="__main__":unittest.main()
