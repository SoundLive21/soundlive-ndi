import ast
import copy
import re
import secrets
import threading
import unittest
from base64 import b64decode
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
tree=ast.parse((ROOT/"tableau.py").read_text())
nodes=[n for n in tree.body if (
    isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="OVERLAY_DEFAULT" for t in n.targets)
    or isinstance(n,ast.FunctionDef) and n.name in ("overlay_default_layout","overlay_validate_layout","overlay_validate","overlay_mutate")
)]
env={"re":re,"secrets":secrets,"b64decode":b64decode,"OVERLAY_LOCK":threading.Lock()}
exec(compile(ast.Module(body=nodes,type_ignores=[]),"tableau.py","exec"),env)

class Groups(unittest.TestCase):
    def setUp(self):
        self.rows={}
        env["overlay_read"]=lambda:copy.deepcopy(self.rows)
        env["overlay_save"]=lambda rows:setattr(self,"rows",rows)
        self.mutate=env["overlay_mutate"]
        self.ids=[self.mutate({"action":"create"})["id"] for _ in range(5)]
    def test_isolation_and_publish(self):
        a,b,c,d,e=self.ids
        self.mutate({"action":"group","ids":[a,b],"name":"Match"})
        self.mutate({"action":"group","ids":[c,d],"name":"Match"})
        group=self.rows[a]["group_id"]
        self.assertNotEqual(group,self.rows[c]["group_id"])
        settings=copy.deepcopy(self.rows[a]);settings["name"]="Modifié"
        settings["group_id"]="wrong"
        self.mutate({"action":"publish","id":a,"settings":settings})
        self.assertEqual(self.rows[a]["group_id"],group)
        duplicated=self.mutate({"action":"duplicate","id":a})["id"]
        self.assertEqual(self.rows[duplicated]["group_id"],group)
        self.mutate({"action":"delete_group","group_id":group})
        self.assertEqual(set(self.rows),{c,d,e})
    def test_invalid_no_change(self):
        a,b,*_=self.ids
        for data in [{"action":"group","ids":[a,a],"name":"X"},{"action":"group","ids":[a,"missing"],"name":"X"},{"action":"delete_group","group_id":"a"*32}]:
            before=copy.deepcopy(self.rows)
            with self.assertRaises(ValueError): self.mutate(data)
            self.assertEqual(self.rows,before)

if __name__=="__main__":unittest.main()
