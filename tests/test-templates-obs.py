import ast
import threading
import re
import sys
import unittest
from base64 import b64decode
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import templates_obs as t
import sports_live
from tempfile import TemporaryDirectory
ROOT=Path(__file__).resolve().parents[1]
# Use the production overlay validation without binding ports or launching OBS.
tree=ast.parse((ROOT/"tableau.py").read_text())
nodes=[]
for n in tree.body:
    if isinstance(n,ast.Assign) and any(isinstance(target,ast.Name) and target.id=="OVERLAY_DEFAULT" for target in n.targets):
        nodes.append(n)
    if isinstance(n,ast.FunctionDef) and n.name in ("overlay_default_layout","overlay_validate_layout","overlay_validate","scoreboard_report","scoreboard_live","overlay_score_values"):
        nodes.append(n)
env={"sports_live":sports_live,"re":re,"b64decode":b64decode,"LOCK":threading.RLock(),"EMITTER_SCOREBOARDS":{},"EMITTER_REPORTS":{}}
exec(compile(ast.Module(body=nodes,type_ignores=[]),str(ROOT/"tableau.py"),"exec"),env)
class TestTemplates(unittest.TestCase):
    def make(self,pack,**kwargs):
        config=dict(pack=pack,event="Match de handball",cam1="CAM 1 (S21)",cam2="CAM 2 (iPad)",cam3="CAM 1 (S21)",slides="PC (SLIDES)",
                    score_host="ScoreCam",start="2027-01-01T20:00:00+01:00")
        config.update(kwargs)
        plan=t.prepare_overlays(t.build_pack(config,env["OVERLAY_DEFAULT"],env["overlay_default_layout"]))
        for scene in plan["scenes"]: scene["overlay"]=env["overlay_validate"](scene["overlay"])
        return plan
    def test_existing_sport_pack_automatically_restores_match_metadata(self):
        def rows(plan,group=None):
            return {f"{group or 'legacy'}-{i}":{**scene["overlay"],**({"group_id":group,"group_name":plan["event"]+" · Sport"} if group else {})}
                    for i,scene in enumerate(plan["scenes"])}
        old=self.make("sport",event="Ancien match",score_host="OldCam")
        current=self.make("sport",event="Championnat régional de handball",score_host="ScoreCam",event_date="2026-12-22",show_event_date=True)
        other=self.make("seminaire",event="Conférence")
        data={**rows(old,"old"),**rows(current,"current"),**rows(other,"other")}
        boards={"scorecam":{"home":"31","away":"25","clock":"60:00","period":"2"},"oldcam":{"home":"16"}}
        state=sports_live.new_state()
        context=sports_live.resolve_match_context(state,data,boards)
        self.assertEqual(context["group"],"current")
        self.assertEqual(context["info"],{"event":current["event"],"event_date":"2026-12-22","score_host":"scorecam"})
        self.assertEqual(len(context["groups"]),2)
        sports_live.mutate(state,{"action":"prepare","kind":"score_summary"},scoreboards=boards,match_context=context)
        self.assertEqual(state["preview"]["graphic"]["scores"],boards["scorecam"])
        self.assertEqual(state["match_group"],"current")
        self.assertEqual(sports_live.resolve_match_context(state,data,{"oldcam":boards["oldcam"]})["info"]["score_host"],"scorecam")
        alternate=sports_live.resolve_match_context(state,data,boards,"old")
        self.assertEqual(alternate["info"],{"event":"Ancien match","event_date":"2027-01-01","score_host":"oldcam"})
        sports_live.mutate(state,{"action":"prepare","kind":"score_summary","event":"Correction"},scoreboards=boards,match_context=alternate)
        self.assertEqual(sports_live.resolve_match_context(state,data,boards)["info"]["event"],"Correction")
        with self.assertRaises(ValueError): sports_live.resolve_match_context(state,data,boards,"absent")
        legacy=sports_live.resolve_match_context(sports_live.new_state(),rows(current),boards)
        self.assertEqual(legacy["info"]["event"],current["event"])
        self.assertEqual(legacy["info"]["score_host"],"scorecam")
        self.assertEqual(legacy["info"]["event_date"],"2026-12-22")
        no_host=self.make("sport",score_host="")
        inferred=sports_live.resolve_match_context(sports_live.new_state(),rows(no_host,"no-host"),{"scorecam":boards["scorecam"]})
        self.assertEqual(inferred["info"]["score_host"],"scorecam")

    def test_profile_roundtrip_and_crud(self):
        import production_obs
        with TemporaryDirectory() as d:
            path=Path(d)/"templates.json"
            state=t.read_profiles(path)
            def change(action,**data):
                result=t.profile_mutation(state,{"action":action,**data},env["OVERLAY_DEFAULT"],env["overlay_default_layout"],env["overlay_validate"])
                production_obs.save(path,state)
                return result
            config=dict(pack="sport",event="Championnat",camera_count=2,cam1="CAM LARGE",cam_name1="Plan large",
                        wide_camera=2,partners="Partenaire A\nPartenaire B",event_date="2026-12-22",
                        show_event_date=True,show_penalties=True,origin="http://10.10.2.161:8766",
                        logo="",start="2026-12-22T20:00:00+01:00",private_token="never",
                        standings=[{"team":"CSHB","played":"12","points":"24"}],
                        upcoming_matches=[{"date":"2027-01-03","time":"16:00","home":"CSHB","away":"Troyes"}])
            a=change("save_profile",name="Handball",config=config)["active_profile"]
            key=a["id"]
            self.assertNotIn("private_token",a["config"])
            self.assertEqual(t.profile_view(t.read_profiles(path))["active_profile"],a)
            self.assertEqual(a["config"]["wide_camera"],2)
            self.assertEqual(a["config"]["partners"],config["partners"])
            self.assertEqual(a["config"]["standings"],config["standings"])
            self.assertEqual(a["config"]["upcoming_matches"],config["upcoming_matches"])
            self.assertEqual(path.stat().st_mode&0o777,0o600)
            with self.assertRaises(ValueError): change("save_profile",name="HANDBALL",config=config)
            with self.assertRaises(ValueError): change("save_profile",name="Invalid",config={**config,"camera_count":0})
            b=change("save_profile",name="Interview",config={"pack":"interview"})["active_profile"]
            self.assertEqual(change("load_profile",id=key)["active_profile"]["name"],"Handball")
            change("save_profile",id=key,name="Handball modifié",config={**config,"pause_minutes":10})
            self.assertEqual(t.profile_view(t.read_profiles(path))["active_profile"]["config"]["pause_minutes"],10)
            self.assertEqual(len(change("delete_profile",id=b["id"])["profiles"]),1)
            self.assertIsNone(change("delete_profile",id=key)["active_profile"])
            self.assertEqual(t.profile_view(t.read_profiles(path))["profiles"],[])
    def test_packs(self):
        for pack,count in (("seminaire",8),("interview",7),("sport",18)):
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
                        if s["name"]=="Plan large sans habillage":
                            self.assertEqual(len(s["settings"]["items"]),1)
                            self.assertEqual(by_name[s["settings"]["items"][0]["name"]]["id"],"ndi_source")
                        else:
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
        duel=next(s for s in col["sources"] if s["name"]=="SoundLive · Duel 7 mètres")
        self.assertTrue(duel["settings"]["url"].endswith("/sport-seven/"+"b"*48))
        special={s["name"] for s in p["scenes"] if s.get("clean") or s.get("standalone")}
        for scene in [s for s in col["sources"] if s["id"]=="scene"]:
            if scene["name"] in special:
                self.assertNotIn(shared["uuid"],[i["source_uuid"] for i in scene["settings"]["items"]])
            else:
                self.assertEqual(scene["settings"]["items"][-1]["source_uuid"],duel["uuid"] if scene["name"]=="SoundLive 7 mètres" else shared["uuid"])
        seven=next(s for s in col["sources"] if s["name"]=="SoundLive 7 mètres")
        by_id={s["uuid"]:s for s in col["sources"]}
        videos=[i for i in seven["settings"]["items"] if by_id[i["source_uuid"]]["id"]=="ndi_source"]
        self.assertEqual(len(videos),3)
        self.assertEqual(sum(v["visible"] for v in videos),1)
        self.assertEqual(col["transitions"][1]["name"],"JET DE 7 MÈTRES")
        self.assertEqual(col["transitions"][1]["settings"]["transition_point"],600)
        with self.assertRaises(ValueError): self.make("sport",show_event_date=True,event_date="")
        plan=t.prepare_overlays(t.build_pack({"pack":"sport","event":"A"*120},env["OVERLAY_DEFAULT"],env["overlay_default_layout"]))
        for scene in plan["scenes"]: env["overlay_validate"](scene["overlay"])
        self.assertEqual(len({s["overlay"]["name"] for s in plan["scenes"]}),len(plan["scenes"]))
    def test_sport_tables(self):
        standings=[dict(team=f"Équipe {i:02}",played=12,won="6",drawn=2,lost=4,
                        difference=-12,points=14) for i in range(1,14)]
        upcoming=[dict(date="2027-01-03",time="15:30",home="CSHB",away=f"Équipe {i:02}") for i in range(1,14)]
        p=self.make("sport",standings=standings,upcoming_matches=upcoming)
        by_name={s["name"]:s for s in p["scenes"]}
        for prefix,kind in (("Classement","Ligne"),("Prochains matchs","Match")):
            for page,count in ((1,12),(2,1)):
                scene=by_name[f"{prefix} {page}/2"]
                self.assertTrue(scene["standalone"])
                self.assertFalse(scene["videos"])
                rows=[l for l in scene["overlay"]["layout"] if l["name"].startswith(kind+" ")]
                self.assertEqual(len(rows),count)
                self.assertEqual(rows[0]["name"],f"{kind} {1 if page==1 else 13}")
                for l in rows:
                    self.assertLessEqual(l["y"]+l["h"],1080)
                    self.assertLessEqual(len(l["text"])*l["size"]*.61,l["w"]-16)
                    self.assertEqual(l["font"],"monospace")
        first=by_name["Classement 1/2"]["overlay"]["layout"]
        self.assertIn("Équipe 01",first[5]["text"])
        self.assertIn("-12",first[5]["text"])
        match=next(l for l in by_name["Prochains matchs 1/2"]["overlay"]["layout"] if l["name"]=="Match 1")
        self.assertIn("03/01/2027",match["text"])
        self.assertIn("15:30",match["text"])
        max_p=self.make("sport",camera_count=8,
                        standings=[dict(team="W"*36,played=999,won=999,drawn=999,lost=999,difference=-999,points=-999)]*36,
                        upcoming_matches=[dict(home="W"*30,away="W"*30,date="2027-12-31",time="23:59")]*36)
        self.assertEqual(len([s for s in max_p["scenes"] if s["name"].startswith("Classement")]),3)
        self.assertEqual(len([s for s in max_p["scenes"] if s["name"].startswith("Prochains matchs")]),3)
        for kw in (dict(standings=[{}]*37),dict(standings="x"),dict(standings=[dict(team="",points=5)]),
                   dict(standings=[dict(team="X",won=-1)]),dict(standings=[dict(team="X",points=True)]),
                   dict(upcoming_matches=[dict(home="X",away="Y",date="2027-02-30")]),
                   dict(upcoming_matches=[dict(home="X",away="Y",time="26:99")]),
                   dict(upcoming_matches=[dict(home="X")])):
            with self.assertRaises(ValueError): self.make("sport",**kw)
    def test_wide_scenes_reuse_sources_and_no_overlay(self):
        p=self.make("sport",wide_camera=2,interview_camera=1)
        plan={s["name"]:s for s in p["scenes"]}
        clean=plan["Plan large sans habillage"]
        self.assertTrue(clean["clean"])
        self.assertFalse(clean["overlay"]["logo_visible"])
        self.assertEqual(clean["videos"][0]["ndi"],"CAM 2 (iPad)")
        pip=plan["Plan large + interview"]
        self.assertEqual([v["ndi"] for v in pip["videos"]],["CAM 2 (iPad)","CAM 1 (S21)"])
        self.assertEqual(pip["videos"][0]["box"],(0,0,1920,1080))
        self.assertEqual(pip["videos"][1]["box"],(1248,622,608,342))
        x,y,w,h=pip["videos"][1]["box"]
        for l in pip["overlay"]["layout"]:
            if l["id"] in ("logo","ticker"): continue
            self.assertTrue(l["x"]+l["w"]<=x or l["x"]>=x+w or l["y"]+l["h"]<=y or l["y"]>=y+h)
        tokens=[None if s.get("clean") else "a"*46+f"{i:02}" for i,s in enumerate(p["scenes"])]
        c=t.collection(p,tokens,"https://regie:8766","b"*48)
        sources={s["name"]:s for s in c["sources"]}
        ci=sources["Plan large sans habillage"]["settings"]["items"]
        self.assertEqual(len(ci),1)
        self.assertEqual(sources[ci[0]["name"]]["settings"]["ndi_source_name"],"CAM 2 (iPad)")
        pi=sources["Plan large + interview"]["settings"]["items"]
        self.assertEqual([sources[i["name"]]["settings"]["ndi_source_name"] for i in pi if sources[i["name"]]["id"]=="ndi_source"],["CAM 2 (iPad)","CAM 1 (S21)"])
        self.assertEqual(len([s for s in c["sources"] if s["id"]=="ndi_source"]),2)
        self.assertNotIn("Habillage • Plan large sans habillage",sources)
        for name in ("Classement","Prochains matchs"):
            items=sources[name]["settings"]["items"]
            self.assertEqual(len(items),1)
            self.assertEqual(sources[items[0]["name"]]["id"],"browser_source")
        one=self.make("sport",camera_count=1)
        self.assertEqual(len(next(s for s in one["scenes"] if s["name"]=="Plan large + interview")["videos"]),1)
    def test_sport_options(self):
        plan=self.make("sport",show_period=False,show_penalties=True,stinger_path=r"C:\SoundLive\GO-Replay-1080p60.webm")
        for scene in plan["scenes"]:
            layers=scene["overlay"]["layout"]
            self.assertFalse(any(l.get("score_field")=="period" for l in layers))
            if scene["name"].startswith("Direct") or scene["name"] in ("SoundLive Replay","Temps mort","SoundLive 7 mètres"):
                self.assertEqual([l["score_field"] for l in layers if l.get("score_field","").startswith("penalty_")],["penalty_home","penalty_away"])
        col=t.collection(plan,["a"*46+f"{i:02}" for i in range(len(plan["scenes"]))],"https://regie:8766")
        tr=col["transitions"][0]
        self.assertEqual(tr["name"],"GO REPLAY")
        self.assertEqual(tr["settings"]["path"],"C:/SoundLive/GO-Replay-1080p60.webm")
        self.assertEqual(tr["settings"]["transition_point"],600)
        self.assertNotEqual(col.get("current_transition"),"GO REPLAY")
        plan=self.make("sport",use_stinger=False)
        self.assertNotIn("transitions",t.collection(plan,["a"*48]*len(plan["scenes"]),"https://regie:8766"))
        with self.assertRaises(ValueError): self.make("sport",stinger_path="wrong.webm")
        with self.assertRaises(ValueError): self.make("sport",show_penalties="true")
    def test_exclusion_clocks(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env["SPORT_LIVE_FILE"]=Path(tmp.name)/"sport-live.json"
        data=env["scoreboard_report"]({"enabled":True,"home":20,"away":19,"clock":2540,"period":2,
            "penalty_home_1":142,"penalty_home_2":0,"penalty_home_3":38,"penalty_away_1":116,
            "penalty_away_2":160,"penalty_away_3":201})
        self.assertIsNone(data["penalty_away_2"])
        self.assertIsNone(data["penalty_away_3"])
        env["EMITTER_SCOREBOARDS"]["cam"]=data
        env["EMITTER_REPORTS"]["cam"]={"seen":100,"metrics":{"scoreboard":data}}
        self.assertEqual(env["scoreboard_live"](101)["cam"]["penalty_home"],"1:42\n0:38")
        self.assertEqual(env["scoreboard_live"](101)["cam"]["penalty_away"],"1:16")
        self.assertEqual(env["scoreboard_live"](104)["cam"]["penalty_home"],"1:42\n0:38")
        self.assertEqual(env["scoreboard_live"](104)["cam"]["home"],"20")
        env["EMITTER_REPORTS"]["cam"]["metrics"]["scoreboard"]=env["scoreboard_report"]({"enabled":True,"home":20})
        self.assertEqual(env["scoreboard_live"](101)["cam"]["penalty_home"],"1:42\n0:38")
    def test_inputs(self):
        for v in ("file:///tmp/x","https://a/path","http://user@a","https://a:0","https://a?b"):
            with self.assertRaises(ValueError): t.validate_origin(v)
        with self.assertRaises(ValueError): self.make("sport",primary="invalid")
        with self.assertRaises(ValueError): self.make("bad")
if __name__=="__main__": unittest.main()
