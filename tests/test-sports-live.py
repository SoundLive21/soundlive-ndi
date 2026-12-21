import copy
import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sports_live as s

class Live(unittest.TestCase):
    def setUp(self):
        self.state=s.new_state()
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"]=[{"id":"","name":"Joueur A","number":7,"position":"DC","starter":True}]
        s.mutate(self.state,{"action":"save_teams","teams":teams,"roster_revision":0})
        self.pid=self.state["teams"][0]["players"][0]["id"]
    def action(self,action,**kw): s.mutate(self.state,{"action":action,**kw})
    def test_obs_output_background(self):
        # The root canvas, body and stage all need to be transparent.
        html=(Path(__file__).resolve().parents[1]/"sports-live.html").read_text()
        self.assertRegex(html,r"html,body\{[^}]*background:transparent")
        self.assertIn("html.admin,html.operator{background:#10151d}",html)
        self.assertRegex(html,r"html\.output,body\.output\{[^}]*background:transparent")
        self.assertRegex(html,r"\.stage\.output-stage\{[^}]*background:transparent")
        self.assertIn("document.documentElement.classList.add(mode);",html)
        self.assertIn("if(!graphic)return;",html)
    def test_preview_frozen_until_publish(self):
        self.action("prepare",team=0,kind="stats",player=self.pid)
        p=self.state["preview"]["id"]
        self.assertIsNone(s.view(self.state,"display")["graphic"])
        s.mutate(self.state,{"action":"stat","team":0,"player":self.pid,"key":"goals","delta":1},operator=True)
        self.action("publish",id=p)
        self.assertEqual(s.view(self.state,"display")["graphic"]["player"]["stats"]["goals"],0)
        self.action("prepare",team=0,kind="stats",player=self.pid)
        with self.assertRaises(ValueError): self.action("publish",id=p)
        self.action("publish",id=self.state["preview"]["id"])
        self.assertEqual(s.view(self.state,"display")["graphic"]["player"]["stats"]["goals"],1)
        self.action("hide")
        self.assertIsNone(s.view(self.state,"display")["graphic"])
    def test_operator_permissions_and_persistence(self):
        for action in ("publish","hide","prepare","reset_stats","rotate_operator","save_teams"):
            with self.assertRaises(PermissionError): s.mutate(self.state,{"action":action},operator=True)
        self.assertNotIn("display",s.view(self.state,"operator"))
        self.assertNotIn("operator",s.view(self.state,"display"))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"state.json";s.save(p,self.state);self.assertEqual(s.read(p),self.state)
        self.action("stat",team=0,player=self.pid,key="shots",delta=1)
        teams=copy.deepcopy(self.state["teams"]);teams[0]["players"][0]["name"]="Renommé"
        s.mutate(self.state,{"action":"save_teams","teams":teams,"roster_revision":1})
        self.assertEqual(self.state["teams"][0]["players"][0]["stats"]["shots"],1)
    def test_formation_and_validation(self):
        self.action("prepare",team=0,kind="formation")
        self.assertEqual(self.state["preview"]["graphic"]["players"][0]["position"],"DC")
        self.action("prepare",team=0,kind="roster")
        self.assertEqual(len(self.state["preview"]["graphic"]["players"]),1)
        teams=copy.deepcopy(self.state["teams"]);teams[0]["players"].append({"id":"","number":8,"name":"B","position":"DC","starter":True})
        with self.assertRaises(ValueError): s.mutate(self.state,{"action":"save_teams","teams":teams,"roster_revision":1})
        with self.assertRaises(ValueError): self.action("stat",team=0,player=self.pid,key="goals",delta=99)
if __name__=="__main__":unittest.main()
