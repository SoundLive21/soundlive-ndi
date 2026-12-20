import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import production_obs as p

class ProductionTests(unittest.TestCase):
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
if __name__=="__main__": unittest.main()
