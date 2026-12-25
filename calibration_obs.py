"""Authenticated LAN camera calibration using the existing OBS sources and VISCA.
No NDI receiver, no OBS agent, no third-party Python dependency.
"""
import base64
from array import array
import shutil
import statistics
import subprocess
import tempfile
import zlib
import hashlib
import ipaddress
import json
import math
import os
import secrets
import socket
import struct
import threading
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import production_obs

LOCK = threading.RLock()
LAN = tuple(ipaddress.IPv4Network(x) for x in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
DELAY_KIND = "async_delay_filter"
COLOR_NAME = "SoundLive · Harmonisation"
COLOR_KINDS = ("color_filter_v2", "color_filter")
MAX_CAMERAS = 16
MAX_FRAME = 4 * 1024 * 1024
COLOR_DEFAULTS = {"gamma": 0.0, "contrast": 0.0, "brightness": 0.0, "saturation": 0.0,
                  "hue_shift": 0.0, "color_multiply": 0xffffff, "color_add": 0}
COLOR_LIMITS = {"gamma": (-3, 3), "contrast": (-2, 2), "brightness": (-1, 1),
                "saturation": (-1, 5), "hue_shift": (-180, 180)}
IMAGE_IDS = {1: {1, 2, 3, 4, 5, 12}, 2: {6, 7}, 3: {8, 9, 10, 11}}


def lan_ip(value):
    if not isinstance(value, str):
        raise ValueError("Adresse IPv4 privée requise.")
    try:
        addr = ipaddress.IPv4Address(value.strip())
    except ValueError as exc:
        raise ValueError("Adresse IPv4 privée requise.") from exc
    if not any(addr in net for net in LAN):
        raise ValueError("Utilise une adresse IPv4 du réseau local.")
    return str(addr)


def text(value, maximum=180):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or not value.isprintable():
        raise ValueError("Nom invalide.")
    return value.strip()


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("Valeur hors limites.")
    return value


def color_settings(values):
    if not isinstance(values, dict) or not values or set(values) - COLOR_DEFAULTS.keys():
        raise ValueError("Correction couleur invalide.")
    out = {}
    for key, v in values.items():
        if key in COLOR_LIMITS:
            lo, hi = COLOR_LIMITS[key]
            if type(v) not in (int, float) or not math.isfinite(v) or not lo <= v <= hi:
                raise ValueError("Correction couleur hors limites.")
            out[key] = round(v, 4)
        else:
            out[key] = integer(v, 0, 0xffffff)
    return out

# Analyse d'un court enregistrement réel OBS : les deux pistes utilisent
# les PTS du même conteneur. Aucun timestamp HTTP ou compteur NDI comparé.
CLAP_MAX_BYTES = 128 * 1024 * 1024
CLAP_MAX_SECONDS = 35
CLAP_RATE = 16000
CLAP_HOP = 80  # 5 ms
_CLAP_LOCK = threading.Lock()
_CLAP_DECODE = threading.Lock()
_CLAP_CLIPS = {}


def _clap_exec(args, timeout=35):
    try:
        r = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Échec du décodage FFmpeg. Vérifie son installation et la durée du fichier.") from exc
    if r.returncode:
        raise ValueError("Enregistrement illisible ou piste audio absente. Utilise un fichier MKV/MP4 OBS finalisé.")
    return r.stdout


def _clap_png(frame, w, h):
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data) & 0xffffffff)
    rows = b"".join(b"\0" + frame[y*w:(y+1)*w] for y in range(h))
    return "data:image/png;base64," + base64.b64encode(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w,h,8,0,0,0,0))
        + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")).decode("ascii")


def _clap_decode(path, fmt, track):
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise ValueError("FFmpeg et FFprobe sont nécessaires sur le PC Régie (Ubuntu : sudo apt install ffmpeg).")
    src = ["-protocol_whitelist", "file,pipe", "-f", fmt]
    try:
        probe = json.loads(_clap_exec([ffprobe,"-v","error",*src,"-show_streams","-show_format","-of","json",str(path)]))
        duration = float(probe["format"]["duration"])
        videos = [x for x in probe["streams"] if x.get("codec_type") == "video"]
        audios = [x for x in probe["streams"] if x.get("codec_type") == "audio"]
        video = videos[0]
        num, den = map(int, video["avg_frame_rate"].split("/"))
        fps = round(num/den)
        vw, vh = int(video["width"]), int(video["height"])
        if not math.isfinite(duration) or not 4 <= duration <= CLAP_MAX_SECONDS:
            raise ValueError("Enregistre un test de 4 à 35 secondes (5 claps espacés).")
        if not 0 <= track < len(audios):
            raise ValueError(f"Piste audio absente : {len(audios)} piste(s) disponible(s).")
        if not (20 <= fps <= 60 and 16 <= vw <= 4096 and 16 <= vh <= 4096):
            raise ValueError("Utilise un enregistrement OBS de 20 à 60 images/s, au maximum 4K.")
    except (KeyError, IndexError, TypeError, ZeroDivisionError, json.JSONDecodeError) as exc:
        raise ValueError("Métadonnées de l’enregistrement OBS invalides.") from exc
    # Retain aspect ratio and a bounded image size. fps/start_time and
    # aresample/first_pts share the same -copyts -start_at_zero origin.
    w, h = max(16, round(320 * vw / max(vw,vh))), max(16, round(320 * vh / max(vw,vh)))
    common = [ffmpeg,"-v","error","-nostdin","-threads","2","-filter_threads","1",
              "-copyts","-start_at_zero",*src,"-i",str(path)]
    limit = str(CLAP_MAX_SECONDS)
    frames = _clap_exec(common+["-map","0:v:0","-an","-sn","-dn","-vf",
        f"fps={fps}:start_time=0,scale={w}:{h},format=gray","-t",limit,"-f","rawvideo","pipe:1"])
    pcm = _clap_exec(common+["-map",f"0:a:{track}","-vn","-sn","-dn","-af",
        f"aresample={CLAP_RATE}:async=1:first_pts=0","-ac","2","-t",limit,"-f","s16le","pipe:1"])
    count = len(frames)//(w*h)
    if count < fps*4 or len(frames) != count*w*h or count > fps*(CLAP_MAX_SECONDS+1):
        raise ValueError("Images de test insuffisantes.")
    samples = array("h")
    samples.frombytes(pcm)
    if struct.pack("=H",1) != b"\x01\x00":
        samples.byteswap()
    # Stereo peak; avoid a downmix cancelling out a transient.
    hop = CLAP_HOP*2
    peaks = [max(abs(v) for v in samples[i:i+hop])/32768
             for i in range(0,len(samples)-hop+1,hop)]
    if not peaks or len(peaks) > (CLAP_MAX_SECONDS+1)*200:
        raise ValueError("Piste audio de test invalide.")
    return {"frames":frames,"w":w,"h":h,"fps":fps,"count":count,"peaks":peaks,
            "duration":duration,"track":track+1}


def _expire_clap(token):
    with _CLAP_LOCK:
        _CLAP_CLIPS.pop(token,None)


