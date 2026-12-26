import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import direct_obs as d
import production_obs as p
REAL_REPLAY_STATUS=d.replay_status

class FakeOBS:
    def __init__(self):
        self.collection="Handball"
        self.names=["Attente","Direct – caméra 1 · Plan large","Direct – caméra 2 · PTZ","Pause","Fin","SoundLive Replay","SoundLive 7 mètres"]
        self.program=self.names[1]; self.preview=self.names[2];self.studio=True
        self.transition="Fondu";self.calls=[];self.override=None;self.cursor=1
    def __enter__(self):return self
    def __exit__(self,*_):pass
    def call(self,kind,**args):
        self.calls.append((kind,args))
        if kind=="GetSceneCollectionList":return {"currentSceneCollectionName":self.collection}
        if kind=="GetSceneList":return {"scenes":[{"sceneName":n} for n in self.names],"currentProgramSceneName":self.program,"currentPreviewSceneName":self.preview if self.studio else None}
        if kind=="GetStudioModeEnabled":return {"studioModeEnabled":self.studio}
        if kind=="GetSceneTransitionList":return {"currentSceneTransitionName":self.transition,"transitions":[{"transitionName":"Coupure","transitionKind":"cut_transition"},{"transitionName":"Fondu","transitionKind":"fade_transition"},{"transitionName":"GO REPLAY","transitionKind":"obs_stinger_transition"},{"transitionName":"JET DE 7 MÈTRES","transitionKind":"obs_stinger_transition"},{"transitionName":"Balayage","transitionKind":"swipe_transition"}]}
        if kind=="GetSourceScreenshot":return {"imageData":"data:image/jpeg;base64,abc="}
        if kind=="GetHotkeyList":return {"hotkeys":[d.APPROVE_HOTKEY]}
        if kind=="TriggerHotkeyByName":return {}
        if kind=="GetCurrentSceneTransitionCursor":return {"transitionCursor":self.cursor}
        if kind=="GetSceneSceneTransitionOverride":return {"transitionName":self.override}
        if kind=="SetCurrentSceneTransition":self.transition=args["transitionName"];return {}
        if kind=="SetCurrentPreviewScene":self.preview=args["sceneName"];return {}
        if kind=="TriggerStudioModeTransition":self.program,self.preview=self.preview,self.program;return {}
        if kind=="SetCurrentProgramScene":self.program=args["sceneName"];return {}
        raise AssertionError(kind)

class DirectTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        base=Path(self.tmp.name);self.cal=base/"cal.json";self.prod=base/"prod.json";self.layout=base/"layout.json"
        p.save(self.cal,{"host":"10.10.2.162","password":"private","profiles":{},"bindings":{}})
        p.save(self.prod,{"collections":{},"replay":{"host":"10.10.2.162","token":"a"*32}})
        self.obs=FakeOBS()
        self.obs_patch=patch.object(d.calibration_obs,"OBS",return_value=self.obs);self.obs_patch.start();self.addCleanup(self.obs_patch.stop)
        self.guard=patch.object(d,"replay_status",return_value=("",True,False));self.guardmock=self.guard.start();self.addCleanup(self.guard.stop)
    def run_action(self,action,**kw):
        return d.execute(self.cal,self.prod,self.layout,{"action":action,**kw})
    def command(self,action,**kw):
        return self.run_action(action,collection=self.obs.collection,program=self.obs.program,
            preview=self.obs.preview if self.obs.studio else "",studio=self.obs.studio,**kw)
    def test_inventory_and_prepare_take(self):
        s=self.run_action("status")
        self.assertEqual(s["slots"]["cam1"],self.obs.names[1])
        self.assertEqual(s["slots"]["cam2"],self.obs.names[2])
        self.assertEqual(s["slots"]["match"],self.obs.names[1])
        self.assertEqual(s["slots"]["pause"],"Pause")
        self.assertEqual(s["slots"]["cam8"],"")
        self.assertNotIn("private",json.dumps(s));self.assertNotIn("a"*32,json.dumps(s))
        self.command("prepare",name="Pause")
        self.assertEqual(self.obs.program,self.obs.names[1]);self.assertEqual(self.obs.preview,"Pause")
        s=self.command("take",name="Pause",transition="cut")
        self.assertEqual(s["program"],"Pause");self.assertEqual(self.obs.transition,"Coupure")
        self.assertTrue(any(c=="TriggerStudioModeTransition" for c,_ in self.obs.calls))
    def test_nonstudio_take(self):
        self.obs.studio=False;old=self.obs.program
        self.command("prepare",name="Pause")
        self.assertEqual(self.obs.program,old)
        self.command("take",name="Pause",transition="fade")
        self.assertEqual(self.obs.program,"Pause")
    def test_protection_and_no_stale_actions(self):
        for name in ("SoundLive Replay","SoundLive 7 mètres"):
            with self.assertRaisesRegex(ValueError,"réservée"):
                self.command("take",name=name)
        self.guardmock.return_value= ("REPLAY À L’ANTENNE",True,False)
        with self.assertRaisesRegex(ValueError,"REPLAY"):
            self.command("take",name="Pause")
        with self.assertRaisesRegex(ValueError,"REPLAY"):
            self.command("prepare",name="Pause")
        self.guardmock.return_value=("",True,False)
        self.obs.program="SoundLive Replay"
        with self.assertRaisesRegex(ValueError,"SCÈNE REPLAY"):
            self.command("take",name="Pause")
        self.obs.program=self.obs.names[1]
        with self.assertRaisesRegex(ValueError,"changé"):
            self.run_action("take",name="Pause",collection=self.obs.collection,program="Attente",studio=True,preview=self.obs.preview)
        self.assertFalse(any(c in ("SetCurrentProgramScene","TriggerStudioModeTransition") for c,_ in self.obs.calls))
    def test_guard_rechecked(self):
        self.guardmock.side_effect=[("",True,False),("REPLAY",True,False)]
        with self.assertRaisesRegex(ValueError,"REPLAY"):
            self.command("take",name="Pause")
        self.assertFalse(any(c.startswith("SetCurrent") for c,_ in self.obs.calls))
    def test_special_transition_and_override(self):
        self.obs.transition="GO REPLAY"
        with self.assertRaisesRegex(ValueError,"réservée"):
            self.command("take",name="Pause")
        self.obs.override="GO REPLAY"
        with self.assertRaisesRegex(ValueError,"spécifique"):
            self.command("take",name="Pause",transition="cut")
    def test_custom_layout_per_collection(self):
        slots=self.run_action("status")["slots"];slots["cam1"]="Pause"
        self.command("layout",slots=slots)
        self.assertEqual(self.run_action("status")["slots"]["cam1"],"Pause")
        self.obs.collection="Autre"
        self.assertEqual(self.run_action("status")["slots"]["cam1"],self.obs.names[1])
        slots["cam1"]="SoundLive Replay"
        with self.assertRaises(ValueError):self.command("layout",slots=slots)
        self.obs.collection="Handball";self.obs.names.remove("Pause")
        self.assertEqual(self.run_action("status")["slots"]["cam1"],"")
    def test_groups_and_named_transition(self):
        self.obs.names.append("Sponsor")
        state=self.run_action("status")
        self.assertIn("scene:Sponsor",state["groups"][2]["buttons"])
        self.assertNotIn("GO REPLAY",[r["name"] for r in state["transitions"]])
        groups=[{"id":"custom","label":"Mes plans","buttons":["cam2","scene:Sponsor","cam1","cam2"],"width":1},
                {"id":"studio","label":"Studio","buttons":["waiting"],"width":1}]
        saved=self.command("layout",slots=state["slots"],groups=groups)
        self.assertEqual(saved["groups"][0]["buttons"],["cam2","scene:Sponsor","cam1"])
        self.assertEqual([g["width"] for g in saved["groups"]],[1,1])
        with self.assertRaises(ValueError):self.command("layout",slots=state["slots"],groups=[{**groups[0],"width":3}])
        all_buttons=[k for g in saved["groups"] for k in g["buttons"]]
        self.assertEqual(len(all_buttons),len(set(all_buttons)))
        self.assertEqual(set(all_buttons),set(d.group_buttons(state["scenes"],state["slots"])))
        self.command("direct_transition",name="Balayage")
        self.assertEqual(self.run_action("status")["direct_transition"],"Balayage")
        self.assertEqual(self.run_action("status")["groups"],saved["groups"])
        for name in ("GO REPLAY","JET DE 7 MÈTRES","inconnue"):
            with self.assertRaises(ValueError):self.command("direct_transition",name=name)
            with self.assertRaises(ValueError):self.command("take",name="Pause",transition="named",transition_name=name)
        self.command("take",name="Pause",transition="named",transition_name="Balayage")
        self.assertEqual(self.obs.transition,"Balayage")
        self.obs.collection="Autre"
        self.assertEqual(self.run_action("status")["direct_transition"],"Coupure")
        self.obs.collection="Handball";self.obs.names.append("Nouvelle scène")
        self.assertIn("scene:Nouvelle scène",[k for g in self.run_action("status")["groups"] for k in g["buttons"]])
        self.command("reset_layout")
        self.assertEqual(self.run_action("status")["groups"][0]["id"],"cameras")
    def test_legacy_config(self):
        slots=self.run_action("status")["slots"];slots["cam1"]="Pause"
        p.save(self.layout,{self.obs.collection:slots})
        s=self.run_action("status")
        self.assertEqual(s["slots"]["cam1"],"Pause")
        self.assertEqual(s["groups"][0]["buttons"],d.SLOTS[:8])
    def test_replay_approval_only_when_ready(self):
        with self.assertRaises(ValueError):self.command("approve_replay")
        self.guardmock.return_value=("",True,True)
        s=self.run_action("status")
        self.assertTrue(s["replayReady"]);self.assertTrue(s["replayApprovalSupported"])
        self.command("approve_replay")
        self.assertIn(("TriggerHotkeyByName",{"hotkeyName":d.APPROVE_HOTKEY}),self.obs.calls)
        self.obs.calls.clear()
        self.guardmock.side_effect=[("",True,True),("",True,False)]
        with self.assertRaises(ValueError):self.command("approve_replay")
        self.assertFalse(any(c=="TriggerHotkeyByName" for c,_ in self.obs.calls))
    def test_scene_frames_are_read_only_and_protected(self):
        state=self.run_action("status")
        self.obs.calls.clear()
        result=self.run_action("frames",collection=state["collection"],program=self.obs.program,preview=self.obs.preview)
        self.assertTrue(result["programImage"].startswith("data:image/jpeg;base64,"))
        self.assertTrue(result["previewImage"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(sum(name=="GetSourceScreenshot" for name,_ in self.obs.calls),2)
        self.assertFalse(any(name.startswith("Set") or name.startswith("Trigger") for name,_ in self.obs.calls))
        with self.assertRaises(ValueError):
            self.run_action("frames",collection=state["collection"],program="Attente",preview="Pause")
        with self.assertRaises(ValueError):
            self.run_action("frames",collection=state["collection"],program=self.obs.program,preview="SoundLive Replay")
        self.obs.program="SoundLive Replay"
        allowed=self.run_action("frames",collection=state["collection"],program=self.obs.program,preview="")
        self.assertTrue(allowed["programImage"])
        self.assertEqual(allowed["previewImage"],"")
        with d.FRAMES_LOCK:
            skipped=self.run_action("frames",collection=state["collection"],program=self.obs.program,preview="")
            self.assertTrue(skipped["skipped"])
    def test_no_link_with_special_scenes_fails_closed(self):
        self.assertTrue(REAL_REPLAY_STATUS({},"10.10.2.162",[{"protected":True}])[0])
        self.assertEqual(REAL_REPLAY_STATUS({},"10.10.2.162",[{"protected":False}]),("",False,False))

if __name__=="__main__":unittest.main()
