import base64
import hashlib
import json
import socket
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import calibration_obs as cal

class FakeOBS:
    def __init__(self):
        self.collection="Handball"
        self.live=False
        self.filters={"CAM 1":[{"filterKind":"soundlive_local_camera_tap","filterName":"SoundLive capture locale","filterEnabled":True,"filterSettings":{}}],"CAM 2":[]}
        self.audio=0
        self.active=False
        self.calls=[]
    def __enter__(self):return self
    def __exit__(self,*_):pass
    def call(self,kind,**data):
        self.calls.append((kind,data))
        if kind=="GetVersion":return {}
        if kind=="GetSceneCollectionList":return {"currentSceneCollectionName":self.collection}
        if kind=="GetInputList":return {"inputs":[{"inputName":n,"inputUuid":str(i),"inputKind":"ndi_source"} for i,n in enumerate(self.filters)]+[{"inputName":"UI24","inputKind":"wasapi_input_capture"}]}
        if kind=="GetInputSettings":return {"inputSettings":{"ndi_source_name":"Test NDI "+data["inputName"]}}
        if kind=="GetStreamStatus":return {"outputActive":self.live}
        if kind=="GetRecordStatus":return {"outputActive":False}
        if kind=="GetSourceActive":return {"videoActive":self.active}
        if kind=="GetSourceFilterKindList":return {"sourceFilterKinds":["color_filter_v2","async_delay_filter"]}
        if kind=="GetInputAudioSyncOffset":return {"inputAudioSyncOffset":self.audio}
        if kind=="SetInputAudioSyncOffset":self.audio=data["inputAudioSyncOffset"];return {}
        if kind=="GetSourceScreenshot":return {"imageData":"data:image/jpeg;base64,abc"}
        fs=self.filters[data["sourceName"]]
        if kind=="GetSourceFilterList":return {"filters":[{**r,"filterIndex":i} for i,r in enumerate(fs)]}
        if kind=="CreateSourceFilter":
            fs.append({k:data[k] for k in ("filterName","filterKind","filterSettings")}|{"filterEnabled":True});return {}
        f=next(r for r in fs if r["filterName"]==data["filterName"])
        if kind=="RemoveSourceFilter":fs.remove(f);return {}
        if kind=="SetSourceFilterEnabled":f["filterEnabled"]=data["filterEnabled"];return {}
        if kind=="SetSourceFilterSettings":f["filterSettings"].update(data["filterSettings"]);return {}
        if kind=="SetSourceFilterIndex":fs.remove(f);fs.insert(data["filterIndex"],f);return {}
        raise AssertionError(kind)
