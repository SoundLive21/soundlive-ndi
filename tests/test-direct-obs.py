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
        if kind=="GetSceneTransitionList":return {"currentSceneTransitionName":self.transition,"transitions":[{"transitionName":"Coupure","transitionKind":"cut_transition"},{"transitionName":"Fondu","transitionKind":"fade_transition"},{"transitionName":"GO REPLAY","transitionKind":"obs_stinger_transition"}]}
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
        self.guard=patch.object(d,"replay_status",return_value=("",True));self.guardmock=self.guard.start();self.addCleanup(self.guard.stop)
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
        self.guardmock.return_value=("REPLAY À L’ANTENNE",True)
        with self.assertRaisesRegex(ValueError,"REPLAY"):
            self.command("take",name="Pause")
        with self.assertRaisesRegex(ValueError,"REPLAY"):
            self.command("prepare",name="Pause")
        self.guardmock.return_value=("",True)
        self.obs.program="SoundLive Replay"
        with self.assertRaisesRegex(ValueError,"SCÈNE REPLAY"):
            self.command("take",name="Pause")
        self.obs.program=self.obs.names[1]
        with self.assertRaisesRegex(ValueError,"changé"):
            self.run_action("take",name="Pause",collection=self.obs.collection,program="Attente",studio=True,preview=self.obs.preview)
        self.assertFalse(any(c in ("SetCurrentProgramScene","TriggerStudioModeTransition") for c,_ in self.obs.calls))
    def test_guard_rechecked(self):
        self.guardmock.side_effect=[("",True),("REPLAY",True)]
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
    def test_no_link_with_special_scenes_fails_closed(self):
        self.assertTrue(REAL_REPLAY_STATUS({},"10.10.2.162",[{"protected":True}])[0])
        self.assertEqual(REAL_REPLAY_STATUS({},"10.10.2.162",[{"protected":False}]),("",False))

if __name__=="__main__":unittest.main()
