#!/usr/bin/env python3
"""Tests audio isolés, sans matériel ni démarrage du serveur."""
import ast
import copy
from pathlib import Path
import re
import secrets
import subprocess
import sys
import unittest

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from commun import audio_configuration,audio_settings,audio_item,audio_name,AUDIO_TRACK_LIMIT

source=(root/"tableau.py").read_text(encoding="utf-8")
tree=ast.parse(source)
names={"audio_library_action","audio_control","audio_for_reader","audio_report","audio_capable","music_devices","audio_device_list"}
scope=dict(audio_configuration=audio_configuration,audio_settings=audio_settings,audio_item=audio_item,
           audio_name=audio_name,AUDIO_TRACK_LIMIT=AUDIO_TRACK_LIMIT,MEDIA_FOLDER_LIMIT=32,
           Path=Path,secrets=secrets)
exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names],type_ignores=[]),"audio-test","exec"),scope)

def item(n):
    return dict(id=str(n)*32,sha256="f"*64,size=100,name="Titre "+str(n)+".mp3")

class AudioTests(unittest.TestCase):
    def setUp(self):
        self.p="a"*32
        self.catalog={self.p:dict(name="Ambiance",items=[item(1),item(2)])}
    def test_validation(self):
        self.assertEqual(audio_configuration({})["state"],"stop")
        for value in ("../x.mp3","/x.wav","x.exe"):
            with self.assertRaises(ValueError): audio_name(value,True)
        with self.assertRaises(ValueError): audio_configuration(dict(items=[item(1),item(1)]))
        with self.assertRaises(ValueError): audio_settings(dict(volume=101))
    def test_playlist_commands(self):
        row={"report":{"audio_devices":[{"id":"jack"}]}}
        row["audio"]=scope["audio_control"](row,self.catalog,dict(action="load",playlist=self.p))
        self.assertEqual(row["audio"]["state"],"play")
        self.assertEqual(len(scope["audio_for_reader"](row,self.catalog)["items"]),2)
        original=row["audio"]["command"]
        row["audio"]=scope["audio_control"](row,self.catalog,dict(action="settings",volume=23,sink="jack"))
        self.assertEqual(row["audio"]["command"],original)
        with self.assertRaises(ValueError): scope["audio_control"](row,self.catalog,dict(action="settings",sink="unknown"))
        row["audio"]=scope["audio_control"](row,self.catalog,dict(action="pause"))
        self.assertEqual(row["audio"]["state"],"pause")
        self.assertNotEqual(row["audio"]["command"],original)
        self.catalog.clear()
        self.assertEqual(scope["audio_for_reader"](row,self.catalog)["state"],"stop")
    def test_order_and_delete(self):
        scope["audio_library_action"](self.catalog,dict(action="reorder",playlist=self.p,items=[item(2)["id"],item(1)["id"]]))
        self.assertEqual(self.catalog[self.p]["items"][0],item(2))
        with self.assertRaises(ValueError):
            scope["audio_library_action"](self.catalog,dict(action="reorder",playlist=self.p,items=[item(1)["id"]]*2))
        self.assertEqual(scope["audio_library_action"](self.catalog,dict(action="delete",playlist=self.p)),[item(2)["id"],item(1)["id"]])
    def test_headless(self):
        self.assertTrue(scope["audio_capable"](dict(kind="pi",report=dict(audio_headless=True))))
        self.assertFalse(scope["audio_capable"](dict(kind="android-tv",report=dict(audio_supported=True))))
        self.assertEqual(scope["audio_report"]({"position":-1})["position"],0)
    def test_music_outputs(self):
        row={"report":{"audio_devices":[{"id":"video"}],"music_audio_devices":[{"id":"alsa:plughw:CARD=Headphones,DEV=0"}]}}
        self.assertEqual(scope["music_devices"](row)[0]["id"],"alsa:plughw:CARD=Headphones,DEV=0")
        self.assertEqual(scope["audio_device_list"]([{"id":"bad\nname"},{"id":"jack","label":"Jack"}]),[{"id":"jack","label":"Jack"}])
        self.assertTrue(scope["audio_capable"]({"kind":"pi","report":{"audio_engine":True}}))
        self.assertTrue(scope["audio_report"]({"state":"play","muted":True})["muted"])

    def test_javascript(self):
        for name in ("AUDIO_PAGE","AUDIO_MODAL"):
            node=next(n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id==name for x in n.targets))
            script=re.search(r"<script>(.*?)</script>",ast.literal_eval(node.value),re.S).group(1)
            subprocess.run(["node","--check"],input=script,text=True,check=True)

if __name__=="__main__":
    unittest.main()