def prepare_clap(stream, length, track):
    """Bounded temporary upload; never keep the recording on disk."""
    integer(length, 16, CLAP_MAX_BYTES)
    track=integer(track,1,8)-1
    if not _CLAP_DECODE.acquire(blocking=False):
        raise ValueError("Une analyse de fichier est déjà en cours.")
    try:
        with tempfile.TemporaryDirectory(prefix="soundlive-clap-") as directory:
            path=Path(directory)/"clap"
            head=stream.read(min(length,16))
            if len(head)!=min(length,16):
                raise ValueError("Fichier incomplet.")
            if head.startswith(b"\x1a\x45\xdf\xa3"):
                fmt="matroska"
            elif head[4:8]==b"ftyp":
                fmt="mov"
            else:
                raise ValueError("Utilise un enregistrement OBS MKV ou MP4.")
            with path.open("wb") as file:
                file.write(head)
                left=length-len(head)
                while left:
                    block=stream.read(min(left,1024*1024))
                    if not block:
                        raise ValueError("Fichier incomplet.")
                    file.write(block)
                    left-=len(block)
            clip=_clap_decode(path,fmt,track)
        # One clip at a time; a new import replaces the old one.
        token=secrets.token_urlsafe(24)
        with _CLAP_LOCK:
            _CLAP_CLIPS.clear()
            _CLAP_CLIPS[token]=clip
        timer=threading.Timer(600,_expire_clap,args=(token,))
        timer.daemon=True
        timer.start()
        size=clip["w"]*clip["h"]
        idx=min(clip["count"]-1,round(.5*clip["fps"]))
        preview=_clap_png(clip["frames"][idx*size:(idx+1)*size],clip["w"],clip["h"])
        return {"token":token,"image":preview,"width":clip["w"],"height":clip["h"],
                "fps":clip["fps"],"duration":round(clip["duration"],2),"track":clip["track"]}
    finally:
        _CLAP_DECODE.release()


def clap_audio_events(peaks):
    if not peaks:
        return []
    noise=statistics.median(peaks)
    high=max(.012, noise*5, max(peaks)*.16)
    events=[]
    i=2
    while i<len(peaks):
        if peaks[i]>=high and peaks[i]>=max(noise*3, min(peaks[max(0,i-10):i])*3):
            # Use onset (not the loudest sample, which may be an echo).
            start=i
            while start>max(0,i-6) and peaks[start-1]>=max(.006,noise*2,high*.3):
                start-=1
            events.append(start*5.)
            i+=70  # ignore the rest of the same clap/echo for 350 ms
        else:
            i+=1
    return events