class CalibrationTests(unittest.TestCase):
    def test_control_and_profiles(self):
        fake=FakeOBS()
        with tempfile.TemporaryDirectory() as d,patch.object(cal,"OBS",return_value=fake):
            file=Path(d)/"cal.json"
            def action(kind,**data):return cal.execute(file,{"action":kind,"collection":"Handball",**data})
            r=action("configure",host="10.10.2.162",password="SECRET")
            self.assertEqual(len(r["cameras"]),2)
            self.assertNotIn("SECRET",json.dumps(r))
            self.assertEqual(file.stat().st_mode&0o777,0o600)
            r=action("apply",changes=[{"name":"CAM 1","delay":160,"color":{"brightness":.12}},{"name":"CAM 2","delay":0}])
            self.assertEqual(r["cameras"][0]["delay"],160)
            self.assertEqual(r["cameras"][0]["replay_order"],"aligné")
            self.assertEqual(fake.filters["CAM 1"][0]["filterKind"],"async_delay_filter")
            action("apply",changes=[{"name":"CAM 1","delay":80}])
            self.assertEqual(len([f for f in fake.filters["CAM 1"] if f["filterKind"]==cal.DELAY_KIND]),1)
            r=action("preview",names=["CAM 1","CAM 2"])
            self.assertEqual(len(r["frames"]),2)
            self.assertLessEqual(r["frames"][0]["start"],r["frames"][0]["end"])
            action("audio_set",name="UI24",offset=200)
            result=action("save_profile",name="Gymnase",names=["CAM 1","CAM 2"])
            profile=result["profiles"][0]["id"]
            action("apply",changes=[{"name":"CAM 1","delay":0,"color":{"brightness":0}}])
            action("audio_set",name="UI24",offset=0)
            r=action("load_profile",id=profile,native=False)
            self.assertEqual(r["cameras"][0]["delay"],80)
            self.assertEqual(r["cameras"][0]["color"]["brightness"],.12)
            self.assertEqual(fake.audio,200)
            fake.live=True
            with self.assertRaisesRegex(ValueError,"direct actif"):action("apply",changes=[{"name":"CAM 1","delay":200}])
            fake.live=False
            with self.assertRaises(ValueError):action("apply",changes=[{"name":"UI24","delay":200}])
            with self.assertRaises(ValueError):action("apply",changes=[{"name":"CAM 1","delay":True}])
            with self.assertRaises(ValueError):action("apply",changes=[{"name":"CAM 1","color":{"unknown":1}}])
            with self.assertRaises(ValueError):action("apply",collection="Another",changes=[{"name":"CAM 1","delay":42}])
            action("bind",name="CAM 1",ip="10.10.2.51")
            fake.active=True
            with self.assertRaisesRegex(ValueError,"antenne"):action("camera_set",name="CAM 1",group=1,pairs=[[1,1]])
            with patch.object(cal,"set_image",return_value=[[1,0,1,1,3]]) as mock:
                action("camera_set",name="CAM 1",group=1,pairs=[[1,1]],allow_live=True)
                mock.assert_called_once_with("10.10.2.51",1,[[1,1]])
            with self.assertRaises(ValueError):action("bind",name="CAM 1",ip="8.8.8.8")
            self.assertEqual(action("delete_profile",id=profile)["profiles"],[])
    def test_reset_checked_cameras_only_and_preserve_other_filters(self):
        fake=FakeOBS()
        with tempfile.TemporaryDirectory() as d,patch.object(cal,"OBS",return_value=fake):
            file=Path(d)/"cal.json"
            def action(kind,**data):return cal.execute(file,{"action":kind,"collection":"Handball",**data})
            action("configure",host="10.10.2.162")
            action("apply",changes=[{"name":"CAM 1","delay":220,"color":{"brightness":.25}},{"name":"CAM 2","delay":88,"color":{"saturation":.5}}])
            external={"filterKind":"color_filter_v2","filterName":"Filtre tiers","filterEnabled":True,"filterSettings":{"brightness":.3}}
            fake.filters["CAM 1"].append(external)
            action("bind",name="CAM 1",ip="10.10.2.51")
            r=action("reset_obs_calibration",names=["CAM 1"],kinds=["timing","color"])
            self.assertTrue(all(x["ok"] for x in r["results"]))
            after=r["results"][-1]["camera"]
            self.assertEqual(after["delay"],0)
            self.assertFalse(after["color_enabled"])
            self.assertEqual(after["color"],cal.COLOR_DEFAULTS)
            self.assertIn(external,fake.filters["CAM 1"])
            self.assertEqual(cal.camera_state(fake,cal.cameras(fake)[1])["delay"],88)
            self.assertEqual(cal.read(file)["bindings"]["Handball"]["CAM 1"],"10.10.2.51")
            fake.live=True
            with self.assertRaises(ValueError):action("reset_obs_calibration",names=["CAM 2"],kinds=["timing"],allow_live=True)
            self.assertEqual(cal.camera_state(fake,cal.cameras(fake)[1])["delay"],88)
            fake.live=False
            fake.filters["CAM 2"].clear()
            r=action("reset_obs_calibration",names=["CAM 2"],kinds=["timing","color"])
            self.assertTrue(all(x["ok"] for x in r["results"]))
            self.assertEqual(fake.filters["CAM 2"],[])

    def test_visca_reset_neutral_automatic_modes_and_safety(self):
        fake=FakeOBS()
        with tempfile.TemporaryDirectory() as d,patch.object(cal,"OBS",return_value=fake):
            file=Path(d)/"cal.json"
            def action(kind,**data):return cal.execute(file,{"action":kind,"collection":"Handball",**data})
            action("configure",host="10.10.2.162")
            action("bind",name="CAM 1",ip="10.10.2.51")
            rows={1:[[1,0,1,1,3],[2,50,800,400,-1],[3,100000,100000000,10000000,-1],[4,0,1,1,3],[5,-3,3,2,-1]],2:[[6,0,8,4,511],[7,0,1,1,3]]}
            def read(ip,group):return [r.copy() for r in rows[group]]
            def write(ip,group,pairs):
                cal.validate_image(group,rows[group],pairs)
                for ident,val in pairs:
                    next(r for r in rows[group] if r[0]==ident)[3]=val
                return read(ip,group)
            with patch.object(cal,"image_rows",side_effect=read),patch.object(cal,"set_image",side_effect=write) as set_:
                r=action("reset_visca",name="CAM 1",ip="10.10.2.51")
                self.assertTrue(all(g["ok"] for g in r["groups"].values()))
                self.assertEqual(set_.call_args_list[0].args,("10.10.2.51",1,[[1,0],[4,0],[5,0]]))
                self.assertEqual(set_.call_args_list[1].args,("10.10.2.51",2,[[6,1],[7,0]]))
                self.assertEqual(rows[1][1][3],400)
                self.assertEqual(rows[1][2][3],10000000)
                self.assertEqual(set_.call_count,2)
                action("reset_visca",name="CAM 1",ip="10.10.2.51")
                self.assertEqual(set_.call_count,2) # already neutral
                fake.live=True
                with self.assertRaises(ValueError):action("reset_visca",name="CAM 1",ip="10.10.2.51",allow_live=True)
                fake.live=False
                action("bind",name="CAM 2",ip="10.10.2.51")
                with self.assertRaisesRegex(ValueError,"plusieurs sources"):action("reset_visca",name="CAM 1",ip="10.10.2.51")
            with patch.object(cal,"image_rows",return_value=[[1,1,1,1,2]]),patch.object(cal,"set_image") as set_:
                with self.assertRaisesRegex(ValueError,"non pris en charge"):cal.reset_native_group("10.10.2.51",1)
                set_.assert_not_called()

    def test_chart_trials_and_restore(self):
        fake=FakeOBS()
        with tempfile.TemporaryDirectory() as d,patch.object(cal,"OBS",return_value=fake):
            file=Path(d)/"cal.json"
            def action(kind,**data):return cal.execute(file,{"action":kind,"collection":"Handball",**data})
            action("configure",host="10.10.2.162",password="")
            original=action("chart_snapshot",names=["CAM 1"])["snapshots"][0]
            self.assertIsNone(original["kind"])
            settings={**cal.COLOR_DEFAULTS,"brightness":.12}
            r=action("chart_apply",previous=original,settings=settings)
            self.assertEqual(r["snapshot"]["settings"],settings)
            self.assertEqual(r["snapshot"]["kind"],"color_filter_v2")
            self.assertFalse(action("chart_apply",previous=original,settings=settings)["modified"])
            restored=action("chart_restore",snapshot=original,previous=r["snapshot"])
            self.assertEqual(restored["snapshot"],original)
            self.assertEqual(len(fake.filters["CAM 1"]),1)
            fake.live=True
            with self.assertRaises(ValueError):action("chart_apply",previous=original,settings=settings,allow_live=True)
            self.assertEqual(len(fake.filters["CAM 1"]),1)

    def test_replay_duplicate_inputs_and_disabled_tap(self):
        fake=FakeOBS()
        call=fake.call
        def calls(kind,**data):
            if kind=="GetInputSettings":return {"inputSettings":{"ndi_source_name":"S21"}}
            return call(kind,**data)
        fake.call=calls
        fake.filters["CAM 1"][0]["filterEnabled"]=False
        result=cal.inventory(fake,{"profiles":{}})
        self.assertEqual(result["cameras"][0]["replay_duplicates"],["CAM 2"])
        self.assertEqual(result["cameras"][0]["replay_order"],"désactivé")
        self.assertEqual(result["cameras"][1]["replay_order"],"absent")

    def test_automatic_timing_snapshots_and_safety(self):
        fake=FakeOBS()
        # A disabled custom-named delay after the replay tap must be restored
        # exactly, including its enabled state and order.
        fake.filters["CAM 1"].append({"filterKind":"async_delay_filter","filterName":"Mon retard","filterEnabled":False,"filterSettings":{"delay_ms":80}})
        with tempfile.TemporaryDirectory() as d,patch.object(cal,"OBS",return_value=fake):
            file=Path(d)/"cal.json"
            def action(kind,**data):return cal.execute(file,{"action":kind,"collection":"Handball",**data})
            action("configure",host="10.10.2.162")
            saved=action("timing_auto_snapshot",names=["CAM 1","CAM 2"])["snapshots"]
            self.assertEqual(saved[0]["delay"],80);self.assertFalse(saved[0]["enabled"]);self.assertIsNone(saved[1]["filter"])
            r=action("timing_auto_apply",snapshots=saved,delays={"CAM 1":160,"CAM 2":0})
            self.assertFalse(r["errors"]);self.assertTrue(r["modified"]);self.assertEqual(r["cameras"][0]["delay"],160)
            self.assertEqual(r["cameras"][0]["replay_order"],"aligné")
            self.assertIsNone(r["snapshots"][1]["filter"])
            # Stale measurement must not overwrite manual changes.
            stale=action("timing_auto_apply",snapshots=saved,delays={"CAM 1":240,"CAM 2":0})
            self.assertTrue(stale["errors"]);self.assertFalse(stale["modified"])
            self.assertEqual(fake.filters["CAM 1"][0]["filterSettings"]["delay_ms"],160)
            updated=action("timing_auto_apply",snapshots=r["snapshots"],delays={"CAM 1":0,"CAM 2":90})
            self.assertFalse(updated["errors"]);self.assertIsNotNone(updated["snapshots"][1]["filter"])
            restored=action("timing_auto_restore",snapshots=saved)
            self.assertFalse(restored["errors"]);self.assertEqual(restored["snapshots"],saved)
            self.assertEqual(fake.filters["CAM 1"][1]["filterName"],"Mon retard");self.assertFalse(fake.filters["CAM 1"][1]["filterEnabled"])
            self.assertEqual(fake.filters["CAM 2"],[])
            wrong=[{**saved[0],"uuid":"other"},saved[1]]
            with self.assertRaises(ValueError):action("timing_auto_restore",snapshots=wrong)
            fake.live=True
            with self.assertRaisesRegex(ValueError,"direct"):action("timing_auto_snapshot",names=["CAM 1","CAM 2"],allow_live=True)
            denied=action("timing_auto_apply",snapshots=saved,delays={"CAM 1":120,"CAM 2":0},allow_live=True)
            self.assertFalse(denied["modified"]);self.assertTrue(denied["errors"])
            with self.assertRaisesRegex(ValueError,"direct"):action("timing_auto_restore",snapshots=saved,allow_live=True)
    def test_automatic_visca_off_air_and_binding_guard(self):
        fake=FakeOBS()
        with tempfile.TemporaryDirectory() as d,patch.object(cal,"OBS",return_value=fake):
            file=Path(d)/"cal.json"
            def action(kind,**data):return cal.execute(file,{"action":kind,"collection":"Handball","name":"CAM 1",**data})
            action("configure",host="10.10.2.162")
            action("bind",ip="10.10.2.51")
            fake.active=True  # Multiview can be the program scene, off-air.
            with patch.object(cal,"image_rows",return_value=[[5,-6,6,0,-1]]) as read,patch.object(cal,"set_image",return_value=[[5,-6,6,-2,-1]]) as write:
                r=action("camera_auto_read",ip="10.10.2.51")
                self.assertEqual(set(r["groups"]),{"1","2"})
                self.assertEqual(action("camera_auto_read",ip="10.10.2.51",group=1)["rows"],[[5,-6,6,0,-1]])
                action("camera_auto_set",ip="10.10.2.51",group=1,pairs=[[5,-2]])
                write.assert_called_once_with("10.10.2.51",1,[[5,-2]])
                for kwargs in (dict(ip="10.10.2.52",group=1),dict(ip="10.10.2.51",group=3)):
                    with self.assertRaises(ValueError):action("camera_auto_set",pairs=[[5,-2]],**kwargs)
                fake.live=True
                for kind in ("camera_auto_read","camera_auto_set"):
                    with self.assertRaisesRegex(ValueError,"direct actif"):
                        action(kind,ip="10.10.2.51",group=1,pairs=[[5,-2]],allow_live=True)
                self.assertEqual(write.call_count,1)
    def test_image_modes_and_payload(self):
        rows=[[1,0,1,0,3],[2,50,800,100,-1],[3,100000,100000000,10000000,-1],[4,0,1,0,3],[5,-3,3,0,-1]]
        self.assertEqual(cal.validate_image(1,rows,[[1,1]]),[[1,1],[2,100],[3,10000000]])
        self.assertEqual(cal.validate_image(1,rows,[[5,-2]]),[[5,-2]])
        with self.assertRaises(ValueError):cal.validate_image(1,rows,[[2,100]])
        with self.assertRaises(ValueError):cal.validate_image(1,rows,[[1,1],[5,1]])
        with self.assertRaises(ValueError):cal.validate_image(1,rows,[[1,9]])
        payload=cal.image_payload(1,[[5,-2]])
        self.assertEqual(payload[:7],bytes([129,1,126,83,1,1,5]))
        self.assertEqual(cal.nibble_int(payload[7:15]),-2)
        for ip in ("127.0.0.1","8.8.8.8","169.254.1.1","example.org"):
            with self.assertRaises(ValueError):cal.lan_ip(ip)
    def test_websocket_auth_masking_and_fragment(self):
        a,b=socket.socketpair();errors=[]
        def serve():
            try:
                f=b.makefile("rb")
                lines={}
                while True:
                    line=f.readline()
                    if line==b"\r\n":break
                    if b":" in line:
                        k,v=line.split(b":",1);lines[k.lower()]=v.strip()
                accept=base64.b64encode(hashlib.sha1(lines[b"sec-websocket-key"]+b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
                b.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: "+accept+b"\r\n\r\n")
                def send(o,op=1,fin=True):
                    raw=o if isinstance(o,bytes) else json.dumps(o).encode()
                    header=bytes([(128 if fin else 0)|op,len(raw)]) if len(raw)<126 else bytes([(128 if fin else 0)|op,126])+struct.pack("!H",len(raw))
                    b.sendall(header+raw)
                def receive():
                    first,size=f.read(2);self.assertEqual(first,129);self.assertTrue(size&128);size&=127
                    if size==126:size=struct.unpack("!H",f.read(2))[0]
                    mask=f.read(4);raw=f.read(size);return json.loads(bytes(v^mask[i%4] for i,v in enumerate(raw)))
                send({"op":0,"d":{"authentication":{"salt":"s","challenge":"c"}}})
                identify=receive()
                secret=base64.b64encode(hashlib.sha256(b"passwords").digest())
                self.assertEqual(identify["d"]["authentication"],base64.b64encode(hashlib.sha256(secret+b"c").digest()).decode())
                send({"op":2,"d":{"negotiatedRpcVersion":1}})
                req=receive()["d"]
                raw=json.dumps({"op":7,"d":{"requestId":req["requestId"],"requestStatus":{"result":True},"responseData":{"ok":123}}}).encode()
                send(raw[:40],fin=False);send(raw[40:],op=0)
                f.close()
            except Exception as exc:errors.append(exc)
            finally:b.close()
        t=threading.Thread(target=serve);t.start()
        with patch.object(cal.socket,"create_connection",return_value=a):
            with cal.OBS("10.0.0.1","password") as obs:self.assertEqual(obs.call("GetVersion"),{"ok":123})
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertFalse(errors,errors)

class ReaderMireTests(unittest.TestCase):
    def setUp(self):
        import copy
        self.now=1000
        self.mires=cal.ReaderMires()
        self.row=dict(name="Régie", kind="ubuntu", token="private", version=1,
                      options=dict(source="OBS PROGRAM", enabled=True, bandwidth="1", volume=50, muted=False),
                      extra_outputs={"1":dict(enabled=True, mode="independent", source="OBS MULTIVIEW")},
                      report=dict(seen=self.now, return_supported=True, outputs=[{"id":"0"},{"id":"1"}]))
        self.screens={"reader":self.row,"other":copy.deepcopy(self.row)}
        self.original=copy.deepcopy(self.row)
        self.media={"enabled":True,"items":[{"id":"image"}]}
        self.secondary={"1":{"enabled":True,"items":[]}}
    def start(self, output="0", mode="time", reader="reader", now=None):
        return self.mires.command(self.screens,dict(action="start",reader=reader,output=output,mode=mode),self.now if now is None else now)
    def playback(self,key="reader",now=None):
        return self.mires.playback(self.screens,key,self.screens[key],self.now if now is None else now,self.media,self.secondary)
    def test_primary_and_restore(self):
        view=self.start()
        self.assertNotIn("token",view["active"])
        self.assertFalse(view["active"]["ready"])
        opts,extra,media,secondary,path=self.playback()
        self.assertEqual(opts["source"],"SoundLive-Retour")
        self.assertFalse(media["enabled"])
        self.assertEqual(extra,self.original["extra_outputs"])
        self.assertEqual(secondary,self.secondary)
        self.assertEqual(self.row,self.original)
        self.assertIsNone(self.playback("other")[-1])
        token=path.split("/")[-1]
        self.assertEqual(self.mires.view(self.screens,token,self.now,True)["mode"],"time")
        self.assertTrue(self.mires.public(self.screens,self.now)["active"]["ready"])
        self.assertIsNone(self.mires.view(self.screens,"0"*48,self.now))
        self.start(mode="time-slow")
        self.assertEqual(path,self.playback()[-1])
        self.assertEqual(self.mires.view(self.screens,token,self.now)["mode"],"time-slow")
        self.start(mode="color")
        self.assertEqual(path,self.playback()[-1])
        self.assertEqual(self.mires.view(self.screens,token,self.now)["mode"],"color")
        self.mires.command(self.screens,{"action":"stop"},self.now)
        self.assertEqual(self.playback(),(self.row["options"],self.row["extra_outputs"],self.media,self.secondary,None))
        self.assertIsNone(self.mires.view(self.screens,token,self.now))
    def test_secondary(self):
        self.row["extra_outputs"]["1"]["mode"]="same"
        with self.assertRaisesRegex(ValueError,"miroir"): self.start()
        self.start(output="1",mode="gray")
        opts,extra,media,secondary,path=self.playback()
        self.assertEqual(opts,self.row["options"])
        self.assertEqual(extra["1"]["mode"],"independent")
        self.assertEqual(extra["1"]["source"],"SoundLive-Retour")
        self.assertEqual(media,self.media)
        self.assertNotIn("1",secondary)
        self.assertEqual(self.row["extra_outputs"]["1"]["mode"],"same")
        self.assertIsNotNone(path)
    def test_expiry_and_config_change(self):
        self.start()
        token=self.playback()[-1].split("/")[-1]
        self.assertIsNone(self.mires.view(self.screens,token,self.now+900))
        self.assertIsNone(self.playback()[-1])
        self.start()
        self.row["options"]["source"]="NEW PROGRAM"
        self.assertIsNone(self.playback()[-1])
        self.assertEqual(self.playback()[0]["source"],"NEW PROGRAM")
    def test_bad_targets_and_switch(self):
        self.row["report"]["return_supported"]=False
        with self.assertRaisesRegex(ValueError,"indisponible"):self.start()
        self.row["report"]["return_supported"]=True
        with self.assertRaisesRegex(ValueError,"Hors ligne"):self.start(now=self.now+12)
        self.row["extra_outputs"]["1"]["source"]="SoundLive-Retour"
        with self.assertRaisesRegex(ValueError,"déjà"):self.start()
        self.row["extra_outputs"]["1"]["source"]="OBS MULTIVIEW"
        self.start()
        first=self.playback()[-1]
        self.start(reader="other")
        self.assertIsNone(self.playback()[-1])
        self.assertNotEqual(first,self.playback("other")[-1])
    def test_standalone_page(self):
        html=cal.reader_mire_page(Path(__file__).resolve().parents[1]).decode()
        self.assertIn("function patternBits",html)
        self.assertIn("STEP_MS=40",html)
        self.assertIn("SLOW_STEP_MS=120",html)
        self.assertIn("time-slow",html)
        self.assertIn("location.pathname",html)
        self.assertNotIn("__SOUNDLIVE_PATTERN__",html)
        self.assertNotIn('src="/',html)

class ClapTests(unittest.TestCase):
    def test_clap_pairing_positive_negative_and_ambiguity(self):
        audio=[1200.,2940.,5330.,7110.,10280.]
        for delta in (160,-80):
            video=[v+delta for v in audio]
            r=cal.match_clap_events(audio,{1:video},25)
            self.assertEqual(r["delta"],delta)
            self.assertEqual(r["count"],5)
        with self.assertRaises(ValueError):
            cal.match_clap_events(audio[:3],{1:audio},25)
        with self.assertRaisesRegex(ValueError,"Plusieurs"):
            cal.match_clap_events(audio,{1:[v+100 for v in audio],-1:[v-400 for v in audio]},25)

    def test_closed_polarity_and_flat_region(self):
        events=[2,3.8,6.1,7.8,10.6]
        w,h,fps=32,24,25
        for invert in (False,True):
            frames=b"".join(bytes([((20 if any(t-.6<=i/fps<t for t in events) else 220) if not invert else (220 if any(t-.6<=i/fps<t for t in events) else 20))])*(w*h)
                            for i in range(13*fps))
            clip={"frames":frames,"w":w,"h":h,"fps":fps,"count":13*fps}
            peaks=[.0]*(13*200)
            for t in events:
                peaks[round((t-.16)*200)]=.8
            audio=cal.clap_audio_events(peaks)
            video=cal.clap_video_events(clip,[.2,.2,.6,.6])
            self.assertEqual(list(video),[-1 if invert else 1])
            r=cal.match_clap_events(audio,video,25)
            self.assertEqual(r["count"],5)
            self.assertLessEqual(abs(r["delta"]-160),40)
            with self.assertRaises(ValueError):
                cal.clap_video_events(clip,[0,0,.01,.01])

    def test_measured_offset_requires_unchanged_source_and_off_air(self):
        fake=FakeOBS()
        with tempfile.TemporaryDirectory() as directory,patch.object(cal,"OBS",return_value=fake):
            file=Path(directory)/"state.json"
            cal.execute(file,{"action":"configure","host":"10.10.2.162"})
            req={"action":"audio_set","collection":"Handball","name":"UI24","offset":120,"expected_offset":0}
            self.assertEqual(cal.execute(file,req)["offset"],120)
            with self.assertRaisesRegex(ValueError,"modifié"):
                cal.execute(file,{**req,"offset":160})
            fake.live=True
            with self.assertRaisesRegex(ValueError,"direct actif"):
                cal.execute(file,{**req,"expected_offset":120,"allow_live":True})
            self.assertEqual(fake.audio,120)

    @unittest.skipUnless(cal.shutil.which("ffmpeg") and cal.shutil.which("ffprobe"),"FFmpeg absent")
    def test_real_muxed_clap(self):
        # A true MKV with audio transients 160 ms before recorded image changes.
        import subprocess
        from array import array
        w,h,fps=96,54,25
        times=[2.,3.8,6.1,7.8,10.6]
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)
            (p/"v.raw").write_bytes(b"".join(bytes([20 if any(t-.6<=i/fps<t for t in times) else 220])*(w*h) for i in range(13*fps)))
            samples=array("h",[0]*(13*16000))
            for t in times:
                start=round((t-.16)*16000);samples[start:start+160]=array("h",[18000]*160)
            (p/"a.raw").write_bytes(samples.tobytes())
            file=p/"test.mkv"
            subprocess.run(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","gray","-s",f"{w}x{h}","-r",str(fps),"-i",str(p/"v.raw"),"-f","s16le","-ar","16000","-ac","1","-i",str(p/"a.raw"),"-c:v","ffv1","-c:a","pcm_s16le",str(file)],check=True,timeout=20)
            with file.open("rb") as stream:
                prepared=cal.prepare_clap(stream,file.stat().st_size,1)
            try:
                self.assertEqual(prepared["fps"],25)
                self.assertTrue(prepared["image"].startswith("data:image/png;base64,"))
                result=cal.analyze_clap(prepared["token"],[.2,.2,.4,.4])
                self.assertEqual(result["count"],5)
                self.assertLessEqual(abs(result["delta"]-160),40)
            finally:
                cal._expire_clap(prepared["token"])
            with self.assertRaises(ValueError):
                cal.analyze_clap(prepared["token"],[.2,.2,.4,.4])

if __name__=="__main__":unittest.main()
