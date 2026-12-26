import json
import io
import sys
import tempfile
import subprocess
import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import production_obs as p

class ProductionTests(unittest.TestCase):
    def test_associations_only_pending_installation_codes(self):
        state={"active":{"name":"Enrolled","token":"SECRET-READER","pairing":"old-code","pairing_until":200},
               "expired":{"name":"Expired","pairing":"expired-code","pairing_until":90},
               "pending":{"name":"Nouveau","kind":"pi","pairing":"pending-code","pairing_until":200,
                          "installation_network":{"regie":"10.10.2.161","installation":"basic","ssid":"private"}}}
        result=p.association_view(state,{"pc-obs":"SECRET-AGENT"},100)
        self.assertEqual(result["agents"],["pc-obs"])
        self.assertEqual(len(result["readers"]),1)
        self.assertEqual(result["readers"][0]["code"],"pending-code")
        self.assertEqual(result["readers"][0]["regie"],"10.10.2.161")
        for secret in ("SECRET-READER","old-code","expired-code","SECRET-AGENT","private"):
            self.assertNotIn(secret,json.dumps(result))
    def test_links_and_metadata(self):
        token="a"*32
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"production-obs.json"
            state=p.read(path)
            self.assertIsNone(p.public(state)["replay_host"])
            p.mutation(state,{"action":"configure","link":"http://10.10.2.162:8775/#"+token,"notes":"Match"})
            p.save(path,state)
            state=p.read(path)
            self.assertEqual(p.target(state),"http://10.10.2.162:8775/#"+token)
            self.assertEqual(p.target(state,True),"http://10.10.2.162:8775/monitor#"+token)
            self.assertNotIn(token,json.dumps(p.public(state)))
            p.mutation(state,{"action":"configure","link":"","notes":"Autre"})
            self.assertEqual(p.target(state,True),"http://10.10.2.162:8775/monitor#"+token)
            p.mutation(state,{"action":"clear_replay"})
            with self.assertRaises(ValueError): p.target(state)
    def test_link_validation(self):
        for url in ["https://10.10.2.162:8775/#"+"a"*32,"http://127.0.0.1:8775/#"+"a"*32,"http://8.8.8.8:8775/#"+"a"*32,"http://10.0.0.1:99/#"+"a"*32,"http://10.0.0.1:8775/#bad","javascript:alert(1)"]:
            with self.subTest(url=url), self.assertRaises(ValueError): p.replay_link(url)
    def test_seven_remote_is_lan_and_authenticated(self):
        state={"replay":{"host":"10.10.2.162","token":"a"*32}}
        response=MagicMock()
        response.__enter__.return_value.read.return_value=json.dumps({"sevenAir":True,"sevenCameras":[{"id":2,"label":"Cam 2"}],"sevenMessage":"OK","sevenBusy":False,"sevenBlocked":False,"token":"private"}).encode()
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value=response
            result=p.seven_remote(state,"seven_start",2)
            request=opener.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url,"http://10.10.2.162:8775/api/action")
            self.assertEqual(request.get_header("Authorization"),"Bearer "+"a"*32)
            self.assertEqual(json.loads(request.data),{"action":"seven_start","value":2})
            self.assertTrue(result["sevenAir"])
            self.assertNotIn("token",result)
            with self.assertRaises(ValueError): p.seven_remote(state,"air",2)
            with self.assertRaises(ValueError): p.seven_remote(state,"seven_start",True)
            with self.assertRaises(ValueError): p.seven_remote({"replay":{"host":"8.8.8.8","token":"a"*32}})
    def test_replay_control_forwarding(self):
        state={"replay":{"host":"10.10.2.162","token":"a"*32}}
        response=MagicMock()
        response.__enter__.return_value.read.return_value=json.dumps({"angles":["CAM1"],"ready":False,"air":False,"token":"private"}).encode()
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value=response
            self.assertEqual(p.replay_control(state),{"angles":["CAM1"],"ready":False,"air":False})
            req=opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url,"http://10.10.2.162:8775/api/state")
            self.assertEqual(req.get_header("Authorization"),"Bearer "+"a"*32)
            for cmd in ({"action":"seek","value":750},{"action":"air","value":0},{"action":"sync_step:CAM1","value":40}):
                p.replay_control(state,cmd)
                req=opener.return_value.open.call_args.args[0]
                self.assertEqual(req.full_url,"http://10.10.2.162:8775/api/action")
                self.assertEqual(json.loads(req.data),cmd)
            for cmd in ({"action":"seven_start","value":1},{"action":"angle","value":8},{"action":"seek","value":1001},{"action":"air","value":True}):
                with self.assertRaises(ValueError):p.replay_control(state,cmd)
    def test_webm_storage_download_delete_and_duplicate_names(self):
        media=bytes.fromhex("1a45dfa3874282847765626d1853806780")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"production-obs-webm"
            name="JET DE 7 MÈTRES.webm"
            self.assertEqual(p.webm_library(root)["files"],[])
            a=p.store_webm(root,name,io.BytesIO(media),len(media))
            b=p.store_webm(root,name,io.BytesIO(media),len(media))
            self.assertNotEqual(a,b)
            library=p.webm_library(root)
            self.assertEqual(library["used"],len(media)*2)
            self.assertEqual([x["name"] for x in library["files"]],[name,name])
            self.assertEqual(library["files"][0]["size"],len(media))
            f,row=p.open_webm(root,a)
            with f: self.assertEqual(f.read(),media)
            self.assertEqual(row["name"],name)
            self.assertNotIn(str(root),json.dumps(library))
            p.delete_webm(root,a)
            with self.assertRaises(FileNotFoundError): p.open_webm(root,a)
            self.assertEqual(len(p.webm_library(root)["files"]),1)
            p.delete_webm(root,b)
            self.assertEqual(p.webm_library(root)["used"],0)
    def test_webm_rejects_bad_names_and_containers(self):
        for name in ("../escape.webm",r"C:\test.webm","test.mp4","bad\n.webm","CON.webm",".webm","x"*200+".webm"):
            with self.subTest(name=name), self.assertRaises(ValueError): p.webm_name(name)
        valid=bytes.fromhex("1a45dfa3874282847765626d1853806780")
        matroska=bytes.fromhex("1a45dfa38b4282886d6174726f736b611853806780")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for data,length in ((b"not webm",8),(matroska,len(matroska)),(valid,len(valid)+1)):
                with self.assertRaises(ValueError): p.store_webm(root,"test.webm",io.BytesIO(data),length)
                self.assertEqual(list(root.iterdir()),[])
            with self.assertRaises(ValueError): p.store_webm(root,"test.webm",io.BytesIO(valid),p.MAX_WEBM_BYTES+1)
            with self.assertRaises(ValueError): p.open_webm(root,"../bad")
            with patch.object(p,"MAX_WEBM_TOTAL",len(valid)-1):
                with self.assertRaises(ValueError): p.store_webm(root,"test.webm",io.BytesIO(valid),len(valid))
            self.assertEqual(list(root.iterdir()),[])
    def test_collections(self):
        state={"replay":None,"collections":{},"notes":""}
        col={"name":"Test","sources":[],"scene_order":[],"private_token":"secret"}
        key=p.mutation(state,{"action":"save_collection","collection":col})
        self.assertEqual(p.mutation(state,{"action":"save_collection","collection":col}),key)
        self.assertEqual(state["collections"][key]["collection"],col)
        self.assertNotIn("secret",json.dumps(p.public(state)))
        p.mutation(state,{"action":"delete_collection","id":key})
        self.assertFalse(state["collections"])
        with self.assertRaises(ValueError): p.mutation(state,{"action":"save_collection","collection":{"name":"bad"}})
class CalibrationRegressionTests(unittest.TestCase):
    def test_module(self):
        root=Path(__file__).resolve().parents[1]
        subprocess.run([sys.executable,str(root/"tests/test-calibration-obs.py")],check=True)
        subprocess.run(["node",str(root/"tests/test-calibration-ui.js")],check=True)

if __name__=="__main__": unittest.main()

