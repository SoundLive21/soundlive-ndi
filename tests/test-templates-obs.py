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
        current=self.make("sport",event="Championnat régional de handball",score_host="ScoreCam",event_date="2026-12-22",event_time="20:30",show_event_date=True)
        other=self.make("seminaire",event="Conférence")
        data={**rows(old,"old"),**rows(current,"current"),**rows(other,"other")}
        boards={"scorecam":{"home":"31","away":"25","clock":"60:00","period":"2"},"oldcam":{"home":"16"}}
        state=sports_live.new_state()
        context=sports_live.resolve_match_context(state,data,boards)
        self.assertEqual(context["group"],"current")
        self.assertEqual(context["info"],{"event":current["event"],"event_date":"2026-12-22","event_time":"20:30","score_host":"scorecam"})
        self.assertEqual(len(context["groups"]),2)
        sports_live.mutate(state,{"action":"prepare","kind":"score_summary"},scoreboards=boards,match_context=context)
        self.assertEqual(state["preview"]["graphic"]["scores"],boards["scorecam"])
        self.assertEqual(state["match_group"],"current")
        self.assertEqual(sports_live.resolve_match_context(state,data,{"oldcam":boards["oldcam"]})["info"]["score_host"],"scorecam")
        alternate=sports_live.resolve_match_context(state,data,boards,"old")
        self.assertEqual(alternate["info"],{"event":"Ancien match","event_date":"2027-01-01","event_time":"","score_host":"oldcam"})
        sports_live.mutate(state,{"action":"prepare","kind":"score_summary","event":"Correction"},scoreboards=boards,match_context=alternate)
        self.assertEqual(sports_live.resolve_match_context(state,data,boards)["info"]["event"],"Correction")
        with self.assertRaises(ValueError): sports_live.resolve_match_context(state,data,boards,"absent")
        legacy=sports_live.resolve_match_context(sports_live.new_state(),rows(current),boards)
        self.assertEqual(legacy["info"]["event"],current["event"])
        self.assertEqual(legacy["info"]["score_host"],"scorecam")
        self.assertEqual(legacy["info"]["event_date"],"2026-12-22")
        self.assertEqual(legacy["info"]["event_time"],"20:30")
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
                        wide_camera=2,presenter_camera=1,presenter_name="Camille Martin",partners="Partenaire A\nPartenaire B",event_date="2026-12-22",event_time="18:45",
                        show_event_date=True,show_penalties=True,pause_ocr=True,score_host="ScoreCam",origin="http://10.10.2.161:8766",
                        logo="",start="2026-12-22T20:00:00+01:00",private_token="never",
                        standings=[{"team":"CSHB","played":"12","points":"24","goals_for":"320","goals_against":"290"}],
                        ffhb_url="https://www.ffhandball.fr/competitions/saison-2026-2027-22/national/nationale-2-feminine-2026-2027-32609/poule-191246/classements/",ffhb_auto=True,
                        upcoming_matches=[{"date":"2027-01-03","time":"16:00","home":"CSHB","away":"Troyes"}])
            a=change("save_profile",name="Handball",config=config)["active_profile"]
            key=a["id"]
            self.assertNotIn("private_token",a["config"])
            self.assertEqual(t.profile_view(t.read_profiles(path))["active_profile"],a)
            self.assertEqual(a["config"]["wide_camera"],2)
            self.assertTrue(a["config"]["pause_ocr"])
            self.assertEqual(a["config"]["presenter_camera"],1)
            self.assertEqual(a["config"]["presenter_name"],"Camille Martin")
            self.assertEqual(a["config"]["event_time"],"18:45")
            self.assertEqual(a["config"]["partners"],config["partners"])
            self.assertEqual(a["config"]["standings"],config["standings"])
            self.assertEqual(a["config"]["ffhb_url"],config["ffhb_url"])
            self.assertTrue(a["config"]["ffhb_auto"])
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
        for pack,count in (("seminaire",9),("interview",8),("sport",21)):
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
                        elif s["name"]=="Multiview – contrôle synchro et couleurs":
                            self.assertTrue(all(by_name[i["name"]]["id"]=="ndi_source" for i in s["settings"]["items"]))
                        else:
                            self.assertEqual(by_name[s["settings"]["items"][-1]["name"]]["id"],"browser_source")
                if pack=="sport":
                    self.assertIn("SoundLive Replay",by_name)
                    self.assertEqual(by_name["SoundLive Replay"]["settings"]["items"][0]["name"],"Vidéo replay SoundLive")
                    scores=[l for s in p["scenes"] for l in s["overlay"]["layout"] if l["kind"]=="scoreboard"]
                    self.assertTrue(scores)
                    self.assertTrue(all(l["score_host"]=="scorecam" for l in scores))
    def test_calibration_multiview(self):
        name="Multiview – contrôle synchro et couleurs"
        for pack in t.PACKS:
            for count in range(1,9):
                with self.subTest(pack=pack,count=count):
                    config={"camera_count":count,"logo":"",**{f"cam{i}":f"Source NDI {i}" for i in range(1,count+1)}}
                    p=self.make(pack,**config)
                    scene=next(s for s in p["scenes"] if s["name"]==name)
                    self.assertTrue(scene["clean"])
                    self.assertEqual(scene["overlay"]["background"],"#000000")
                    self.assertFalse(scene["overlay"]["logo_visible"])
                    self.assertEqual([v["ndi"] for v in scene["videos"]],[f"Source NDI {i}" for i in range(1,count+1)])
                    boxes=[v["box"] for v in scene["videos"]]
                    self.assertEqual(len(boxes),count)
                    for i,(x,y,w,h) in enumerate(boxes):
                        self.assertEqual(w*9,h*16)
                        self.assertGreaterEqual(min(x,y),0)
                        self.assertLessEqual(x+w,1920)
                        self.assertLessEqual(y+h,1080)
                        for a,b,c,d in boxes[:i]:
                            self.assertTrue(x+w<=a or a+c<=x or y+h<=b or b+d<=y)
                    if count==4:
                        self.assertEqual(boxes,[(0,0,960,540),(960,0,960,540),(0,540,960,540),(960,540,960,540)])
                    if count==8:
                        self.assertEqual(boxes[-2:],[(320,720,640,360),(960,720,640,360)])
                    tokens=[None if s.get("clean") else "a"*48 for s in p["scenes"]]
                    c=t.collection(p,tokens,"https://regie:8766","b"*48)
                    by_name={s["name"]:s for s in c["sources"]}
                    items=by_name[name]["settings"]["items"]
                    self.assertEqual(len(items),count)
                    self.assertNotIn("Habillage • "+name,by_name)
                    for item,video in zip(items,scene["videos"]):
                        cam=by_name[item["name"]]
                        self.assertEqual(cam["id"],"ndi_source")
                        self.assertEqual(cam["settings"]["ndi_source_name"],video["ndi"])
                        self.assertEqual(cam["uuid"],item["source_uuid"])
                        self.assertTrue(cam["settings"]["ndi_recv_hw_accel"])
                        self.assertEqual(cam["filters"][0]["id"],"async_delay_filter")
                        self.assertTrue(item["visible"])
                        self.assertEqual(item["bounds_type"],2)
                        self.assertEqual(tuple(item["pos"].values())+tuple(item["bounds"].values()),video["box"])
                        # Every mosaic input is already referenced by a normal scene.
                        self.assertTrue(any(
                            any(other["source_uuid"]==cam["uuid"] for other in src["settings"]["items"])
                            for src in c["sources"] if src["id"]=="scene" and src["name"]!=name
                        ))
                    self.assertEqual(len([s for s in c["sources"] if s["id"]=="ndi_source"]),count+(pack=="seminaire"))
                    self.assertEqual(c["current_program_scene"],"Attente")
    def test_camera_sources_hardware_acceleration_and_zero_delay(self):
        for pack in ("sport","seminaire","interview"):
            p=self.make(pack,cam1="CAM 1 (S21)",cam2="CAM 1 (S21)",cam3="")
            col=t.collection(p,["a"*46+f"{i:02}" for i in range(len(p["scenes"]))],"http://10.10.2.161:8766")
            cameras=[s for s in col["sources"] if s["id"]=="ndi_source" and "CAM " in s["name"]]
            self.assertTrue(cameras)
            self.assertEqual(len([s for s in cameras if s["settings"]["ndi_source_name"]=="CAM 1 (S21)"]),1)
            for s in cameras:
                self.assertIs(s["settings"]["ndi_recv_hw_accel"],True)
                self.assertFalse(s["settings"]["ndi_audio"])
                self.assertEqual(len(s["filters"]),1)
                f=s["filters"][0]
                self.assertEqual(f["id"],"async_delay_filter")
                self.assertEqual(f["versioned_id"],"async_delay_filter")
                self.assertTrue(f["enabled"])
                self.assertEqual(f["settings"],{"delay_ms":0})
            for s in col["sources"]:
                if s not in cameras:
                    self.assertNotIn("filters",s)
                    self.assertNotIn("ndi_recv_hw_accel",s["settings"])
        # If the presentation source is also used as a camera, both scenes
        # share the same configured receiver, whatever their creation order.
        p=self.make("seminaire",slides="CAM 2 (iPad)")
        c=t.collection(p,["b"*46+f"{i:02}" for i in range(len(p["scenes"]))],"http://10.10.2.161:8766")
        shared=[s for s in c["sources"] if s["id"]=="ndi_source" and s["settings"]["ndi_source_name"]=="CAM 2 (iPad)"]
        self.assertEqual(len(shared),1)
        self.assertTrue(shared[0]["settings"]["ndi_recv_hw_accel"])
        self.assertEqual(len(shared[0]["filters"]),1)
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
    def test_optional_ocr_pause(self):
        plan=self.make("sport",pause_ocr=True,pause_minutes=0)
        pause=next(s for s in plan["scenes"] if s["name"]=="Pause")
        layers=pause["overlay"]["layout"]
        self.assertFalse(any(l["kind"]=="scene-countdown" for l in layers))
        clock=next(l for l in layers if l["name"]=="Chrono pause OCR")
        self.assertEqual((clock["kind"],clock["score_host"],clock["score_field"]),("scoreboard","scorecam","clock"))
        self.assertEqual(tuple(clock[k] for k in ("x","y","w","h","size")),(155,550,800,130,96))
        stored={}
        for now,raw,expected in [(1,1000,"10:00"),(2,959,"09:59"),(3,None,"09:59"),(4,0,"00:00")]:
            report=env["scoreboard_report"]({"enabled":True,"clock":raw})
            sports_live.update_scoreboard(stored,report,now)
            env["EMITTER_SCOREBOARDS"]["scorecam"]=stored
            try:
                self.assertEqual(env["overlay_score_values"](layers,env["scoreboard_live"](now=now+120))[clock["id"]],expected)
            finally:
                env["EMITTER_SCOREBOARDS"].clear()
        self.assertEqual(env["overlay_score_values"](layers,{})[clock["id"]],"—")
        col=t.collection(plan,["a"*46+f"{i:02}" for i in range(len(plan["scenes"]))],"http://10.10.2.161:8766")
        browser=next(s["settings"] for s in col["sources"] if s["name"]=="Habillage • Pause")
        self.assertNotIn("?scene=",browser["url"])
        self.assertNotIn("webpage_control_level",browser)
        self.assertFalse(any(l["name"]=="Chrono pause OCR" for s in plan["scenes"] if s["name"]!="Pause" for l in s["overlay"]["layout"]))
        with self.assertRaises(ValueError): self.make("sport",pause_ocr=True,score_host="")
        with self.assertRaises(ValueError): self.make("sport",pause_ocr="true")
        seminar=self.make("seminaire",pause_ocr=True,pause_minutes=15)
        self.assertTrue(any(l["kind"]=="scene-countdown" for s in seminar["scenes"] for l in s["overlay"]["layout"]))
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
    def test_optional_event_time_and_hidden_date(self):
        plan=self.make("sport",event_date="2026-12-21",event_time="20:30",show_event_date=True)
        for name in ("Attente","Pause"):
            row=next(s["overlay"] for s in plan["scenes"] if s["name"]==name)
            self.assertEqual(next(l["text"] for l in row["layout"] if l["name"]=="Date"),"21/12/2026 · 20h30")
        no_time=self.make("sport",event_date="2026-12-21",show_event_date=True)
        self.assertEqual(next(l["text"] for l in no_time["scenes"][0]["overlay"]["layout"] if l["name"]=="Date"),"21/12/2026")
        hidden=self.make("sport",event_date="2026-12-21",event_time="00:00",show_event_date=False)
        self.assertFalse(any(l["name"]=="Date" for l in hidden["scenes"][0]["overlay"]["layout"]))
        rows={str(i):{**s["overlay"],"group_id":"hidden","group_name":hidden["event"]+" · Sport",
                "match_event_date":hidden["event_date"],"match_event_time":hidden["event_time"]} for i,s in enumerate(hidden["scenes"])}
        context=sports_live.resolve_match_context(sports_live.new_state(),rows,{"scorecam":{}})
        self.assertEqual(context["info"]["event_date"],"2026-12-21")
        self.assertEqual(context["info"]["event_time"],"00:00")
        for invalid in ("24:01","9:00","20:60","20h30"):
            with self.assertRaises(ValueError): self.make("sport",event_date="2026-12-21",event_time=invalid)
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
                        goals_for=304,goals_against=316,difference=-12,points=14) for i in range(1,14)]
        upcoming=[dict(date="2027-01-03",time="15:30",home="CSHB",away=f"Équipe {i:02}") for i in range(1,14)]
        p=self.make("sport",standings=standings,upcoming_matches=upcoming)
        by_name={s["name"]:s for s in p["scenes"]}
        for page,count in ((1,12),(2,1)):
            scene=by_name[f"Classement {page}/2"]
            self.assertTrue(scene["standalone"]); self.assertFalse(scene["videos"])
            rows=[l for l in scene["overlay"]["layout"] if l["name"].startswith("Ligne ")]
            self.assertEqual(len(rows),count)
            self.assertEqual(rows[0]["name"],f"Ligne {1 if page==1 else 13}")
            for l in rows:
                self.assertLessEqual(l["y"]+l["h"],1080)
                self.assertLessEqual(len(l["text"])*l["size"]*.61,l["w"]-16)
                self.assertEqual(l["font"],"monospace")
        first=by_name["Classement 1/2"]["overlay"]["layout"]
        self.assertIn("BUTS+",first[4]["text"]); self.assertIn("BUTS-",first[4]["text"])
        for value in ("Équipe 01","304","316","-12"): self.assertIn(value,first[5]["text"])
        for page,count in ((1,6),(2,6),(3,1)):
            scene=by_name[f"Prochains matchs {page}/3"]
            self.assertTrue(scene["standalone"]); self.assertFalse(scene["videos"])
            cards=[l for l in scene["overlay"]["layout"] if l["name"].startswith("Match ")]
            self.assertEqual(len(cards),3*count)
            self.assertEqual(cards[0]["name"],f"Match {(page-1)*6+1} · Domicile")
            self.assertEqual(cards[1]["text"],"VS\n03/01/2027\n15:30")
            self.assertEqual(cards[0]["text"],"CSHB")
            self.assertLessEqual(len(scene["overlay"]["layout"]),40)
            for l in cards:
                self.assertLessEqual(l["y"]+l["h"],1080)
        max_p=self.make("sport",camera_count=8,
                        standings=[dict(team="W"*60,played=999,won=999,drawn=999,lost=999,goals_for=9999,goals_against=9999,difference=-9999,points=-999)]*36,
                        upcoming_matches=[dict(home="W"*30,away="W"*30,date="2027-12-31",time="23:59")]*36)
        self.assertEqual(len([s for s in max_p["scenes"] if s["name"].startswith("Classement")]),3)
        self.assertEqual(len([s for s in max_p["scenes"] if s["name"].startswith("Prochains matchs")]),6)
        for kw in (dict(standings=[{}]*37),dict(standings="x"),dict(standings=[dict(team="",points=5)]),
                   dict(standings=[dict(team="X",won=-1)]),dict(standings=[dict(team="X",points=True)]),
                   dict(standings=[dict(team="X",goals_for=-1)]),dict(standings=[dict(team="X",goals_against=10000)]),
                   dict(upcoming_matches=[dict(home="X",away="Y",date="2027-02-30")]),
                   dict(upcoming_matches=[dict(home="X",away="Y",time="26:99")]),
                   dict(upcoming_matches=[dict(home="X")])):
            with self.assertRaises(ValueError): self.make("sport",**kw)
    def test_ffhb_import_and_cache(self):
        import base64,json
        from urllib.parse import urlsplit,parse_qs
        url="https://www.ffhandball.fr/competitions/saison-2026-2027-22/national/nationale-2-feminine-2026-2027-32609/poule-191246/classements/"
        raw={"classements":[
            {"place":"2","equipe_libelle":"E. STRASBOURG SCHILTIGHEIM ALSACE HANDBALL","point":"19","joue":9,"gagne":5,"nul":0,"perdu":4,"butPlus":282,"butMoins":238,"diff":44},
            {"place":1,"equipe_libelle":"CHEVIGNY ST SAUVEUR HANDBALL","point":23,"joue":9,"gagne":7,"nul":0,"perdu":2,"butPlus":278,"butMoins":256,"diff":22}]}
        key=b"test-public-key"; encoded=base64.b64encode(bytes(v^key[i%len(key)] for i,v in enumerate(json.dumps(raw).encode()))).decode()
        requests=[]
        def get(target):
            requests.append(target)
            if target==url: return '<html><body data-cfk="test-public-key"></body></html>'
            params=parse_qs(urlsplit(target).query)
            self.assertEqual(params["ext_poule_id"],["191246"]); self.assertEqual(params["ext_saison_id"],["22"])
            self.assertEqual(params["url_competition_type"],["national"])
            if params["block"]==["competitions---poule-selector"]: return json.dumps({"selected_poule":{"ext_pouleId":191246},"equipe_options":[{},{}]})
            return json.dumps(encoded)
        rows=t.fetch_ffhb_standings(url,get)
        self.assertEqual(requests[1],url)
        self.assertEqual(rows[0]["team"],"CHEVIGNY ST SAUVEUR HANDBALL")
        self.assertEqual(rows[0]["goals_for"],"278"); self.assertEqual(rows[0]["goals_against"],"256")
        self.assertEqual(rows[1]["team"],raw["classements"][0]["equipe_libelle"])
        def plain(target):
            return json.dumps({"selected_poule":{"ext_pouleId":191246},"equipe_options":[{},{}]} if "poule-selector" in target else raw)
        self.assertEqual(t.fetch_ffhb_standings(url,plain),rows)
        with self.assertRaises(ValueError):
            t.fetch_ffhb_standings(url,lambda target:json.dumps({"selected_poule":{"ext_pouleId":999}} if "poule-selector" in target else raw))
        for invalid in ("http://www.ffhandball.fr/", "https://www.ffhandball.fr.evil.invalid/",url+"?redirect=http://127.0.0.1",url.replace("www.ffhandball.fr","user@www.ffhandball.fr")):
            with self.assertRaises(ValueError): t.ffhb_reference(invalid)
        for block in ({"classements":[]},{"classements":[raw["classements"][0]]},{"classements":[{"place":1}]}):
            with self.assertRaises(ValueError): t.ffhb_standings_from_block(block)
        now=[1000]; calls=[]; fail=[False]
        def fetch(_):
            calls.append(1)
            if fail[0]: raise ValueError("FFHB indisponible")
            return rows
        with TemporaryDirectory() as directory:
            file=Path(directory)/"ffhb.json"
            cache=t.FFHBStandingsCache(file,fetch,lambda:now[0])
            self.assertEqual(cache.refresh(url)["standings"],rows)
            self.assertEqual(cache.refresh(url)["standings"],rows); self.assertEqual(len(calls),1)
            self.assertEqual(cache.display_rows(url),rows); self.assertEqual(len(calls),1)
            now[0]+=t.FFHB_REFRESH_SECONDS+1; fail[0]=True
            result=cache.refresh(url); self.assertTrue(result["stale"]); self.assertEqual(result["standings"],rows)
            self.assertIn("indisponible",result["error"]); self.assertEqual(len(calls),2)
            self.assertEqual(cache.refresh(url,True)["standings"],rows); self.assertEqual(len(calls),2)
            reopened=t.FFHBStandingsCache(file,fetch,lambda:1001)
            self.assertEqual(reopened.refresh(url)["standings"],rows)
            self.assertEqual(file.stat().st_mode&0o777,0o600)
    def test_ffhb_fixtures_import_cache_and_overlay(self):
        import json
        from urllib.parse import urlsplit,parse_qs
        base="https://www.ffhandball.fr/competitions/saison-2026-2027-22/national/nationale-2-feminine-2026-2027-32609/poule-191246/"
        url=base+"journee-10/"
        names=["PALENTE BESANCON HANDBALL","ILLKIRCH GRAFFENSTADEN","E. STRASBOURG SCHILTIGHEIM ALSACE HANDBALL","VILLERS HANDBALL"]
        import base64
        logo="data:image/webp;base64,"+base64.b64encode(b"RIFF"+b"\x08\x00\x00\x00"+b"WEBP"+b"TEST").decode()
        def match(a,b,day,date):
            return dict(equipe1Id=a+500,equipe2Id=b+500,equipe1Libelle=names[a],equipe2Libelle=names[b],journeeNumero=day,date=date,
                        extPouleId="191246",equipe1ShowLogo="1",structure1Logo="2023-06-13-test.png",
                        equipe2ShowLogo="0",structure2Logo="2023-06-13-absent.png")
        fixtures=[match(0,1,10,"2027-01-09T19:30:00Z"),match(2,3,10,"2027-01-10T16:00:00+01:00")]
        calls=[]; images=[]
        def get(target):
            params=parse_qs(urlsplit(target).query)
            self.assertEqual(params["block"],["competitions---rencontre-list"])
            self.assertEqual(params["ext_poule_id"],["191246"])
            calls.append(params["numero_journee"][0])
            return json.dumps(dict(poule=dict(ext_pouleId="191246"),selected_numero_journee="10",rencontres=fixtures))
        def get_logo(filename):
            images.append(filename);return logo
        rows=t.fetch_ffhb_fixtures(url,get,get_logo)
        self.assertEqual(calls,["10"])
        self.assertEqual(images,["2023-06-13-test.png"]*2)
        self.assertEqual(rows,[dict(home=names[0],away=names[1],date="2027-01-09",time="20:30",home_logo=logo),dict(home=names[2],away=names[3],date="2027-01-10",time="16:00",home_logo=logo)])
        for bad in (base+"journee-0/",base+"journee-100/",url+"?other=1",url.replace("www.ffhandball.fr","evil.invalid")):
            with self.assertRaises(ValueError): t.ffhb_calendar_reference(bad)
        with self.assertRaises(ValueError): t.fetch_ffhb_fixtures(base+"journee-12/",get)
        with TemporaryDirectory() as directory:
            file=Path(directory)/"calendar.json"; now=[1000]; fail=[False]
            def fetch(_):
                if fail[0]: raise ValueError("FFHB indisponible")
                return rows
            cache=t.FFHBFixturesCache(file,fetch,lambda:now[0])
            self.assertEqual(cache.refresh(url)["upcoming_matches"],rows)
            fail[0]=True;now[0]+=t.FFHB_REFRESH_SECONDS+1
            self.assertTrue(cache.refresh(url)["stale"])
            self.assertEqual(cache.display_rows(url),rows)
            with self.assertRaises(ValueError): cache.refresh(base+"journee-11/")
            self.assertEqual(t.FFHBFixturesCache(file,fetch,lambda:1001).refresh(url)["upcoming_matches"],rows)
        plan=self.make("sport",upcoming_matches=rows,ffhb_fixtures_url=url,ffhb_fixtures_auto=True)
        scene=next(s for s in plan["scenes"] if s["name"]=="Prochains matchs")
        self.assertEqual(scene["ffhb_fixtures_url"],url)
        self.assertIn("J10",next(l["text"] for l in scene["overlay"]["layout"] if l["name"]=="Titre"))
        cards=[l for l in scene["overlay"]["layout"] if l["name"].startswith("Match ")]
        self.assertEqual(len(cards),18);self.assertEqual(sum(l["visible"] for l in cards),6)
        badges={l["name"]:l for l in scene["overlay"]["layout"] if l["name"].startswith("Logo match ")}
        self.assertEqual(badges["Logo match 1 · Domicile"]["image"],logo)
        self.assertEqual(badges["Logo match 1 · Extérieur"]["kind"],"text")
        self.assertEqual(badges["Logo match 1 · Extérieur"]["text"],"IG")
        self.assertFalse(badges["Logo match 3 · Domicile"]["visible"])
        fresh=[{**rows[0],"time":"21:00"}]
        layout=t.apply_ffhb_fixtures(scene["overlay"],fresh,0)
        self.assertEqual([l["id"] for l in layout],[l["id"] for l in scene["overlay"]["layout"]])
        self.assertEqual(sum(l["visible"] for l in layout if l["name"].startswith("Match ")),3)
        self.assertIn("21:00",next(l["text"] for l in layout if l["name"]=="Match 1 · Date et heure"))
        self.assertIn("20:30",cards[1]["text"])
        manual=self.make("sport",upcoming_matches=rows,ffhb_fixtures_url=url,ffhb_fixtures_auto=False)
        self.assertNotIn("ffhb_fixtures_url",next(s for s in manual["scenes"] if s["name"]=="Prochains matchs"))

    def test_six_matches_one_scene_and_preferences(self):
        import production_obs,base64
        base="https://www.ffhandball.fr/competitions/saison-2026-2027-22/national/nationale-2-feminine-2026-2027-32609/poule-191246/"
        logo="data:image/webp;base64,"+base64.b64encode(b"RIFF"+b"\x08\x00\x00\x00"+b"WEBP"+b"TEST").decode()
        rows=[dict(home=f"Équipe domicile {i}",away=f"Équipe extérieure {i}",home_logo=logo,date="2027-01-09",time="20:30") for i in range(6)]
        plan=self.make("sport",upcoming_matches=rows,ffhb_fixtures_url=base+"journee-10/")
        scenes=[s for s in plan["scenes"] if s["name"].startswith("Prochains matchs")]
        self.assertEqual(len(scenes),1)
        layout=scenes[0]["overlay"]["layout"]
        self.assertEqual(sum(l["visible"] for l in layout if l["name"].startswith("Match ")),18)
        self.assertEqual(sum(l["kind"]=="image" and l["visible"] for l in layout),6)
        self.assertLessEqual(len(layout),40)
        self.assertTrue(all(l["y"]+l["h"]<=1080 for l in layout))
        with TemporaryDirectory() as d:
            path=Path(d)/"templates.json";state=t.read_profiles(path)
            def change(action,**data):
                result=t.profile_mutation(state,dict(action=action,**data),env["OVERLAY_DEFAULT"],env["overlay_default_layout"],env["overlay_validate"])
                production_obs.save(path,state);return result
            change("save_ffhb_preference",field="ffhb_url",value=base+"classements/")
            change("save_ffhb_preference",field="ffhb_fixtures_url",value=base+"journee-10/")
            self.assertEqual(t.profile_view(t.read_profiles(path))["ffhb_preferences"]["ffhb_fixtures_url"],base+"journee-10/")
            profile=change("save_profile",name="Handball",config=dict(pack="sport",event="Championnat",ffhb_url=base+"classements/"))["active_profile"]
            key=profile["id"]
            change("save_ffhb_preference",id=key,field="ffhb_fixtures_url",value=base+"journee-11/")
            change("save_ffhb_preference",id=key,field="ffhb_fixtures_auto",value=False)
            view=t.profile_view(t.read_profiles(path));self.assertEqual(view["ffhb_preferences"]["ffhb_fixtures_url"],base+"journee-11/")
            self.assertFalse(view["ffhb_preferences"]["ffhb_fixtures_auto"])
            self.assertEqual(view["active_profile"]["config"]["event"],"Championnat")
            with self.assertRaises(ValueError): change("save_ffhb_preference",id=key,field="ffhb_url",value="http://localhost/")
            change("delete_profile",id=key)
            self.assertEqual(t.profile_view(t.read_profiles(path))["ffhb_preferences"]["ffhb_fixtures_url"],base+"journee-10/")

    def test_ffhb_linked_overlay(self):
        url="https://www.ffhandball.fr/competitions/saison-2026-2027-22/national/nationale-2-feminine-2026-2027-32609/poule-191246/classements/"
        config=dict(standings=[{"team":"CSHB","points":23,"goals_for":278,"goals_against":256}],ffhb_url=url,ffhb_auto=True)
        plan=self.make("sport",**config)
        scene=next(s for s in plan["scenes"] if s["name"]=="Classement")
        self.assertEqual(scene["ffhb_url"],url); self.assertEqual(scene["ffhb_page"],0)
        original=scene["overlay"]; slots=[l for l in original["layout"] if l["name"].startswith("Ligne ")]
        self.assertEqual(len(slots),12); self.assertEqual(sum(l["visible"] for l in slots),1)
        new=t.sport_table_rows({"standings":[dict(team="Villers",goals_for=300,goals_against=222),dict(team="CSHB",goals_for=278,goals_against=256)]},"standings")
        new_layout=t.apply_ffhb_standings(original,new,0)
        self.assertEqual([l["id"] for l in new_layout],[l["id"] for l in original["layout"]])
        self.assertIn("Villers",new_layout[5]["text"]); self.assertIn("300",new_layout[5]["text"])
        new_slots={l["name"]:l for l in new_layout}
        self.assertTrue(new_slots["Ligne 2"]["visible"]); self.assertFalse(new_slots["Ligne 3"]["visible"])
        self.assertEqual(new_slots["Logo ligne 1"]["text"],"VIL")
        self.assertIn("CSHB",original["layout"][5]["text"])
        manual=self.make("sport",**{**config,"ffhb_auto":False})
        self.assertNotIn("ffhb_url",next(s for s in manual["scenes"] if s["name"]=="Classement"))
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
    def test_presenter_scenes_and_shared_ndi(self):
        plan=self.make("sport",camera_count=3,cam3="CAM 3 (Présentateur)",
                       wide_camera=1,interview_camera=2,presenter_camera=3,presenter_name="Camille Martin")
        by_name={s["name"]:s for s in plan["scenes"]}
        full=by_name["Présentateur"];pip=by_name["Plan large + présentateur"]
        self.assertEqual(full["videos"][0]["ndi"],"CAM 3 (Présentateur)")
        self.assertEqual(full["videos"][0]["box"],(0,0,1920,1080))
        self.assertEqual(by_name["Interview"]["videos"][0]["ndi"],"CAM 2 (iPad)")
        self.assertEqual([v["ndi"] for v in pip["videos"]],["CAM 1 (S21)","CAM 3 (Présentateur)"])
        self.assertEqual(pip["videos"][0]["box"],(0,0,1920,1080))
        self.assertEqual(pip["videos"][1]["box"],(1248,622,608,342))
        self.assertTrue(any(l.get("text")=="Camille Martin" for l in full["overlay"]["layout"]))
        self.assertTrue(any(l.get("text")=="Camille Martin" for l in pip["overlay"]["layout"]))
        x,y,w,h=pip["videos"][1]["box"]
        for layer in pip["overlay"]["layout"]:
            if layer["id"] in ("logo","ticker"): continue
            self.assertTrue(layer["x"]+layer["w"]<=x or layer["x"]>=x+w or layer["y"]+layer["h"]<=y or layer["y"]>=y+h)
        tokens=[None if s.get("clean") else "a"*46+f"{i:02}" for i,s in enumerate(plan["scenes"])]
        c=t.collection(plan,tokens,"https://regie:8766","b"*48)
        sources={s["name"]:s for s in c["sources"]}
        ndi_sources=[s for s in c["sources"] if s["id"]=="ndi_source"]
        self.assertEqual(len(ndi_sources),3)
        def cameras(scene):
            return [x["source_uuid"] for x in sources[scene]["settings"]["items"] if sources[x["name"]]["id"]=="ndi_source"]
        self.assertEqual(cameras("Présentateur"),cameras("Direct – caméra 3"))
        self.assertEqual(cameras("Plan large + présentateur"),cameras("Direct – caméra 1")+cameras("Direct – caméra 3"))
        for kw in (dict(camera_count=1),dict(wide_camera=1,presenter_camera=1),
                   dict(wide_camera=1,presenter_camera=3,cam3="CAM 1 (S21)")):
            fallback=self.make("sport",**kw)
            shot=next(scene for scene in fallback["scenes"] if scene["name"]=="Plan large + présentateur")
            self.assertEqual(len(shot["videos"]),1)
            self.assertTrue(any(l.get("text")=="PRÉSENTATEUR" for l in shot["overlay"]["layout"]))
        legacy=self.make("sport",interview_camera=2)
        self.assertEqual(next(scene for scene in legacy["scenes"] if scene["name"]=="Présentateur")["videos"][0]["ndi"],"CAM 2 (iPad)")
        for invalid in (0,4,True,"2"):
            with self.assertRaises(ValueError): self.make("sport",presenter_camera=invalid)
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
    def test_shared_ui24_all_except_three_slates(self):
        for pack in ("sport","interview","seminaire"):
            plan=self.make(pack,audio_ui24=True)
            data=t.collection(plan,["token"]*len(plan["scenes"]),"http://10.10.2.161:8766",audio_device_id="{0.0.1.00000000}.{device}")
            audio=[s for s in data["sources"] if s["id"]=="wasapi_input_capture"]
            self.assertEqual(len(audio),1)
            self.assertEqual(audio[0]["name"],"Capture audio (entrée)")
            self.assertEqual(audio[0]["settings"]["device_id"],"{0.0.1.00000000}.{device}")
            self.assertFalse(audio[0]["muted"])
            for scene in [s for s in data["sources"] if s["id"]=="scene"]:
                items=[i for i in scene["settings"]["items"] if i["source_uuid"]==audio[0]["uuid"]]
                self.assertEqual(len(items),0 if scene["name"] in ("Attente","Pause","Fin") else 1,scene["name"])
            with self.assertRaises(ValueError):
                t.collection(plan,["token"]*len(plan["scenes"]),"http://10.10.2.161:8766")

    def test_detect_windows_ui24_name_not_default(self):
        class OBS:
            def call(self,kind,**args):
                if kind=="GetInputList":return {"inputs":[{"inputName":"Capture audio (entrée)","inputKind":"wasapi_input_capture"}]}
                self.assertion=(kind,args)
                return {"propertyItems":[{"itemName":"Default","itemValue":"default"},{"itemName":t.UI24_DEVICE,"itemValue":"endpoint-guid","itemEnabled":True}]}
        obs=OBS()
        self.assertEqual(t.resolve_ui24_device(obs),"endpoint-guid")
        self.assertEqual(obs.assertion[0],"GetInputPropertiesListPropertyItems")
if __name__=="__main__": unittest.main()
