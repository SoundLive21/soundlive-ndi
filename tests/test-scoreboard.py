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
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sports_live
src=(Path(__file__).resolve().parents[1]/"tableau.py").read_text()
names={"scoreboard_report","scoreboard_live","overlay_score_values","overlay_validate_layout","overlay_default_layout","emitter_poll","emitter_key_change","emitter_keys","persist_scoreboard_cache","reset_scoreboard_host"}
tree=ast.parse(src)
scope={"sports_live":sports_live,"time":time,"re":re,"LOCK":threading.Lock(),"EMITTER_REPORTS":{},"EMITTER_SCOREBOARDS":{},"EMITTER_UPDATES":{},"hmac":hmac,"sha256":hashlib.sha256,"secrets":secrets,"json":json,"Path":Path,"NamedTemporaryFile":NamedTemporaryFile,"replace_preserving_permissions":lambda src,dst:src.replace(dst),"emitter_update_view":lambda *args:None}
exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names],type_ignores=[]),"tableau.py","exec"),scope)

class ScoreboardTests(unittest.TestCase):
    def setUp(self):
        for name in ("EMITTER_REPORTS","EMITTER_SCOREBOARDS","EMITTER_UPDATES"):
            scope[name].clear()
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        scope["SPORT_LIVE_FILE"]=Path(tmp.name)/"sport-live.json"
        scope["EMITTER_KEYS"]=Path(tmp.name)/"emetteurs.json"
        scope["SCOREBOARD_CACHE_FILE"]=Path(tmp.name)/"scoreboard-last.json"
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

    def test_match_values_survive_loss_restart_and_period_rollback(self):
        initial={"enabled":True,"home":23,"away":19,"clock":2540,"period":2}
        self.assertEqual(self.poll(initial),200)
        live=scope["scoreboard_live"]
        host="camera-test"
        expected={"home":"23","away":"19","clock":"25:40","period":"2"}
        # An intermittent default or a delayed first-period report must not
        # overwrite any of the four fields (the diagnostic remains raw).
        for report in (
            {"enabled":True,"home":11,"away":9,"clock":1000,"period":1},
            {"enabled":True,"home":0,"away":0,"clock":0,"period":2},
            {"enabled":True,"home":0,"away":0,"clock":0,"period":3},
            {"enabled":True,"home":0,"away":0,"clock":0},
            {"enabled":True,"period":8},
            {"enabled":False},None):
            self.assertEqual(self.poll(report),200)
            values,fresh=live(with_status=True)
            self.assertEqual(values[host],expected)
            self.assertFalse(any(fresh[host].values()))
        self.assertEqual(self.poll({"enabled":True,"period":1}),200)
        self.assertEqual(scope["EMITTER_REPORTS"][host]["metrics"]["scoreboard"]["period"],1)
        # Reconstruct the cache from disk, with no active agent reports.
        scope["EMITTER_REPORTS"].clear()
        scope["EMITTER_SCOREBOARDS"].clear()
        scope["EMITTER_SCOREBOARDS"].update(sports_live.load_scoreboard_cache(scope["SCOREBOARD_CACHE_FILE"],scope["emitter_keys"]()))
        values,fresh=live(with_status=True)
        self.assertEqual(values[host],expected)
        self.assertFalse(any(fresh[host].values()))
        # Genuine next-period/reset of the clock works, while still allowing
        # independent legitimate corrections to scores within the period.
        self.assertEqual(self.poll({"enabled":True,"period":3,"clock":0,"home":22}),200)
        self.assertEqual(live()[host],{"home":"22","away":"19","clock":"00:00","period":"3"})
        scope["reset_scoreboard_host"](host)
        self.assertNotIn(host,live())
        self.assertNotIn(host,sports_live.load_scoreboard_cache(scope["SCOREBOARD_CACHE_FILE"],scope["emitter_keys"]()))
        self.assertEqual(self.poll({"enabled":True,"period":1,"clock":0,"home":0,"away":0}),200)
        self.assertEqual(live()[host],{"home":"0","away":"0","clock":"00:00","period":"1"})
        scope["emitter_key_change"](host,revoke=True)
        self.assertNotIn(host,sports_live.load_scoreboard_cache(scope["SCOREBOARD_CACHE_FILE"],scope["emitter_keys"]()))

    def test_independent_penalties_with_manual_numbers(self):
        state=sports_live.new_state()
        teams=state["teams"]
        for side,numbers in enumerate(((7,14,18),(12,23))):
            teams[side]["players"]=[{"id":"","name":f"Joueur {n}","number":n,"position":"","starter":False} for n in numbers]
        sports_live.mutate(state,{"action":"save_teams","teams":teams,"roster_revision":0})
        def sanction(side,index,delta=1):
            pid=state["teams"][side]["players"][index]["id"]
            sports_live.mutate(state,{"action":"stat","team":side,"player":pid,"key":"suspensions","delta":delta},operator=True)
            sports_live.save(scope["SPORT_LIVE_FILE"],state)
        def read(**fields):
            self.assertEqual(self.poll({"enabled":True,**fields}),200)
            return scope["scoreboard_live"]()["camera-test"]
        sanction(0,0)
        sanction(1,0)
        got=read(penalty_home_1=156,penalty_away_1=142,penalty_home_1_player=99)
        self.assertEqual(got["penalty_home"],"N° 7 · 1:56")
        self.assertEqual(got["penalty_away"],"N° 12 · 1:42")
        # OCR interruptions and disconnected camera retain the last values.
        got=read(penalty_home_1=None,penalty_away_1=199)
        self.assertEqual(got["penalty_home"],"N° 7 · 1:56")
        self.assertEqual(got["penalty_away"],"N° 12 · 1:42")
        values,fresh=scope["scoreboard_live"](time.time()+30,with_status=True)
        self.assertEqual(values["camera-test"]["penalty_home"],"N° 7 · 1:56")
        self.assertFalse(fresh["camera-test"]["penalty_home"])
        # A second home exclusion keeps the first player's association.
        sanction(0,1)
        got=read(penalty_home_1=120,penalty_home_2=159,penalty_away_1=38)
        self.assertEqual(got["penalty_home"],"N° 7 · 1:20\nN° 14 · 1:59")
        self.assertEqual(got["penalty_away"],"N° 12 · 0:38")
        # Zero releases only the correct slot, with no reuse of prior events.
        got=read(penalty_home_1=0,penalty_away_1=0)
        self.assertEqual(got["penalty_home"],"N° 14 · 1:59")
        self.assertEqual(got["penalty_away"],"")
        got=read(penalty_home_1=200)
        self.assertEqual(got["penalty_home"],"2:00\nN° 14 · 1:59")
        # A sanction entered after the OCR activation is associated as well.
        sanction(0,2)
        got=read(penalty_home_1=157)
        self.assertEqual(got["penalty_home"],"N° 18 · 1:57\nN° 14 · 1:59")
        sanction(0,2,-1)
        got=read(penalty_home_1=155)
        self.assertEqual(got["penalty_home"],"1:55\nN° 14 · 1:59")

    def test_staff_penalty_without_jersey_number(self):
        state=sports_live.new_state()
        teams=state["teams"]
        teams[0]["staff"]=[{"name":"Coach","role":"Entraîneur"}]
        teams[1]["players"]=[{"id":"","name":"Joueur","number":10,"position":"","starter":False}]
        sports_live.mutate(state,{"action":"save_teams","teams":teams,"roster_revision":0})
        for side,p in ((0,state["teams"][0]["staff"][0]),(1,state["teams"][1]["players"][0])):
            sports_live.mutate(state,{"action":"stat","team":side,"player":p["id"],"key":"suspensions","delta":1},operator=True)
        sports_live.save(scope["SPORT_LIVE_FILE"],state)
        self.assertEqual(self.poll({"enabled":True,"penalty_home_1":200,"penalty_away_1":159}),200)
        values=scope["scoreboard_live"]()["camera-test"]
        self.assertEqual(values["penalty_home"],"STAFF · 2:00")
        self.assertEqual(values["penalty_away"],"N° 10 · 1:59")

    def test_penalty_end_with_false_seven_and_blank(self):
        stored={}
        def sample(t,clock,home=None,away=None,period=1):
            sports_live.update_exclusion_clocks(stored,{"clock":clock,"period":period,
                "penalty_home_1":home,"penalty_away_1":away},t)
            return stored.get("penalty_home_1"),stored.get("penalty_away_1")
        self.assertEqual(sample(100,1240,2,40),(2,40))
        self.assertEqual(sample(101,1241,1,39),(1,39))
        self.assertEqual(sample(102,1242,7,38),(1,38))
        self.assertEqual(sample(103,1243,None,37),(0,37))
        # Neither the bad seven nor a blank can resurrect a released slot.
        self.assertEqual(sample(104,1244,7,36),(0,36))
        self.assertEqual(sample(105,1245,200,35),(200,35))

    def test_penalty_fallback_does_not_run_during_timeout(self):
        stored={}
        def sample(t,clock,reading=None,period=1):
            sports_live.update_exclusion_clocks(stored,{"clock":clock,"period":period,
                 "penalty_home_1":reading},t)
            return stored.get("penalty_home_1")
        self.assertEqual(sample(100,1234,7),7)
        self.assertEqual(sample(101,1234),7)
        self.assertEqual(sample(110,1234),7)
        self.assertEqual(sample(120,None),7)
        self.assertEqual(sample(121,1234),7)
        # Match clock runs down: only eight observed playing seconds count.
        for i in range(1,8):
            self.assertEqual(sample(121+i,1234-i),max(1,7-i))
        self.assertEqual(sample(129,1226),0)

    def test_penalty_fallback_ignores_clock_reset_or_ocr_jump(self):
        stored={}
        def sample(t,clock,reading=None,period=1):
            sports_live.update_exclusion_clocks(stored,{"clock":clock,"period":period,
                "penalty_home_1":reading},t)
            return stored.get("penalty_home_1")
        self.assertEqual(sample(100,2959,1),1)
        self.assertEqual(sample(101,0,period=2),1)
        self.assertEqual(sample(102,7,period=2),1)
        self.assertEqual(sample(103,1,period=2),1)
        self.assertEqual(sample(104,2,period=2),1)
        self.assertEqual(sample(105,3,period=2),0)

    def test_penalty_shadow_countdown_rejects_bad_sevens(self):
        for start,bad,expected in ((22,27,21),(43,47,42),(13,17,12),(12,17,11)):
            with self.subTest(start=start,bad=bad):
                stored={}
                def sample(t,clock,reading):
                    sports_live.update_exclusion_clocks(stored,{"clock":clock,"period":1,
                         "penalty_home_1":reading},t)
                    return stored.get("penalty_home_1")
                self.assertEqual(sample(100,2000,start),start)
                self.assertEqual(sample(101,2001,bad),expected)
                # Repeated bad OCR during a timeout must not run down.
                self.assertEqual(sample(104,2001,bad),expected)
                self.assertEqual(sample(105,2002,bad),expected-1)
        stored={}
        for i in range(4):
            sports_live.update_exclusion_clocks(stored,{"clock":1200+i,"period":1,"penalty_away_1":2 if i==0 else None},100+i)
        self.assertEqual(stored["penalty_away_1"],0)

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
