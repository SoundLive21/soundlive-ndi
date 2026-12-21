import ast
import re
import sys
import unittest
from base64 import b64decode
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import templates_obs as t
ROOT=Path(__file__).resolve().parents[1]
# Use the production overlay validation without binding ports or launching OBS.
tree=ast.parse((ROOT/"tableau.py").read_text())
nodes=[]
for n in tree.body:
    if isinstance(n,ast.Assign) and any(isinstance(target,ast.Name) and target.id=="OVERLAY_DEFAULT" for target in n.targets):
        nodes.append(n)
    if isinstance(n,ast.FunctionDef) and n.name in ("overlay_default_layout","overlay_validate_layout","overlay_validate"):
        nodes.append(n)
env={"re":re,"b64decode":b64decode}
exec(compile(ast.Module(body=nodes,type_ignores=[]),str(ROOT/"tableau.py"),"exec"),env)
class TestTemplates(unittest.TestCase):
    def make(self,pack,**kwargs):
        config=dict(pack=pack,event="Match de handball",cam1="CAM 1 (S21)",cam2="CAM 2 (iPad)",cam3="CAM 1 (S21)",slides="PC (SLIDES)",
                    score_host="ScoreCam",start="2027-01-01T20:00:00+01:00",**kwargs)
        plan=t.prepare_overlays(t.build_pack(config,env["OVERLAY_DEFAULT"],env["overlay_default_layout"]))
        for scene in plan["scenes"]: scene["overlay"]=env["overlay_validate"](scene["overlay"])
        return plan
    def test_packs(self):
        for pack,count in (("seminaire",8),("interview",7),("sport",13)):
            with self.subTest(pack=pack):
                p=self.make(pack)
                self.assertEqual(len(p["scenes"]),count)
                col=t.collection(p,["a"*47+str(i) for i in range(count)],"https://10.10.2.161:8766")
                by_name={s["name"]:s for s in col["sources"]}
                self.assertEqual(len(by_name),len(col["sources"]))
                self.assertEqual(len({s["uuid"] for s in col["sources"]}),len(col["sources"]))
                self.assertEqual(len(col["scene_order"]),count)
                self.assertTrue(any(l["kind"]=="countdown" for l in p["scenes"][0]["overlay"]["layout"]))
                ndi=[s for s in col["sources"] if s["id"]=="ndi_source"]
                self.assertEqual(len(ndi),len({s["settings"]["ndi_source_name"] for s in ndi}))
                for s in ndi: self.assertFalse(s["settings"]["ndi_audio"])
                for s in col["sources"]:
                    if s["id"]=="scene":
                        for i in s["settings"]["items"]:
                            self.assertEqual(i["source_uuid"],by_name[i["name"]]["uuid"])
                        self.assertEqual(by_name[s["settings"]["items"][-1]["name"]]["id"],"browser_source")
                if pack=="sport":
                    self.assertIn("SoundLive Replay",by_name)
                    self.assertEqual(by_name["SoundLive Replay"]["settings"]["items"][0]["name"],"Vidéo replay SoundLive")
                    scores=[l for s in p["scenes"] for l in s["overlay"]["layout"] if l["kind"]=="scoreboard"]
                    self.assertTrue(scores)
                    self.assertTrue(all(l["score_host"]=="scorecam" for l in scores))
    def test_camera_counts_and_pause(self):
        for count in (1,3,8):
            for pack in ("sport","seminaire","interview"):
                p=self.make(pack,camera_count=count,cam_name1="Plan large",pause_minutes=10)
                roles={v["role"].split(" · ")[0] for s in p["scenes"] for v in s["videos"] if v["role"].startswith("CAM ")}
                self.assertEqual(roles,{"CAM "+str(i) for i in range(1,count+1)})
                pause=next(s for s in p["scenes"] if s["name"]=="Pause")
                self.assertEqual(next(l["text"] for l in pause["overlay"]["layout"] if l["kind"]=="scene-countdown"),"10")
                col=t.collection(p,["a"*46+f"{i:02}" for i in range(len(p["scenes"]))],"http://10.10.2.161:8766")
                b=next(s for s in col["sources"] if s["name"]=="Habillage • Pause")
                self.assertTrue(b["settings"]["url"].endswith("?scene=Pause"))
                self.assertEqual(b["settings"]["webpage_control_level"],2)
                if pack=="sport":
                    self.assertEqual(len([s for s in p["scenes"] if s["name"].startswith("Direct – caméra")]),count)
                    for name in ("coach domicile","coach extérieur","capitaine domicile","capitaine extérieur"):
                        self.assertTrue(any(s["name"]=="Interview – "+name for s in p["scenes"]))
        p=self.make("sport",pause_minutes=0)
        self.assertFalse(any(l["kind"]=="scene-countdown" for s in p["scenes"] for l in s["overlay"]["layout"]))
        for kw in (dict(camera_count=9),dict(camera_count=0),dict(pause_minutes=181),dict(pause_minutes=-1),dict(camera_count=2,interview_camera=3)):
            with self.assertRaises(ValueError): self.make("sport",**kw)
    def test_halftime(self):
        p=self.make("sport",wide_camera=2,partners="Partenaire A\n\nPartenaire B",pause_minutes=15)
        pause=next(s for s in p["scenes"] if s["name"]=="Pause")
        self.assertEqual(pause["videos"][0]["ndi"],"CAM 2 (iPad)")
        self.assertEqual(pause["videos"][0]["box"],(1200,680,640,360))
        layers=pause["overlay"]["layout"]
        self.assertTrue(any(l.get("text")=="C'EST LA MI-TEMPS" for l in layers))
        for name,box in (("Événement",(155,125,1500,145)),("Titre",(155,285,1550,135)),("Durée de pause (minutes)",(155,550,800,130))):
            layer=next(l for l in layers if l["name"]==name)
            self.assertEqual(tuple(layer[k] for k in ("x","y","w","h")),box)
        ticker=next(l for l in layers if l["kind"]=="ticker")
        self.assertEqual(ticker["text"],"Partenaire A   •   Partenaire B")
        self.assertTrue(ticker["visible"])
        x,y,w,h=pause["videos"][0]["box"]
        for l in layers:
            if l["id"] in ("logo","ticker"): continue
            self.assertTrue(l["x"]+l["w"]<=x or l["x"]>=x+w or l["y"]+l["h"]<=y or l["y"]>=y+h,l["name"])
        col=t.collection(p,["a"*46+f"{i:02}" for i in range(len(p["scenes"]))],"http://10.10.2.161:8766")
        rows={s["name"]:s for s in col["sources"]}
        items=rows["Pause"]["settings"]["items"]
        self.assertEqual(rows[items[0]["name"]]["versioned_id"],"color_source_v3")
        self.assertEqual(rows[items[1]["name"]]["settings"]["ndi_source_name"],"CAM 2 (iPad)")
        self.assertEqual(rows[items[2]["name"]]["settings"]["url"].split("?")[-1],"scene=Pause")
        p=self.make("sport")
        pause=next(s for s in p["scenes"] if s["name"]=="Pause")
        self.assertFalse(next(l for l in pause["overlay"]["layout"] if l["kind"]=="ticker")["visible"])
        with self.assertRaises(ValueError): self.make("sport",wide_camera=4)
        with self.assertRaises(ValueError): self.make("sport",partners="A"*2001)
    def test_waiting_and_sport_live(self):
        p=self.make("sport",wide_camera=2,partners="Partenaire A",show_event_date=True,event_date="2026-12-21")
        waiting=next(s for s in p["scenes"] if s["name"]=="Attente")
        self.assertEqual(waiting["videos"][0]["ndi"],"CAM 2 (iPad)")
        self.assertEqual(waiting["videos"][0]["box"],(1200,680,640,360))
        self.assertTrue(any(l.get("text")=="21/12/2026" for l in waiting["overlay"]["layout"]))
        self.assertTrue(any(l["kind"]=="ticker" and l["visible"] for l in waiting["overlay"]["layout"]))
        col=t.collection(p,["a"*46+f"{i:02}" for i in range(len(p["scenes"]))],"http://10.10.2.161:8766","b"*48)
        shared=next(s for s in col["sources"] if s["name"]=="SoundLive · Équipes et statistiques")
        self.assertTrue(shared["settings"]["url"].endswith("/sport-live/"+"b"*48))
        for scene in [s for s in col["sources"] if s["id"]=="scene"]:
            self.assertEqual(scene["settings"]["items"][-1]["source_uuid"],shared["uuid"])
        with self.assertRaises(ValueError): self.make("sport",show_event_date=True,event_date="")
        plan=t.prepare_overlays(t.build_pack({"pack":"sport","event":"A"*120},env["OVERLAY_DEFAULT"],env["overlay_default_layout"]))
        for scene in plan["scenes"]: env["overlay_validate"](scene["overlay"])
        self.assertEqual(len({s["overlay"]["name"] for s in plan["scenes"]}),len(plan["scenes"]))
    def test_inputs(self):
        for v in ("file:///tmp/x","https://a/path","http://user@a","https://a:0","https://a?b"):
            with self.assertRaises(ValueError): t.validate_origin(v)
        with self.assertRaises(ValueError): self.make("sport",primary="invalid")
        with self.assertRaises(ValueError): self.make("bad")
if __name__=="__main__": unittest.main()