def clap_video_events(clip, rect):
    if not isinstance(rect,list) or len(rect)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in rect):
        raise ValueError("Délimite la zone du clap.")
    w,h,fps=clip["w"],clip["h"],clip["fps"]
    x0,y0,x1,y1=rect
    x0,x1=sorted((int(x0*w),int(x1*w)))
    y0,y1=sorted((int(y0*h),int(y1*h)))
    if x1-x0<3 or y1-y0<3:
        raise ValueError("Zone du clap trop petite : rapproche le clap de la caméra.")
    # Sample the small area occupied by the tip of the closed clapper.
    size=w*h; raw=clip["frames"]; values=[]
    for n in range(clip["count"]):
        base=n*size
        total=sum(sum(raw[base+y*w+x0:base+y*w+x1]) for y in range(y0,y1))
        values.append(total/((x1-x0)*(y1-y0)))
    if max(values)-min(values)<35:
        raise ValueError("Contraste du clap insuffisant : choisis une zone noire/blanche qui change à la fermeture.")
    # The first second must show the CLOSED bar. This determines polarity so
    # a regularly timed opening cannot be mistaken for the audible closure.
    ordered=sorted(values)
    lo,hi=ordered[len(ordered)//10],ordered[len(ordered)*9//10]
    initial=values[:max(3,round(fps*.6))]
    baseline=statistics.median(initial)
    if hi-lo<35 or max(initial)-min(initial)>max(15,(hi-lo)*.25):
        raise ValueError("Garde le clap fermé et immobile pendant la première seconde et délimite la barre mobile.")
    if abs(baseline-hi)<=(hi-lo)*.25:
        sign=1
    elif abs(baseline-lo)<=(hi-lo)*.25:
        sign=-1
    else:
        raise ValueError("État fermé du clap non reconnu. Recadre la zone contrastée.")
    jumps=[values[i]-values[i-1] for i in range(1,len(values))]
    threshold=max(13,statistics.median(abs(v) for v in jumps)*7,(hi-lo)*.22)
    result={sign:[]}
    for sign in result:
        i=0
        while i<len(jumps):
            if sign*jumps[i]<threshold:
                i+=1; continue
            end=min(len(jumps), i+max(2,round(fps*.15)))
            best=max(range(i,end), key=lambda j:sign*jumps[j])
            result[sign].append((best+.5)*1000/fps)
            i=best+max(1,round(fps*.35))
    return result


def match_clap_events(audio, video_by_sign, fps):
    # At least 4 repeated, consistently matched impulses; reject ambiguous
    # periodic matches instead of guessing. Positive = audio precedes video.
    if not 4<=len(audio)<=15:
        raise ValueError("Détection audio insuffisante ou bruit excessif. Fais 5 claps nets, espacés irrégulièrement.")
    tol=max(35,1000/fps*1.25)
    solutions=[]
    for sign,video in video_by_sign.items():
        if not 4<=len(video)<=20:
            continue
        for a in audio:
            for v in video:
                shift=v-a
                if abs(shift)>2000:
                    continue
                pairs=[]; used=set()
                for ai in audio:
                    candidates=[(abs(vi-ai-shift),j,vi) for j,vi in enumerate(video) if j not in used]
                    if not candidates:
                        break
                    error,j,vi=min(candidates)
                    if error<=tol:
                        pairs.append((ai,vi)); used.add(j)
                if len(pairs)<4 or len(pairs)<math.ceil(max(len(audio),min(len(video),len(audio)+1))*.7):
                    continue
                diffs=[v-a for a,v in pairs]; med=statistics.median(diffs)
                spread=max(abs(d-med) for d in diffs)
                if spread<=tol:
                    solutions.append((len(pairs),spread,med,pairs,sign))
    if not solutions:
        raise ValueError("Claps non concordants entre audio et vidéo. Vérifie la piste, la zone et le cadrage.")
    best=sorted(solutions,key=lambda s:(-s[0],s[1],abs(s[2])))[0]
    if any(s[0]>=best[0] and abs(s[2]-best[2])>tol*1.5 and s[1]<=best[1]+1000/fps
           for s in solutions):
        raise ValueError("Plusieurs décalages possibles. Recommence avec des intervalles irréguliers entre les claps.")
    count,spread,med,pairs,_=best
    error=math.ceil(500/fps+5+spread)
    return {"delta":round(med),"uncertainty":error,"count":count,
            "pairs":[{"audio":round(a),"video":round(v),"delta":round(v-a)} for a,v in pairs]}


def analyze_clap(token, rect):
    if not isinstance(token,str) or len(token)>64:
        raise ValueError("Import invalide.")
    with _CLAP_LOCK:
        clip=_CLAP_CLIPS.get(token)
    if clip is None:
        raise ValueError("Import expiré. Sélectionne à nouveau l’enregistrement.")
    audio=clap_audio_events(clip["peaks"])
    video=clap_video_events(clip,rect)
    return match_clap_events(audio,video,clip["fps"])


class OBS:
    """Small bounded, masked WebSocket v5 client. Only private IPv4:4455."""
    def __init__(self, host, password):
        self.socket = socket.create_connection((lan_ip(host), 4455), timeout=3)
        self.socket.settimeout(4)
        self.file = self.socket.makefile("rb")
        try:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            request = (f"GET / HTTP/1.1\r\nHost: {host}:4455\r\nUpgrade: websocket\r\n"
                       f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
            self.socket.sendall(request.encode("ascii"))
            status = self.file.readline(2048)
            headers = {}
            total = len(status)
            while True:
                line = self.file.readline(2048)
                total += len(line)
                if not line or total > 8192:
                    raise ValueError("Réponse WebSocket OBS invalide.")
                if line == b"\r\n":
                    break
                name, sep, value = line.partition(b":")
                if not sep:
                    raise ValueError("En-tête WebSocket invalide.")
                headers[name.strip().lower()] = value.strip()
            accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
            if not status.startswith(b"HTTP/1.1 101 ") or headers.get(b"sec-websocket-accept") != accept:
                raise ValueError("Le serveur WebSocket OBS ne répond pas sur le port 4455.")
            hello = self.receive()
            if hello.get("op") != 0:
                raise ValueError("Protocole OBS WebSocket 5 requis.")
            auth = hello["d"].get("authentication")
            identify = {"rpcVersion": 1, "eventSubscriptions": 0}
            if auth:
                secret = base64.b64encode(hashlib.sha256((password + auth["salt"]).encode()).digest()).decode()
                identify["authentication"] = base64.b64encode(hashlib.sha256((secret + auth["challenge"]).encode()).digest()).decode()
            self.send({"op": 1, "d": identify})
            if self.receive().get("op") != 2:
                raise ValueError("Mot de passe WebSocket OBS incorrect.")
        except Exception:
            self.close()
            raise

    def close(self):
        try:
            self.file.close()
        finally:
            self.socket.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def exact(self, count):
        data = self.file.read(count)
        if len(data) != count:
            raise OSError("Connexion OBS interrompue (vérifie le mot de passe).")
        return data

    def frame(self, opcode, data):
        mask = os.urandom(4)
        size = len(data)
        header = bytes((0x80 | opcode, 0x80 | (size if size < 126 else 126 if size < 65536 else 127)))
        if size >= 126:
            header += struct.pack("!H" if size < 65536 else "!Q", size)
        masked = bytes(v ^ mask[i % 4] for i, v in enumerate(data))
        self.socket.sendall(header + mask + masked)

    def send(self, value):
        self.frame(1, json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())

    def receive(self):
        parts = bytearray()
        started = False
        for _ in range(128):
            a, b = self.exact(2)
            if a & 0x70 or b & 0x80:
                raise ValueError("Trame WebSocket OBS invalide.")
            opcode, size, fin = a & 15, b & 127, bool(a & 128)
            if size == 126:
                size = struct.unpack("!H", self.exact(2))[0]
            elif size == 127:
                size = struct.unpack("!Q", self.exact(8))[0]
            if size > MAX_FRAME or len(parts) + size > MAX_FRAME or (opcode >= 8 and (size > 125 or not fin)):
                raise ValueError("Réponse OBS trop volumineuse.")
            data = self.exact(size)
            if opcode == 8:
                raise OSError("Connexion OBS fermée (vérifie le mot de passe).")
            if opcode == 9:
                self.frame(10, data)
                continue
            if opcode == 10:
                continue
            if opcode == 1 and not started:
                started = True
            elif opcode != 0 or not started:
                raise ValueError("Trame OBS inattendue.")
            parts.extend(data)
            if fin:
                obj = json.loads(parts.decode())
                if not isinstance(obj, dict):
                    raise ValueError("Réponse OBS invalide.")
                return obj
        raise ValueError("Réponse OBS incomplète.")

    def call(self, kind, **data):
        req = secrets.token_hex(8)
        self.send({"op": 6, "d": {"requestType": kind, "requestId": req, "requestData": data}})
        for _ in range(16):
            reply = self.receive()
            d = reply.get("d", {})
            if reply.get("op") != 7 or d.get("requestId") != req:
                continue
            status = d.get("requestStatus", {})
            if not status.get("result"):
                raise ValueError(f"{kind} : {str(status.get('comment') or status.get('code'))[:200]}")
            return d.get("responseData") or {}
        raise ValueError("Réponse OBS non confirmée.")


def read(path):
    if not path.exists():
        return {"host": "", "password": "", "bindings": {}, "profiles": {}, "audio": {}}
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or not isinstance(state.get("bindings"), dict) or not isinstance(state.get("profiles"), dict):
        raise ValueError("Configuration calibration invalide.")
    return state


def public(state, replay_host=""):
    return {"host": state.get("host") or replay_host, "configured": bool(state.get("host")),
            "password_saved": bool(state.get("password")), "bindings": state.get("bindings", {}),
            "profiles": [{"id": k, "name": v["name"], "collection": v["collection"], "count": len(v["cameras"])}
                         for k, v in state["profiles"].items()]}


def collection(obs):
    return obs.call("GetSceneCollectionList").get("currentSceneCollectionName", "")


def current(obs, expected):
    if not expected or collection(obs) != expected:
        raise ValueError("La collection OBS a changé. Actualise les caméras.")


def running(obs):
    return bool(obs.call("GetStreamStatus").get("outputActive") or obs.call("GetRecordStatus").get("outputActive"))


def guard(obs, allow_live):
    if allow_live is not True and running(obs):
        raise ValueError("Enregistrement ou direct actif. Autorise explicitement la correction à l’antenne.")


def camera_kind(kind):
    k = str(kind).lower()
    return (k.startswith(("ndi_source", "dshow_input", "v4l2_input", "av_capture_input", "decklink-input",
                          "decklink_input", "aja_source", "capture_card", "blackmagic", "obs_ndi", "distroav"))
            or k in ("ffmpeg_source", "vlc_source"))


def inputs(obs):
    all_inputs = obs.call("GetInputList").get("inputs", [])
    return [{"name": r["inputName"], "uuid": r.get("inputUuid", ""), "kind": r.get("inputKind", "")}
            for r in all_inputs if isinstance(r.get("inputName"), str)]


def cameras(obs):
    return [r for r in inputs(obs) if camera_kind(r["kind"])][:MAX_CAMERAS]


def choose(rows, names):
    if not isinstance(names, list) or not 1 <= len(names) <= MAX_CAMERAS or any(not isinstance(n, str) for n in names) or len(set(names)) != len(names):
        raise ValueError("Sélectionne les caméras.")
    entries = {r["name"]: r for r in rows}
    if any(n not in entries for n in names):
        raise ValueError("Une source n’est plus disponible. Actualise la liste.")
    return [entries[n] for n in names]


def filters(obs, name):
    rows = obs.call("GetSourceFilterList", sourceName=name).get("filters", [])
    ds = [x for x in rows if x.get("filterKind") == DELAY_KIND]
    cs = [x for x in rows if x.get("filterName") == COLOR_NAME and x.get("filterKind") in COLOR_KINDS]
    if len(ds) > 1:
        raise ValueError("Plusieurs filtres de retard existent : conserve un seul filtre par source.")
    if any(x.get("filterName") == COLOR_NAME and x.get("filterKind") not in COLOR_KINDS for x in rows):
        raise ValueError("Nom du filtre SoundLive déjà utilisé.")
    return (ds[0] if ds else None, cs[0] if cs else None)


def replay_filter_order(obs, name, fix=False):
    """OBS enumerates asynchronous filters in actual frame-processing order.
    If the existing SoundLive local tap precedes a newly created delay, move
    only that delay before the tap. The tap remains on the existing source.
    """
    rows = obs.call("GetSourceFilterList", sourceName=name).get("filters", [])
    taps = [r for r in rows if r.get("filterKind") == "soundlive_local_camera_tap"]
    delays = [r for r in rows if r.get("filterKind") == DELAY_KIND and r.get("filterEnabled")]
    if not taps:
        return "absent"
    if not any(t.get("filterEnabled") for t in taps):
        return "désactivé"
    if not delays:
        return "sans retard"
    tap, delay = taps[0], delays[0]
    if delay.get("filterIndex", -1) < tap.get("filterIndex", -1):
        return "aligné"
    if fix:
        obs.call("SetSourceFilterIndex", sourceName=name, filterName=delay["filterName"],
                 filterIndex=tap["filterIndex"])
        if replay_filter_order(obs, name) != "aligné":
            raise ValueError("Ordre du retard et de la capture Replay non confirmé.")
        return "aligné"
    return "à aligner"


def camera_state(obs, row):
    delay, color = filters(obs, row["name"])
    ds = delay.get("filterSettings", {}) if delay else {}
    cs = color.get("filterSettings", {}) if color else {}
    actual = int(ds.get("delay_ms", 0))
    return {**row, "delay": actual, "delay_enabled": bool(delay and delay.get("filterEnabled")),
            "color_enabled": bool(color and color.get("filterEnabled")),
            "color_kind": color.get("filterKind") if color else "",
            "replay_order": replay_filter_order(obs, row["name"]),
            "color": {k: cs.get(k, v) if k not in ("color_add", "color_multiply") else int(cs.get(k, v)) & 0xffffff
                      for k, v in COLOR_DEFAULTS.items()}}


def inventory(obs, state):
    name = collection(obs)
    rows = cameras(obs)
    result = []
    for row in rows:
        try:
            result.append(camera_state(obs, row))
        except ValueError as exc:
            result.append({**row, "error": str(exc)})
    # Multiple OBS inputs can subscribe to the very same NDI sender.
    # The Replay plugin selects one of them; an aligned filter on another
    # input does not establish that the Replay track is aligned.
    by_ndi = {}
    for item in result:
        if item.get("kind","").startswith("ndi_source"):
            try:
                settings=obs.call("GetInputSettings",inputName=item["name"]).get("inputSettings",{})
                ndi=settings.get("ndi_source_name")
                if isinstance(ndi,str) and ndi.strip():
                    item["ndi_name"]=ndi.strip()
                    by_ndi.setdefault(ndi.strip(),[]).append(item)
            except (ValueError,OSError):
                pass
    for group in by_ndi.values():
        if len(group)>1:
            for item in group:
                item["replay_duplicates"]=[r["name"] for r in group if r is not item]
    audio = inputs(obs)
    current(obs, name)
    return {"collection": name, "cameras": result, "audio": audio, "live": running(obs),
            **public(state)}


def set_filter(obs, source, kind, name, existing, values):
    if existing is None:
        obs.call("CreateSourceFilter", sourceName=source, filterName=name, filterKind=kind, filterSettings=values)
    else:
        name = existing["filterName"]
        obs.call("SetSourceFilterSettings", sourceName=source, filterName=name, filterSettings=values, overlay=True)
    obs.call("SetSourceFilterEnabled", sourceName=source, filterName=name, filterEnabled=True)


def apply_obs(obs, row, delay=None, color=None):
    d, c = filters(obs, row["name"])
    if color is not None:
        kinds = obs.call("GetSourceFilterKindList").get("sourceFilterKinds", [])
        kind = c["filterKind"] if c else next((k for k in COLOR_KINDS if k in kinds), None)
        if kind is None or (kind == "color_filter" and set(color).intersection(("color_multiply", "color_add"))):
            raise ValueError("Filtre Correction colorimétrique OBS récent requis.")
    if delay is not None:
        set_filter(obs, row["name"], DELAY_KIND, "Retard vidéo (asynchrone)", d, {"delay_ms": delay})
        replay_filter_order(obs, row["name"], fix=True)
    if color is not None:
        set_filter(obs, row["name"], kind, COLOR_NAME, c, color)
    actual = camera_state(obs, row)
    if delay is not None and (not actual["delay_enabled"] or actual["delay"] != delay):
        raise ValueError("Retard vidéo non confirmé par OBS.")
    if color is not None and (not actual["color_enabled"] or any(abs(actual["color"][k]-v) > .0002 for k, v in color.items())):
        raise ValueError("Correction couleur non confirmée par OBS.")
    return actual


def color_snapshot(obs, row):
    _, color = filters(obs, row["name"])
    values = color.get("filterSettings", {}) if color else {}
    return {"name":row["name"], "uuid":row["uuid"],
            "kind":color.get("filterKind") if color else None,
            "enabled":bool(color and color.get("filterEnabled")),
            "settings":{k:round(values.get(k,v),4) if k in COLOR_LIMITS else int(values.get(k,v)) & 0xffffff
                        for k,v in COLOR_DEFAULTS.items()}}


def checked_color_snapshot(value, row):
    if (not isinstance(value,dict) or set(value)!={"name","uuid","kind","enabled","settings"}
        or value["name"]!=row["name"] or value["uuid"]!=row["uuid"]
        or value["kind"] not in (None,"color_filter_v2") or type(value["enabled"]) is not bool):
        raise ValueError("Instantané couleur OBS invalide ou filtre ancien non compatible.")
    if set(color_settings(value["settings"]))!=set(COLOR_DEFAULTS):
        raise ValueError("Instantané couleur incomplet.")
    if value["kind"] is None and (value["enabled"] or value["settings"]!=COLOR_DEFAULTS):
        raise ValueError("Instantané de filtre absent invalide.")


def auto_chart(obs, expected, rows, data):
    action=data["action"]
    guard(obs,False)
    if action=="chart_snapshot":
        selected=choose(rows,data.get("names"))
        return {"snapshots":[color_snapshot(obs,r) for r in selected]}
    previous=data.get("previous")
    if not isinstance(previous,dict):
        raise ValueError("Instantané précédent manquant.")
    row=choose(rows,[previous.get("name")])[0]
    checked_color_snapshot(previous,row)
    if color_snapshot(obs,row)!=previous:
        return {"errors":["Le filtre OBS a été modifié ailleurs. Correction arrêtée."],"modified":False}
    current(obs,expected)
    guard(obs,False)
    if action=="chart_apply":
        settings=color_settings(data.get("settings"))
        if set(settings)!=set(COLOR_DEFAULTS):
            raise ValueError("Correction couleur incomplète.")
        apply_obs(obs,row,color=settings)
    else:
        target=data.get("snapshot")
        checked_color_snapshot(target,row)
        _,color=filters(obs,row["name"])
        if target["kind"] is None:
            if color:
                obs.call("RemoveSourceFilter",sourceName=row["name"],filterName=COLOR_NAME)
        else:
            if not color or color["filterKind"]!=target["kind"]:
                raise ValueError("Filtre d’origine supprimé ou remplacé.")
            obs.call("SetSourceFilterSettings",sourceName=row["name"],filterName=COLOR_NAME,
                     filterSettings=target["settings"],overlay=True)
            obs.call("SetSourceFilterEnabled",sourceName=row["name"],filterName=COLOR_NAME,filterEnabled=target["enabled"])
        if color_snapshot(obs,row)!=target:
            raise ValueError("Restauration couleur non confirmée par OBS.")
    return {"snapshot":color_snapshot(obs,row),"cameras":[camera_state(obs,row)],"modified":True}


def timing_snapshot(obs, row):
    delay, _ = filters(obs, row["name"])
    return {"name":row["name"],"uuid":row["uuid"],"filter":delay["filterName"] if delay else None,
            "delay":int(delay.get("filterSettings",{}).get("delay_ms",0)) if delay else 0,
            "enabled":bool(delay and delay.get("filterEnabled")),
            "index":int(delay["filterIndex"]) if delay else None}


def checked_timing_snapshots(rows, values):
    if not isinstance(values,list) or not 2<=len(values)<=8 or any(not isinstance(v,dict) for v in values):
        raise ValueError("Instantanés de synchronisation invalides.")
    selected=choose(rows,[v.get("name") for v in values])
    for row,value in zip(selected,values):
        if set(value)!={"name","uuid","filter","delay","enabled","index"} or value["uuid"]!=row["uuid"] or type(value["enabled"]) is not bool:
            raise ValueError("Identité OBS ou instantané modifié.")
        integer(value["delay"],0,20000)
        if value["filter"] is None:
            if value["index"] is not None or value["enabled"] or value["delay"]!=0:
                raise ValueError("Instantané de filtre absent invalide.")
        else:
            text(value["filter"],256)
            integer(value["index"],0,1024)
    return selected


def restore_timing_snapshot(obs,row,value):
    name=row["name"]
    delay,_=filters(obs,name)
    if value["filter"] is None:
        if delay:
            if delay["filterName"]!="Retard vidéo (asynchrone)":
                raise ValueError("Filtre externe détecté : restauration automatique refusée.")
            obs.call("RemoveSourceFilter",sourceName=name,filterName=delay["filterName"])
    else:
        if not delay or delay["filterName"]!=value["filter"]:
            raise ValueError("Filtre de retard d’origine modifié ou supprimé.")
        filter_name=value["filter"]
        if int(delay.get("filterSettings",{}).get("delay_ms",0))!=value["delay"]:
            obs.call("SetSourceFilterSettings",sourceName=name,filterName=filter_name,filterSettings={"delay_ms":value["delay"]},overlay=True)
        if bool(delay.get("filterEnabled"))!=value["enabled"]:
            obs.call("SetSourceFilterEnabled",sourceName=name,filterName=filter_name,filterEnabled=value["enabled"])
        if delay["filterIndex"]!=value["index"]:
            obs.call("SetSourceFilterIndex",sourceName=name,filterName=filter_name,filterIndex=value["index"])
    if timing_snapshot(obs,row)!=value:
        raise ValueError("Restauration du retard non confirmée par OBS.")


def auto_timing(obs, expected, rows, data):
    # Automatic changes are always off-air, even when the manual override
    # checkbox is checked. Confirm identities and filter state before writes.
    action=data["action"]
    if running(obs):
        if action=="timing_auto_apply":
            return {"errors":["Arrête le direct ou l’enregistrement avant la synchronisation automatique."],"modified":False}
        raise ValueError("Arrête le direct ou l’enregistrement avant la synchronisation automatique.")
    if action=="timing_auto_snapshot":
        selected=choose(rows,data.get("names"))
        if not 2<=len(selected)<=8:raise ValueError("Sélectionne 2 à 8 caméras.")
        return {"snapshots":[timing_snapshot(obs,r) for r in selected],"cameras":[camera_state(obs,r) for r in selected]}
    values=data.get("snapshots")
    selected=checked_timing_snapshots(rows,values)
    if action=="timing_auto_apply":
        proposals=data.get("delays")
        if not isinstance(proposals,dict) or set(proposals)!={r["name"] for r in selected}:
            raise ValueError("Retards automatiques invalides.")
        targets={n:integer(v,0,20000) for n,v in proposals.items()}
        if any(timing_snapshot(obs,r)!=v for r,v in zip(selected,values)):
            return {"errors":["Les retards OBS ont changé pendant la mesure. Relance la synchronisation."],"modified":False}
    errors=[];modified=False
    for row,value in zip(selected,values):
        try:
            current(obs,expected)
            if running(obs):raise ValueError("Direct ou enregistrement actif : synchronisation arrêtée.")
            if action=="timing_auto_restore":
                modified=True
                restore_timing_snapshot(obs,row,value)
            else:
                target=targets[row["name"]]
                if (value["delay"] if value["enabled"] else 0)!=target:
                    modified=True
                    apply_obs(obs,row,delay=target)
                elif value["enabled"] and replay_filter_order(obs,row["name"])=="à aligner":
                    modified=True
                    replay_filter_order(obs,row["name"],fix=True)
        except (ValueError,OSError) as exc:
            errors.append(row["name"]+" : "+str(exc))
            if action=="timing_auto_apply":break
    snapshots=[];actual=[]
    current(obs,expected)
    for row in selected:
        try:
            snapshots.append(timing_snapshot(obs,row))
            actual.append(camera_state(obs,row))
        except (ValueError,OSError) as exc:
            errors.append(row["name"]+" : "+str(exc))
    return {"snapshots":snapshots,"cameras":actual,"errors":errors,"modified":modified}


def previews(obs, expected, rows):
    current(obs, expected)
    result = []
    for row in rows:
        before = time.monotonic_ns() / 1e6
        try:
            image = obs.call("GetSourceScreenshot", sourceName=row["name"], imageFormat="jpg",
                             imageWidth=640, imageHeight=360, imageCompressionQuality=82).get("imageData", "")
            after = time.monotonic_ns() / 1e6
            if not isinstance(image, str) or not image.startswith(("data:image/jpeg;base64,", "data:image/jpg;base64,")) or len(image) > 750000:
                raise ValueError("Image de source indisponible.")
            result.append({"name": row["name"], "image": image, "start": before, "end": after})
        except ValueError as exc:
            result.append({"name": row["name"], "error": str(exc)})
    current(obs, expected)
    return result


def visca(ip, kind, payload):
    seq = secrets.randbelow(0x60000000) + 0x10000000
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((lan_ip(ip), 52381))
        sock.send(struct.pack("!HHI", kind, len(payload), seq) + payload)
        deadline = time.monotonic() + 2.2
        while time.monotonic() < deadline:
            sock.settimeout(max(.01, deadline - time.monotonic()))
            try:
                raw = sock.recv(1200)
            except TimeoutError:
                break
            if len(raw) < 11:
                continue
            typ, size, reply_seq = struct.unpack("!HHI", raw[:8])
            p = raw[8:]
            if typ != 0x0111 or reply_seq != seq or size != len(p) or p[0] != 0x90 or p[-1] != 255:
                continue
            if p[1] & 0xf0 == 0x60:
                raise ValueError(f"Réglage refusé par la caméra (VISCA {p[2]:02x}).")
            if p[1] & 0xf0 == 0x50:
                return p
    raise ValueError("Caméra sans réponse VISCA. Autorise l’adresse de la régie dans la caméra.")


def nibble_int(data):
    value = 0
    for v in data:
        if v > 15:
            raise ValueError("Réponse VISCA invalide.")
        value = (value << 4) | v
    return value if value < 0x80000000 else value - 0x100000000


def image_rows(ip, group):
    p = visca(ip, 0x0110, bytes((0x81, 9, 0x7e, 0x53, group, 255)))
    if len(p) < 5 or p[2] != 1 or p[3] > 12 or len(p) != 5+33*p[3]:
        raise ValueError("Extension image SoundLive non compatible.")
    rows = []
    for i in range(p[3]):
        at = 4 + 33*i
        row = [p[at]] + [nibble_int(p[at+1+j*8:at+9+j*8]) for j in range(4)]
        if row[0] in IMAGE_IDS[group] and row[1] <= row[2]:
            rows.append(row)
    return rows


def image_payload(group, pairs):
    raw = bytearray((0x81, 1, 0x7e, 0x53, group, len(pairs)))
    for ident, value in pairs:
        raw.append(ident)
        raw.extend((value >> shift) & 15 for shift in range(28,-1,-4))
    return bytes(raw + b"\xff")


def validate_image(group, rows, pairs):
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= 11:
        raise ValueError("Réglages caméra invalides.")
    desc = {r[0]:r for r in rows if r[0] != 12}
    changes = {}
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2 or type(pair[0]) is not int or pair[0] not in desc or pair[0] in changes:
            raise ValueError("Réglage non disponible pour cette caméra.")
        i, v = pair
        _, low, high, _, mask = desc[i]
        integer(v, low, high)
        if mask != -1 and (not 0 <= v <= 30 or not (mask & 1 << v)):
            raise ValueError("Valeur non prise en charge.")
        changes[i] = v
    mode = changes.get(1, desc.get(1,[0,0,0,0])[3])
    wb = changes.get(6, desc.get(6,[0,0,0,1])[3])
    if any((i in (2,3) and mode != 1) or (i in (4,5) and mode == 1) or (i == 7 and wb != 1) for i in changes):
        raise ValueError("Ce réglage est indisponible dans le mode choisi.")
    if changes.get(1) == 1 and desc[1][3] != 1:
        for i in (2,3):
            if i in desc:
                changes.setdefault(i, desc[i][3])
    return [[i,v] for i,v in changes.items()]


def set_image(ip, group, pairs):
    rows = image_rows(ip, group)
    checked = validate_image(group, rows, pairs)
    visca(ip, 0x0100, image_payload(group, checked))
    # Camera hardware may quantize ISO/shutter; show the actual queried settings.
    return image_rows(ip, group)


def read_camera(ip):
    result = {}
    for g in IMAGE_IDS:
        try:
            result[str(g)] = image_rows(ip, g)
        except (ValueError, OSError) as exc:
            result[str(g)] = {"error": str(exc)}
    return result


def saved_groups(groups):
    values = {}
    for g, rows in groups.items():
        if not isinstance(rows, list):
            continue
        actual = {r[0]:r[3] for r in rows if r[0] != 12}
        manual = actual.get(1) == 1
        wb = actual.get(6,1)
        values[g] = [[i,v] for i,v in actual.items() if not ((i in (2,3) and not manual) or (i in (4,5) and manual) or (i == 7 and wb != 1))]
    return values


def reset_obs_correction(obs, row, kind):
    """Reset only the calibration filters; don't create absent filters."""
    name = row["name"]
    delay, color = filters(obs, name)
    if kind == "timing":
        if delay:
            obs.call("SetSourceFilterSettings", sourceName=name, filterName=delay["filterName"],
                     filterSettings={"delay_ms": 0}, overlay=True)
    elif kind == "color":
        if color:
            if color["filterKind"] == "color_filter_v2":
                obs.call("SetSourceFilterSettings", sourceName=name, filterName=COLOR_NAME,
                         filterSettings=COLOR_DEFAULTS, overlay=True)
                obs.call("SetSourceFilterEnabled", sourceName=name, filterName=COLOR_NAME, filterEnabled=False)
            else:
                # The older filter has incompatible color settings. Only
                # remove the named SoundLive filter, not other OBS effects.
                obs.call("RemoveSourceFilter", sourceName=name, filterName=COLOR_NAME)
    else:
        raise ValueError("Type de réinitialisation inconnu.")
    actual = camera_state(obs, row)
    if kind == "timing" and actual["delay"] != 0:
        raise ValueError("Retard à zéro non confirmé par OBS.")
    if kind == "color" and (actual["color_enabled"] or
                           any(abs(actual["color"][k]-v) > .0002 for k,v in COLOR_DEFAULTS.items())):
        raise ValueError("Correction couleur neutre non confirmée par OBS.")
    return actual


def reset_obs_calibration(obs, expected, rows, data):
    if running(obs):
        raise ValueError("Arrête le direct et l’enregistrement avant la réinitialisation.")
    selected = choose(rows, data.get("names"))
    kinds = data.get("kinds")
    if (not isinstance(kinds,list) or not kinds or len(kinds)>2 or
        any(k not in ("timing","color") for k in kinds) or len(set(kinds))!=len(kinds)):
        raise ValueError("Réinitialisation OBS invalide.")
    if len(selected)>8:
        raise ValueError("Sélectionne au maximum 8 caméras.")
    results=[]
    for row in selected:
        for kind in kinds:
            try:
                current(obs,expected)
                if running(obs):
                    raise ValueError("Direct ou enregistrement actif : aucune modification supplémentaire.")
                actual=reset_obs_correction(obs,row,kind)
                results.append({"name":row["name"],"kind":kind,"ok":True,"camera":actual})
            except (ValueError,OSError) as exc:
                results.append({"name":row["name"],"kind":kind,"ok":False,"error":str(exc)})
    return {"results":results}


def reset_native_group(ip, group):
    """Return AE / AWB to neutral automatic modes using advertised controls.

    ISO, shutter, zoom, focus and image processing aren't written. This is
    not a hardware factory reset: original pre-calibration values from older
    versions are not known.
    """
    rows=image_rows(ip,group)
    desc={r[0]:r for r in rows}
    desired=((1,0),(4,0),(5,0)) if group==1 else ((6,1),(7,0))
    def supported(ident,value):
        r=desc.get(ident)
        return bool(r and r[1]<=value<=r[2] and
                    (r[4]==-1 or (0<=value<=30 and r[4] & (1<<value))))
    mode_id,mode_value=desired[0]
    mode=desc.get(mode_id)
    if mode and mode[3]!=mode_value and not supported(mode_id,mode_value):
        raise ValueError("Mode automatique non pris en charge ; groupe non modifié.")
    available=[(ident,value) for ident,value in desired if supported(ident,value)]
    if not available:
        raise ValueError("Aucun réglage automatique compatible.")
    pairs=[[ident,value] for ident,value in available if desc[ident][3]!=value]
    if pairs:
        actual=set_image(ip,group,pairs)
    else:
        actual=rows
    values={r[0]:r[3] for r in actual}
    if any(values.get(ident)!=value for ident,value in available):
        raise ValueError("Réglage automatique non confirmé par la caméra.")
    # An advertised but incompatible control cannot be silently claimed reset.
    skipped=[str(ident) for ident,value in desired if ident in desc and
             not supported(ident,value) and desc[ident][3]!=value]
    return {"rows":actual,"ok":not skipped,
            "error":"Réglages non pris en charge : "+", ".join(skipped) if skipped else ""}


def reset_visca(obs, expected, rows, state, data):
    if running(obs):
        raise ValueError("Arrête le direct et l’enregistrement avant la réinitialisation VISCA.")
    row=choose(rows,[data.get("name")])[0]
    bindings=state["bindings"].get(expected,{})
    ip=bindings.get(row["name"])
    if not ip or ip!=data.get("ip"):
        raise ValueError("Associe ou vérifie l’adresse VISCA de cette caméra.")
    if sum(bindings.get(r["name"])==ip for r in rows)!=1:
        raise ValueError("Cette adresse VISCA est associée à plusieurs sources ; réinitialisation refusée.")
    groups={}
    for group in (1,2):
        try:
            current(obs,expected)
            if running(obs):
                raise ValueError("Direct ou enregistrement actif : aucune modification supplémentaire.")
            groups[str(group)]=reset_native_group(ip,group)
        except (ValueError,OSError) as exc:
            groups[str(group)]={"ok":False,"error":str(exc)}
    return {"groups":groups}


def execute(path, data, replay_host=""):
    if not isinstance(data, dict):
        raise ValueError("Action invalide.")
    action = data.get("action")
    if action == "clap_analyze":
        return analyze_clap(data.get("token"),data.get("rect"))
    with LOCK:
        state = read(path)
        if action == "configure":
            host = lan_ip(data.get("host"))
            password = data.get("password", "")
            if not isinstance(password, str) or len(password) > 256:
                raise ValueError("Mot de passe invalide.")
            if not password and host == state.get("host") and data.get("clear_password") is not True:
                password = state.get("password", "")
            with OBS(host, password) as obs:
                obs.call("GetVersion")
                if host != state.get("host"):
                    state["bindings"] = {}
                state.update(host=host, password=password)
                result = inventory(obs, state)
            production_obs.save(path, state)
            return result
        if action == "delete_profile":
            key = data.get("id")
            if not isinstance(key,str) or key not in state["profiles"]:
                raise ValueError("Profil inconnu.")
            del state["profiles"][key]
            production_obs.save(path,state)
            return public(state, replay_host)
        if not state.get("host"):
            raise ValueError("Configure d’abord la connexion OBS.")
        with OBS(state["host"], state.get("password", "")) as obs:
            if action == "list":
                return inventory(obs, state)
            expected = data.get("collection")
            current(obs, expected)
            rows = cameras(obs)
            if action == "preview":
                selected = choose(rows,data.get("names"))
                if len(selected) > 8:
                    raise ValueError("Huit aperçus maximum à la fois.")
                return {"frames": previews(obs, expected, selected)}
            if action == "reset_obs_calibration":
                return reset_obs_calibration(obs,expected,rows,data)
            if action == "reset_visca":
                return reset_visca(obs,expected,rows,state,data)
            if action in ("chart_snapshot","chart_apply","chart_restore"):
                return auto_chart(obs,expected,rows,data)
            if action in ("timing_auto_snapshot","timing_auto_apply","timing_auto_restore"):
                return auto_timing(obs,expected,rows,data)
            if action == "bind":
                row = choose(rows,[data.get("name")])[0]
                ip = data.get("ip","")
                keys = state["bindings"].setdefault(expected,{})
                if ip:
                    keys[row["name"]] = lan_ip(ip)
                else:
                    keys.pop(row["name"],None)
                production_obs.save(path,state)
                return public(state)
            if action in ("camera_read","camera_set","camera_auto_read","camera_auto_set"):
                row = choose(rows,[data.get("name")])[0]
                ip = state["bindings"].get(expected,{}).get(row["name"])
                if not ip:
                    raise ValueError("Associe une adresse caméra VISCA.")
                if action.startswith("camera_auto_"):
                    # Automatic trials may alter the image significantly. Allow
                    # the active scene off-air, but never stream/record during
                    # the automatic procedure, even with allow_live checked.
                    guard(obs,False)
                    if data.get("ip") != ip:
                        raise ValueError("Association VISCA modifiée. Relance la calibration.")
                    if action == "camera_auto_read":
                        if "group" in data:
                            group=integer(data["group"],1,2)
                            return {"group":group,"rows":image_rows(ip,group)}
                        groups={}
                        for group in (1,2):
                            try:
                                groups[str(group)]=image_rows(ip,group)
                            except (ValueError,OSError) as exc:
                                groups[str(group)]={"error":str(exc)}
                        return {"groups":groups}
                    group=integer(data.get("group"),1,2)
                    return {"group":group,"rows":set_image(ip,group,data.get("pairs"))}
                if action == "camera_read":
                    return {"groups": read_camera(ip)}
                if data.get("allow_live") is not True and obs.call("GetSourceActive",sourceName=row["name"]).get("videoActive"):
                    raise ValueError("Caméra à l’antenne : autorise explicitement son réglage.")
                group = integer(data.get("group"),1,3)
                return {"group":group,"rows":set_image(ip,group,data.get("pairs"))}
            if action == "audio_read":
                name=text(data.get("name"))
                if name not in {r["name"] for r in inputs(obs)}:
                    raise ValueError("Entrée audio inconnue.")
                return {"offset":obs.call("GetInputAudioSyncOffset",inputName=name)["inputAudioSyncOffset"]}
            if action == "audio_set":
                measured = "expected_offset" in data
                guard(obs,False if measured else data.get("allow_live"))
                name=text(data.get("name"))
                if name not in {r["name"] for r in inputs(obs)}:
                    raise ValueError("Entrée audio inconnue.")
                value=integer(data.get("offset"),0 if measured else -950,20000)
                if measured and obs.call("GetInputAudioSyncOffset",inputName=name)["inputAudioSyncOffset"] != integer(data["expected_offset"],-950,20000):
                    raise ValueError("Retard audio modifié depuis la mesure. Recommence le test.")
                obs.call("SetInputAudioSyncOffset",inputName=name,inputAudioSyncOffset=value)
                actual=obs.call("GetInputAudioSyncOffset",inputName=name)["inputAudioSyncOffset"]
                if actual!=value:
                    raise ValueError("Retard audio non confirmé.")
                state.setdefault("audio",{})[expected]={"name":name,"offset":actual}
                production_obs.save(path,state)
                return {"offset":actual}
            if action == "apply":
                guard(obs,data.get("allow_live"))
                changes=data.get("changes")
                if not isinstance(changes,list) or not 1<=len(changes)<=MAX_CAMERAS or any(not isinstance(x,dict) for x in changes):
                    raise ValueError("Corrections invalides.")
                selected=choose(rows,[v.get("name") for v in changes])
                checked=[]
                for row,value in zip(selected,changes):
                    delay=integer(value["delay"],0,20000) if "delay" in value else None
                    color=color_settings(value["color"]) if "color" in value else None
                    if delay is None and color is None:
                        raise ValueError("Aucune correction.")
                    checked.append((row,delay,color))
                result=[]
                for row,delay,color in checked:
                    current(obs,expected)
                    try:
                        result.append(apply_obs(obs,row,delay,color))
                    except (ValueError,OSError) as exc:
                        result.append({**row,"error":str(exc)})
                return {"cameras":result}
            if action == "save_profile":
                name=text(data.get("name"),80)
                selected=choose(rows,data.get("names"))
                matching=[k for k,v in state["profiles"].items() if v["name"]==name and v["collection"]==expected]
                if not matching and len(state["profiles"])>=40:
                    raise ValueError("Limite de 40 profils.")
                key=matching[0] if matching else secrets.token_hex(12)
                items=[camera_state(obs,r) for r in selected]
                binds=state["bindings"].get(expected,{})
                warnings=[]
                def load_native(item):
                    ip=binds.get(item["name"])
                    if ip:
                        groups=read_camera(ip)
                        item["native"]=saved_groups(groups)
                        item["ip"]=ip
                        return [item["name"]+" : "+g["error"] for g in groups.values() if isinstance(g,dict)]
                    return []
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for errs in pool.map(load_native,items):
                        warnings.extend(errs)
                current(obs,expected)
                audio=state.get("audio",{}).get(expected)
                if audio:
                    try:
                        audio={**audio,"offset":obs.call("GetInputAudioSyncOffset",inputName=audio["name"])["inputAudioSyncOffset"]}
                    except ValueError:
                        audio=None
                state["profiles"][key]={"name":name,"collection":expected,"cameras":items,"audio":audio}
                production_obs.save(path,state)
                return {**public(state),"warnings":warnings}
            if action == "load_profile":
                key=data.get("id")
                profile=state["profiles"].get(key) if isinstance(key,str) else None
                if not profile or profile["collection"]!=expected:
                    raise ValueError("Profil d’une autre collection ou inconnu.")
                guard(obs,data.get("allow_live"))
                selected=choose(rows,[v["name"] for v in profile["cameras"]])
                result=[]
                for row,item in zip(selected,profile["cameras"]):
                    current(obs,expected)
                    try:
                        if item.get("uuid") and row["uuid"] and item["uuid"]!=row["uuid"]:
                            raise ValueError("Identité OBS modifiée.")
                        delay_filter,color_filter=filters(obs,row["name"])
                        if not item["delay_enabled"] and delay_filter:
                            obs.call("SetSourceFilterEnabled",sourceName=row["name"],filterName=delay_filter["filterName"],filterEnabled=False)
                        if not item["color_enabled"] and color_filter:
                            obs.call("SetSourceFilterEnabled",sourceName=row["name"],filterName=color_filter["filterName"],filterEnabled=False)
                        actual=apply_obs(obs,row,item["delay"] if item["delay_enabled"] else None,
                                         color_settings(item["color"]) if item["color_enabled"] else None)
                        if data.get("native") is True and item.get("ip") and item.get("native"):
                            # Never redirect stored camera commands to a differently assigned camera.
                            if state["bindings"].get(expected,{}).get(row["name"])!=item["ip"]:
                                raise ValueError("Adresse VISCA modifiée : réaffecte la caméra.")
                            for group,pairs in item["native"].items():
                                if pairs:
                                    set_image(item["ip"],int(group),pairs)
                        result.append(actual)
                    except (ValueError,OSError) as exc:
                        result.append({**row,"error":str(exc)})
                audio=profile.get("audio")
                warnings=[]
                if audio:
                    try:
                        if audio["name"] not in {r["name"] for r in inputs(obs)}:
                            raise ValueError("Entrée audio absente.")
                        current(obs,expected)
                        obs.call("SetInputAudioSyncOffset",inputName=audio["name"],inputAudioSyncOffset=integer(audio["offset"],-950,20000))
                    except (ValueError,OSError) as exc:
                        warnings.append("Audio : "+str(exc))
                return {"cameras":result,"warnings":warnings}
            raise ValueError("Action calibration inconnue.")


# Caller holds the régie's reader LOCK. This temporary lease is deliberately
# never persisted, and does not change the reader's saved configuration.
class ReaderMires:
    SOURCE = "SoundLive-Retour"
    MODES = ("time", "time-slow", "color", "gray")
    DURATION = 15 * 60

    def __init__(self):
        self.active = None

    @staticmethod
    def _signature(row):
        import copy
        return copy.deepcopy({k: row.get(k) for k in (
            "token", "kind", "version", "options", "extra_outputs", "media",
            "media_folder", "media_folders", "extra_media", "reader_mode", "identify")})

    @staticmethod
    def _label(row, output):
        return row.get("name", "Lecteur") + " · " + (
            row.get("output_names", {}).get(output) or "Écran " + str(int(output) + 1))

    def _reason(self, row, output, now):
        report = row.get("report", {})
        if row.get("kind") not in ("pi", "ubuntu", "windows") or row.get("reader_mode") == "audio" or report.get("audio_headless"):
            return "Lecteur vidéo compatible requis"
        if now - report.get("seen", 0) >= 12:
            return "Hors ligne"
        if report.get("return_supported") is not True:
            return "Mode Retour écran indisponible"
        if row.get("identify"):
            return "Désactive l’identification des écrans"
        if output not in {o.get("id") for o in report.get("outputs", [])}:
            return "Écran non connecté"
        options = row.get("options", {})
        extra = row.get("extra_outputs", {})
        # The return_path is shared by all physical outputs on a reader.
        # Do not interrupt another return screen or mirrored live output.
        for other in report.get("outputs", []):
            index = other["id"]
            if index == output:
                continue
            config = options if index == "0" else extra.get(index, {})
            if not config.get("enabled"):
                continue
            same = index != "0" and config.get("mode") == "same"
            if output == "0" and same:
                return "Choisis un écran secondaire : autre écran en miroir"
            if (options.get("source") if same else config.get("source")) == self.SOURCE:
                return "Un autre écran utilise déjà le Retour écran"
        return ""

    def _current(self, screens, now):
        a = self.active
        if a is not None:
            row = screens.get(a["reader"])
            if now >= a["until"] or row is None or self._signature(row) != a["signature"]:
                self.active = a = None
        return a

    def public(self, screens, now):
        active = self._current(screens, now)
        readers = []
        for key, row in screens.items():
            if not row.get("token") or row.get("kind") not in ("pi", "ubuntu", "windows"):
                continue
            outputs = sorted({o["id"] for o in row.get("report", {}).get("outputs", [])} or {"0"}, key=int)
            for output in outputs:
                reason = self._reason(row, output, now)
                readers.append(dict(reader=key, output=output, label=self._label(row, output),
                                    available=not reason, reason=reason))
        readers.sort(key=lambda r:r["label"].casefold())
        if active:
            view = {k: active[k] for k in ("reader", "output", "mode", "label")}
            view.update(remaining=max(0, math.ceil(active["until"]-now)),
                        ready=0 <= now-active["heartbeat"] < 5 and active["heartbeat"] > 0)
        else:
            view = None
        return dict(readers=readers, active=view)

    def command(self, screens, data, now):
        if data.get("action") == "stop":
            self.active = None
        elif data.get("action") == "start":
            reader, output, mode = (data.get(k) for k in ("reader", "output", "mode"))
            if not isinstance(reader, str) or not isinstance(output, str) or output not in tuple(map(str, range(8))) or mode not in self.MODES:
                raise ValueError("Lecteur, écran ou mire invalide.")
            row = screens.get(reader)
            if not row or not row.get("token"):
                raise ValueError("Lecteur non associé.")
            reason = self._reason(row, output, now)
            if reason:
                raise ValueError(reason)
            a = self._current(screens, now)
            same = a and (a["reader"], a["output"]) == (reader, output)
            self.active = dict(reader=reader, output=output, mode=mode, label=self._label(row, output),
                               token=a["token"] if same else secrets.token_hex(24),
                               signature=self._signature(row), until=now+self.DURATION,
                               heartbeat=a["heartbeat"] if same and a["mode"] == mode else 0)
        else:
            raise ValueError("Commande de mire inconnue.")
        return self.public(screens, now)

    def view(self, screens, token, now, heartbeat=False):
        a = self._current(screens, now)
        if not a or not secrets.compare_digest(a["token"], token):
            return None
        if heartbeat:
            a["heartbeat"] = now
        return dict(server_time=now, mode=a["mode"])

    def playback(self, screens, key, row, now, media, extra_media):
        a = self._current(screens, now)
        options, extra = row["options"], row.get("extra_outputs", {})
        path = None
        if a and a["reader"] == key:
            # A hot-plug/new mirror must not affect an unrelated output.
            if self._reason(row, a["output"], now):
                self.active = None
            else:
                path = "/retour-ecran/" + a["token"]
                if a["output"] == "0":
                    options = dict(options, source=self.SOURCE, enabled=True)
                    media = dict(media, enabled=False)
                else:
                    index = a["output"]
                    extra = dict(extra)
                    extra[index] = dict({"bandwidth": options.get("bandwidth", "0"), "volume": 0, "muted": True, "orientation": "landscape", **extra.get(index, {})}, mode="independent", enabled=True, source=self.SOURCE)
                    extra_media = {i: v for i, v in extra_media.items() if i != index}
        return options, extra, media, extra_media, path


def reader_mire_page(root):
    """Reuse the precise encoder of the OBS calibration page in the kiosk.
    The existing reader proxy serves no other assets, so inline it.
    """
    js = (root / "calibration-obs.js").read_text(encoding="utf-8")
    pattern = js.split("// SL_MIRE_PATTERN_BEGIN\n", 1)[1].split("// SL_MIRE_PATTERN_END", 1)[0]
    html = (root / "calibration-mire.html").read_text(encoding="utf-8")
    return html.replace("/*__SOUNDLIVE_PATTERN__*/", pattern).encode("utf-8")
