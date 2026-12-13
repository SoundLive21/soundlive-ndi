#!/usr/bin/python3
# SoundLive-NDI
# Auteur : DUVERNOY Matthieu & ChatGPT
# contact@soundlive.fr
# Société SoundLive
import configparser
from concurrent.futures import Future, ThreadPoolExecutor
from base64 import b64decode, b64encode
import gzip
from hashlib import sha256
from hmac import compare_digest
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import platform
import re
import random
import secrets
import shlex
import shutil
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import textwrap
import threading
import time
import warnings
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from commun import (RegieTransport, APP_NAME, COPYRIGHT, DEFAULT_SOURCE, MEDIA_CHUNK, MEDIA_DISK_PERCENT, MEDIA_EXTENSIONS, MEDIA_LIBRARY_LIMIT,
                    ORIENTATIONS, PREVIEW_LIMIT, PREVIEW_HD_LIMIT, PREVIEW_HD_WIDTH, PREVIEW_HD_HEIGHT, SOFTWARE_VERSION, SSH_PAIRING_PREFIX, client_lock,
                    media_available, media_config, media_disk, media_items, media_revision, options, release_number,
                    ssh_fingerprints, ssh_pairing_proof)
from commun import audio_configuration
from diagnostic import Diagnostic, OsUpdateCheck
from mise_a_jour import (ClientUpdate, FULL_LIMIT, IDENTIFICATION_RENDER_SOURCE, IDENTIFICATION_RUNTIME,
                         MAINTENANCE_FILES, MAINTENANCE_KIT, OS_JOB_ID, OS_NAMESPACE, RESTART, SSH_ACCESS_KEY,
                         authorize_ssh_key, digest, engine_name, maintenance_manifest,
                         ssh_keygen_path, update_target, verify_manifest)



RETURN_SOURCE = "SoundLive-Retour"

def return_browser():
    for name in ("chromium","chromium-browser","google-chrome","google-chrome-stable","microsoft-edge","msedge","chrome"):
        found=shutil.which(name)
        if found:
            return found
    if WINDOWS:
        for folder in ("PROGRAMFILES","PROGRAMFILES(X86)","LOCALAPPDATA"):
            for name in ("Google/Chrome/Application/chrome.exe","Microsoft/Edge/Application/msedge.exe"):
                if os.environ.get(folder):
                    path=Path(os.environ[folder])/name
                    if path.is_file():
                        return str(path)
    return None

class ReturnScreens:
    """Kiosk browser on each selected output; fixed read-only loopback proxy
    uses the existing paired reader's authenticated TLS transport (including
    private CA). No browser certificate bypass or remote control endpoint."""
    def __init__(self, identity, log):
        self.identity,self.log=identity,log
        self.browser=return_browser()
        self.next_browser_check=0
        self.path=None
        self.server=None
        self.secret=secrets.token_hex(24)
        self.players={}
        self.ready_at={}
        self.retries={}
        self.errors={}
        self.active=set()
        self.guard=threading.RLock()

    def set_path(self,path):
        self.path=path if isinstance(path,str) and re.fullmatch(r"/retour-ecran/[a-f0-9]{48}",path) else None

    def serve(self):
        if self.server:
            return
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):
                pass
            def do_GET(self):
                match=re.fullmatch(r"/"+owner.secret+r"/([0-7])(/state)?",urlsplit(self.path).path)
                if self.headers.get("Host")!="127.0.0.1:"+str(self.server.server_port) or not match or not owner.path:
                    self.send_error(404)
                    return
                index=match[1]
                with owner.guard:
                    allowed=index in owner.active
                if not allowed:
                    self.send_error(404)
                    return
                state=bool(match[2])
                try:
                    identity=owner.identity
                    transport=reader_transport(identity["server"],identity["id"],identity["token"])
                    request=Request(identity["server"]+owner.path+("/state" if state else ""),headers={"Accept":"application/json" if state else "text/html"})
                    with transport.open(request,timeout=4) as upstream:
                        body=upstream.read(1024*1024+1)
                    if len(body)>1024*1024:
                        raise ValueError("Réponse Retour trop volumineuse.")
                    if state:
                        data=json.loads(body)
                        if not isinstance(data,dict) or "server_time" not in data:
                            raise ValueError("État Retour invalide.")
                        with owner.guard:
                            owner.ready_at[index]=time.monotonic()
                    self.send_response(200)
                    self.send_header("Content-Type","application/json; charset=utf-8" if state else "text/html; charset=utf-8")
                    self.send_header("Content-Length",str(len(body)))
                    self.send_header("Cache-Control","no-store")
                    self.send_header("Referrer-Policy","no-referrer")
                    self.send_header("X-Content-Type-Options","nosniff")
                    self.end_headers()
                    self.wfile.write(body)
                except (OSError,ValueError,RuntimeError,HTTPException):
                    try:self.send_error(503,"Regie indisponible")
                    except OSError:pass
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.server.daemon_threads=True
        threading.Thread(target=self.server.serve_forever,daemon=True,name="soundlive-retour-proxy").start()

    def stop(self,index):
        entry=self.players.pop(index,None)
        with self.guard:
            self.ready_at.pop(index,None)
            self.active.discard(index)
        if entry:
            process=entry[0]
            if process.poll() is None:
                process.terminate()
                try:process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)

    def sync(self,wanted):
        now=time.monotonic()
        if now>=self.next_browser_check:
            self.browser=return_browser()
            self.next_browser_check=now+15
        for index,(process,bounds,path) in list(self.players.items()):
            if index not in wanted or wanted[index]!=bounds or path!=self.path or process.poll() is not None:
                self.stop(index)
                self.retries[index]=now+2
        for index in list(self.errors):
            if index not in wanted:
                self.errors.pop(index,None)
        for index,bounds in wanted.items():
            if index in self.players:
                continue
            if now<self.retries.get(index,0):
                continue
            if not self.path or not self.identity:
                self.errors[index]="Lien retour en attente de la régie."
                continue
            if not self.browser:
                self.errors[index]="Installe Chromium, Chrome ou Edge sur ce lecteur."
                continue
            try:
                self.serve()
                x,y,w,h=bounds
                profile=STATE/"retour-browser"/index
                profile.mkdir(mode=0o700,parents=True,exist_ok=True)
                url=f"http://127.0.0.1:{self.server.server_port}/{self.secret}/{index}"
                command=[self.browser,"--kiosk","--no-first-run","--no-default-browser-check",
                         "--disable-session-crashed-bubble","--disable-background-networking",
                         "--disable-features=Translate","--disable-translate",
                         "--no-proxy-server","--user-data-dir="+str(profile),
                         f"--window-position={x},{y}",f"--window-size={w},{h}",url]
                if not WINDOWS:
                    # Dedicated read-only kiosk: no desktop secret service or keyring.
                    command.insert(1,"--password-store=basic")
                    if os.environ.get("DISPLAY"):
                        command.insert(1,"--ozone-platform=x11")
                with self.guard:
                    self.active.add(index)
                process=subprocess.Popen(command,stdout=self.log,stderr=subprocess.STDOUT)
                self.players[index]=(process,bounds,self.path)
                self.errors.pop(index,None)
            except (OSError,ValueError) as error:
                self.stop(index)
                self.errors[index]=str(error)[:240]
                self.retries[index]=now+5
        # A browser started during a network failure must retry its initial
        # navigation, but once a page has loaded it handles reconnection itself.
        for index,(process,bounds,path) in list(self.players.items()):
            with self.guard:
                seen=self.ready_at.get(index)
            if seen is None:
                first=self.retries.setdefault("initial-"+index,now)
                if now-first>15:
                    self.stop(index)
                    self.retries[index]=now+3
                    self.retries.pop("initial-"+index,None)
            else:
                self.retries.pop("initial-"+index,None)

    def ready(self,index):
        with self.guard:
            return index in self.players and index in self.ready_at and self.players[index][0].poll() is None

    def report(self,outputs):
        for row in outputs:
            index=row["id"]
            if index in self.players or index in self.errors:
                row.update(playing=self.ready(index),local=False,active_media="",media_error=self.errors.get(index,""))
        return outputs

    def close(self):
        for index in list(self.players):
            self.stop(index)
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server=None

def return_wanted(outputs,settings,extra,primary_media,extra_media):
    wanted={}
    for output in outputs:
        index=output["id"]
        selected=settings if index=="0" else extra.get(index,{})
        source=settings["source"] if index=="0" or selected.get("mode")=="same" else selected.get("source")
        if selected.get("enabled") is True and source==RETURN_SOURCE and not (primary_media if index=="0" else index in extra_media):
            wanted[index]=tuple(output[k] for k in ("x","y","width","height"))
    return wanted


def native_player_path(app, client_dir, filename, linux_sdl=False):
    local = app / filename
    signed = client_dir / filename
    if not signed.is_file():
        return local
    if linux_sdl and signed != local and local.is_file():
        try:
            rebuilt = (app / ".versions/moteur-local").stat().st_mtime_ns
            if rebuilt >= signed.stat().st_mtime_ns:
                return local
        except OSError:
            pass
    return signed


HOME = Path.home()
WINDOWS = sys.platform == "win32"
WINDOWS_LOCAL_DATA = Path(os.environ.get("LOCALAPPDATA", HOME / "AppData/Local"))
WINDOWS_CURRENT_DATA = WINDOWS_LOCAL_DATA / "soundlive-ndi"
WINDOWS_LEGACY_DATA = WINDOWS_LOCAL_DATA / "SoundLive"
WINDOWS_DATA = WINDOWS_CURRENT_DATA
if (WINDOWS and not (WINDOWS_CURRENT_DATA / "config/association.json").is_file()
        and (WINDOWS_LEGACY_DATA / "config/association.json").is_file()):
    WINDOWS_DATA = WINDOWS_LEGACY_DATA
CONFIG = WINDOWS_DATA / "config" if WINDOWS else Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "soundlive-ndi"
STATE = WINDOWS_DATA / "state" if WINDOWS else Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / "soundlive-ndi"
PAIRING = CONFIG / "association.json"
LAST_SETTINGS = CONFIG / "lecture.json"
WAITING_SETTINGS = CONFIG / "attente.json"
NDI = Path("/opt/ndi-pi")
UBUNTU = os.environ.get("SOUNDLIVE_PLAYER") == "ubuntu"
CLIENT_DIR = Path(__file__).resolve().parent
APP = Path(os.environ.get("SOUNDLIVE_APP", CLIENT_DIR))
DEVICE_KIND = "windows" if WINDOWS else os.environ.get("SOUNDLIVE_DEVICE_KIND", "ubuntu" if UBUNTU else "pi")
PLAYER = NDI / "bin/ffplay"
if WINDOWS or UBUNTU:
    filename = "lecteur-ndi-windows.exe" if WINDOWS else "lecteur-ndi-ubuntu"
    PLAYER = native_player_path(APP, CLIENT_DIR, filename, linux_sdl=UBUNTU)
PLAYER = str(PLAYER)
if UBUNTU:
    os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, (str(APP / "lib"), os.environ.get("LD_LIBRARY_PATH"))))
READY = STATE / "video.prete"
IDENTIFICATION_TEXT = STATE / "identification.txt"
IDENTIFICATION_TEXTURE = STATE / "identification.rgba"
RENDER_PREVIEW = STATE / "apercu-interne"
BOOT = "windows-" + secrets.token_hex(16) if WINDOWS else Path("/proc/sys/kernel/random/boot_id").read_text().strip()
REGIE_UNPAIRED = ("Lecteur non associé à la régie", "#ffacb8")
REGIE_CHECKING = ("Vérification du rattachement…", "#dfcbd1")
REGIE_CONNECTED = ("Lecteur rattaché à la régie", "#95e6b3")
REGIE_UNAVAILABLE = ("Régie indisponible · association enregistrée", "#ffc78a")
REGIE_REPAIR = ("Réassociation à la régie nécessaire", "#ffacb8")
MUTTER_DISPLAY = "org.gnome.Mutter.DisplayConfig"
MUTTER_DISPLAY_PATH = "/org/gnome/Mutter/DisplayConfig"

def pulse_json(kind):
    return json.loads(subprocess.run(["pactl", "-f", "json", "list", kind],
                      capture_output=True, text=True, check=True, timeout=3).stdout)


def prefer_hdmi_audio():
    """Expose simultaneous outputs before playback; never change the global default."""
    if WINDOWS or not shutil.which("pactl"):
        return
    try:
        for card in pulse_json("cards"):
            profiles = card.get("profiles", {})
            if isinstance(profiles, list):
                profiles = {p["name"]: p for p in profiles}
            active = card.get("active_profile")
            if isinstance(active, dict):
                active = active.get("name")
            ports = card.get("ports", {})
            if isinstance(ports, list):
                ports = {p["name"]: p for p in ports}
            hdmi = any("hdmi" in name.lower() and p.get("availability") != "not available"
                       for name, p in ports.items())
            pro = profiles.get("pro-audio", {})
            if hdmi and active != "pro-audio" and pro.get("available") != "no" and int(pro.get("n_sinks", 0)) > 1:
                subprocess.run(["pactl", "set-card-profile", card["name"], "pro-audio"],
                               check=True, capture_output=True, timeout=5)
            elif hdmi and active != "pro-audio" and "hdmi" not in str(active) and "output:hdmi-stereo" in profiles:
                subprocess.run(["pactl", "set-card-profile", card["name"], "output:hdmi-stereo"],
                               check=True, capture_output=True, timeout=5)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        pass


def audio_sinks():
    if WINDOWS or not shutil.which("pactl"):
        return []
    try:
        result = []
        for sink in pulse_json("sinks"):
            name = sink.get("name")
            if not isinstance(name, str):
                continue
            props = sink.get("properties") or {}
            label = sink.get("description") or name
            model = props.get("device.product.name", "")
            hdmi = "hdmi" in name.lower()
            card = props.get("api.alsa.card") or props.get("alsa.card")
            device = props.get("api.alsa.pcm.device") or props.get("alsa.device")
            match = re.search(r"pro-output-(\d+)$", name)
            if device is None and match:
                device = match.group(1)
            if card is not None and device is not None and str(card).isdigit() and str(device).isdigit():
                pcm = Path(f"/proc/asound/card{card}/pcm{device}p/info")
                try:
                    info = pcm.read_text()
                    hdmi = hdmi or "HDMI" in info.upper()
                    if hdmi:
                        label = "HDMI / DisplayPort · " + label
                    elif "ANALOG" in info.upper():
                        label = "Haut-parleurs / jack · " + label
                except OSError:
                    pass
            result.append(dict(id=name, label=label, model=model, hdmi=hdmi))
        return result
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return []


def music_audio_devices(pulse_available=True,alsa_available=True):
    """Expose real playback endpoints; keep ALSA away from NDI's Pulse routing."""
    devices=[]
    if pulse_available:
        devices=audio_sinks()
        if not devices and shutil.which("pactl"):
            try:
                result=subprocess.run(["pactl","list","short","sinks"],capture_output=True,text=True,check=True,timeout=3)
                for line in result.stdout.splitlines():
                    fields=line.split("\t")
                    if len(fields)>=2 and fields[1]:
                        devices.append(dict(id=fields[1],label=fields[1],hdmi="hdmi" in fields[1].lower()))
            except (OSError,ValueError,subprocess.SubprocessError):
                pass
        devices=[d for d in devices if d["id"]!="auto_null" and not d["id"].startswith("auto_null.") and "dummy output" not in d["label"].lower()]
        if devices:
            return devices,""
    if alsa_available:
        try:
            lines=Path("/proc/asound/pcm").read_text().splitlines()
        except OSError:
            lines=[]
        for line in lines:
            match=re.match(r"^(\d+)-(\d+):\s*(.*?)\s*:\s*.*?\bplayback\s+([1-9]\d*)",line)
            if not match:
                continue
            card,device,label,_=match.groups()
            try:
                card_id=Path(f"/proc/asound/card{int(card)}/id").read_text().strip()
            except OSError:
                card_id=""
            if re.fullmatch(r"[A-Za-z0-9_]+",card_id):
                address=f"plughw:CARD={card_id},DEV={int(device)}"
            else:
                address=f"plughw:{int(card)},{int(device)}"
            devices.append(dict(id="alsa:"+address,label=f"ALSA · {label} (carte {int(card)}, sortie {int(device)})",hdmi="hdmi" in label.lower()))
        if devices:
            return devices,""
    return [],"Aucune sortie réelle détectée. Vérifie PipeWire/PulseAudio, ALSA et la connexion de l’enceinte."


def audio_target(output, routes, sinks):
    index = output.get("id", "0")
    chosen = routes.get(index)
    if chosen:
        return chosen if any(s["id"] == chosen for s in sinks) else None
    hdmi = [s for s in sinks if s.get("hdmi")]
    analog = [s for s in sinks if not s.get("hdmi")]
    connector = output.get("connector", "").lower()
    if connector.startswith(("edp", "lvds", "dsi")) and len(analog) == 1:
        return analog[0]["id"]
    if connector.startswith(("hdmi", "dp", "displayport")) and len(hdmi) == 1:
        return hdmi[0]["id"]
    if len(sinks) == 1:
        return sinks[0]["id"]
    if not connector and len(hdmi) == 1:
        return hdmi[0]["id"]
    return None


def audio_env(env, target):
    if target:
        return {**(env or os.environ), "PULSE_SINK": target, "SDL_AUDIODRIVER": "pulseaudio"}
    return env


def serial():
    if WINDOWS:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                            access=winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            return "win-" + str(winreg.QueryValueEx(key, "MachineGuid")[0])
    if DEVICE_KIND == "ubuntu":
        return "pc-" + Path("/etc/machine-id").read_text().strip()
    try:
        return Path("/proc/device-tree/serial-number").read_bytes().rstrip(b"\0").decode()
    except FileNotFoundError:
        return socket.gethostname()

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    fd = os.open(temp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
    temp.replace(path)

def initial_settings():
    cached = read_json(LAST_SETTINGS)
    if cached:
        return options(cached)
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(CONFIG / "ecran.ini", encoding="utf-8")
    return options(dict(source=ini.get("ndi", "source", fallback=DEFAULT_SOURCE),
                        bandwidth=ini.get("ndi", "bandwidth", fallback="0" if UBUNTU else "1"),
                        volume=100, muted=False, enabled=True))


def waiting_bitmap(matrix):
    if not isinstance(matrix, list) or len(matrix) not in range(21, 58, 4):
        return None
    count = len(matrix)
    if any(not isinstance(row, str) or len(row) != count or set(row) - {"0", "1"}
           for row in matrix):
        return None
    # Integer scaling and four light modules around the symbol keep its edges sharp.
    scale = max(1, 220 // (count + 8))
    side = (count + 8) * scale
    light = b"\xff" * (3 * scale)
    dark = b"\x00" * (3 * scale)
    empty = b"\xff" * (side * 3 * 4 * scale)
    rows = [(light * 4 + b"".join(dark if cell == "1" else light for cell in row)
             + light * 4) * scale for row in matrix]
    return side, empty + b"".join(rows) + empty


def capture_ndi_preview(source_name, high=False):
    import ctypes as c
    import struct
    import zlib

    class Source(c.Structure):
        _fields_ = [("name", c.c_char_p), ("address", c.c_char_p)]

    class Receiver(c.Structure):
        _fields_ = [("source", Source), ("color", c.c_int), ("bandwidth", c.c_int),
                    ("fields", c.c_bool), ("name", c.c_char_p)]

    class Frame(c.Structure):
        _fields_ = [("width", c.c_int), ("height", c.c_int), ("fourcc", c.c_int),
                    ("rate_n", c.c_int), ("rate_d", c.c_int), ("aspect", c.c_float),
                    ("format", c.c_int), ("timecode", c.c_int64), ("data", c.c_void_p),
                    ("stride", c.c_int), ("metadata", c.c_char_p), ("timestamp", c.c_int64)]

    library = (APP / "Processing.NDI.Lib.x64.dll" if WINDOWS else
               (APP if UBUNTU else NDI) / "lib/libndi.so.6")
    ndi = c.CDLL(str(library))
    for name, returns, args in (
        ("initialize", c.c_bool, ()),
        ("destroy", None, ()),
        ("find_create_v2", c.c_void_p, (c.c_void_p,)),
        ("find_destroy", None, (c.c_void_p,)),
        ("find_wait_for_sources", c.c_bool, (c.c_void_p, c.c_uint32)),
        ("find_get_current_sources", c.POINTER(Source), (c.c_void_p, c.POINTER(c.c_uint32))),
        ("recv_create_v3", c.c_void_p, (c.POINTER(Receiver),)),
        ("recv_destroy", None, (c.c_void_p,)),
        ("recv_capture_v2", c.c_int, (c.c_void_p, c.POINTER(Frame), c.c_void_p, c.c_void_p, c.c_uint32)),
        ("recv_free_video_v2", None, (c.c_void_p, c.POINTER(Frame))),
    ):
        function = getattr(ndi, "NDIlib_" + name)
        function.restype, function.argtypes = returns, args

    if not ndi.NDIlib_initialize():
        raise RuntimeError("Le runtime NDI est indisponible.")
    finder = receiver = None
    try:
        finder = ndi.NDIlib_find_create_v2(None)
        if not finder:
            raise RuntimeError("La découverte NDI est indisponible.")
        target = source_name.encode("utf-8")
        expires = time.monotonic() + 3.3
        while time.monotonic() < expires:
            count = c.c_uint32()
            sources = ndi.NDIlib_find_get_current_sources(finder, c.byref(count))
            candidate = next((sources[i] for i in range(count.value) if sources[i].name == target), None)
            if candidate is not None:
                # BGRX/BGRA ; haut débit uniquement pour les captures HD demandées.
                receiver = ndi.NDIlib_recv_create_v3(c.byref(Receiver(candidate, 0, 100 if high else 0, False, b"SoundLive-NDI Preview")))
                break
            ndi.NDIlib_find_wait_for_sources(finder, 180)
        if not receiver:
            raise RuntimeError("Source NDI introuvable sur ce lecteur.")
        expires = time.monotonic() + 3.5
        while time.monotonic() < expires:
            frame = Frame()
            if ndi.NDIlib_recv_capture_v2(receiver, c.byref(frame), None, None, 200) != 1:
                continue
            try:
                formats = (int.from_bytes(b"BGRX", "little"), int.from_bytes(b"BGRA", "little"))
                if not frame.data or frame.fourcc not in formats or not (1 <= frame.width <= 16384 and 1 <= frame.height <= 16384):
                    continue
                stride = frame.stride or frame.width * 4
                if not frame.width * 4 <= stride <= 131072:
                    continue
                aspect = frame.aspect
                if not .1 <= aspect <= 10:
                    aspect = frame.width / frame.height
                max_w, max_h = (PREVIEW_HD_WIDTH, PREVIEW_HD_HEIGHT) if high else (240, 135)
                if high:
                    max_w, max_h = min(max_w, frame.width), min(max_h, frame.height)
                width, height = max(1, min(max_w, int(max_h * aspect))), max(1, min(max_h, int(max_w / aspect)))
                scanlines = bytearray()
                columns = [4 * (x * frame.width // width) for x in range(width)]
                for y in range(height):
                    line = c.string_at(frame.data + (y * frame.height // height) * stride, frame.width * 4)
                    scanlines.append(0)
                    for x in columns:
                        scanlines.extend((line[x + 2], line[x + 1], line[x]))

                def chunk(kind, payload):
                    return (struct.pack(">I", len(payload)) + kind + payload
                            + struct.pack(">I", zlib.crc32(kind + payload)))

                return (b"\x89PNG\r\n\x1a\n"
                        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                        + chunk(b"IDAT", zlib.compress(scanlines, 1)) + chunk(b"IEND", b""))
            finally:
                ndi.NDIlib_recv_free_video_v2(receiver, c.byref(frame))
        raise RuntimeError("Aucune image reçue sur ce flux.")
    finally:
        if receiver:
            ndi.NDIlib_recv_destroy(receiver)
        if finder:
            ndi.NDIlib_find_destroy(finder)
        ndi.NDIlib_destroy()


def linux_monitor_identity(display, monitor, index):
    screen = display.get_default_screen()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        connector = screen.get_monitor_plug_name(index) if index >= 0 else None
    model = " ".join(dict.fromkeys(filter(None, (monitor.get_manufacturer(), monitor.get_model()))))
    outputs = list(Path("/sys/class/drm").glob("card*-*/edid"))
    # Match the connector, never assign another monitor's EDID by list order.
    exact = [item for item in outputs if item.parent.name.partition("-")[2] == connector]
    if not exact and display.get_n_monitors() == 1:
        for item in outputs:
            try:
                if (item.parent / "status").read_text().strip() == "connected":
                    exact.append(item)
            except OSError:
                continue
    if len(exact) == 1:
        try:
            edid = exact[0].read_bytes()
        except OSError:
            edid = b""
        if len(edid) >= 128 and edid[:8] == bytes.fromhex("00ffffffffffff00"):
            connector = exact[0].parent.name.partition("-")[2]
            for start in (54, 72, 90, 108):
                descriptor = edid[start:start + 18]
                if descriptor[:5] == b"\x00\x00\x00\xfc\x00":
                    name = descriptor[5:].decode("ascii", "replace").strip(" \r\n\x00")
                    if name:
                        model = name
                        break
    return dict(model=model, connector=connector or "")


def display_snapshot_linux(player_pid, capture):
    import gi
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib

    Gdk.init_check([])
    display = Gdk.Display.get_default()
    if display is None:
        raise RuntimeError("Session graphique indisponible.")
    x11 = display.__gtype__.name == "GdkX11Display"
    gnome_portal = not x11 and "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    monitor = display.get_primary_monitor() or display.get_monitor(0)
    screen = display.get_default_screen()
    if player_pid < 0:
        monitor = display.get_monitor(-player_pid - 1)
    elif player_pid and display.get_n_monitors() > 1:
        if not x11:
            if gnome_portal and not capture:
                return {"portal": True}
            raise RuntimeError("Sortie du lecteur indéterminée en Wayland avec plusieurs moniteurs.")
        for window in reversed(screen.get_window_stack() or []):
            try:
                found, _, _, value = Gdk.property_get(window, Gdk.Atom.intern("_NET_WM_PID", False),
                                                      Gdk.Atom.intern("CARDINAL", False), 0, 4, False)
                if found and value and (list(value) == [player_pid] or
                                        int.from_bytes(bytes(value)[:4], sys.byteorder) == player_pid):
                    monitor = display.get_monitor_at_window(window)
                    break
            except (TypeError, ValueError, OverflowError):
                continue
        else:
            raise RuntimeError("Sortie du lecteur indéterminée.")
    if monitor is None:
        raise RuntimeError("Aucun moniteur détecté.")
    rect = monitor.get_geometry()
    scale = monitor.get_scale_factor()
    index = next((i for i in range(display.get_n_monitors()) if display.get_monitor(i) == monitor), -1)
    identity = linux_monitor_identity(display, monitor, index)
    grim = shutil.which("grim") if not x11 else None
    info = dict(width=rect.width * scale, height=rect.height * scale,
                **identity, estimated=not x11, capture=bool(x11 or grim))
    if not capture and gnome_portal:
        info["capture"] = False
        info["portal"] = True
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            state = bus.call_sync(MUTTER_DISPLAY, MUTTER_DISPLAY_PATH, MUTTER_DISPLAY, "GetCurrentState",
                                  None, None, Gio.DBusCallFlags.NO_AUTO_START, 800, None).unpack()
            for spec, modes, properties in state[1]:
                logical = next((item for item in state[2] if spec in item[5]), None)
                if logical is None or logical[:2] != (rect.x, rect.y):
                    continue
                for _, width, height, _, _, _, flags in modes:
                    if flags.get("is-current"):
                        if logical[3] in (1, 3, 5, 7):
                            width, height = height, width
                        info.update(width=width, height=height, connector=spec[0],
                                    model=properties.get("display-name") or info["model"], estimated=False)
                        break
                break
        except (GLib.Error, IndexError, TypeError, ValueError):
            pass
    if not capture:
        return info
    if x11:
        image = Gdk.pixbuf_get_from_window(screen.get_root_window(), rect.x, rect.y, rect.width, rect.height)
    else:
        if not grim:
            raise RuntimeError("Capture Wayland indisponible. Une session compatible avec grim est nécessaire.")
        region = f"{rect.x},{rect.y} {rect.width}x{rect.height}"
        factor = min(240 / rect.width, 135 / rect.height, 1)
        try:
            raw = subprocess.run([grim, "-g", region, "-s", str(factor), "-t", "png", "-"],
                                 capture_output=True, timeout=8)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError("Grim n’a pas reçu l’image du moniteur en 8 secondes. Relance la capture.") from error
        if raw.returncode != 0:
            raise RuntimeError("Capture indisponible sur ce bureau Wayland.")
        loader = GdkPixbuf.PixbufLoader.new_with_type("png")
        loader.write(raw.stdout)
        loader.close()
        image = loader.get_pixbuf()
    if image is None:
        raise RuntimeError("Lecture du moniteur indisponible.")
    width, height = preview_size(image.get_width(), image.get_height())
    image = image.scale_simple(width, height, GdkPixbuf.InterpType.BILINEAR)
    if image.get_has_alpha():
        output = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, width, height)
        output.fill(0)
        image.composite(output, 0, 0, width, height, 0, 0, 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
        image = output
    ok, png = image.save_to_bufferv("png", [], [])
    if not ok:
        raise RuntimeError("Impossible d’encoder la capture.")
    return bytes(png)


def orient_desktop_mutter(connector, transform):
    from gi.repository import Gio, GLib

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        state = bus.call_sync(MUTTER_DISPLAY, MUTTER_DISPLAY_PATH, MUTTER_DISPLAY, "GetCurrentState",
                              None, None, Gio.DBusCallFlags.NO_AUTO_START, 900, None)
        serial, monitors, logical, properties = state.unpack()
        if connector:
            targets = [item for item in logical if any(spec[0] == connector for spec in item[5])]
        else:
            targets = logical
        if not targets and len(logical) == 1:
            targets = logical
        if len(targets) != 1 or len(targets[0][5]) != 1:
            raise RuntimeError("Sortie GNOME indéterminée. Vérifie la configuration des moniteurs.")
        target = targets[0]
        if target[3] == transform:
            return False
        active_modes = {}
        for spec, modes, monitor_properties in monitors:
            for mode in modes:
                if mode[-1].get("is-current"):
                    flags = {}
                    if "is-underscanning" in monitor_properties:
                        flags["underscanning"] = GLib.Variant("b", monitor_properties["is-underscanning"])
                    if "color-mode" in monitor_properties:
                        flags["color-mode"] = GLib.Variant("u", monitor_properties["color-mode"])
                    active_modes[tuple(spec)] = (spec[0], mode[0], flags)
                    break
        layout = []
        for item in logical:
            x, y, scale, rotation, primary, outputs, _ = item
            layout.append((x, y, scale, transform if item == target else rotation, primary,
                           [active_modes[tuple(spec)] for spec in outputs]))
        global_options = {}
        if properties.get("supports-changing-layout-mode") and "layout-mode" in properties:
            global_options["layout-mode"] = GLib.Variant("u", properties["layout-mode"])
        original = state.get_child_value(3)
        lease = original.lookup_value("monitors-for-lease", None)
        if lease is not None:
            global_options["monitors-for-lease"] = lease
        # La méthode de session applique la rotation sans boîte de confirmation. Le client
        # réapplique la valeur enregistrée par la régie à la prochaine ouverture de session.
        arguments = GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (serial, 1, layout, global_options))
        bus.call_sync(MUTTER_DISPLAY, MUTTER_DISPLAY_PATH, MUTTER_DISPLAY, "ApplyMonitorsConfig",
                      arguments, None, Gio.DBusCallFlags.NO_AUTO_START, 2200, None)
    except (GLib.Error, KeyError) as error:
        raise RuntimeError(f"GNOME a refusé l’orientation de l’écran. {error}") from error
    return True


def orient_desktop_linux(player_pid, orientation):
    import gi
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk

    Gdk.init_check([])
    display = Gdk.Display.get_default()
    if display is None:
        raise RuntimeError("Session graphique indisponible.")
    info = display_snapshot_linux(player_pid, False)
    connector = info.get("connector")
    index = ORIENTATIONS.index(orientation)
    wayland = (display.__gtype__.name == "GdkWaylandDisplay"
               or os.environ.get("XDG_SESSION_TYPE") == "wayland")
    if wayland and "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        return orient_desktop_mutter(connector, (0, 1, 3)[index])

    utility = "wlr-randr" if wayland else "xrandr"
    executable = shutil.which(utility)
    if not executable:
        raise RuntimeError(f"Installe {utility if wayland else 'x11-xserver-utils'} sur ce lecteur.")

    def command(*args):
        result = subprocess.run([executable, *args], capture_output=True, text=True, timeout=2,
                                env={**os.environ, "LC_ALL": "C"})
        if result.returncode:
            message = result.stderr.strip() or "Le bureau a refusé l’orientation."
            raise RuntimeError(f"{utility} · {message}")
        return result.stdout

    outputs = {}
    if wayland:
        # La sortie texte existe aussi dans les anciennes versions de wlr-randr.
        output = None
        enabled = False
        for line in command().splitlines():
            if line and not line[0].isspace():
                output = line.split()[0]
                enabled = False
            elif line.strip() == "Enabled: yes":
                enabled = True
            elif output and enabled and line.strip().startswith("Transform:"):
                outputs[output] = line.partition(":")[2].strip()
        desired, flag = ("normal", "90", "270")[index], "--transform"
    else:
        for line in command("--query").splitlines():
            match = re.match(r"^(\S+) connected (?:primary )?\d+x\d+[-+]\d+[-+]\d+\s+([^()]*)", line)
            if match:
                fields = match[2].split()
                outputs[match[1]] = fields[0] if fields and fields[0] in ("left", "right", "inverted") else "normal"
        desired, flag = ("normal", "left", "right")[index], "--rotate"
    if connector not in outputs:
        if len(outputs) == 1:
            connector = next(iter(outputs))
        else:
            raise RuntimeError("La sortie à tourner n’a pas pu être identifiée.")
    if outputs[connector] == desired:
        return False
    command("--output", connector, flag, desired)
    return True


def orient_desktop_windows(player_pid, orientation):
    import ctypes as c
    from ctypes import wintypes as w

    connector = display_snapshot_windows(player_pid, False)["connector"]
    user = c.windll.user32

    class DisplayMode(c.Structure):
        # Branche écran de DEVMODEW (l’union imprimante a la même taille).
        _fields_ = [
            ("device", w.WCHAR * 32), ("spec_version", w.WORD), ("driver_version", w.WORD),
            ("size", w.WORD), ("driver_extra", w.WORD), ("fields", w.DWORD),
            ("position", w.POINT), ("orientation", w.DWORD), ("fixed_output", w.DWORD),
            ("printer_fields", w.WORD * 5), ("form", w.WCHAR * 32), ("log_pixels", w.WORD),
            ("bits_per_pixel", w.DWORD), ("width", w.DWORD), ("height", w.DWORD),
            ("display_fields", w.DWORD * 10),
        ]

    query = user.EnumDisplaySettingsW
    query.argtypes = (w.LPCWSTR, w.DWORD, c.POINTER(DisplayMode))
    query.restype = w.BOOL
    change = user.ChangeDisplaySettingsExW
    change.argtypes = (w.LPCWSTR, c.POINTER(DisplayMode), w.HWND, w.DWORD, c.c_void_p)
    change.restype = w.LONG
    mode = DisplayMode(size=c.sizeof(DisplayMode))
    if not query(connector, 0xffffffff, c.byref(mode)):
        raise RuntimeError("Windows ne peut pas lire le mode de cet écran.")
    desired = (0, 1, 3)[ORIENTATIONS.index(orientation)]
    if mode.orientation == desired:
        return False
    if (mode.orientation - desired) % 2:
        mode.width, mode.height = mode.height, mode.width
    mode.orientation = desired
    mode.fields |= 0x00000080 | 0x00080000 | 0x00100000  # DM_DISPLAYORIENTATION, DM_PELSWIDTH, DM_PELSHEIGHT
    result = change(connector, c.byref(mode), None, 2, None)  # CDS_TEST
    if result == 0:
        result = change(connector, c.byref(mode), None, 1, None)  # CDS_UPDATEREGISTRY
    if result != 0:
        raise RuntimeError(f"Windows a refusé l’orientation de cet écran (code {result}).")
    return True


def preview_size(width, height):
    scale = min(240 / width, 135 / height, 1)
    return max(1, round(width * scale)), max(1, round(height * scale))


def load_local_image(path, width, height):
    from gi.repository import GdkPixbuf

    # Appliquer l’orientation EXIF avant le calcul du cadrage.
    side = max(width, height, 1)
    return GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), side, side, True).apply_embedded_orientation()


def fit_local_image(pixbuf, width, height):
    from gi.repository import GdkPixbuf

    original_width, original_height = pixbuf.get_width(), pixbuf.get_height()
    scale = min(width / original_width, height / original_height)
    size = max(1, round(original_width * scale)), max(1, round(original_height * scale))
    if size == (original_width, original_height):
        return pixbuf
    return pixbuf.scale_simple(*size, GdkPixbuf.InterpType.BILINEAR)


def image_fit_rect(source_width, source_height, width, height):
    """Contain, sans recadrage, centré dans la surface réellement allouée."""
    if min(source_width, source_height, width, height) <= 0:
        return (0, 0, 0, 0)
    scale = min(width / source_width, height / source_height)
    w = max(1, min(width, round(source_width * scale)))
    h = max(1, min(height, round(source_height * scale)))
    return (width - w) // 2, (height - h) // 2, w, h


def local_image_canvas(Gtk):
    """Le média est une surcouche : sa taille naturelle ne contraint pas la fenêtre."""
    from gi.repository import GdkPixbuf
    area = Gtk.Overlay()
    area.set_hexpand(True)
    area.set_vexpand(True)
    background = Gtk.DrawingArea()
    background.get_style_context().add_class("local-image")
    area.add(background)
    image = Gtk.Image()
    image.set_halign(Gtk.Align.CENTER)
    image.set_valign(Gtk.Align.CENTER)
    area.add_overlay(image)
    area.set_overlay_pass_through(image, True)
    area.picture = None
    area.fitted_key = None

    def resize(widget, allocation):
        picture = widget.picture
        width, height = allocation.width, allocation.height
        if picture is None or min(width, height) <= 0:
            return
        _, _, w, h = image_fit_rect(picture.get_width(), picture.get_height(), width, height)
        key = (w, h)
        if key != widget.fitted_key:
            widget.fitted_key = key
            fitted = picture if key == (picture.get_width(), picture.get_height()) else picture.scale_simple(w, h, GdkPixbuf.InterpType.BILINEAR)
            image.set_from_pixbuf(fitted)

    def set_picture(picture):
        area.picture = picture
        area.fitted_key = None
        if picture is None:
            image.clear()
        else:
            resize(area, area.get_allocation())
        area.queue_resize()

    area.set_picture = set_picture
    area.connect("size-allocate", resize)
    return area


def local_image_preview(pixbuf, screen_size):
    from gi.repository import GdkPixbuf

    width, height = preview_size(*screen_size)
    picture = fit_local_image(pixbuf, width, height)
    picture_width, picture_height = picture.get_width(), picture.get_height()
    x, y = (width - picture_width) // 2, (height - picture_height) // 2
    frame = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, width, height)
    frame.fill(0)
    picture.composite(frame, x, y, picture_width, picture_height, x, y, 1, 1,
                      GdkPixbuf.InterpType.NEAREST, 255)
    ok, png = frame.save_to_bufferv("png", [], [])
    if not ok:
        raise RuntimeError("Impossible d’encoder l’aperçu de l’image locale.")
    return bytes(png)


def player_render_preview(base=None):
    base = base or RENDER_PREVIEW
    import struct
    import zlib

    token = secrets.token_hex(12)
    request = base.with_suffix(".request")
    temporary = base.with_suffix(".new")
    output = base.with_suffix(".rgb")
    temporary.write_text(token + "\n", encoding="ascii")
    temporary.replace(request)
    try:
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            try:
                with output.open("rb") as stream:
                    if stream.readline(26) == token.encode() + b"\n":
                        width, height = map(int, stream.readline(16).split())
                        if not (1 <= width <= 240 and 1 <= height <= 135):
                            raise ValueError("Dimensions d’aperçu invalides.")
                        stride = width * 3
                        pixels = stream.read(stride * height + 1)
                        if len(pixels) != stride * height:
                            raise ValueError("Image du lecteur incomplète.")
                        raw = b"".join(b"\0" + pixels[row:row + stride] for row in range(0, len(pixels), stride))

                        def chunk(kind, data):
                            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

                        return (b"\x89PNG\r\n\x1a\n" +
                                chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
                                chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))
            except FileNotFoundError:
                pass
            time.sleep(.10)
        raise RuntimeError("Le lecteur n’a pas produit d’image. Réessaie quand le flux est en lecture.")
    finally:
        request.unlink(missing_ok=True)


class PortalCapture:
    name = "org.freedesktop.portal.Desktop"
    path = "/org/freedesktop/portal/desktop"
    interface = "org.freedesktop.portal.ScreenCast"

    def __init__(self):
        self.session = None
        self.stream = None
        self.bus = None
        self.lock = threading.Lock()
        self.token_path = STATE / "screen-cast-restore-token"
        self.restore_token = None
        try:
            token = self.token_path.read_text(encoding="utf-8").strip()
            if token and len(token) <= 4096:
                self.restore_token = token
        except (OSError, ValueError):
            pass

    def save_restore_token(self, token):
        self.restore_token = token if isinstance(token, str) and token else None
        try:
            if not self.restore_token:
                self.token_path.unlink(missing_ok=True)
                return
            self.token_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.token_path.with_name(self.token_path.name + "." + secrets.token_hex(8))
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(self.restore_token)
                os.replace(temporary, self.token_path)
            finally:
                temporary.unlink(missing_ok=True)
        except OSError as error:
            print("Capture Wayland : sauvegarde de l’autorisation impossible : " + str(error), flush=True)

    @property
    def needs_consent(self):
        return not self.stream and not self.restore_token

    def request(self, method, signature, arguments, options, timeout):
        from gi.repository import Gio, GLib

        token = "ndi_" + secrets.token_hex(12)
        options = {**options, "handle_token": GLib.Variant("s", token)}
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        path = f"{self.path}/request/{sender}/{token}"
        context = GLib.MainContext.new()
        loop = GLib.MainLoop.new(context, False)
        response = None

        def received(_bus, _sender, _path, _interface, _signal, parameters):
            nonlocal response
            response = parameters.unpack()
            loop.quit()

        def expired(*_):
            loop.quit()
            return GLib.SOURCE_REMOVE

        timer = GLib.timeout_source_new(timeout * 1000)
        context.push_thread_default()
        try:
            subscription = self.bus.signal_subscribe(self.name, "org.freedesktop.portal.Request",
                                                     "Response", path, None, Gio.DBusSignalFlags.NONE, received)
            try:
                (request_path,) = self.bus.call_sync(
                    self.name, self.path, self.interface, method, GLib.Variant(signature, (*arguments, options)),
                    GLib.VariantType.new("(o)"), Gio.DBusCallFlags.NONE, 3000, None).unpack()
                if request_path != path:
                    raise RuntimeError("Le portail a renvoyé une requête de partage inattendue.")
                timer.set_callback(expired)
                timer.attach(context)
                loop.run()
                if response is None:
                    self.close(path, "Request")
                    raise RuntimeError("Le délai d’autorisation a expiré. Relance la capture et valide sur Ubuntu.")
                if response[0] != 0:
                    raise RuntimeError("Partage d’écran annulé ou refusé sur Ubuntu.")
                return response[1]
            finally:
                self.bus.signal_unsubscribe(subscription)
        finally:
            timer.destroy()
            context.pop_thread_default()

    def close(self, path, interface):
        from gi.repository import Gio, GLib

        try:
            self.bus.call_sync(self.name, path, "org.freedesktop.portal." + interface, "Close",
                               None, None, Gio.DBusCallFlags.NONE, 1000, None)
        except GLib.Error:
            pass

    def snapshot(self, allow_prompt, geometry=None):
        with self.lock:
            return self.snapshot_locked(allow_prompt, geometry)

    def snapshot_locked(self, allow_prompt, geometry):
        from gi.repository import Gio, GLib

        gst = shutil.which("gst-launch-1.0")
        if not gst:
            raise RuntimeError("Installe les dépendances GStreamer sur le lecteur Ubuntu.")
        try:
            if self.session is None:
                if not allow_prompt and not self.restore_token:
                    raise RuntimeError("Clique sur Autoriser la capture puis valide le partage sur Ubuntu.")
                self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                version = self.bus.call_sync(self.name, self.path, "org.freedesktop.DBus.Properties", "Get",
                                             GLib.Variant("(ss)", (self.interface, "version")),
                                             GLib.VariantType.new("(v)"), Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
                if version < 4 and not allow_prompt:
                    self.save_restore_token(None)
                    raise RuntimeError("Le portail ne permet pas de restaurer l’autorisation. Autorise la capture sur Ubuntu.")
                session = self.request("CreateSession", "(a{sv})", (),
                                       {"session_handle_token": GLib.Variant("s", "ndi_" + secrets.token_hex(12))}, 4)
                self.session = session["session_handle"]
                selection = {"types": GLib.Variant("u", 1), "multiple": GLib.Variant("b", True)}
                if version >= 4:
                    selection["persist_mode"] = GLib.Variant("u", 2)
                    if self.restore_token:
                        selection["restore_token"] = GLib.Variant("s", self.restore_token)
                # Restore tokens are single-use. Keep only the replacement returned by Start.
                self.save_restore_token(None)
                self.request("SelectSources", "(oa{sv})", (self.session,), selection, 4)
                result = self.request("Start", "(osa{sv})", (self.session, ""), {}, 55)
                self.stream = result["streams"]
                if self.stream and version >= 4:
                    self.save_restore_token(result.get("restore_token"))
                print("Capture Wayland : moniteurs autorisés " + repr(self.stream), flush=True)
                if not self.stream:
                    raise RuntimeError("Aucun moniteur autorisé par le portail.")
            response, fds = self.bus.call_with_unix_fd_list_sync(
                self.name, self.path, self.interface, "OpenPipeWireRemote",
                GLib.Variant("(oa{sv})", (self.session, {})), GLib.VariantType.new("(h)"),
                Gio.DBusCallFlags.NONE, 3000, None, None)
            fd = fds.get(response.unpack()[0])
            try:
                streams = self.stream
                if geometry is not None:
                    x, y, width, height = geometry
                    matches = [(n,p) for n,p in streams if tuple(p.get("position", ())) == (x,y)]
                    if len(matches) != 1:
                        # SDL and the portal may use different scale factors. Match a unique size only when position metadata is absent.
                        matches = [(n,p) for n,p in streams if not p.get("position") and tuple(p.get("size", ())) == (width,height)]
                    if len(matches) != 1:
                        raise RuntimeError(f"Moniteur non identifiable : position {x},{y}, taille {width}x{height}. Autorise tous les écrans ; consulte lancement.log.")
                    node, props = matches[0]
                elif len(streams) == 1:
                    node, props = streams[0]
                else:
                    raise RuntimeError("Moniteur principal non identifiable.")
                serial = props.get("pipewire-serial")
                target = f"path={node}"
                result = subprocess.run(
                    [gst, "-q", "pipewiresrc", f"fd={fd}", target, "num-buffers=1",
                     "!", "videoconvert", "!", "videoscale", "add-borders=true",
                     "!", "video/x-raw,format=RGB,width=240,height=135,pixel-aspect-ratio=1/1",
                     "!", "pngenc", "!", "fdsink", "fd=1", "sync=false"],
                    capture_output=True, pass_fds=(fd,), timeout=8)
            finally:
                os.close(fd)
            if result.returncode or not result.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
                if b"no element" in result.stderr or b"no property" in result.stderr:
                    raise RuntimeError("Un module GStreamer manque sur Ubuntu. Installe les paquets indiqués dans le README.")
                detail = result.stderr.decode("utf-8", "replace").strip()[-180:]
                raise RuntimeError("PipeWire : capture impossible. " + detail)
            return result.stdout
        except (GLib.Error, KeyError, ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
            print("Capture Wayland : " + repr(error), flush=True)
            # Keep a granted session on mapping / frame errors. Only reopen when the portal rejects the session itself.
            if not self.stream or isinstance(error, GLib.Error):
                if self.session:
                    self.close(self.session, "Session")
                self.session = self.stream = None
            if isinstance(error, RuntimeError):
                raise
            raise RuntimeError("Capture Wayland : " + str(error)[:200]) from error


def display_snapshot_windows(player_pid, capture, point=None):
    import ctypes as c
    from ctypes import wintypes as w
    import struct
    import zlib

    user, gdi = c.windll.user32, c.windll.gdi32
    if not hasattr(user, "SetProcessDpiAwarenessContext") or not user.SetProcessDpiAwarenessContext(c.c_void_p(-4)):
        user.SetProcessDPIAware()
    callback_type = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

    class Monitor(c.Structure):
        _fields_ = [("size", w.DWORD), ("area", w.RECT), ("work", w.RECT),
                    ("flags", w.DWORD), ("name", w.WCHAR * 32)]

    class Device(c.Structure):
        _fields_ = [("size", w.DWORD), ("name", w.WCHAR * 32), ("description", w.WCHAR * 128),
                    ("flags", w.DWORD), ("id", w.WCHAR * 128), ("key", w.WCHAR * 128)]

    for library, name, result, args in (
        (user, "EnumWindows", w.BOOL, (callback_type, w.LPARAM)),
        (user, "GetWindowThreadProcessId", w.DWORD, (w.HWND, c.POINTER(w.DWORD))),
        (user, "IsWindowVisible", w.BOOL, (w.HWND,)),
        (user, "IsIconic", w.BOOL, (w.HWND,)),
        (user, "MonitorFromWindow", w.HANDLE, (w.HWND, w.DWORD)),
        (user, "MonitorFromPoint", w.HANDLE, (w.POINT, w.DWORD)),
        (user, "GetMonitorInfoW", w.BOOL, (w.HANDLE, c.POINTER(Monitor))),
        (user, "EnumDisplayDevicesW", w.BOOL, (w.LPCWSTR, w.DWORD, c.POINTER(Device), w.DWORD)),
        (user, "GetDC", w.HDC, (w.HWND,)),
        (user, "ReleaseDC", c.c_int, (w.HWND, w.HDC)),
        (gdi, "CreateCompatibleDC", w.HDC, (w.HDC,)),
        (gdi, "CreateDIBSection", w.HBITMAP, (w.HDC, c.c_void_p, w.UINT, c.POINTER(c.c_void_p), w.HANDLE, w.DWORD)),
        (gdi, "SelectObject", w.HANDLE, (w.HDC, w.HANDLE)),
        (gdi, "SetStretchBltMode", c.c_int, (w.HDC, c.c_int)),
        (gdi, "StretchBlt", w.BOOL, (w.HDC, c.c_int, c.c_int, c.c_int, c.c_int,
                                    w.HDC, c.c_int, c.c_int, c.c_int, c.c_int, w.DWORD)),
        (gdi, "GdiFlush", w.BOOL, ()),
        (gdi, "DeleteObject", w.BOOL, (w.HANDLE,)),
        (gdi, "DeleteDC", w.BOOL, (w.HDC,)),
    ):
        function = getattr(library, name)
        function.restype, function.argtypes = result, args
    window = None

    @callback_type
    def find_window(handle, _):
        nonlocal window
        owner = w.DWORD()
        user.GetWindowThreadProcessId(handle, c.byref(owner))
        if owner.value == player_pid and user.IsWindowVisible(handle) and not user.IsIconic(handle):
            window = handle
            return False
        return True

    if player_pid:
        user.EnumWindows(find_window, 0)
        if not window:
            raise RuntimeError("Fenêtre du lecteur introuvable.")
    monitor = Monitor(size=c.sizeof(Monitor))
    handle = user.MonitorFromPoint(w.POINT(*point), 0) if point is not None else user.MonitorFromWindow(window, 1)
    if not handle or not user.GetMonitorInfoW(handle, c.byref(monitor)):
        raise RuntimeError("Aucun moniteur détecté.")
    rect = monitor.area
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if not capture:
        device = Device(size=c.sizeof(Device))
        model = ""
        if user.EnumDisplayDevicesW(monitor.name, 0, c.byref(device), 0):
            model = device.description
            identifier = device.id.split("\\")
            if len(identifier) > 1 and identifier[0] == "MONITOR" and identifier[1] != "Default_Monitor":
                model = f"{model} · {identifier[1]}" if model else identifier[1]
        return dict(width=width, height=height, model=model, connector=monitor.name, capture=True,
                    bounds=(rect.left, rect.top, width, height))
    w_out, h_out = preview_size(width, height)
    header = c.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, w_out, -h_out, 1, 32, 0, 0, 0, 0, 0, 0))
    dc = user.GetDC(None)
    if not dc:
        raise RuntimeError("Session graphique Windows indisponible.")
    memory = bitmap = previous = None
    try:
        memory = gdi.CreateCompatibleDC(dc)
        pixels = c.c_void_p()
        bitmap = gdi.CreateDIBSection(dc, header, 0, c.byref(pixels), None, 0)
        if not memory or not bitmap or not pixels:
            raise RuntimeError("Impossible d’allouer la capture Windows.")
        previous = gdi.SelectObject(memory, bitmap)
        if not previous or previous == c.c_void_p(-1).value:
            previous = None
            raise RuntimeError("Impossible de sélectionner le bitmap Windows.")
        gdi.SetStretchBltMode(memory, 4)
        if not gdi.StretchBlt(memory, 0, 0, w_out, h_out, dc, rect.left, rect.top, width, height, 0x40CC0020):
            raise RuntimeError("Impossible de capturer l’affichage Windows.")
        gdi.GdiFlush()
        pixels = c.string_at(pixels, w_out * h_out * 4)
    finally:
        if previous:
            gdi.SelectObject(memory, previous)
        if bitmap:
            gdi.DeleteObject(bitmap)
        if memory:
            gdi.DeleteDC(memory)
        user.ReleaseDC(None, dc)
    scanlines = bytearray()
    for start in range(0, len(pixels), w_out * 4):
        scanlines.append(0)
        for offset in range(start, start + w_out * 4, 4):
            scanlines.extend((pixels[offset + 2], pixels[offset + 1], pixels[offset]))

    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w_out, h_out, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(scanlines, 1)) + chunk(b"IEND", b""))


def waiting_update_message(recommendation):
    if not isinstance(recommendation, dict):
        return ""
    version = recommendation.get("version")
    state = recommendation.get("state")
    offered = release_number(version)
    installed = release_number(SOFTWARE_VERSION)
    if not offered or offered < installed:
        return ""
    if state == "available":
        return f"Mise à jour {version} disponible depuis la régie"
    if state in ("unsupported", "key_required"):
        return f"Mise à jour {version} disponible · intervention sur la régie"
    return ""


def waiting_qr_matrix(details):
    details = details or {}
    return details.get("qr_matrix", details.get("qr"))


def waiting_qr_visible(details, index):
    details = details or {}
    outputs = details.get("qr_outputs")
    return bool(waiting_qr_matrix(details)) and (outputs.get(str(index), False) is True if isinstance(outputs, dict) else True)


def waiting_group(details):
    group = details.get("group")
    if isinstance(group, str) and 0 < len(group) <= 80 and group.strip() and group.isprintable():
        return f"Groupe · {group.strip()}"
    return ""


def waiting_output_name(details, index):
    names = (details or {}).get("output_names", {})
    name = names.get(str(index), "") if isinstance(names, dict) else ""
    name = name.strip()[:80] if isinstance(name, str) and name.isprintable() else ""
    return "Écran " + str(int(index) + 1) + (" (" + name + ")" if name else "")


def identification_labels(reply):
    details = reply.get("waiting")
    if reply.get("identify") is not True or not isinstance(details, dict):
        return None
    name = details.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    name = "".join(char if char.isprintable() else " " for char in name[:80]).strip()
    return (name, waiting_group(details) or "Sans groupe") if name else None


def replace_overlay_file(path, data):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def bundled_layer_shell_directory():
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64") and struct.calcsize("P") == 8:
        architecture = "amd64"
    elif machine.startswith("arm") or machine == "aarch64":
        architecture = "arm64" if struct.calcsize("P") == 8 else "armhf"
    else:
        return None
    distributions = IDENTIFICATION_RUNTIME.get("files", {})
    if not distributions:
        return None
    try:
        codename = platform.freedesktop_os_release().get("VERSION_CODENAME", "")
    except (AttributeError, OSError):
        codename = ""
    files = distributions.get(codename, distributions.get("bookworm", {})).get(architecture)
    expected = {"libgtk-layer-shell.so.0", "GtkLayerShell-0.1.typelib"}
    if not files or set(files) != expected:
        return None
    revision = digest({name: value.encode("ascii") for name, value in files.items()})[:24]
    folder = STATE / "identification-gtk" / revision
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, encoded in files.items():
        data = gzip.decompress(b64decode(encoded, validate=True))
        path = folder / name
        if not path.is_file() or path.read_bytes() != data:
            replace_overlay_file(path, data)
    notice = folder / "copyright"
    if not notice.is_file():
        replace_overlay_file(notice, IDENTIFICATION_RUNTIME["copyright"].encode("utf-8"))
    return folder


def layer_shell_module(gi):
    try:
        gi.require_version("GtkLayerShell", "0.1")
    except ValueError:
        folder = bundled_layer_shell_directory()
        if folder is None:
            return None
        gi.require_version("GIRepository", "2.0")
        from gi.repository import GIRepository
        repository = GIRepository.Repository
        repository.prepend_search_path(str(folder))
        repository.prepend_library_path(str(folder))
        gi.require_version("GtkLayerShell", "0.1")
    from gi.repository import GtkLayerShell
    return GtkLayerShell if GtkLayerShell.is_supported() else None


def supports_identification(program):
    try:
        check = subprocess.run([str(program), "--identification"], capture_output=True, timeout=2)
        return check.returncode == 0 and check.stdout.strip() == b"identification"
    except (OSError, subprocess.SubprocessError):
        return False


def supports_multi_outputs(program):
    try:
        result = subprocess.run([str(program), "--multi-ecrans"], capture_output=True, timeout=2)
        return result.returncode == 0 and result.stdout.strip() == b"multi-ecrans-1"
    except (OSError, subprocess.SubprocessError):
        return False


def stable_ndi_engine(program):
    try:
        result=subprocess.run([str(program),"--ndi-stable"],capture_output=True,timeout=2)
        return result.returncode==0 and result.stdout.strip()==b"ndi-stable-1"
    except (OSError,subprocess.SubprocessError):
        return False


def updated_identification_player(program, log):
    if not IDENTIFICATION_RENDER_SOURCE or stable_ndi_engine(program):
        return program
    compiler = shutil.which("gcc")
    pkg_config = shutil.which("pkg-config")
    include = APP / "ndi-sdk/include"
    library = APP / "lib/libndi.so.6"
    if not compiler or not pkg_config or not (include / "Processing.NDI.Lib.h").is_file() or not library.is_file():
        print("Identification SDL : outils de compilation ou en-têtes NDI locaux indisponibles.", file=log)
        return program

    revision = sha256(IDENTIFICATION_RENDER_SOURCE).hexdigest()[:24]
    folder = STATE / "identification-rendu" / revision
    engine = folder / "lecteur-ndi-ubuntu"
    if engine.is_file() and supports_multi_outputs(engine) and stable_ndi_engine(engine):
        return str(engine)
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        flags = shlex.split(subprocess.check_output([pkg_config, "--cflags", "--libs", "sdl2"],
                                                    text=True, stderr=subprocess.PIPE, timeout=2))
        with TemporaryDirectory(dir=folder) as directory:
            source = Path(directory) / "lecteur-ndi-ubuntu.c"
            pending = Path(directory) / engine.name
            source.write_bytes(IDENTIFICATION_RENDER_SOURCE)
            subprocess.run([compiler, "-O2", "-std=c11", "-I", str(include), str(source), *flags,
                            str(library), "-o", str(pending)], check=True, capture_output=True, timeout=14)
            if not supports_multi_outputs(pending) or not stable_ndi_engine(pending):
                raise RuntimeError("Le nouveau moteur ne répond pas au test de stabilité NDI.")
            pending.replace(engine)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        details = getattr(error, "stderr", None)
        detail = details.decode(errors="replace")[-240:] if isinstance(details, bytes) else details or str(error)
        print(f"Identification SDL : {detail}", file=log)
        return program
    print(f"Moteur SDL pour l’identification prêt : {engine}", file=log)
    return str(engine)


def identification_filter():
    return (f"drawtext=textfile={IDENTIFICATION_TEXT.name}:reload=1:expansion=none:fontcolor=white:"
            "fontsize=max(11\\,min(h/32\\,w/34)):box=1:boxcolor=black@0.72:boxborderw=8:"
            "x=max(8\\,w-tw-20):y=max(8\\,h-th-20)")


def waiting_key(identity):
    return [identity["server"], identity["id"]]


def restore_waiting_details(identity, log):
    if identity:
        try:
            saved = read_json(WAITING_SETTINGS)
            if isinstance(saved, dict) and saved.get("screen") == waiting_key(identity):
                return saved.get("waiting")
        except (ValueError, OSError) as error:
            print(f"Détails de l’écran d’attente : {error}", file=log)
    return None


def save_waiting_details(identity, details, log):
    try:
        write_json(WAITING_SETTINGS, dict(screen=waiting_key(identity), waiting=details))
    except OSError as error:
        print(f"Détails de l’écran d’attente : {error}", file=log)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class RegieResponseError(RuntimeError):
    def __init__(self, status, message, code=None):
        super().__init__(f"HTTP {status} : {message}")
        self.reassociation_required = (
            (status, code) in ((403, "association_invalid"), (404, "screen_unknown"))
            or (status, message) in ((403, "Réassocie le récepteur depuis le tableau."), (404, "Écran inconnu."))
        )


def regie_unavailable(error):
    if isinstance(error, RegieResponseError) and error.reassociation_required:
        return REGIE_REPAIR
    return REGIE_UNAVAILABLE


_TRANSPORTS = {}
_TRANSPORT_LOCK = threading.Lock()

def reader_transport(server, identity, token):
    key = (server, identity, token)
    with _TRANSPORT_LOCK:
        if key not in _TRANSPORTS:
            _TRANSPORTS[key] = RegieTransport(server, identity, token, "reader", cache_path=PAIRING.with_name("transport.json"))
        return _TRANSPORTS[key]

def post(server, path, data, token=None, transport=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request(server + path, json.dumps(data).encode(), headers, method="POST")
    opener = transport or (reader_transport(server, data["id"], token) if token else build_opener(NoRedirect))
    try:
        if path == "/api/client-package":
            with opener.open(request, timeout=20) as response:
                body = response.read(2 * FULL_LIMIT + 1)
                if len(body) > 2 * FULL_LIMIT:
                    raise ValueError("Paquet de mise à jour trop volumineux.")
                return json.loads(body)
        with opener.open(request, timeout=3) as response:
            return json.load(response)
    except HTTPError as error:
        code = None
        with error:
            try:
                details = json.load(error)
                message = details.get("error", error.reason)
                code = details.get("code")
            except (AttributeError, ValueError, HTTPException):
                message = error.reason
        raise RegieResponseError(error.code, message, code) from error
    except HTTPException as error:
        raise OSError(f"Réponse HTTP interrompue ou invalide ({type(error).__name__}).") from error

def server_address(server):
    url = urlsplit(server)
    if (url.scheme not in ("http", "https") or not url.hostname or url.port == 0
            or url.path not in ("", "/") or url.query or url.fragment or url.username is not None):
        raise ValueError("Utilise https://ADRESSE_DU_PC:8766 ou http://ADRESSE_DU_PC:8765.")
    return server.rstrip("/")

def association():
    identity = read_json(PAIRING)
    if not isinstance(identity, dict) or any(
        not isinstance(identity.get(key), str) or not identity[key]
        for key in ("server", "serial", "id", "token")
    ):
        raise ValueError("Association absente ou invalide pour ce compte.")
    if identity["serial"] != serial():
        raise ValueError("Cette association appartient à un autre appareil. Utilise un code d’association propre à cet écran.")
    return identity

def check_connection(address=None):
    identity = association()
    server = server_address(address if address is not None else identity["server"])
    try:
        reply = post(server, "/api/poll", dict(id=identity["id"], boot=BOOT,
                     state="Démarrage", check=True), identity["token"])
        options(reply["options"])
    except (KeyError, TypeError) as error:
        raise RuntimeError(f"{server} : réponse du tableau invalide.") from error
    except (OSError, RuntimeError, ValueError) as error:
        raise RuntimeError(f"{server} : {error}") from error
    if address is not None and server != identity["server"]:
        write_json(PAIRING, {**identity, "server": server})
    print(f"Connexion et association vérifiées avec {server}.")

def local_ssh_fingerprints(directory=Path("/etc/ssh")):
    fingerprints = []
    for path in sorted(directory.glob("ssh_host_*_key.pub")):
        try:
            algorithm, encoded, *_ = path.read_text(encoding="utf-8").split()
            if not re.fullmatch(r"ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)", algorithm):
                continue
            key = b64decode(encoded, validate=True)
            name_length = int.from_bytes(key[:4], "big")
            if key[4:4 + name_length] != algorithm.encode("ascii") or len(key) <= 4 + name_length:
                continue
        except (OSError, ValueError):
            continue
        fingerprint = "SHA256:" + b64encode(sha256(key).digest()).decode("ascii").rstrip("=")
        if fingerprint not in fingerprints:
            fingerprints.append(fingerprint)
    if not fingerprints:
        raise ValueError("Aucune clé d’hôte SSH lisible dans /etc/ssh. Vérifie l’installation d’OpenSSH sur le lecteur.")
    return ssh_fingerprints(fingerprints)


def pair(server, code):
    server = server_address(server)
    transport = RegieTransport(server, "", code, "pair")
    board = serial()
    data = dict(serial=board, kind=DEVICE_KIND, options=initial_settings())
    if os.environ.get("SOUNDLIVE_AUDIO_ONLY") == "1":
        data["reader_mode"] = "audio"
    if not WINDOWS and code.startswith(SSH_PAIRING_PREFIX):
        if not os.environ.get("SOUNDLIVE_INSTALL_FINGERPRINT"):
            raise ValueError("Utilise la commande complète d’installation affichée par la régie.")
        import pwd
        nonce = secrets.token_hex(32)
        data.update(nonce=nonce, ssh_user=pwd.getpwuid(os.getuid()).pw_name,
                    ssh_host_fingerprints=local_ssh_fingerprints())
        proof = ssh_pairing_proof(code, "request", data)
        result = post(server, "/api/enroll", {**data, "proof": proof}, transport=transport)
        signed = result.pop("proof", None)
        if (not isinstance(signed, str) or not re.fullmatch(r"[a-f0-9]{64}", signed)
                or not compare_digest(signed, ssh_pairing_proof(code, "response", {**result, "nonce": nonce}))):
            raise ValueError("Impossible de vérifier la réponse d’association de la régie.")
        print("Les empreintes SSH du lecteur ont été enregistrées sur la régie.")
    else:
        result = post(server, "/api/enroll", {**data, "code": code}, transport=transport)
    write_json(PAIRING, dict(server=server, serial=board, **result))
    print("Écran associé. Ouvre une nouvelle session pour lancer le lecteur.")


class LocalMedia:
    def __init__(self, identity):
        self.identity = identity
        self.folder = STATE / "medias" / sha256((identity or {}).get("id", "").encode()).hexdigest()
        self.manifest = self.folder / "lecture.json"
        self.applied = {"enabled": False, "items": []}
        try:
            cached = read_json(self.manifest) if identity else None
            if cached is not None:
                self.applied = media_config(cached)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self.desired = None
        self.catalog = None
        self.catalog_ids = None
        self.transfer = None
        self.request = None
        self.retry_at = 0
        self.error = ""
        self.play_error = ""
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.closed = threading.Event()
        self.ffplay = shutil.which("ffplay")
        if WINDOWS and (APP / "ffplay.exe").is_file():
            self.ffplay = str(APP / "ffplay.exe")
        elif not self.ffplay and not WINDOWS and not UBUNTU and (NDI / "bin/ffplay").is_file():
            self.ffplay = str(NDI / "bin/ffplay")
        self.index = 0
        self.deadline = None

    @property
    def enabled(self):
        return self.applied["enabled"]

    def path(self, item):
        return self.folder / (item["id"] + Path(item["name"]).suffix.lower())

    def receive(self, value, catalog=None):
        if value is None:
            return
        desired = media_config(value)
        library = media_items(catalog, MEDIA_LIBRARY_LIMIT) if catalog is not None else desired["items"]
        if desired != self.desired or library != self.catalog:
            self.desired = desired
            self.catalog = library
            self.catalog_ids = frozenset(item["id"] for item in library)
            self.retry_at = 0

    def report(self):
        error = self.error or self.play_error
        items = (self.desired or self.applied)["items"]
        if not error and self.needs_ffplay(items) and not self.ffplay:
            error = self.missing_ffplay()
        try:
            disk = media_disk(self.folder if self.folder.is_dir() else STATE)
        except OSError:
            disk = None
        catalog = self.catalog if self.catalog is not None else self.applied["items"]
        cached = [item["id"] for item in catalog if self.downloaded(item)]
        transfer = self.transfer
        return dict(revision=media_revision(self.applied), error=error, local=self.enabled,
                    disk=disk, cached=cached,
                    transfer=dict(id=transfer[0], received=transfer[1]) if transfer else None)

    def needs_ffplay(self, items):
        return any(WINDOWS or MEDIA_EXTENSIONS[self.path(item).suffix] != "image2" for item in items)

    @staticmethod
    def missing_ffplay():
        return ("FFplay est absent. Rends ffplay.exe accessible au lecteur."
                if WINDOWS else "FFplay est absent. Installe FFmpeg pour lire les vidéos locales.")

    def downloaded(self, item):
        path = self.path(item)
        try:
            return path.is_file() and path.stat().st_size == item["size"]
        except OSError:
            return False

    def download_wanted(self, item):
        catalog_ids = self.catalog_ids
        return not self.closed.is_set() and (catalog_ids is None or item["id"] in catalog_ids)

    def synchronize(self, items):
        self.folder.mkdir(parents=True, exist_ok=True)
        opener = reader_transport(self.identity["server"], self.identity["id"], self.identity["token"])
        for item in items:
            if not self.download_wanted(item):
                continue
            target = self.path(item)
            if self.downloaded(item):
                continue
            if item["size"] > media_available(media_disk(self.folder)):
                raise ValueError(f"Le fichier ferait dépasser le seuil de {MEDIA_DISK_PERCENT} % du disque du lecteur.")
            temporary = target.with_suffix(".part")
            query = urlencode({"id": self.identity["id"], "file": item["id"]})
            request = Request(self.identity["server"] + "/api/client-media?" + query,
                              headers={"Authorization": "Bearer " + self.identity["token"]})
            try:
                checksum = sha256()
                remaining = item["size"]
                self.transfer = (item["id"], 0)
                with opener.open(request, timeout=8) as response, temporary.open("wb") as handle:
                    while remaining and self.download_wanted(item):
                        data = response.read(min(MEDIA_CHUNK, remaining))
                        if not data or not self.download_wanted(item):
                            break
                        if len(data) > media_available(media_disk(self.folder)):
                            raise ValueError(f"Le disque du lecteur a atteint le seuil de {MEDIA_DISK_PERCENT} %.")
                        handle.write(data)
                        checksum.update(data)
                        remaining -= len(data)
                        self.transfer = (item["id"], item["size"] - remaining)
                if not self.download_wanted(item):
                    continue
                if remaining or checksum.hexdigest() != item["sha256"]:
                    raise ValueError("Fichier local incomplet ou différent de celui envoyé par la régie.")
                temporary.replace(target)
            finally:
                self.transfer = None
                temporary.unlink(missing_ok=True)

    def tick(self):
        now = time.monotonic()
        changed = False
        if self.request and self.request.done():
            try:
                self.request.result()
            except (OSError, HTTPException, ValueError) as error:
                self.error = f"Transfert des médias : {error}"
                self.retry_at = now + 8
            else:
                self.error = ""
            self.request = None
        desired = self.desired
        if desired is None:
            return False
        if desired != self.applied and (not desired["enabled"] or all(map(self.downloaded, desired["items"]))):
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                write_json(self.manifest, desired)
            except OSError as error:
                self.error = f"Enregistrement de la lecture locale : {error}"
            else:
                changed = self.enabled or desired["enabled"]
                self.applied = desired
                if changed:
                    self.index = 0
                    self.play_error = ""
        if not self.request and now >= self.retry_at:
            self.prune()
            selected = {item["id"] for item in desired["items"]}
            pending = [item for item in self.catalog if not self.downloaded(item)]
            if pending:
                pending.sort(key=lambda item: item["id"] not in selected)
                self.request = self.executor.submit(self.synchronize, pending)
            elif self.error and self.error.startswith("Transfert des médias :"):
                self.error = ""
            if not pending:
                self.retry_at = now + 4
        return changed

    def prune(self):
        if self.catalog is not None and self.folder.is_dir() and not self.request:
            kept = {self.path(item) for item in (*self.applied["items"], *self.catalog)}
            for path in self.folder.iterdir():
                if path.suffix in MEDIA_EXTENSIONS and path not in kept:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass

    def selected_file(self):
        item = self.applied["items"][self.index]
        path = self.path(item)
        if not path.is_file():
            raise OSError(f"Le fichier local {item['name']} est absent.")
        return path, item["name"]

    def schedule_image(self):
        self.deadline = (time.monotonic() + self.applied.get("image_seconds", 10)
                         if len(self.applied["items"]) > 1 else None)

    def command(self, settings):
        path, name = self.selected_file()
        if not self.ffplay:
            raise OSError(self.missing_ffplay())
        container = MEDIA_EXTENSIONS[path.suffix]
        image = container == "image2"
        single = len(self.applied["items"]) == 1
        if image:
            self.schedule_image()
        else:
            duration = self.applied.get("video_seconds", 0)
            self.deadline = time.monotonic() + duration if duration else None
        seek = [] if image else ["-loop", "0"] if single else ["-autoexit"]
        still = ["-pattern_type", "none"] if image else []
        volume = 0 if settings["muted"] else settings["volume"]
        return ([self.ffplay, "-hide_banner", "-nostats", "-fs", "-showmode", "video",
                 "-framedrop", "-volume", str(volume), "-protocol_whitelist", "file", "-f", container, *still,
                 *seek, "-i", str(path)], name)

    def finished(self, code, error=None):
        if error:
            self.play_error = str(error)
        elif code:
            name = self.applied["items"][self.index]["name"]
            self.play_error = f"Impossible de lire {name}. Consulte gestion.log."
        self.index = (self.index + 1) % len(self.applied["items"])
        self.deadline = None

    def elapsed(self):
        return self.deadline is not None and time.monotonic() >= self.deadline

    def close(self):
        self.closed.set()
        self.executor.shutdown(wait=False, cancel_futures=True)


def configure_reader_time():
    """One-time setup of privileged OS clock settings, not a software update."""
    if WINDOWS:
        from commun import configure_windows_time
        configure_windows_time(association()["server"])
        return 0
    if os.geteuid() == 0:
        raise ValueError("Lance cette commande sous le compte du lecteur, sans sudo devant Python.")
    source = MAINTENANCE_KIT.get("installation-lecteur-linux.sh")
    if not source or b"configure_reader_time()" not in source:
        raise ValueError("Mets d'abord à jour le lecteur avec le nouveau kit SoundLive.")
    identity = association()
    with TemporaryDirectory(prefix="soundlive-time-") as directory:
        script = Path(directory) / "installation-lecteur-linux.sh"
        script.write_bytes(source)
        return subprocess.call(["/bin/bash", "-c", 'source "$1" && configure_reader_time "$2"',
                                "soundlive-ndi", str(script), identity["server"]])


def activate_os_maintenance():
    if WINDOWS or os.geteuid() == 0:
        raise ValueError("Lance l’activation sous le compte du lecteur Linux, sans sudo devant Python.")
    if not MAINTENANCE_KIT:
        raise ValueError("Pousse le client 1.4.38 depuis la régie, puis relance l’activation.")
    with TemporaryDirectory(prefix="soundlive-maintenance-") as folder:
        for name in MAINTENANCE_FILES:
            (Path(folder) / name).write_bytes(MAINTENANCE_KIT[name])
        code = subprocess.call(["/bin/bash", "-c",
                                'source "$1/installation-lecteur-linux.sh" && install_os_maintenance "$1"',
                                "soundlive-ndi", folder])
    if code == 0:
        print("Maintenance système activée. Lance la mise à jour du système depuis la régie.")
    return code


class OsMaintenance:
    helper = Path("/usr/local/sbin/soundlive-ndi-maintenance")
    unit = Path("/etc/systemd/system/soundlive-ndi-maintenance@.service")
    results = Path("/var/lib/soundlive-ndi-maintenance")
    pending = ("waiting", "starting", "running", "rebooting")

    def __init__(self, path):
        self.path = path
        self.job = None
        try:
            record = read_json(path)
            if (isinstance(record, dict) and OS_JOB_ID.fullmatch(str(record.get("id")))
                    and isinstance(record.get("boot"), str) and isinstance(record.get("message"), str)
                    and (record.get("state") in self.pending or record.get("state") in ("updated", "failed"))
                    and (record.get("state") != "starting" or isinstance(record.get("started"), (int, float)))):
                self.job = record
        except (OSError, ValueError):
            pass

    @property
    def active(self):
        return bool(self.job and self.job["state"] in self.pending)

    def report(self):
        if self.job:
            return {key: self.job[key] for key in ("id", "state", "message")}

    def change(self, state, message=""):
        if state != self.job["state"] or message != self.job.get("message"):
            job = {**self.job, "state": state, "message": message}
            write_json(self.path, job)
            self.job = job

    def accept(self, job):
        if self.active or (self.job and self.job["id"] == job):
            return False
        record = dict(id=job, boot=BOOT, state="waiting", message="")
        write_json(self.path, record)
        self.job = record
        return True

    def start(self):
        if not self.job or self.job["state"] != "waiting":
            return
        self.job["started"] = time.monotonic()
        self.change("starting")
        try:
            proc = subprocess.run(["sudo", "-n", str(self.helper)], input=self.job["id"] + "\n",
                                  capture_output=True, text=True, timeout=4)
        except subprocess.TimeoutExpired:
            # The start may already have been queued. Wait for the service's durable result.
            return
        except OSError as error:
            self.change("failed", str(error))
            return
        if proc.returncode:
            self.change("failed", "Activation administrateur requise : " + proc.stderr.strip()[:180])

    def refresh(self):
        if not self.active:
            return
        path = self.results / self.job["id"]
        try:
            boot, state = path.read_text(encoding="ascii").split()
            written = path.stat().st_mtime
        except (OSError, ValueError):
            if self.job["boot"] != BOOT or (self.job["state"] == "starting"
                    and time.monotonic() - self.job["started"] > 45):
                self.change("failed", "Le service de mise à jour n’a pas démarré.")
            return
        if state == "rebooting":
            if boot != BOOT:
                self.change("updated")
            elif time.time() - written > 300:
                self.change("failed", "Redémarrage non confirmé après la mise à jour.")
            else:
                self.change("rebooting")
        elif state == "running" and boot == BOOT:
            self.change("running")
        elif state == "busy":
            self.change("failed", "Une autre mise à jour système est déjà en cours.")
        elif state == "reboot_failed":
            self.change("failed", "Paquets installés. Le redémarrage automatique a échoué.")
        else:
            self.change("failed", "Mise à jour système interrompue ou APT en échec. Consulte le journal du lecteur.")


def report_outputs(outputs, primary_ready, primary_local, players, local_players):
    result = []
    for output in outputs:
        index = output["id"]
        entry = players.get(index)
        local = local_players.get(index)
        playing = (primary_ready if index == "0" else bool(
            (local and local.ready) or (entry and entry[0].poll() is None and entry[2].exists())))
        result.append({**output, "playing": playing,
                       "local": bool(primary_local if index == "0" else local and local.ready),
                       "media_error": local.error if local else "",
                       "active_media": local.config["items"][local.index]["name"] if local and local.ready and local.config else ""})
    return result


class SecondaryMedia:
    """Playlist indépendante ; les fichiers proviennent du cache LocalMedia commun."""
    def __init__(self, cache, log, gtk=None):
        self.cache, self.log, self.gtk = cache, log, gtk
        self.config = None
        self.signature = None
        self.index = 0
        self.window = self.pipeline = self.process = None
        self.gst = None
        self.gl_failed = False
        self.using_gl = False
        self.transitioning = False
        self.deadline = None
        self.started = 0
        self.retry = 0
        self.ready = False
        self.error = ""

    def close(self):
        self.ready = False
        self.transitioning = False
        self.deadline = None
        if self.pipeline is not None:
            self.pipeline.set_state(self.gst.State.NULL)
            self.pipeline = None
        if self.window is not None:
            self.window.destroy()
            self.window = None
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=2)
            self.process = None

    def advance(self):
        next_index = (self.index + 1) % len(self.config["items"])
        next_path = self.cache.path(self.config["items"][next_index])
        if not WINDOWS and self.ready and self.window is not None and self.pipeline is None and MEDIA_EXTENSIONS[next_path.suffix] == "image2":
            from gi.repository import GLib
            _, _, width, height = self.signature[1]
            try:
                picture = load_local_image(next_path, width, height)
            except GLib.Error as error:
                raise RuntimeError(error.message) from error
            self.window.get_child().set_picture(picture)
            self.index = next_index
            self.deadline = time.monotonic() + self.config.get("image_seconds", 10)
            return
        if not WINDOWS and self.ready and self.pipeline is not None and MEDIA_EXTENSIONS[next_path.suffix] != "image2":
            self.pipeline.set_state(self.gst.State.READY)
            self.pipeline.set_property("uri", next_path.resolve().as_uri())
            self.index = next_index
            self.deadline = None
            self.started = time.monotonic()
            self.transitioning = True
            if self.pipeline.set_state(self.gst.State.PLAYING) == self.gst.StateChangeReturn.FAILURE:
                raise RuntimeError("Impossible de démarrer la vidéo suivante.")
            return
        self.close()
        self.index = next_index
        self.retry = time.monotonic()

    def fail(self, error):
        self.close()
        message = str(error)[:240]
        if message != self.error:
            print("Média secondaire : " + message, file=self.log)
        self.error = message
        self.retry = time.monotonic() + 5

    def update(self, config, settings, output, monitor=None):
        config = media_config(config)
        bounds = tuple(output[k] for k in ("x", "y", "width", "height"))
        volume = 0 if settings.get("muted", True) else settings.get("volume", 0)
        signature = (config, bounds, volume, monitor, settings.get("audio_sink"))
        self.audio_sink = settings.get("audio_sink")
        if signature != self.signature:
            self.close()
            self.signature = signature
            self.config = config
            self.index = 0
            self.retry = 0
            self.error = ""
        if not config["enabled"] or not all(self.cache.downloaded(item) for item in config["items"]):
            return
        now = time.monotonic()
        try:
            if self.process is not None:
                status = self.process.poll()
                if status is not None:
                    if status:
                        raise RuntimeError("FFplay a quitté avec le code " + str(status))
                    self.advance()
                    return
                if not self.ready:
                    try:
                        info = display_snapshot_windows(self.process.pid, False)
                    except RuntimeError:
                        if now - self.started >= 8:
                            raise RuntimeError("Fenêtre du média secondaire introuvable.")
                    else:
                        if info["bounds"] != bounds:
                            raise RuntimeError("Le média n’a pas été placé sur l’écran demandé.")
                        self.ready = True
                        self.error = ""
            elif self.window is not None:
                if self.pipeline is not None:
                    message = self.pipeline.get_bus().pop_filtered(self.gst.MessageType.ERROR | self.gst.MessageType.EOS)
                    if message and message.type == self.gst.MessageType.ERROR:
                        error, _ = message.parse_error()
                        if self.using_gl:
                            print("Rendu OpenGL indisponible : " + error.message, file=self.log)
                            self.gl_failed = True
                            self.close()
                            self.retry = now
                            return
                        raise RuntimeError(error.message)
                    if message and message.type == self.gst.MessageType.EOS:
                        self.advance()
                        return
                if self.transitioning:
                    if self.pipeline.get_state(0)[1] == self.gst.State.PLAYING:
                        self.transitioning = False
                    elif now - self.started >= 15:
                        raise RuntimeError("La vidéo suivante n’a pas démarré.")
                    else:
                        return
                if not self.ready and self.window.get_mapped():
                    display = self.window.get_display()
                    actual = display.get_monitor_at_window(self.window.get_window())
                    rect = actual.get_geometry() if actual else None
                    if rect and (rect.x, rect.y, rect.width, rect.height) == bounds:
                        if self.pipeline is None or self.pipeline.get_state(0)[1] == self.gst.State.PLAYING:
                            self.ready = True
                            self.error = ""
                    elif now - self.started >= 5:
                        raise RuntimeError("Le compositeur n’a pas placé le média sur l’écran demandé.")
                if not self.ready and now - self.started >= 15:
                    raise RuntimeError("Le média secondaire n’a pas démarré.")
            if self.ready and self.deadline is None:
                item = config["items"][self.index]
                is_image = MEDIA_EXTENSIONS[self.cache.path(item).suffix] == "image2"
                duration = config.get("image_seconds", 10) if is_image and len(config["items"]) > 1 else config.get("video_seconds", 0) if not is_image else 0
                if duration:
                    self.deadline = now + duration
            if self.ready and self.deadline is not None and now >= self.deadline:
                self.advance()
                return
            if self.window is None and self.process is None and now >= self.retry:
                self.start(bounds, volume, monitor)
        except (OSError, RuntimeError, ValueError, ImportError, subprocess.SubprocessError) as error:
            self.fail(error)

    def start(self, bounds, volume, monitor):
        item = self.config["items"][self.index]
        path = self.cache.path(item)
        image = MEDIA_EXTENSIONS[path.suffix] == "image2"
        x, y, width, height = bounds
        self.started = time.monotonic()
        if WINDOWS:
            if not self.cache.ffplay:
                raise RuntimeError(self.cache.missing_ffplay())
            command = [self.cache.ffplay, "-hide_banner", "-nostats", "-fs",
                       "-left", str(x), "-top", str(y), "-x", str(width), "-y", str(height),
                       "-showmode", "video", "-framedrop", "-volume", str(volume), "-protocol_whitelist", "file",
                       "-f", MEDIA_EXTENSIONS[path.suffix]]
            if image:
                command += ["-pattern_type", "none"]
            elif len(self.config["items"]) == 1:
                command += ["-loop", "0"]
            else:
                command += ["-autoexit"]
            self.process = subprocess.Popen(command + ["-i", str(path)], stdout=self.log,
                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
                env={**os.environ, "SDL_VIDEO_WINDOW_POS": f"{x},{y}"})
            return
        if monitor is None or self.gtk is None:
            raise RuntimeError("Sortie graphique secondaire introuvable.")
        Gtk, GdkPixbuf = self.gtk
        from gi.repository import GLib
        self.window = Gtk.Window(decorated=False, accept_focus=False, focus_on_map=False)
        if image:
            try:
                picture = load_local_image(path, width, height)
            except GLib.Error as error:
                raise RuntimeError(error.message) from error
            canvas = local_image_canvas(Gtk)
            canvas.set_picture(picture)
            self.window.add(canvas)
        else:
            try:
                import gi
                gi.require_version("Gst", "1.0")
                from gi.repository import Gst
            except (ImportError, ValueError) as error:
                raise RuntimeError("GStreamer requis : installe gir1.2-gstreamer-1.0 et gstreamer1.0-gtk3.") from error
            Gst.init(None)
            self.gst = Gst
            self.using_gl = False
            sink = widget_sink = None
            if not self.gl_failed:
                widget_sink = Gst.ElementFactory.make("gtkglsink")
                sink = Gst.ElementFactory.make("glsinkbin")
                if widget_sink is not None and sink is not None:
                    sink.set_property("sink", widget_sink)
                    self.using_gl = True
            if not self.using_gl:
                sink = widget_sink = Gst.ElementFactory.make("gtksink")
            self.pipeline = Gst.ElementFactory.make("playbin")
            if sink is None or self.pipeline is None:
                self.pipeline = None
                raise RuntimeError("GStreamer : installe gstreamer1.0-gtk3 et les plugins de lecture vidéo.")
            self.window.add(widget_sink.get_property("widget"))
            print("Vidéo locale : " + ("OpenGL" if self.using_gl else "GTK logiciel"), file=self.log)
            self.pipeline.set_property("video-sink", sink)
            if self.audio_sink:
                audio_sink = Gst.ElementFactory.make("pulsesink")
                if audio_sink is not None:
                    audio_sink.set_property("device", self.audio_sink)
                    self.pipeline.set_property("audio-sink", audio_sink)
            self.pipeline.set_property("uri", path.resolve().as_uri())
            self.pipeline.set_property("volume", volume / 100)
        self.window.fullscreen_on_monitor(self.window.get_screen(), monitor)
        self.window.show_all()
        if self.pipeline is not None and self.pipeline.set_state(self.gst.State.PLAYING) == self.gst.StateChangeReturn.FAILURE:
            if self.using_gl:
                self.gl_failed = True
                self.close()
                self.retry = time.monotonic()
                return
            raise RuntimeError("Impossible de démarrer la vidéo locale.")


class AudioPlayer:
    """Moteur audio autonome. Aucun appel GTK/NDI ni fenêtre de rendu."""
    def __init__(self, identity):
        self.identity=identity
        self.folder=STATE / "audio" / sha256(identity["id"].encode()).hexdigest()
        self.manifest=self.folder / "lecture.json"
        self.config=audio_configuration({})
        self.track=""
        self.command=""
        self.mode="stop"
        self.error=""
        self.sink=""
        self.pipeline=None
        self.gst=None
        self.seek_pending=None
        self.position=0
        self.duration=0
        self.pending=None
        self.retry=0
        self.failed_tracks=set()
        self.shuffle_remaining=[]
        self.executor=ThreadPoolExecutor(max_workers=1)
        self.closed=threading.Event()
        self.wanted=set()
        self.devices=[]
        self.device_error="Détection des sorties audio en cours…"
        self.pulse_available=False
        self.alsa_available=False
        self.device_at=0
        self.device_future=None
        self.device_worker=ThreadPoolExecutor(max_workers=1)
        self.prune_at=0
        self.supported=False
        try:
            import gi
            gi.require_version("Gst","1.0")
            from gi.repository import Gst
            Gst.init(None)
            self.gst=Gst
            self.supported=bool(Gst.ElementFactory.find("playbin") and Gst.ElementFactory.find("fakesink"))
            self.pulse_available=bool(Gst.ElementFactory.find("pulsesink"))
            self.alsa_available=bool(Gst.ElementFactory.find("alsasink"))
            if not self.supported:
                self.error="GStreamer : plugins playbin/fakesink manquants."
            elif not (self.pulse_available or self.alsa_available):
                self.device_error="Installe gstreamer1.0-pulseaudio ou gstreamer1.0-alsa sur le lecteur."
        except (ImportError,ValueError,RuntimeError) as error:
            self.error="GStreamer indisponible : "+str(error)
        if not self.supported:
            self.device_error="Installe les dépendances GStreamer du lecteur audio."
        try:
            saved=read_json(self.manifest)
            if isinstance(saved,dict):
                self.config=audio_configuration(saved["config"])
                self.track=saved.get("track","")
                self.command=saved.get("command","")
                self.mode=saved.get("mode","stop")
                if self.mode not in ("play","pause","stop"):
                    self.mode=self.config["state"]
                self.wanted={i["id"] for i in self.config["items"]}
                self.seek_pending=max(0,int(saved.get("position",0)))
        except (OSError,ValueError,TypeError,KeyError):
            pass

    def persist(self):
        try:
            write_json(self.manifest,dict(config=self.config,track=self.track,command=self.command,mode=self.mode,position=self.position))
        except OSError as error:
            print("Sauvegarde audio : "+str(error),flush=True)

    def path(self,item):
        return self.folder / (item["id"]+Path(item["name"]).suffix.lower())

    def cached(self,item):
        try:
            return self.path(item).is_file() and self.path(item).stat().st_size==item["size"]
        except OSError:
            return False

    def transfer(self,items):
        self.folder.mkdir(parents=True,mode=0o700,exist_ok=True)
        opener=reader_transport(self.identity["server"],self.identity["id"],self.identity["token"])
        for item in items:
            if self.closed.is_set() or item["id"] not in self.wanted:
                continue
            if self.cached(item):
                continue
            if item["size"]>media_available(media_disk(self.folder)):
                raise ValueError("Espace disque audio insuffisant.")
            dest=self.path(item)
            temporary=dest.with_suffix(".part")
            query=urlencode({"id":self.identity["id"],"file":item["id"]})
            request=Request(self.identity["server"]+"/api/client-audio?"+query,headers={"Authorization":"Bearer "+self.identity["token"]})
            try:
                checksum=sha256()
                remaining=item["size"]
                with opener.open(request,timeout=8) as response, temporary.open("wb") as stream:
                    while remaining and not self.closed.is_set() and item["id"] in self.wanted:
                        chunk=response.read(min(MEDIA_CHUNK,remaining))
                        if not chunk:
                            break
                        if len(chunk)>media_available(media_disk(self.folder)):
                            raise ValueError("Disque audio plein.")
                        stream.write(chunk)
                        checksum.update(chunk)
                        remaining-=len(chunk)
                if self.closed.is_set() or item["id"] not in self.wanted:
                    continue
                if remaining or checksum.hexdigest()!=item["sha256"]:
                    raise ValueError("Fichier audio incomplet ou empreinte invalide.")
                temporary.replace(dest)
            finally:
                temporary.unlink(missing_ok=True)

    def item(self):
        return next((i for i in self.config["items"] if i["id"]==self.track),None)

    def stop_pipeline(self):
        if self.pipeline is not None:
            self.pipeline.set_state(self.gst.State.NULL)
            self.pipeline=None

    def select_track(self,track,position=0):
        self.stop_pipeline()
        self.track=track
        self.position=position
        self.duration=0
        self.seek_pending=position if position else None
        self.persist()

    def move(self,direction=1,natural=False):
        items=self.config["items"]
        ids=[i["id"] for i in items]
        if not ids:
            self.mode="stop"
            self.select_track("")
            return
        if natural and self.config["repeat"]=="one" and self.track not in self.failed_tracks:
            self.select_track(self.track)
            return
        if self.config["shuffle"] and direction>0:
            valid=[i for i in ids if i not in self.failed_tracks]
            self.shuffle_remaining=[i for i in self.shuffle_remaining if i in valid and i!=self.track]
            if not self.shuffle_remaining and (self.config["repeat"]=="all" or not natural):
                self.shuffle_remaining=[i for i in valid if i!=self.track]
                random.shuffle(self.shuffle_remaining)
                if not self.shuffle_remaining and self.track in valid:
                    self.shuffle_remaining=[self.track]
            if self.shuffle_remaining:
                self.select_track(self.shuffle_remaining.pop())
                return
            self.mode="stop"
            self.stop_pipeline()
            self.persist()
            return
        index=ids.index(self.track) if self.track in ids else (-1 if direction>0 else 0)
        for offset in range(1,len(ids)+1):
            next_index=index+direction*offset
            if natural and self.config["repeat"]=="off" and not 0<=next_index<len(ids):
                break
            target=ids[next_index%len(ids)]
            if target not in self.failed_tracks:
                self.select_track(target)
                return
        self.mode="stop"
        self.stop_pipeline()
        self.persist()

    def receive(self,value):
        if value is None:
            return
        new=audio_configuration(value)
        old=self.config
        if new==old:
            return
        self.config=new
        self.wanted={i["id"] for i in new["items"]}
        if old["items"]!=new["items"]:
            self.failed_tracks.clear()
            self.shuffle_remaining=[i["id"] for i in new["items"] if i["id"]!=self.track]
            random.shuffle(self.shuffle_remaining)
            self.retry=0
        if old["shuffle"]!=new["shuffle"]:
            self.shuffle_remaining=[i["id"] for i in new["items"] if i["id"]!=self.track]
            random.shuffle(self.shuffle_remaining)
        changed_playlist=old["playlist"]!=new["playlist"]
        fresh=new["command"]!=self.command
        if changed_playlist or self.track not in self.wanted:
            self.select_track(new["items"][0]["id"] if new["items"] else "")
            self.mode=new["state"]
        if fresh:
            self.command=new["command"]
            previous_mode=self.mode
            self.mode=new["state"]
            self.failed_tracks.clear()
            self.error=""
            self.retry=0
            operation=new["operation"]
            if operation=="restart":
                self.shuffle_remaining=[i["id"] for i in new["items"]]
                if new["shuffle"]:
                    random.shuffle(self.shuffle_remaining)
                self.select_track(self.shuffle_remaining.pop(0) if self.shuffle_remaining else "")
            elif operation=="next":
                self.move(1)
            elif operation=="previous":
                self.move(-1)
            elif operation=="track":
                self.select_track(new["track"])
            elif operation=="seek":
                self.seek_pending=new["position"]
            elif self.mode=="play" and previous_mode=="stop" and self.pipeline is None:
                self.position=0
                self.seek_pending=None
        if not new["items"]:
            self.mode="stop"
        if self.mode=="stop":
            self.stop_pipeline()
            self.position=self.duration=0
            self.seek_pending=None
        elif self.pipeline is not None:
            if old["sink"]!=new["sink"]:
                self.seek_pending=self.position
                self.stop_pipeline()
            else:
                self.pipeline.set_property("volume",0.0 if new["muted"] else new["volume"]/100)
                self.pipeline.set_state(self.gst.State.PAUSED if self.mode=="pause" else self.gst.State.PLAYING)
        self.persist()

    def start_pipeline(self,item):
        Gst=self.gst
        if not self.devices:
            raise RuntimeError(self.device_error or "Aucune sortie audio disponible.")
        if self.config["sink"] and self.config["sink"] not in {d["id"] for d in self.devices}:
            raise RuntimeError("Sortie audio sélectionnée indisponible.")
        pipeline=Gst.ElementFactory.make("playbin")
        fake=Gst.ElementFactory.make("fakesink")
        if pipeline is None or fake is None:
            raise RuntimeError("Moteur GStreamer incomplet.")
        pipeline.set_property("video-sink",fake)
        selected=self.config["sink"]
        # The default uses the sound server if available, otherwise the first ALSA output.
        if not selected and all(d["id"].startswith("alsa:") for d in self.devices):
            selected=next((d["id"] for d in self.devices if not d.get("hdmi")),self.devices[0]["id"])
        direct=selected.startswith("alsa:")
        output=Gst.ElementFactory.make("alsasink" if direct else "pulsesink")
        if output is None:
            raise RuntimeError("Plugin de sortie audio GStreamer manquant.")
        if selected:
            output.set_property("device",selected.removeprefix("alsa:") if direct else selected)
        pipeline.set_property("audio-sink",output)
        self.sink=selected
        pipeline.set_property("uri",self.path(item).resolve().as_uri())
        pipeline.set_property("volume",0.0 if self.config["muted"] else self.config["volume"]/100)
        self.pipeline=pipeline
        if pipeline.set_state(Gst.State.PAUSED if self.mode=="pause" or self.seek_pending is not None else Gst.State.PLAYING)==Gst.StateChangeReturn.FAILURE:
            self.stop_pipeline()
            raise RuntimeError("Impossible d’ouvrir la sortie audio.")

    def tick(self):
        if not self.supported:
            return
        now=time.monotonic()
        if self.device_future is not None and self.device_future.done():
            self.devices,self.device_error=self.device_future.result()
            self.device_future=None
        if self.device_future is None and now>=self.device_at:
            self.device_future=self.device_worker.submit(music_audio_devices,self.pulse_available,self.alsa_available)
            self.device_at=now+5
        if self.pending and self.pending.done():
            try:
                self.pending.result()
                if self.error.startswith("Transfert audio"):
                    self.error=""
            except (OSError,HTTPException,ValueError,RuntimeError) as error:
                self.error="Transfert audio : "+str(error)
                self.retry=now+5
            self.pending=None
        if self.pending is None and now>=self.prune_at:
            self.prune_at=now+5
            if self.folder.is_dir():
                for path in self.folder.iterdir():
                    if re.fullmatch(r"[a-f0-9]{32}\.[a-z0-9]+",path.name) and path.stem not in self.wanted:
                        try: path.unlink()
                        except OSError: pass
        if self.pending is None and now>=self.retry:
            missing=[i for i in self.config["items"] if not self.cached(i)]
            if missing:
                item=self.item()
                if item in missing:
                    missing.remove(item)
                    missing.insert(0,item)
                self.pending=self.executor.submit(self.transfer,missing)
        if self.mode=="stop":
            return
        item=self.item()
        if item is None or not self.cached(item):
            return
        if self.pipeline is not None and (not self.devices or self.sink and self.sink not in {d["id"] for d in self.devices}):
            self.seek_pending=self.position
            self.stop_pipeline()
            self.error="Sortie audio déconnectée."
            self.retry=now+5
        if self.pipeline is None:
            if now<self.retry:
                return
            try:
                self.start_pipeline(item)
                self.error=""
            except (RuntimeError,ValueError) as error:
                self.error=str(error)
                self.retry=now+5
                return
        Gst=self.gst
        bus=self.pipeline.get_bus()
        message=bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
        if message:
            if message.type==Gst.MessageType.EOS:
                self.move(1,True)
            else:
                error,_=message.parse_error()
                self.error=error.message
                self.stop_pipeline()
                # Output/transport errors must not cause a playlist to be skipped.
                if self.config["sink"] and self.config["sink"] not in {d["id"] for d in self.devices}:
                    self.retry=now+5
                else:
                    self.retry=now+5
            return
        if self.seek_pending is not None:
            _,state,_=self.pipeline.get_state(0)
            if state in (Gst.State.PAUSED,Gst.State.PLAYING):
                ok,length=self.pipeline.query_duration(Gst.Format.TIME)
                position=min(self.seek_pending,max(0,int(length/Gst.SECOND)-1)) if ok and length>0 else self.seek_pending
                self.pipeline.seek_simple(Gst.Format.TIME,Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT,position*Gst.SECOND)
                self.seek_pending=None
                self.pipeline.set_state(Gst.State.PAUSED if self.mode=="pause" else Gst.State.PLAYING)
        for name,query in (("position",self.pipeline.query_position),("duration",self.pipeline.query_duration)):
            ok,value=query(Gst.Format.TIME)
            if ok and value>=0:
                setattr(self,name,min(86400,int(value/Gst.SECOND)))

    def report(self):
        item=self.item()
        state="error" if not self.supported else "stop" if self.mode=="stop" else "error" if self.error and self.pipeline is None else "loading"
        if self.pipeline is not None:
            _,actual,_=self.pipeline.get_state(0)
            if self.mode=="play" and actual==self.gst.State.PLAYING:
                state="play"
            elif self.mode=="pause" and actual==self.gst.State.PAUSED:
                state="pause"
        return dict(state=state,track=self.track,title=item["name"] if item else "",position=self.position,duration=self.duration,
                    muted=self.config["muted"] or self.config["volume"]==0,volume=self.config["volume"],sink=self.sink or self.config["sink"],
                    device_error=self.device_error,
                    cached=sum(self.cached(i) for i in self.config["items"]),count=len(self.config["items"]),error=self.error)

    def close(self):
        self.persist()
        self.closed.set()
        self.stop_pipeline()
        self.executor.shutdown(wait=True,cancel_futures=True)
        self.device_worker.shutdown(wait=True,cancel_futures=True)


def headless_audio():
    """Service utilisateur systemd : aucune session graphique ni SDK NDI requis."""
    identity=association()
    STATE.mkdir(parents=True,exist_ok=True)
    with client_lock(STATE / "ecran.lock") as acquired:
        if not acquired:
            return 0
        audio=AudioPlayer(identity)
        client=DashboardClient(identity,"landscape",headless=True)
        stopping=threading.Event()
        for sig in (signal.SIGINT,signal.SIGTERM):
            signal.signal(sig,lambda *_:stopping.set())
        worker=ThreadPoolExecutor(max_workers=1)
        pending=None
        next_poll=0
        try:
            if not audio.supported:
                print(audio.error or "Moteur audio indisponible.",flush=True)
            while not stopping.is_set():
                now=time.monotonic()
                audio.tick()
                if pending is not None and pending.done():
                    try:
                        result=pending.result()
                        audio.receive(result.get("audio"))
                        if client.can_update:
                            client.updater.ready()
                        if result.get("restart_client"):
                            return RESTART
                        if result.get("reboot") or result.get("poweroff"):
                            subprocess.run(["sudo","-n","/usr/bin/systemctl","reboot" if result.get("reboot") else "poweroff"],timeout=5,check=False)
                    except (OSError,RuntimeError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
                        print("Régie audio : "+str(error),flush=True)
                        if isinstance(error,RegieResponseError) and error.reassociation_required:
                            audio.mode="stop"
                            audio.stop_pipeline()
                            audio.persist()
                        # Music continues from the cached playlist on LAN failure.
                    pending=None
                    next_poll=now+2
                if pending is None and now>=next_poll:
                    status=audio.report()
                    report=dict(id=identity["id"],boot=BOOT,state="Lecture" if status["state"]=="play" else "En attente" if status["state"]=="loading" else "Arrêté",
                                sources=[],outputs=[],audio_supported=audio.supported,audio_headless=True,
                                audio_status=status,audio_devices=[d for d in audio.devices if not d["id"].startswith("alsa:")],
                                music_audio_devices=audio.devices,audio_engine=True,can_poweroff=True,can_reboot=True)
                    pending=worker.submit(client.poll,report)
                stopping.wait(.15)
        finally:
            audio.close()
            worker.shutdown(wait=True,cancel_futures=True)
            client.close()
    return 0


class DashboardClient:
    def __init__(self, identity, orientation, headless=False):
        self.identity = identity
        self.headless = headless
        self.diagnostic = Diagnostic()
        self.os_update_check = OsUpdateCheck()
        self.latency_ms = None
        self.latency_test = None
        self.updater = ClientUpdate(APP, CLIENT_DIR)
        self.update_issue = None
        if "SOUNDLIVE_APP" not in os.environ:
            self.update_issue = "launcher_required"
        elif not self.updater.public.is_file():
            self.update_issue = "client_key_required"
        elif not ssh_keygen_path():
            self.update_issue = "client_openssh_required"
        self.can_update = self.update_issue is None
        self.target = update_target()
        files = self.updater.installed_files(self.target)
        self.version = digest(files)
        self.has_versioned_engine = CLIENT_DIR != APP and engine_name(self.target) in files
        self.preview_job = None
        self.display_work = ThreadPoolExecutor(max_workers=1)
        self.display_request = None
        self.display_target = None
        self.display_info = {}
        self.display_check_at = 0
        self.orientation = orientation
        self.orientation_report = None
        self.portal = PortalCapture() if not WINDOWS and not headless else None
        self.internal_preview = None
        self.internal_preview_required = False
        self.local_screen_capture = None
        self.internal_preview_error = ""

    def probe_display(self, display_pid, orientation):
        status = dict(value=orientation)
        try:
            self.client_command("--orienter-ecran", f"{display_pid} {orientation}", 6)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            status["error"] = ("La rotation n’a pas répondu dans le délai prévu."
                               if isinstance(error, subprocess.TimeoutExpired) else str(error))
        try:
            info = json.loads(self.client_command("--info-ecran", str(display_pid), 3))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            info = None
        return status, info

    def refresh_display(self, display_pid, orientation):
        target = (display_pid, orientation)
        if self.display_request is not None:
            if not self.display_request.done():
                return
            status, info = self.display_request.result()
            self.display_request = None
            if target == self.display_target:
                self.orientation_report = status
                if info is not None:
                    self.display_info = info
        now = time.monotonic()
        changed = self.display_target != target
        if changed or now >= self.display_check_at:
            if self.display_target is None or self.display_target[0] != display_pid:
                self.display_info = {}
            self.display_target = target
            self.display_check_at = now + (15 if changed or not self.orientation_report
                                           or self.orientation_report.get("error") else 45)
            self.display_request = self.display_work.submit(self.probe_display, *target)

    def close(self):
        self.display_work.shutdown(wait=False, cancel_futures=True)

    def poll(self, report, display_pid=0, image_preview=None):
        server = self.identity["server"]
        token = self.identity["token"]
        uses_portal = not WINDOWS and self.portal is not None and "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper() and os.environ.get("XDG_SESSION_TYPE") == "wayland"
        monitor_capture, monitor_error = self.local_screen_capture or (self.display_info.get("capture") is True, "")
        physical_available = not self.headless and (WINDOWS or uses_portal or monitor_capture or bool(shutil.which("grim")))
        try:
            diagnostic=self.diagnostic.sample(server)
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as error:
            print(f"Diagnostic lecteur indisponible : {error}",flush=True)
            diagnostic=None
        report.update(kind=DEVICE_KIND, latency_ms=self.latency_ms, latency_test=self.latency_test,
                      diagnostic=diagnostic, can_update=self.can_update,
                      client_version=self.version, client_release=SOFTWARE_VERSION, update_target=self.target,
                      update_issue=self.update_issue,
                      update_has_engine=self.has_versioned_engine,
                      orientation_status=self.orientation_report,
                      display=self.display_info, display_capture=bool(physical_available),
                      display_preview_kind="monitor",
                      display_preview_error="" if physical_available else monitor_error,
                      capture_needs_consent=uses_portal and self.portal.needs_consent)
        if (report.get("os_result") or {}).get("state") not in OsMaintenance.pending:
            report["os_health"] = self.os_update_check.report()
        if self.can_update:
            report["update_result"] = self.updater.report()
        nonce = secrets.token_hex(32) if report.get("os_capability") == "ready" else None
        if nonce:
            report["os_nonce"] = nonce
        started = time.monotonic()
        try:
            reply = post(server, "/api/poll", report, token)
        except (OSError, RuntimeError, ValueError):
            self.latency_ms = None
            self.latency_test = None
            if not self.headless:
                self.refresh_display(display_pid, self.orientation)
            raise
        self.latency_ms = round((time.monotonic() - started) * 1000, 1)
        job = reply.pop("os_job", None)
        reply.pop("maintenance", None)
        if nonce and isinstance(job, dict) and OS_JOB_ID.fullmatch(str(job.get("id"))) and isinstance(job.get("signature"), str):
            try:
                verify_manifest(self.updater.public, job["signature"],
                                maintenance_manifest(report["id"], job["id"], BOOT, nonce), OS_NAMESPACE)
            except (OSError, RuntimeError, ValueError):
                pass
            else:
                reply["maintenance"] = job["id"]
        if not self.headless and not (reply.get("reboot") or reply.get("poweroff")):
            self.orientation = options(reply["options"])["orientation"]
            self.refresh_display(display_pid, self.orientation)
        preview = reply.get("preview_request")
        if not self.headless and isinstance(preview, dict) and not (reply.get("reboot") or reply.get("poweroff")):
            job, source = preview.get("id"), preview.get("source")
            screen = preview.get("screen") is True
            if isinstance(job, str) and (screen or isinstance(source, str)) and job != self.preview_job:
                self.preview_job = job
                argument = str(display_pid) if screen else source
                output = preview.get("output", "0")
                if screen:
                    target = next((o for o in report.get("outputs", []) if o["id"] == output), None)
                    geometry = tuple(target[k] for k in ("x", "y", "width", "height")) if target else None
                    if output != "0" and target is None:
                        mode, argument = "missing-output", None
                    elif uses_portal:
                        mode, argument = "portal", geometry
                    elif geometry:
                        mode, argument = "--capture-sortie", " ".join(map(str, geometry))
                    else:
                        mode, argument = "--capture-ecran", str(display_pid)
                else:
                    mode, argument = ("--apercu-ndi-hd" if preview.get("high") is True else "--apercu-ndi"), source
                threading.Thread(target=self.send_preview,
                                 args=(job, mode, argument, screen, preview.get("automatic") is not True),
                                 daemon=True).start()
        reply.pop("restart_client", None)
        if self.can_update and not (reply.get("reboot") or reply.get("poweroff")):
            job = reply.get("client_update")
            if job and job != (report.get("update_result") or {}).get("id"):
                self.receive_update(reply, report["id"], job)
        test = reply.get("latency_test")
        if test and test != (self.latency_test or {}).get("id"):
            check = dict(id=report["id"], boot=BOOT, state="Démarrage", check=True)
            try:
                started = time.monotonic()
                post(server, "/api/poll", check, token)
                self.latency_test = dict(id=test, ms=round((time.monotonic() - started) * 1000, 1))
            except (OSError, RuntimeError, ValueError):
                self.latency_test = dict(id=test, ms=None)
        return reply

    def client_command(self, mode, argument, timeout):
        python = Path(sys.executable)
        if WINDOWS and python.name.lower() == "pythonw.exe" and python.with_name("python.exe").is_file():
            python = python.with_name("python.exe")
        probe = subprocess.run(
            [str(python), "-B", str(Path(__file__).resolve()), mode, argument],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0,
        )
        if probe.returncode:
            raise RuntimeError(probe.stderr.decode("utf-8", "replace").strip()[-240:])
        return probe.stdout

    def send_preview(self, job, mode, argument, screen, allow_prompt):
        result = {"id": self.identity["id"], "job": job}
        try:
            if mode == "player":
                png = player_render_preview()
            elif mode == "primary-player":
                try:
                    png = player_render_preview(argument[0])
                except (OSError, RuntimeError, ValueError):
                    if argument[1] is None:
                        raise
                    png = self.client_command("--capture-sortie", argument[1], 7)
            elif mode == "secondary-player":
                try:
                    png = player_render_preview(argument[0])
                except (OSError, RuntimeError, ValueError):
                    png = self.client_command("--capture-sortie", argument[1], 7)
            elif mode == "missing-output":
                raise RuntimeError("Écran déconnecté.")
            elif mode == "local-image":
                png = local_image_preview(*argument)
            elif mode == "unavailable":
                raise RuntimeError(self.internal_preview_error)
            elif mode == "waiting":
                png = self.internal_preview()
            elif mode == "portal":
                png = self.portal.snapshot(allow_prompt, argument)
            else:
                png = self.client_command(mode, argument, 11 if screen or mode == "--apercu-ndi-hd" else 9)
            limit = PREVIEW_HD_LIMIT if mode == "--apercu-ndi-hd" else PREVIEW_LIMIT
            if 0 < len(png) <= limit:
                result["image"] = b64encode(png).decode("ascii")
        except RuntimeError as error:
            if screen and str(error):
                result["error"] = str(error)
        except (OSError, ValueError, subprocess.SubprocessError):
            if screen:
                result["error"] = "La capture locale n’a pas abouti. Relance la capture."
        try:
            post(self.identity["server"], "/api/preview-result", result, self.identity["token"])
        except (OSError, RuntimeError, ValueError):
            pass

    def receive_update(self, reply, device, job):
        try:
            nonce = secrets.token_hex(32)
            bundle = post(self.identity["server"], "/api/client-package",
                          dict(id=device, job=job, nonce=nonce), self.identity["token"])
            if self.updater.stage(bundle, device, job, nonce):
                reply["restart_client"] = True
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, SyntaxError,
                subprocess.SubprocessError) as error:
            self.updater.failed(job, error)


def desktop():
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

    class Screen:
        def __init__(self, log):
            self.log = log
            self.settings = initial_settings()
            try:
                self.identity = association()
            except (OSError, ValueError) as error:
                self.identity = None
                print(error, file=log)
            self.dashboard = DashboardClient(self.identity, self.settings["orientation"]) if self.identity else None
            self.media = LocalMedia(self.identity)
            self.audio = AudioPlayer(self.identity) if self.identity else None
            self.returns = ReturnScreens(self.identity,log)
            self.connection_status = None
            self.regie_state = None
            self.sources = []
            self.player = None
            self.outputs = []
            self.display_suspended = False
            self.audio_routes = {}
            self.audio_devices = audio_sinks()
            self.audio_request = None
            self.next_audio = 0
            self.primary_audio = None
            self.extra_settings = {}
            self.extra_players = {}
            self.extra_retry = {}
            self.extra_waiting = {}
            self.extra_media_settings = {}
            self.extra_media_players = {}
            self.extra_orientation = {}
            self.extra_orientation_jobs = {}
            self.output_request = None
            self.next_outputs = 0
            self.active_source = None
            self.playing_local = False
            self.local_pixbuf = None
            self.local_image_size = None
            self.local_map_deadline = 0
            self.video_ready = False
            self.stop_at = None
            self.retry_at = 0
            self.misses = 0
            self.error = ""
            self.discovery_error = ""
            self.power_id = None
            self.maintenance = OsMaintenance(STATE / "maintenance-os.json")
            self.maintenance.refresh()
            self.work = ThreadPoolExecutor(max_workers=1)
            self.poll_work = ThreadPoolExecutor(max_workers=1)
            self.request = None
            self.restart_client = False
            self.waiting_data = None

            self.window = Gtk.Window(title=APP_NAME, decorated=False)
            self.window.connect("destroy", lambda *_: Gtk.main_quit())
            self.window.connect("key-press-event", self.key_press)
            wayland = (self.window.get_display().__gtype__.name == "GdkWaylandDisplay"
                       or os.environ.get("XDG_SESSION_TYPE") == "wayland")
            self.video_engine = PLAYER
            css = Gtk.CssProvider()
            css.load_from_data(b"""
                window {background-image:linear-gradient(145deg,#230c11,#100e11 46%,#08080a);}
                .local-image {background:#000;}
                label {color:white;}
                .line {background:#d93249;border-radius:3px;min-height:5px;}
                .waiting-status {color:#dfcbd1;font-size:22px;}
                .reader-group {color:#ffc0cd;font-size:18px;}
                .reader-regie {font-size:15px;}
                .qr-caption {color:#f0dce2;font-size:16px;}
                .reader-version {color:#dfcbd1;font-size:16px;}
                .reader-update {color:#ffc78a;font-size:18px;}
                window.identification-window {background:transparent;}
                .screen-identification {background:rgba(18,15,19,.80);border-radius:9px;padding:9px 13px;}
                .screen-identification .name {font-size:18px;font-weight:bold;}
                .screen-identification .group {font-size:14px;color:#ffd4dc;}
            """)
            Gtk.StyleContext.add_provider_for_screen(self.window.get_screen(), css,
                                                     Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_halign(Gtk.Align.CENTER)
            box.set_valign(Gtk.Align.CENTER)
            box.set_border_width(16)
            self.pages = Gtk.Stack()
            self.pages.set_homogeneous(False)
            self.waiting_box = box
            self.pages.add_named(box, "waiting")
            layer = Gtk.Overlay()
            layer.add(self.pages)
            self.window.add(layer)
            self.identification = None
            self.output_groups = {}
            self.identification_state = {"visible": False, "error": ""}
            self.identification_output = None
            self.identification_files = (None, None)
            self.identification_probes = {}
            self.identification_monitor = None
            self.extra_identification_popups = {}
            self.extra_identification_textures = {}
            self.identification_reason = ""
            self.identification_badge = self.make_identification_badge()
            badge, _, _ = self.identification_badge
            badge.set_halign(Gtk.Align.END)
            badge.set_valign(Gtk.Align.END)
            badge.set_margin_end(18)
            badge.set_margin_bottom(18)
            layer.add_overlay(badge)
            layer.set_overlay_pass_through(badge, True)
            self.identification_popup = self.make_identification_popup(wayland)
            if UBUNTU:
                self.video_engine = updated_identification_player(PLAYER, self.log)
            # Physical captures use the compositor portal on GNOME Wayland.
            replace_overlay_file(IDENTIFICATION_TEXT, b"")
            IDENTIFICATION_TEXTURE.unlink(missing_ok=True)
            for path in STATE.glob("identification-sortie-*.rgba"):
                path.unlink(missing_ok=True)
            self.image_page = local_image_canvas(Gtk)
            self.image_page.get_style_context().add_class("local-image")
            self.image_page.connect("size-allocate", self.resize_local_image)
            self.pages.add_named(self.image_page, "image")
            brand = Gtk.Label()
            brand.set_markup(f'<span size="46000" weight="bold">{APP_NAME}</span>')
            box.pack_start(brand, False, False, 0)
            line = Gtk.Box()
            line.set_size_request(64, 5)
            line.set_halign(Gtk.Align.CENTER)
            line.get_style_context().add_class("line")
            box.pack_start(line, False, False, 0)
            self.screen_name = Gtk.Label(label=(self.identity or {}).get("name") or socket.gethostname())
            self.screen_name.set_line_wrap(True)
            self.screen_name.set_max_width_chars(44)
            self.screen_name.set_justify(Gtk.Justification.CENTER)
            attrs = Pango.AttrList()
            attrs.insert(Pango.attr_size_new(28 * Pango.SCALE))
            attrs.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
            self.screen_name.set_attributes(attrs)
            box.pack_start(self.screen_name, False, False, 0)
            self.output_label = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, no_show_all=True)
            self.output_label.set_halign(Gtk.Align.CENTER)
            icon = Gtk.Image.new_from_icon_name("video-display", Gtk.IconSize.DIALOG)
            number = self.output_number = Gtk.Label(label="Écran 1")
            number.get_style_context().add_class("reader-group")
            for widget in (icon, number):
                self.output_label.pack_start(widget, False, False, 0)
                widget.show()
            box.pack_start(self.output_label, False, False, 0)
            self.group_label = Gtk.Label(no_show_all=True)
            self.group_label.set_line_wrap(True)
            self.group_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            self.group_label.set_max_width_chars(44)
            self.group_label.set_justify(Gtk.Justification.CENTER)
            self.group_label.get_style_context().add_class("reader-group")
            box.pack_start(self.group_label, False, False, 0)
            self.title = Gtk.Label()
            self.title.get_style_context().add_class("waiting-status")
            self.title.set_line_wrap(True)
            self.title.set_justify(Gtk.Justification.CENTER)
            self.title.set_max_width_chars(56)
            box.pack_start(self.title, False, False, 0)
            self.regie_label = Gtk.Label()
            self.regie_label.get_style_context().add_class("reader-regie")
            self.regie_label.set_line_wrap(True)
            self.regie_label.set_max_width_chars(44)
            self.regie_label.set_justify(Gtk.Justification.CENTER)
            box.pack_start(self.regie_label, False, False, 0)
            version = Gtk.Label(label=f"Version du lecteur {SOFTWARE_VERSION}")
            version.get_style_context().add_class("reader-version")
            box.pack_start(version, False, False, 0)
            copyright_label = Gtk.Label(label=COPYRIGHT)
            copyright_label.get_style_context().add_class("reader-version")
            box.pack_start(copyright_label, False, False, 0)
            self.update_label = Gtk.Label(no_show_all=True)
            self.update_label.get_style_context().add_class("reader-update")
            self.update_label.set_line_wrap(True)
            self.update_label.set_justify(Gtk.Justification.CENTER)
            box.pack_start(self.update_label, False, False, 0)
            self.qr_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, no_show_all=True)
            self.qr_image = Gtk.Image()
            self.qr_panel.pack_start(self.qr_image, False, False, 0)
            caption = Gtk.Label(label="Scanner pour ouvrir le tableau de régie")
            caption.get_style_context().add_class("qr-caption")
            self.qr_panel.pack_start(caption, False, False, 0)
            self.qr_image.show()
            caption.show()
            box.pack_start(self.qr_panel, False, False, 0)
            self.show_waiting_details(restore_waiting_details(self.identity, log))
            self.show_regie_state(REGIE_CHECKING if self.identity else REGIE_UNPAIRED)
            self.waiting()
            GLib.idle_add(self.probe)
            GLib.timeout_add(500, self.check)
            GLib.timeout_add_seconds(2, self.poll)

        def key_press(self, _window, event):
            if event.keyval == Gdk.KEY_Escape:
                Gtk.main_quit()
                return True
            return False

        def make_identification_badge(self):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, no_show_all=True)
            box.get_style_context().add_class("screen-identification")
            labels = []
            for role in ("name", "group"):
                label = Gtk.Label(xalign=0)
                label.get_style_context().add_class(role)
                label.set_line_wrap(True)
                label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                label.set_max_width_chars(35)
                box.pack_start(label, False, False, 0)
                label.show()
                labels.append(label)
            return box, *labels

        def make_identification_popup(self, wayland):
            layer_shell = None
            if wayland:
                try:
                    layer_shell = layer_shell_module(gi)
                except (ImportError, OSError, RuntimeError, ValueError, GLib.Error) as error:
                    print(f"Surcouche GTK pour l’identification : {error}", file=self.log)
                if layer_shell is None:
                    return None
            popup = Gtk.Window(type=Gtk.WindowType.TOPLEVEL if wayland else Gtk.WindowType.POPUP,
                               decorated=False, accept_focus=False, focus_on_map=False)
            popup.get_style_context().add_class("identification-window")
            visual = popup.get_screen().get_rgba_visual()
            if visual:
                popup.set_visual(visual)
            popup.connect("realize", lambda widget: widget.get_window().set_pass_through(True))
            if layer_shell:
                layer_shell.init_for_window(popup)
                layer_shell.set_layer(popup, layer_shell.Layer.OVERLAY)
                for edge in (layer_shell.Edge.BOTTOM, layer_shell.Edge.RIGHT):
                    layer_shell.set_anchor(popup, edge, True)
                    layer_shell.set_margin(popup, edge, 18)
            badge = self.make_identification_badge()
            popup.add(badge[0])
            return popup, badge, layer_shell

        def render_identification_texture(self, labels, path=IDENTIFICATION_TEXTURE):
            import cairo
            gi.require_foreign("cairo")
            gi.require_version("PangoCairo", "1.0")
            from gi.repository import PangoCairo
            layouts = [self.window.create_pango_layout(value) for value in labels]
            for layout, font in zip(layouts, ("Sans Bold 18", "Sans 14")):
                layout.set_font_description(Pango.FontDescription(font))
                if layout.get_pixel_size()[0] > 450:
                    layout.set_width(450 * Pango.SCALE)
                    layout.set_ellipsize(Pango.EllipsizeMode.END)
            dimensions = [layout.get_pixel_size() for layout in layouts]
            width = max(item[0] for item in dimensions) + 26
            height = sum(item[1] for item in dimensions) + 20
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
            context = cairo.Context(surface)
            context.set_source_rgba(.07, .06, .075, .80)
            context.paint()
            top = 9
            for index, layout in enumerate(layouts):
                context.move_to(13, top)
                colour = (1, 1, 1) if index == 0 else (1, .83, .87)
                context.set_source_rgb(*colour)
                PangoCairo.show_layout(context, layout)
                top += dimensions[index][1] + 2
            pixels = Gdk.pixbuf_get_from_surface(surface, 0, 0, width, height)
            if pixels is None or not pixels.get_has_alpha():
                raise RuntimeError("Impossible de préparer l’incrustation du lecteur.")
            stride = pixels.get_rowstride()
            rows = pixels.get_pixels()
            bitmap = b"".join(rows[start:start + width * 4] for start in range(0, stride * height, stride))
            header = struct.pack("<III", width, height, secrets.randbits(32))
            replace_overlay_file(path, header + bitmap)

        def refresh_identification(self):
            labels = None if self.maintenance.active else self.identification
            if labels:
                labels = (labels[0], "Écran 1 · " + labels[1])
            waiting = self.window.get_visible()
            route = self.identification_output
            popup = self.identification_popup
            visible = False
            error = ""
            try:
                text = labels if route == "text" else None
                texture = labels if route == "texture" else None
                old_text, old_texture = self.identification_files
                if text != old_text:
                    message = "\n".join(textwrap.fill(line, 32) for line in text) if text else ""
                    replace_overlay_file(IDENTIFICATION_TEXT, message.encode("utf-8"))
                if texture != old_texture:
                    if texture:
                        self.render_identification_texture(texture)
                    else:
                        IDENTIFICATION_TEXTURE.unlink(missing_ok=True)
                self.identification_files = text, texture
                badge, name, group = self.identification_badge
                badge.set_visible(bool(labels and waiting))
                if labels and waiting:
                    name.set_text(labels[0])
                    group.set_text(labels[1])
                    visible = True
                if popup:
                    window, (box, name, group), layer_shell = popup
                    if labels and not waiting:
                        resize = not window.get_visible() or (name.get_text(), group.get_text()) != labels
                        if resize:
                            name.set_text(labels[0])
                            group.set_text(labels[1])
                            box.show()
                            # Wayland can allocate the label's minimum instead of its natural width.
                            box.set_size_request(-1, -1)
                            width = box.get_preferred_width()[1]
                            height = box.get_preferred_height_for_width(width)[1]
                            box.set_size_request(width, -1)
                            window.resize(width, height)
                        display = self.window.get_display()
                        primary = next((o for o in self.outputs if o["id"] == "0"), None)
                        monitor_index = self.output_monitor(primary) if primary else None
                        monitor = display.get_monitor(monitor_index) if monitor_index is not None else (display.get_monitor_at_window(self.window.get_window()) if self.window.get_window() else None)
                        if monitor is None:
                            monitor = display.get_primary_monitor()
                        if monitor and layer_shell and monitor != self.identification_monitor:
                            layer_shell.set_monitor(window, monitor)
                            self.identification_monitor = monitor
                        elif monitor and not layer_shell:
                            area = monitor.get_geometry()
                            width = box.get_preferred_width()[1]
                            height = box.get_preferred_height_for_width(width)[1]
                            window.move(area.x + area.width - width - 18, area.y + area.height - height - 18)
                        window.show()
                        visible = True
                    else:
                        window.hide()
                elif labels and not waiting:
                    visible = bool(route)
                    if not visible:
                        error = self.identification_reason or "Identification indisponible avec ce moteur de lecture."
            except (OSError, RuntimeError, ImportError, AttributeError, ValueError, GLib.Error) as failure:
                error = str(failure)
            try:
                extra_visible, extra_error = self.refresh_extra_identification()
                if extra_error:
                    error = " · ".join(filter(None, (error, extra_error)))
                visible = visible and extra_visible
            except (OSError, RuntimeError, ImportError, AttributeError, ValueError, GLib.Error) as failure:
                visible = False
                error = " · ".join(filter(None, (error, str(failure))))
            self.identification_state = {"visible": visible, "error": error[:240]}

        def refresh_extra_identification(self):
            labels = None if self.maintenance.active else self.identification
            outputs = {o["id"]: o for o in self.outputs if o["id"] != "0"}
            display = self.window.get_display()
            wayland = display.__gtype__.name != "GdkX11Display"
            for index in set(self.extra_identification_popups) - set(outputs):
                popup = self.extra_identification_popups.pop(index)
                if popup:
                    popup[0].destroy()
            for index in set(self.extra_identification_textures) - set(outputs):
                (STATE / ("identification-sortie-" + index + ".rgba")).unlink(missing_ok=True)
                self.extra_identification_textures.pop(index, None)
            errors = []
            for index, output in outputs.items():
                path = STATE / ("identification-sortie-" + index + ".rgba")
                group = self.output_groups.get(index, None)
                group_text = (waiting_group({"group": group}) or "Sans groupe") if index in self.output_groups else (labels[1] if labels else "")
                numbered = (labels[0], "Écran " + str(int(index) + 1) + " · " + group_text) if labels else None
                popup = self.extra_identification_popups.get(index)
                if not labels:
                    if popup:
                        popup[0].hide()
                    path.unlink(missing_ok=True)
                    self.extra_identification_textures.pop(index, None)
                    continue
                if index not in self.extra_identification_popups:
                    popup = self.make_identification_popup(wayland)
                    self.extra_identification_popups[index] = popup
                monitor_index = self.output_monitor(output)
                monitor = display.get_monitor(monitor_index) if monitor_index is not None else None
                if popup and monitor:
                    window, (box, name, group), layer_shell = popup
                    name.set_text(numbered[0])
                    group.set_text(numbered[1])
                    box.show()
                    box.set_size_request(-1, -1)
                    width = box.get_preferred_width()[1]
                    height = box.get_preferred_height_for_width(width)[1]
                    box.set_size_request(width, -1)
                    window.resize(width, height)
                    if layer_shell:
                        layer_shell.set_monitor(window, monitor)
                    else:
                        area = monitor.get_geometry()
                        window.move(area.x + area.width - width - 18, area.y + area.height - height - 18)
                        window.set_keep_above(True)
                    window.show()
                else:
                    entry = self.extra_players.get(index)
                    if entry and entry[0].poll() is None and entry[2].exists():
                        if self.extra_identification_textures.get(index) != numbered:
                            self.render_identification_texture(numbered, path)
                            self.extra_identification_textures[index] = numbered
                    else:
                        waiting = self.extra_waiting.get(index)
                        local = self.extra_media_players.get(index)
                        if waiting and waiting[0].get_visible() and not (local and local.ready):
                            # The waiting page already contains the reader name and numbered display.
                            waiting[1][0].set_text(numbered[0])
                            waiting[1][1].set_text(waiting_output_name(self.waiting_data, index))
                        else:
                            errors.append("Écran " + str(int(index)+1) + " : surcouche indisponible.")
            return not errors, " · ".join(errors)

        def identification_video(self, command, native):
            self.identification_reason = ""
            if self.identification_popup:
                return None
            program = command[0]
            signature = (program, native)
            if signature not in self.identification_probes:
                try:
                    if native:
                        supported = supports_identification(program)
                    else:
                        probe = subprocess.run([program, "-filters"], stdout=subprocess.PIPE,
                                               stderr=subprocess.STDOUT, timeout=3)
                        supported = not probe.returncode and re.search(
                            rb"(?m)^\s*(?:[.A-Z]+\s+)?drawtext(?:\s|$)", probe.stdout)
                except (OSError, subprocess.SubprocessError):
                    supported = False
                self.identification_probes[signature] = supported
            if not self.identification_probes[signature]:
                self.identification_reason = ("Le moteur SDL actif doit être mis à jour pour l’identification." if native else
                    "FFplay ne fournit pas drawtext et la surcouche du bureau est indisponible.")
                print(f"Identification : {self.identification_reason} Moteur : {program}", file=self.log)
                return None
            if native:
                return "texture"
            command[1:1] = ["-vf", identification_filter()]
            return "text"

        def waiting(self):
            if self.display_suspended:
                self.window.hide()
                return
            text = ("En attente d’un média local" if self.media.enabled else "En attente du flux vidéo")
            if self.maintenance.active:
                text = "Mise à jour système, veuillez patienter.\nLe système redémarrera automatiquement."
            elif not self.settings["enabled"]:
                text = "Diffusion arrêtée"
            self.title.set_text(text)
            primary = next((o for o in self.outputs if o["id"] == "0"), None)
            monitor = self.output_monitor(primary) if primary else None
            if monitor is not None:
                self.window.fullscreen_on_monitor(self.window.get_screen(), monitor)
            else:
                self.window.fullscreen()
            self.window.show_all()
            self.pages.set_visible_child(self.waiting_box)

        def resize_local_image(self, _widget, allocation):
            size = allocation.width, allocation.height
            if self.local_pixbuf is not None and min(size) > 1 and self.local_image_size != size:
                self.local_image_size = size
                self.image_page.queue_draw()

        def show_local_image(self, path, name):
            display = self.window.get_display()
            window = self.window.get_window()
            monitor = display.get_monitor_at_window(window) if window else display.get_primary_monitor()
            allocation = monitor.get_geometry() if monitor else self.window.get_allocation()
            self.local_pixbuf = load_local_image(path, allocation.width, allocation.height)
            self.local_image_size = None
            self.image_page.set_picture(self.local_pixbuf)
            self.active_source = name
            self.playing_local = True
            self.video_ready = False
            self.local_map_deadline = time.monotonic() + 5
            self.media.play_error = self.error = ""
            primary = next((o for o in self.outputs if o["id"] == "0"), None)
            index = self.output_monitor(primary) if primary else None
            self.pages.set_visible_child(self.image_page)
            if index is not None:
                self.window.fullscreen_on_monitor(self.window.get_screen(), index)
            else:
                self.window.fullscreen()
            self.window.present()
            self.resize_local_image(self.image_page, self.image_page.get_allocation())

        def prepare_internal_preview(self):
            try:
                check = subprocess.run([self.video_engine, "--apercu-interne"], capture_output=True, timeout=2)
                if check.returncode or check.stdout.strip() != b"apercu-interne":
                    raise RuntimeError("Moteur SDL ancien. Sur le lecteur, lance installer-ubuntu.sh --mettre-a-jour-rendu puis redémarre-le.")
                try:
                    gi.require_foreign("cairo")
                except ImportError as error:
                    raise RuntimeError("Paquet python3-gi-cairo manquant sur le lecteur. Relance installer-ubuntu.sh --mettre-a-jour-rendu.") from error
                RENDER_PREVIEW.with_suffix(".request").unlink(missing_ok=True)
                RENDER_PREVIEW.with_suffix(".rgb").unlink(missing_ok=True)
            except RuntimeError as error:
                self.dashboard.internal_preview_error = str(error)
            except (OSError, subprocess.SubprocessError):
                self.dashboard.internal_preview_error = "Moteur SDL inaccessible. Relance installer-ubuntu.sh --mettre-a-jour-rendu puis redémarre le lecteur."
            else:
                self.dashboard.internal_preview = self.waiting_preview
                self.dashboard.internal_preview_error = ""
            print(self.dashboard.internal_preview_error or "Aperçu du rendu SoundLive-NDI actif.", file=self.log)

        def waiting_preview(self):
            import cairo

            result = Future()

            def draw():
                if not result.set_running_or_notify_cancel():
                    return GLib.SOURCE_REMOVE
                try:
                    allocation = self.window.get_allocation()
                    if not self.window.get_mapped() or allocation.width < 2 or allocation.height < 2:
                        raise RuntimeError("L’écran d’attente n’est plus affiché. Relance la capture.")
                    width, height = preview_size(allocation.width, allocation.height)
                    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
                    context = cairo.Context(surface)
                    context.scale(width / allocation.width, height / allocation.height)
                    self.window.draw(context)
                    pixbuf = Gdk.pixbuf_get_from_surface(surface, 0, 0, width, height)
                    ok, png = pixbuf.save_to_bufferv("png", [], [])
                    if not ok:
                        raise RuntimeError("Impossible d’encoder l’écran d’attente.")
                    if png[25] != 2:
                        rgb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, width, height)
                        rgb.fill(0)
                        pixbuf.composite(rgb, 0, 0, width, height, 0, 0, 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
                        ok, png = rgb.save_to_bufferv("png", [], [])
                        if not ok:
                            raise RuntimeError("Impossible d’encoder l’écran d’attente.")
                    result.set_result(bytes(png))
                except (RuntimeError, ValueError, AttributeError, GLib.Error, cairo.Error) as error:
                    result.set_exception(RuntimeError(str(error)))
                return GLib.SOURCE_REMOVE

            GLib.idle_add(draw)
            try:
                return result.result(timeout=3)
            except TimeoutError as error:
                result.cancel()
                raise RuntimeError("Le rendu de l’écran d’attente n’a pas répondu.") from error

        def show_regie_state(self, state):
            if state != self.regie_state:
                text, color = state
                self.regie_label.set_markup(f'<span foreground="{color}">{text}</span>')
                self.regie_state = state
            self.group_label.set_visible(bool(waiting_group(self.waiting_data or {})) and state != REGIE_REPAIR)

        def show_waiting_details(self, details):
            if not isinstance(details, dict) or details == self.waiting_data:
                return False
            name = details.get("name")
            if not isinstance(name, str) or not name.strip() or len(name) > 80:
                return False
            matrix = waiting_qr_matrix(details)
            self.screen_name.set_text(name)
            group = waiting_group(details)
            self.group_label.set_text(group)
            if matrix != waiting_qr_matrix(self.waiting_data):
                bitmap = waiting_bitmap(matrix)
                if bitmap:
                    side, pixels = bitmap
                    pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(pixels), GdkPixbuf.Colorspace.RGB,
                                                           False, 8, side, side, side * 3)
                    self.qr_image.set_from_pixbuf(pixbuf)
                    self.qr_panel.show()
                else:
                    self.qr_image.clear()
                    self.qr_panel.hide()
            self.qr_panel.set_visible(waiting_qr_visible(details, "0"))
            self.waiting_data = details
            return True

        def probe(self):
            if self.media.enabled and len(self.outputs) < 2:
                GLib.timeout_add_seconds(5, self.probe)
                return GLib.SOURCE_REMOVE
            cmd = ["/usr/bin/timeout", "-k", "2s", "12s", PLAYER,
                   "-hide_banner", "-nostats", "-nodisp", "-an", "-f", "libndi_newtek",
                   "-wait_sources", "3", "-find_sources", "1", "-i", "dummy"]
            if UBUNTU:
                cmd = cmd[:4] + [PLAYER, "--sources"]
            try:
                proc = Gio.Subprocess.new(cmd, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
                proc.communicate_utf8_async(None, None, self.probe_finished)
            except GLib.Error as error:
                print(error, file=self.log)
                GLib.timeout_add_seconds(5, self.probe)
            return GLib.SOURCE_REMOVE

        def probe_finished(self, proc, result):
            try:
                _, output, _ = proc.communicate_utf8_finish(result)
                if UBUNTU:
                    if not proc.get_successful():
                        self.sources = []
                        self.error = (output or "Découverte NDI indisponible.").strip()[:240]
                        if self.error != self.discovery_error:
                            print(self.error, file=self.log)
                        self.discovery_error = self.error
                    else:
                        self.sources = sorted(set(filter(None, (output or "").splitlines())))
                        if self.discovery_error == self.error:
                            self.error = ""
                        self.discovery_error = ""
                else:
                    self.sources = sorted({
                        line.split("\t")[1][1:-1]
                        for line in (output or "").splitlines()
                        if len(line.split("\t")) >= 3
                        and line.split("\t")[1].startswith("'") and line.split("\t")[1].endswith("'")
                    })
            except GLib.Error as error:
                print(error, file=self.log)
            if self.settings["source"]!=RETURN_SOURCE and self.settings["source"] in self.sources:
                self.misses = 0
                if (self.settings["enabled"] and not self.media.enabled and self.player is None
                        and GLib.get_monotonic_time() >= self.retry_at):
                    self.start()
            elif self.player is not None and not self.playing_local and not UBUNTU:
                # Discovery is not a receive-health signal. Screen Capture can
                # disappear from a short mDNS scan while its stream is healthy.
                # Let the running ffplay receiver retain its connection.
                self.misses += 1
            GLib.timeout_add_seconds(5, self.probe)

        def discover_outputs(self):
            result = subprocess.run([self.video_engine, "--displays"], capture_output=True,
                                    text=True, timeout=4)
            if result.returncode:
                raise RuntimeError("Détection SDL des écrans indisponible.")
            outputs = []
            for line in result.stdout.splitlines():
                index, x, y, width, height = map(int, line.split())
                if 0 <= index < 8 and 0 < width <= 16384 and 0 < height <= 16384:
                    outputs.append(dict(id=str(index), x=x, y=y, width=width, height=height))
            return outputs

        def actual_monitor(self):
            # SDL reports the actual display rectangle; match it to GTK, not
            # the numeric index, which can differ across display backends.
            try:
                _, x, y, width, height = map(int, READY.read_text().split())
            except (OSError, ValueError):
                return None
            display = self.window.get_display()
            for index in range(display.get_n_monitors()):
                monitor = display.get_monitor(index)
                rect = monitor.get_geometry()
                if (rect.x, rect.y, rect.width, rect.height) == (x, y, width, height):
                    return -index - 1
            return None

        def stop_extra(self, index):
            entry = self.extra_players.pop(index, None)
            if entry:
                process = entry[0]
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=2)

        def output_monitor(self, output):
            display = self.window.get_display()
            for index in range(display.get_n_monitors()):
                rect = display.get_monitor(index).get_geometry()
                if (rect.x, rect.y, rect.width, rect.height) == tuple(output[k] for k in ("x", "y", "width", "height")):
                    return index
            return None

        def sync_waiting_outputs(self):
            multiple = len(self.outputs) > 1
            self.output_number.set_text(waiting_output_name(self.waiting_data, "0"))
            self.output_label.set_visible(multiple or bool((self.waiting_data or {}).get("output_names", {}).get("0")))
            active = {o["id"]: o for o in self.outputs if o["id"] != "0"} if multiple else {}
            for index in list(self.extra_waiting):
                if index not in active:
                    self.extra_waiting.pop(index)[0].destroy()
            for index, output in active.items():
                monitor = self.output_monitor(output)
                if monitor is None:
                    # Preserve an existing waiting window during a transient monitor lookup failure.
                    continue
                if index not in self.extra_waiting:
                    window = Gtk.Window(decorated=False, accept_focus=False, focus_on_map=False)
                    window.connect("key-press-event", self.key_press)
                    panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
                    panel.set_halign(Gtk.Align.CENTER)
                    panel.set_valign(Gtk.Align.CENTER)
                    panel.set_border_width(16)
                    window.add(panel)
                    brand = Gtk.Label()
                    brand.set_markup(f'<span size="46000" weight="bold">{APP_NAME}</span>')
                    panel.pack_start(brand, False, False, 0)
                    line = Gtk.Box()
                    line.set_size_request(64, 5)
                    line.set_halign(Gtk.Align.CENTER)
                    line.get_style_context().add_class("line")
                    panel.pack_start(line, False, False, 0)
                    labels = [Gtk.Label() for _ in range(8)]
                    for widget, style in zip(labels, ("", "reader-group", "reader-group", "waiting-status", "reader-regie", "reader-version", "reader-version", "reader-update")):
                        widget.get_style_context().add_class(style)
                        widget.set_line_wrap(True)
                        if widget is labels[1]:
                            badge = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                            badge.set_halign(Gtk.Align.CENTER)
                            badge.pack_start(Gtk.Image.new_from_icon_name("video-display", Gtk.IconSize.DIALOG), False, False, 0)
                            badge.pack_start(widget, False, False, 0)
                            panel.pack_start(badge, False, False, 0)
                        else:
                            panel.pack_start(widget, False, False, 0)
                    labels[0].set_attributes(self.screen_name.get_attributes())
                    qr = Gtk.Image()
                    panel.pack_start(qr, False, False, 0)
                    caption = Gtk.Label(label="Scanner pour ouvrir le tableau de régie")
                    caption.get_style_context().add_class("qr-caption")
                    panel.pack_start(caption, False, False, 0)
                    self.extra_waiting[index] = (window, labels, qr)
                window, labels, qr = self.extra_waiting[index]
                selected = self.extra_settings.get(index, {})
                entry = self.extra_players.get(index)
                local = self.extra_media_players.get(index)
                if self.returns.ready(index) or (local and local.ready) or (entry and entry[0].poll() is None and entry[2].exists()):
                    window.hide()
                    continue
                texts = (self.screen_name.get_text(), waiting_output_name(self.waiting_data, index), (waiting_group({"group": self.output_groups[index]}) if index in self.output_groups else self.group_label.get_text() if self.group_label.get_visible() else ""),
                         ("En attente d’un média local" if index in self.extra_media_settings else "En attente du flux vidéo") if selected.get("enabled") else "Diffusion arrêtée",
                         self.regie_label.get_text(), f"Version du lecteur {SOFTWARE_VERSION}", COPYRIGHT, self.update_label.get_text())
                for widget, value in zip(labels, texts):
                    widget.set_text(value)
                labels[4].set_markup(self.regie_label.get_label())
                qr.set_from_pixbuf(self.qr_image.get_pixbuf())
                if not window.get_visible():
                    window.show_all()
                    window.fullscreen_on_monitor(window.get_screen(), monitor)
                    window.present()
                labels[2].set_visible(bool(texts[2]))
                labels[7].set_visible(self.update_label.get_visible())
                qr.set_visible(waiting_qr_visible(self.waiting_data, index))
                qr.get_parent().get_children()[-1].set_visible(waiting_qr_visible(self.waiting_data, index))

        def sync_extra_orientation(self):
            now = time.monotonic()
            for index, (job, desired) in list(self.extra_orientation_jobs.items()):
                if not job.done():
                    continue
                self.extra_orientation_jobs.pop(index)
                try:
                    job.result()
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                    self.error = f"Écran {int(index)+1} : {error}"[:240]
                    self.extra_orientation[index] = (desired, now + 30)
                else:
                    self.extra_orientation[index] = (desired, now + 60)
                    self.next_outputs = 0
            for output in self.outputs:
                index = output["id"]
                selected = self.extra_settings.get(index, {})
                desired = selected.get("orientation")
                if index == "0" or desired not in ORIENTATIONS or index in self.extra_orientation_jobs:
                    continue
                previous, retry = self.extra_orientation.get(index, (None, 0))
                if previous == desired and now < retry:
                    continue
                monitor = self.output_monitor(output)
                if monitor is None:
                    continue
                self.extra_orientation_jobs[index] = (
                    self.work.submit(self.dashboard.client_command, "--orienter-ecran", f"{-monitor-1} {desired}", 6),
                    desired)

        def sync_audio(self):
            now = time.monotonic()
            if self.audio_request and self.audio_request.done():
                self.audio_devices = self.audio_request.result()
                self.audio_request = None
            if not self.audio_request and now >= self.next_audio:
                self.audio_request = self.work.submit(audio_sinks)
                self.next_audio = now + 10
            primary = next((o for o in self.outputs if o["id"] == "0"), {"id": "0"})
            target = audio_target(primary, self.audio_routes, self.audio_devices)
            if target != self.primary_audio:
                self.primary_audio = target
                if self.player is not None:
                    self.terminate()

        def sync_outputs(self):
            self.sync_audio()
            if self.display_suspended or not UBUNTU:
                return
            now = time.monotonic()
            if self.output_request and self.output_request.done():
                try:
                    discovered = self.output_request.result()
                    self.outputs = discovered
                    # GTK monitor enumeration runs on the GUI thread.
                    display = self.window.get_display()
                    for output in self.outputs:
                        monitor_index = self.output_monitor(output)
                        if monitor_index is None:
                            continue
                        monitor = display.get_monitor(monitor_index)
                        output.update(linux_monitor_identity(display, monitor, monitor_index))
                        output["resolution_width"] = output["width"] * monitor.get_scale_factor()
                        output["resolution_height"] = output["height"] * monitor.get_scale_factor()
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                    # A failed probe is not a monitor disconnection.
                    pass
                self.output_request = None
            if not self.output_request and now >= self.next_outputs:
                self.output_request = self.work.submit(self.discover_outputs)
                self.next_outputs = now + 10
            display = self.window.get_display()
            # Keep the last verified SDL IDs during a network interruption.
            # Remove an output only if its physical geometry no longer exists.
            geometries = set()
            for i in range(display.get_n_monitors()):
                rect = display.get_monitor(i).get_geometry()
                geometries.add((rect.x, rect.y, rect.width, rect.height))
            self.outputs = [o for o in self.outputs if tuple(o[k] for k in ("x", "y", "width", "height")) in geometries]
            wanted = {}
            if not self.maintenance.active and len(self.outputs) > 1:
                for output in self.outputs:
                    index = output["id"]
                    selected = self.extra_settings.get(index, {})
                    if index == "0" or selected.get("enabled") is not True or index in self.extra_media_settings:
                        continue
                    source = self.settings["source"] if selected.get("mode") == "same" else selected.get("source")
                    running = self.extra_players.get(index)
                    if source and source!=RETURN_SOURCE and (source in self.sources or (running and running[0].poll() is None and running[1][0] == source)):
                        wanted[index] = (source, selected.get("bandwidth", self.settings["bandwidth"]), output["x"], output["y"],
                                         output["width"], output["height"], 0 if selected.get("muted", True) else selected.get("volume", 0),
                                         audio_target(output, self.audio_routes, self.audio_devices))
            for index, (process, config, path) in list(self.extra_players.items()):
                if wanted.get(index) != config or process.poll() is not None:
                    self.stop_extra(index)
                    self.extra_retry[index] = now + 3
                elif path.exists():
                    try:
                        actual = tuple(map(int, path.read_text().split()))
                        if len(actual) == 5 and actual != (int(index), *config[2:6]):
                            self.stop_extra(index)
                            self.extra_retry[index] = now + 15
                            self.error = "Le compositeur Wayland n’a pas placé la sortie secondaire demandée."
                    except (OSError, ValueError):
                        pass
            for index, config in wanted.items():
                if index in self.extra_players or now < self.extra_retry.get(index, 0):
                    continue
                path = STATE / ("video-sortie-" + index + ".prete")
                try:
                    path.unlink(missing_ok=True)
                    process = subprocess.Popen(
                        [self.video_engine, config[0], config[1], str(config[6]), str(path)],
                        stdout=self.log, stderr=subprocess.STDOUT,
                        env=audio_env({**os.environ, "SOUNDLIVE_DISPLAY_INDEX": index,
                             "SOUNDLIVE_RENDER_PREVIEW": str(STATE / ("rendu-sortie-" + index)),
                             "SOUNDLIVE_IDENTIFICATION_TEXTURE": str(STATE / ("identification-sortie-" + index + ".rgba"))}, config[7]))
                    self.extra_players[index] = (process, config, path)
                except OSError as error:
                    self.error = str(error)[:240]
                    self.extra_retry[index] = now + 5

        def sync_local_outputs(self):
            wanted = {}
            primary_managed = len(self.outputs) > 1 and self.media.enabled and self.settings["enabled"]
            if not self.maintenance.active and not self.display_suspended:
                for output in self.outputs:
                    index = output["id"]
                    config = self.media.applied if index == "0" and primary_managed else self.extra_media_settings.get(index)
                    settings = self.settings if index == "0" else self.extra_settings.get(index, {})
                    if index == "0" and primary_managed and (self.player is not None or self.local_pixbuf is not None):
                        self.terminate()
                        continue
                    if config and settings.get("enabled") is True:
                        wanted[index] = (config, settings, output)
            for index in list(self.extra_media_players):
                if index not in wanted:
                    self.extra_media_players.pop(index).close()
                    if index == "0" and self.player is None and self.local_pixbuf is None:
                        self.playing_local = self.video_ready = False
                        self.active_source = None
                        self.waiting()
            for index, (config, settings, output) in wanted.items():
                if index not in self.extra_media_players:
                    self.extra_media_players[index] = SecondaryMedia(self.media, self.log, (Gtk, GdkPixbuf))
                local = self.extra_media_players[index]
                local.update(config, {**settings, "audio_sink": audio_target(output, self.audio_routes, self.audio_devices)}, output, self.output_monitor(output))
                if index == "0":
                    self.playing_local = self.video_ready = local.ready
                    self.active_source = local.config["items"][local.index]["name"] if local.ready else None
                    self.media.play_error = local.error
                    if local.ready:
                        self.window.hide()
                    elif not self.window.get_visible():
                        self.waiting()

        def start(self):
            if self.maintenance.active or self.display_suspended or (self.settings['source']==RETURN_SOURCE and not self.media.enabled):
                return
            volume = 0 if self.settings["muted"] else self.settings["volume"]
            command = [
                PLAYER, "-hide_banner", "-nostats", "-fs", "-framedrop",
                "-volume", str(volume), "-f", "libndi_newtek", "-wait_sources", "3",
                "-bandwidth", self.settings["bandwidth"], "-i", self.settings["source"],
            ]
            try:
                local = self.media.enabled
                source = self.settings["source"]
                if local:
                    path, name = self.media.selected_file()
                    if MEDIA_EXTENSIONS[path.suffix] == "image2":
                        self.show_local_image(path, name)
                        return
                    command, source = self.media.command(self.settings)
                elif UBUNTU:
                    READY.unlink(missing_ok=True)
                    command = [self.video_engine, self.settings["source"], self.settings["bandwidth"],
                               str(volume), str(READY)]
                self.identification_output = self.identification_video(command, UBUNTU and not local)
                env = None
                if self.identification_output == "texture":
                    env = {**os.environ, "SOUNDLIVE_IDENTIFICATION_TEXTURE": str(IDENTIFICATION_TEXTURE)}
                if not local and UBUNTU:
                    RENDER_PREVIEW.with_suffix(".request").unlink(missing_ok=True)
                    RENDER_PREVIEW.with_suffix(".rgb").unlink(missing_ok=True)
                    env = {**(env or os.environ), "SOUNDLIVE_RENDER_PREVIEW": str(RENDER_PREVIEW)}
                if UBUNTU and not local and self.outputs:
                    env = {**(env or os.environ), "SOUNDLIVE_DISPLAY_INDEX": "0"}
                self.player = subprocess.Popen(command, stdout=self.log, stderr=subprocess.STDOUT, env=audio_env(env, self.primary_audio),
                                               cwd=STATE if self.identification_output == "text" else None)
                self.active_source = source
                self.playing_local = local
                self.video_ready = local or not UBUNTU
                self.error = ""
                if local:
                    self.media.play_error = ""
            except (OSError, GLib.Error) as error:
                self.error = str(error)
                if self.media.enabled:
                    self.media.finished(1, error)
                    self.retry_at = GLib.get_monotonic_time() + 2 * GLib.USEC_PER_SEC
                print(error, file=self.log)
                return
            if self.video_ready:
                self.window.hide()

        def terminate(self):
            if self.local_pixbuf is not None:
                self.local_pixbuf = None
                self.image_page.set_picture(None)
                self.local_image_size = None
                self.active_source = None
                self.playing_local = self.video_ready = False
            if self.player is not None and self.player.poll() is None and self.stop_at is None:
                self.player.terminate()
                self.stop_at = GLib.get_monotonic_time() + 3 * GLib.USEC_PER_SEC

        def check(self):
            if self.audio:
                self.audio.tick()
            suspended = self.window.get_display().get_n_monitors() == 0
            if suspended != self.display_suspended:
                self.display_suspended = suspended
                print("Diffusion suspendue : aucun écran détecté." if suspended else "Écran reconnecté : reprise automatique de la diffusion.", file=self.log, flush=True)
                self.next_outputs = 0
                if suspended:
                    self.outputs = []
                    self.terminate()
                    for index in list(self.extra_players):
                        self.stop_extra(index)
                    for local in self.extra_media_players.values():
                        local.close()
                    self.extra_media_players.clear()
                    self.video_ready = self.playing_local = False
                    self.active_source = None
                    self.window.hide()
                else:
                    self.retry_at = 0
                    self.waiting()
            maintaining = self.maintenance.active
            self.maintenance.refresh()
            if maintaining and not self.maintenance.active:
                self.waiting()
            if not self.maintenance.active and self.media.tick():
                self.terminate()
                self.waiting()
                if self.player is None:
                    self.media.prune()
            if self.player is not None:
                now = GLib.get_monotonic_time()
                status = self.player.poll()
                if status is not None:
                    if self.playing_local and self.media.enabled and self.stop_at is None:
                        self.media.finished(status)
                    elif not self.playing_local and UBUNTU and status > 0 and self.stop_at is None:
                        self.error = "Le lecteur NDI a quitté avec une erreur. Consulte gestion.log."
                    self.player = self.stop_at = self.identification_output = None
                    self.active_source = None
                    self.playing_local = False
                    self.video_ready = False
                    self.retry_at = now if self.media.enabled and status <= 0 else now + 2 * GLib.USEC_PER_SEC
                    self.waiting()
                    self.media.prune()
                elif self.stop_at is not None:
                    if now >= self.stop_at:
                        self.player.kill()
                elif UBUNTU and not self.video_ready and READY.exists():
                    self.video_ready = True
                    self.error = ""
                    self.window.hide()
                elif self.playing_local and self.media.elapsed():
                    self.media.finished(0)
                    self.terminate()
            if self.local_pixbuf is not None:
                if not self.video_ready:
                    if self.image_page.get_mapped() and self.local_image_size:
                        self.video_ready = True
                        self.media.schedule_image()
                        print(f"Image locale affichée : {self.active_source}", file=self.log)
                    elif time.monotonic() >= self.local_map_deadline:
                        error = "Impossible d’afficher la fenêtre de l’image locale."
                        self.media.finished(1, error)
                        print(error, file=self.log)
                        self.terminate()
                        self.waiting()
                        self.retry_at = GLib.get_monotonic_time() + 2 * GLib.USEC_PER_SEC
                elif self.media.elapsed():
                    self.media.finished(0)
                    try:
                        path, name = self.media.selected_file()
                        if MEDIA_EXTENSIONS[path.suffix] == "image2":
                            self.show_local_image(path, name)
                        else:
                            self.terminate()
                            self.waiting()
                    except (OSError, GLib.Error) as error:
                        self.media.finished(1, error)
                        self.terminate()
                        self.waiting()
                        self.retry_at = GLib.get_monotonic_time() + 2 * GLib.USEC_PER_SEC
            if self.maintenance.active and self.player is None and self.local_pixbuf is None:
                self.maintenance.start()
            if (not self.maintenance.active and self.media.enabled and self.settings["enabled"]
                    and self.player is None and self.local_pixbuf is None and len(self.outputs) < 2
                    and GLib.get_monotonic_time() >= self.retry_at):
                self.start()
            self.sync_outputs()
            self.sync_local_outputs()
            outputs=self.outputs
            if not outputs and not self.display_suspended:
                display=self.window.get_display()
                monitor=display.get_primary_monitor() or display.get_monitor(0)
                if monitor:
                    rect=monitor.get_geometry()
                    outputs=[dict(id="0",x=rect.x,y=rect.y,width=rect.width,height=rect.height)]
            wanted={} if self.maintenance.active or self.display_suspended else return_wanted(outputs,self.settings,self.extra_settings,self.media.enabled,self.extra_media_settings)
            was_primary="0" in self.returns.players
            self.returns.sync(wanted)
            if "0" in wanted:
                self.video_ready=self.returns.ready("0")
                self.playing_local=False
                self.active_source=RETURN_SOURCE if self.video_ready else None
                if self.video_ready:
                    self.window.hide()
                elif not self.window.get_visible():
                    self.waiting()
            elif was_primary:
                self.video_ready=False
                self.active_source=None
                self.waiting()
            if self.dashboard and not self.maintenance.active:
                self.sync_extra_orientation()
            self.sync_waiting_outputs()
            self.refresh_identification()
            return GLib.SOURCE_CONTINUE

        def poll(self):
            if not self.identity:
                return GLib.SOURCE_CONTINUE
            if self.request:
                if not self.request.done():
                    return GLib.SOURCE_CONTINUE
                try:
                    result = self.request.result()
                    self.apply(result)
                    self.show_regie_state(REGIE_CONNECTED)
                    if self.dashboard.can_update:
                        self.dashboard.updater.ready()
                    if result.get("restart_client") is True:
                        self.restart_client = True
                        Gtk.main_quit()
                        return GLib.SOURCE_REMOVE
                    status = f"Connecté au tableau {self.identity['server']}."
                except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
                    self.show_regie_state(regie_unavailable(error))
                    status = f"Connexion au tableau {self.identity['server']} : {error}"
                if status != self.connection_status:
                    print(status, file=self.log)
                    self.connection_status = status
            state = "Arrêté" if not self.settings["enabled"] else "Lecture" if self.video_ready else "En attente"
            capability = ("setup_required" if not (self.maintenance.helper.is_file() and self.maintenance.unit.is_file())
                          else "ready" if self.dashboard.can_update else "key_required")
            data = dict(id=self.identity["id"], boot=BOOT, state=state, sources=self.sources, return_supported=bool(self.returns.browser),
                        os_capability=capability, os_result=self.maintenance.report(),
                        active_source=self.active_source if state == "Lecture" else None,
                        error=self.error, can_poweroff=True, media_status=self.media.report(),
                        local_video=self.playing_local, identification=self.identification_state,
                        audio_devices=self.audio_devices,
                        audio_supported=bool(self.audio and self.audio.supported),audio_headless=False,audio_engine=self.audio is not None,
                        music_audio_devices=self.audio.devices if self.audio else [],
                        audio_status=self.audio.report() if self.audio else {},
                        outputs=self.returns.report(report_outputs(self.outputs, self.video_ready, self.playing_local,
                                               self.extra_players, self.extra_media_players)))
            display_pid = self.player.pid if state == "Lecture" and self.player else 0
            display = self.window.get_display()
            if UBUNTU and display_pid > 0 and not self.playing_local and display.__gtype__.name != "GdkX11Display":
                actual = self.actual_monitor()
                if actual is not None:
                    display_pid = actual
            if DEVICE_KIND == "pi" and not self.dashboard.internal_preview_required:
                if display.__gtype__.name == "GdkX11Display":
                    self.dashboard.local_screen_capture = (True, "")
                elif not shutil.which("grim"):
                    self.dashboard.local_screen_capture = (False, "Capture Wayland : installe grim sur ce Raspberry Pi.")
                elif display.get_n_monitors() == 0:
                    self.dashboard.local_screen_capture = (False, "Aucun moniteur détecté sur ce Raspberry Pi.")
                elif display_pid > 0 and display.get_n_monitors() > 1:
                    self.dashboard.local_screen_capture = (
                        False, "Capture Wayland : la sortie de lecture est indéterminée avec plusieurs moniteurs.")
                else:
                    self.dashboard.local_screen_capture = (True, "")
                    if display.get_n_monitors() == 1:
                        display_pid = -1
            if not display_pid and self.window.get_window():
                monitor = display.get_monitor_at_window(self.window.get_window())
                display_pid = next((-index - 1 for index in range(display.get_n_monitors())
                                    if display.get_monitor(index) == monitor), 0)
            picture = (self.local_pixbuf, self.local_image_size) if self.local_pixbuf is not None and self.video_ready else None
            self.request = self.poll_work.submit(self.dashboard.poll, data, display_pid, picture)
            return GLib.SOURCE_CONTINUE

        def apply(self, result):
            job = result.get("maintenance")
            if job and self.maintenance.accept(job):
                self.terminate()
                self.waiting()
            new = options(result["options"])
            self.returns.set_path(result.get("return_path"))
            self.audio_routes = result.get("audio_routes") or {}
            self.extra_settings = result.get("extra_outputs") or {}
            self.extra_media_settings = result.get("extra_media") or {}
            self.media.receive(result.get("media"), result.get("media_catalog"))
            if self.audio:
                self.audio.receive(result.get("audio"))
            message = waiting_update_message(result.get("reader_update"))
            self.update_label.set_text(message)
            self.update_label.set_visible(bool(message))
            if self.show_waiting_details(result.get("waiting")):
                save_waiting_details(self.identity, self.waiting_data, self.log)
            self.output_groups = result.get("output_groups") or {}
            self.identification = identification_labels(result)
            self.refresh_identification()
            if new != self.settings:
                write_json(LAST_SETTINGS, new)
                playback_changed = new != {**self.settings, "orientation": new["orientation"]}
                self.settings = new
                if playback_changed:
                    self.terminate()
                    self.waiting()
            if self.maintenance.active:
                return
            if result.get("poweroff"):
                self.power("poweroff", result["poweroff"], "Extinction")
            elif result.get("reboot"):
                self.power("reboot", result["reboot"], "Redémarrage")

        def power(self, operation, request_id, label):
            if request_id == self.power_id:
                return
            self.power_id = request_id
            self.error = ""
            try:
                proc = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", operation],
                                      capture_output=True, text=True, timeout=4)
                if proc.returncode:
                    self.error = label + " : " + proc.stderr.strip()
            except (OSError, subprocess.TimeoutExpired) as error:
                self.error = label + " : " + str(error)

    if not UBUNTU:
        os.environ["LD_LIBRARY_PATH"] = str(NDI / "lib")
    STATE.mkdir(parents=True, exist_ok=True)
    with client_lock(STATE / "ecran.lock") as acquired:
        if not acquired:
            return
        with (STATE / "gestion.log").open("w", buffering=1) as log:
            if SSH_ACCESS_KEY:
                try:
                    authorize_ssh_key(SSH_ACCESS_KEY)
                except (OSError, RuntimeError, ValueError) as error:
                    print(f"Autorisation SSH de la régie : {error}", file=log)
            screen = Screen(log)
            def quit_screen():
                Gtk.main_quit()
                return GLib.SOURCE_REMOVE
            for sig in (signal.SIGINT, signal.SIGTERM):
                GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, quit_screen)
            try:
                Gtk.main()
            finally:
                screen.terminate()
                screen.returns.close()
                for window, _, _ in screen.extra_waiting.values():
                    window.destroy()
                for index in list(screen.extra_players):
                    screen.stop_extra(index)
                for local in screen.extra_media_players.values():
                    local.close()
                if screen.player:
                    try:
                        screen.player.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        screen.player.kill()
                        screen.player.wait()
                for popup in screen.extra_identification_popups.values():
                    if popup:
                        popup[0].destroy()
                for path in STATE.glob("identification-sortie-*.rgba"):
                    path.unlink(missing_ok=True)
                screen.poll_work.shutdown(wait=True, cancel_futures=True)
                screen.work.shutdown(wait=True, cancel_futures=True)
                if screen.dashboard:
                    screen.dashboard.close()
                screen.media.close()
                if screen.audio:
                    screen.audio.close()
                IDENTIFICATION_TEXTURE.unlink(missing_ok=True)
                IDENTIFICATION_TEXT.unlink(missing_ok=True)
            return RESTART if screen.restart_client else 0


def windows_desktop():
    import tkinter as tk

    STATE.mkdir(parents=True, exist_ok=True)
    with client_lock(STATE / "ecran.lock") as acquired:
        if not acquired:
            return 0
        with (STATE / "gestion.log").open("a", encoding="utf-8", buffering=1) as log:
            return run_windows_screen(tk, log)


def run_windows_screen(tk, log):
    import ctypes as c
    from ctypes import wintypes as w

    try:
        identity = association()
    except (OSError, ValueError) as error:
        identity = None
        print(error, file=log)
    settings = initial_settings()
    client = DashboardClient(identity, settings["orientation"]) if identity else None
    media = LocalMedia(identity)
    user = c.windll.user32
    if not hasattr(user, "SetProcessDpiAwarenessContext") or not user.SetProcessDpiAwarenessContext(c.c_void_p(-4)):
        user.SetProcessDPIAware()
    root = tk.Tk()
    root.title(APP_NAME)
    root.configure(background="#100e11")
    root.attributes("-fullscreen", True)
    panel = tk.Frame(root, background="#100e11")
    panel.place(relx=.5, rely=.5, anchor="center")

    def label(text, size, color="white"):
        widget = tk.Label(panel, text=text, bg="#100e11", fg=color, font=("Segoe UI", size), wraplength=760)
        widget.pack(pady=7)
        return widget

    label(APP_NAME, 36)
    name = label((identity or {}).get("name") or socket.gethostname(), 24)
    output_label = label("▣  Écran 1", 18, "#ffc0cd")
    output_label.pack_forget()
    status = label("", 18)
    group_label = label("", 18, "#ffc0cd")
    group_label.pack_forget()
    regie_label = label("", 13)
    label(f"Version du lecteur {SOFTWARE_VERSION}", 13, "#dfcbd1")
    label(COPYRIGHT, 12, "#dfcbd1")
    notice = label("", 14, "#ffc78a")
    qr = label("", 13)
    picture = None
    waiting_data = None
    sources = []
    player = None
    playing_local = False
    local_name = ""
    failure = ""
    request = None
    discovery = None
    next_poll = next_probe = 0
    restart = False
    ready = False
    power_id = None
    work = ThreadPoolExecutor(max_workers=2)
    flags = subprocess.CREATE_NO_WINDOW
    retry_at = 0
    displays = []
    display_suspended = False
    extra_settings = {}
    extra_players = {}
    extra_waiting = {}
    extra_media_settings = {}
    extra_media_players = {}
    returns = ReturnScreens(identity,log)
    next_displays = 0

    badge = tk.Toplevel(root, background="#17141a")
    badge.withdraw()
    badge.overrideredirect(True)
    badge.attributes("-topmost", True)
    badge.attributes("-alpha", .83)
    badge_labels = tuple(tk.Label(badge, justify="left", background="#17141a", fg=colour,
                                  font=font, wraplength=420) for colour, font in
                         (("white", ("Segoe UI", 16, "bold")), ("#ffd4dc", ("Segoe UI", 12))))
    for label, padding in zip(badge_labels, ((8, 1), (1, 8))):
        label.pack(anchor="w", padx=13, pady=padding)
    for function, result, args in (
        ("GetAncestor", w.HWND, (w.HWND, w.UINT)),
        ("GetWindowLongW", w.LONG, (w.HWND, c.c_int)),
        ("SetWindowLongW", w.LONG, (w.HWND, c.c_int, w.LONG)),
        ("SetWindowPos", w.BOOL, (w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)),
    ):
        getattr(user, function).restype, getattr(user, function).argtypes = result, args
    identification = None
    output_groups = {}
    identification_state = {"visible": False, "error": ""}
    extra_badges = {}
    badge_target = None
    next_badge_check = 0

    def refresh_identification(now):
        nonlocal badge_target, next_badge_check, identification_state
        if not identification:
            badge.withdraw()
            for window, _ in extra_badges.values():
                window.withdraw()
            badge_target = None
            identification_state = {"visible": False, "error": ""}
            return
        pid = player.pid if player and ready else 0
        target = identification, tuple(sorted(output_groups.items())), pid, tuple((o["id"], o["x"], o["y"], o["width"], o["height"]) for o in displays)
        if badge_target == target and now < next_badge_check:
            return
        badge_target, next_badge_check = target, now + 1
        outputs = displays
        if not outputs:
            try:
                bounds = display_snapshot_windows(pid, False)["bounds"]
            except RuntimeError:
                bounds = display_snapshot_windows(0, False)["bounds"]
            outputs = [dict(id="0", **dict(zip(("x","y","width","height"), bounds)))]
        active = {o["id"] for o in outputs}
        for index in set(extra_badges) - active:
            extra_badges.pop(index)[0].destroy()
        errors = []
        for output in outputs:
            index = output["id"]
            if index == "0":
                window, labels = badge, badge_labels
            else:
                if index not in extra_badges:
                    window = tk.Toplevel(root, background="#17141a")
                    window.withdraw()
                    window.overrideredirect(True)
                    window.attributes("-topmost", True)
                    window.attributes("-alpha", .83)
                    labels = tuple(tk.Label(window, justify="left", background="#17141a", fg=colour,
                                            font=font, wraplength=420) for colour, font in
                                   (("white", ("Segoe UI", 16, "bold")), ("#ffd4dc", ("Segoe UI", 12))))
                    for label, padding in zip(labels, ((8, 1), (1, 8))):
                        label.pack(anchor="w", padx=13, pady=padding)
                    extra_badges[index] = window, labels
                window, labels = extra_badges[index]
            group_text = (waiting_group({"group": output_groups[index]}) or "Sans groupe") if index in output_groups else identification[1]
            numbered = (identification[0], "Écran " + str(int(index)+1) + " · " + group_text)
            try:
                for label, text in zip(labels, numbered):
                    label.configure(text=text)
                window.update_idletasks()
                hwnd = user.GetAncestor(window.winfo_id(), 2) or window.winfo_id()
                style = user.GetWindowLongW(hwnd, -20)
                user.SetWindowLongW(hwnd, -20, style | 0x080000A0)
                window.deiconify()
                window.update_idletasks()
                x = output["x"] + max(0, output["width"] - window.winfo_width() - 18)
                y = output["y"] + max(0, output["height"] - window.winfo_height() - 18)
                if not user.SetWindowPos(hwnd, w.HWND(-1), x, y, 0, 0, 0x0011):
                    raise RuntimeError("Impossible de placer l’identification sur le moniteur.")
            except (OSError, RuntimeError, ValueError, tk.TclError) as error:
                window.withdraw()
                errors.append("Écran " + str(int(index)+1) + " : " + str(error))
        identification_state = {"visible": not errors, "error": " · ".join(errors)[:240]}

    def show_regie_state(state):
        text, color = state
        regie_label.configure(text=text, fg=color)
        group = waiting_group(waiting_data or {})
        if group and state != REGIE_REPAIR:
            group_label.configure(text=group)
            group_label.pack(before=status, pady=(0, 5))
        else:
            group_label.pack_forget()

    def show_waiting_details(details):
        nonlocal waiting_data, picture
        if not isinstance(details, dict) or details == waiting_data:
            return False
        screen_name = details.get("name")
        if not isinstance(screen_name, str) or not screen_name.strip() or len(screen_name) > 80:
            return False
        name.configure(text=screen_name)
        matrix = waiting_qr_matrix(details)
        if matrix != waiting_qr_matrix(waiting_data):
            bitmap = waiting_bitmap(matrix)
            if bitmap:
                side, rgb = bitmap
                picture = tk.PhotoImage(data=f"P6\n{side} {side}\n255\n".encode() + rgb, format="PPM")
            else:
                picture = None
        qr.configure(image=picture if picture and waiting_qr_visible(details, "0") else "", text="")
        waiting_data = details
        return True

    def show_waiting():
        if display_suspended:
            root.withdraw()
            return
        text = "En attente d’un média local" if media.enabled else "En attente du flux vidéo"
        status.configure(text=text if settings["enabled"] else "Diffusion arrêtée")
        root.deiconify()
        root.attributes("-fullscreen", True)
        primary = next((o for o in displays if o["id"] == "0"), None)
        if primary:
            root.update_idletasks()
            hwnd = user.GetAncestor(root.winfo_id(), 2) or root.winfo_id()
            user.SetWindowPos(hwnd, None, primary["x"], primary["y"], primary["width"], primary["height"], 0x0014)

    def stop_player():
        nonlocal ready, player, playing_local
        if player and player.poll() is None:
            player.terminate()
            player.wait(timeout=4)
        player = None
        playing_local = False
        ready = False

    def discover():
        result = subprocess.run([PLAYER, "--sources"], capture_output=True, encoding="utf-8",
                                errors="replace", timeout=10, creationflags=flags)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "Découverte NDI indisponible.")
        return [line for line in result.stdout.splitlines() if line]

    def stop_extra(index):
        entry = extra_players.pop(index, None)
        if entry:
            process = entry[0]
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)

    def detect_displays():
        result = subprocess.run([PLAYER, "--displays"], capture_output=True, text=True,
                                timeout=4, creationflags=flags)
        if result.returncode:
            raise RuntimeError("Détection SDL des écrans indisponible.")
        found = []
        for line in result.stdout.splitlines():
            index, x, y, width, height = map(int, line.split())
            if 0 <= index < 8 and width > 0 and height > 0:
                output = dict(id=str(index), width=width, height=height, x=x, y=y)
                try:
                    info = display_snapshot_windows(0, False, point=(x + width // 2, y + height // 2))
                    if info["bounds"] == (x, y, width, height):
                        output["model"] = info["model"]
                        output["connector"] = info["connector"]
                except (OSError, RuntimeError, ValueError):
                    pass
                found.append(output)
        return found

    def sync_waiting_outputs():
        output_label.configure(text="▣  " + waiting_output_name(waiting_data, "0"))
        if len(displays) > 1 or bool((waiting_data or {}).get("output_names", {}).get("0")):
            output_label.pack(before=status, pady=7)
        else:
            output_label.pack_forget()
        active = {o["id"]: o for o in displays if o["id"] != "0"} if len(displays) > 1 else {}
        for index in list(extra_waiting):
            if index not in active:
                extra_waiting.pop(index)[0].destroy()
        for index, output in active.items():
            if index not in extra_waiting:
                window = tk.Toplevel(root, background="#100e11")
                window.withdraw()
                window.overrideredirect(True)
                panel = tk.Frame(window, background="#100e11")
                panel.place(relx=.5, rely=.5, anchor="center")
                labels = []
                for size in (36, 24, 18, 18, 18, 13, 13, 12, 14):
                    widget = tk.Label(panel, bg="#100e11", fg="white", font=("Segoe UI", size))
                    widget.pack(pady=7)
                    labels.append(widget)
                image = tk.Label(panel, bg="#100e11")
                image.pack()
                extra_waiting[index] = (window, labels, image)
            window, labels, image = extra_waiting[index]
            entry = extra_players.get(index)
            local = extra_media_players.get(index)
            if returns.ready(index) or (local and local.ready) or (entry and entry[0].poll() is None and entry[2].exists()):
                window.withdraw()
                continue
            selected = extra_settings.get(index, {})
            values = (APP_NAME, name.cget("text"), "▣  " + waiting_output_name(waiting_data, index),
                      ("En attente d’un média local" if index in extra_media_settings else "En attente du flux vidéo") if selected.get("enabled") else "Diffusion arrêtée",
                      (waiting_group({"group": output_groups[index]}) if index in output_groups else group_label.cget("text") if group_label.winfo_manager() else ""),
                      regie_label.cget("text"), f"Version du lecteur {SOFTWARE_VERSION}", COPYRIGHT, notice.cget("text"))
            for widget, value in zip(labels, values):
                widget.configure(text=value)
            labels[2].configure(fg="#ffc0cd")
            labels[4].configure(fg="#ffc0cd")
            labels[5].configure(fg=regie_label.cget("fg"))
            labels[6].configure(fg="#dfcbd1")
            labels[7].configure(fg="#dfcbd1")
            labels[8].configure(fg="#ffc78a")
            for widget in (labels[4], labels[8]):
                if widget.cget("text"):
                    if not widget.winfo_manager(): widget.pack(before=labels[5] if widget is labels[4] else image, pady=7)
                else: widget.pack_forget()
            image.configure(image=picture if picture and waiting_qr_visible(waiting_data, index) else "")
            if window.state() == "withdrawn":
                window.deiconify()
                window.update_idletasks()
                hwnd = user.GetAncestor(window.winfo_id(), 2) or window.winfo_id()
                user.SetWindowPos(hwnd, None, output["x"], output["y"], output["width"], output["height"], 0x0014)

    def sync_extra():
        wanted = {}
        if len(displays) > 1:
            for output in displays:
                index = output["id"]
                if index == "0":
                    continue
                selected = extra_settings.get(index, {})
                if selected.get("enabled") is not True or index in extra_media_settings:
                    continue
                source = settings["source"] if selected.get("mode") == "same" else selected.get("source")
                running = extra_players.get(index)
                if source and source!=RETURN_SOURCE and (source in sources or (running and running[0].poll() is None and running[1][0] == source)):
                    wanted[index] = (source, selected.get("bandwidth", settings["bandwidth"]),
                                     0 if selected.get("muted", True) else selected.get("volume", 0))
        for index, (process, config, path) in list(extra_players.items()):
            if wanted.get(index) != config or process.poll() is not None:
                stop_extra(index)
        for index, config in wanted.items():
            if index in extra_players:
                continue
            path = STATE / ("video-sortie-" + index + ".prete")
            path.unlink(missing_ok=True)
            process = subprocess.Popen([PLAYER, config[0], config[1], str(config[2]), str(path)],
                stdout=log, stderr=subprocess.STDOUT, creationflags=flags,
                env={**os.environ, "SOUNDLIVE_DISPLAY_INDEX": index,
                     "SOUNDLIVE_RENDER_PREVIEW": str(STATE / ("rendu-sortie-" + index))})
            extra_players[index] = (process, config, path)

    def sync_local_outputs():
        nonlocal ready, playing_local, local_name
        wanted = {}
        primary_managed = len(displays) > 1 and media.enabled and settings["enabled"]
        if primary_managed and player is not None:
            stop_player()
        for output in displays:
            index = output["id"]
            config = media.applied if index == "0" and primary_managed else extra_media_settings.get(index)
            selected = settings if index == "0" else extra_settings.get(index, {})
            if config and selected.get("enabled") is True:
                wanted[index] = (config, selected, output)
        for index in list(extra_media_players):
            if index not in wanted:
                extra_media_players.pop(index).close()
                if index == "0" and player is None:
                    ready = playing_local = False
                    local_name = ""
        for index, (config, selected, output) in wanted.items():
            if index not in extra_media_players:
                extra_media_players[index] = SecondaryMedia(media, log)
            local = extra_media_players[index]
            local.update(config, selected, output)
            if index == "0":
                ready = playing_local = local.ready
                local_name = local.config["items"][local.index]["name"] if local.ready else ""
                media.play_error = local.error
                if ready:
                    root.withdraw()

    def update():
        nonlocal request, discovery, next_poll, next_probe, player, settings, sources
        nonlocal failure, restart, ready, power_id, retry_at
        nonlocal playing_local, local_name, identification, displays, extra_settings, next_displays, extra_media_settings, output_groups, display_suspended
        now = time.monotonic()
        try:
            if now >= next_displays:
                next_displays = now + 10
                try:
                    detected = detect_displays()
                    old_primary = next((tuple(o[k] for k in ("x", "y", "width", "height")) for o in displays if o["id"] == "0"), None)
                    new_primary = next((tuple(o[k] for k in ("x", "y", "width", "height")) for o in detected if o["id"] == "0"), None)
                    if playing_local and player is not None and old_primary != new_primary:
                        stop_player()
                        retry_at = 0
                    displays = detected
                    suspended = not displays
                    if suspended != display_suspended:
                        display_suspended = suspended
                        print("Diffusion suspendue : aucun écran détecté." if suspended else "Écran reconnecté : reprise automatique de la diffusion.", file=log, flush=True)
                        if suspended:
                            stop_player()
                            for index in list(extra_players):
                                stop_extra(index)
                            for local in extra_media_players.values():
                                local.close()
                            extra_media_players.clear()
                            root.withdraw()
                        else:
                            retry_at = 0
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                    pass  # Keep the last known monitor layout on transient discovery errors.
            if media.tick():
                stop_player()
                media.prune()
            if request and request.done():
                finished, request = request, None
                try:
                    answer = finished.result()
                    new = options(answer["options"])
                    returns.set_path(answer.get("return_path"))
                    extra_settings = answer.get("extra_outputs") or {}
                    extra_media_settings = answer.get("extra_media") or {}
                    media.receive(answer.get("media"), answer.get("media_catalog"))
                    if new != settings:
                        write_json(LAST_SETTINGS, new)
                        playback_changed = new != {**settings, "orientation": new["orientation"]}
                        settings = new
                        if playback_changed:
                            stop_player()
                    if show_waiting_details(answer.get("waiting")):
                        save_waiting_details(identity, waiting_data, log)
                    output_groups = answer.get("output_groups") or {}
                    identification = identification_labels(answer)
                    show_regie_state(REGIE_CONNECTED)
                    notice.configure(text=waiting_update_message(answer.get("reader_update")))
                    if client.can_update:
                        client.updater.ready()
                    if answer.get("restart_client"):
                        restart = True
                        root.quit()
                        return
                    operation = "poweroff" if answer.get("poweroff") else "reboot"
                    power = answer.get(operation)
                    if power and power != power_id:
                        power_id = power
                        action = "/s" if operation == "poweroff" else "/r"
                        result = subprocess.run(["shutdown.exe", action, "/t", "0"], capture_output=True,
                                                timeout=4, creationflags=flags)
                        if result.returncode:
                            print(result.stderr.decode(errors="replace"), file=log)
                except (OSError, RuntimeError, KeyError, TypeError, ValueError) as error:
                    show_regie_state(regie_unavailable(error))
                    print(error, file=log)
            if discovery and discovery.done():
                finished, discovery = discovery, None
                try:
                    sources = finished.result()
                    failure = ""
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    sources = []
                    failure = str(error)[:240]
            if player and player.poll() is not None:
                if playing_local:
                    media.finished(player.returncode)
                    retry_at = now + (2 if player.returncode else 0)
                else:
                    if player.returncode:
                        failure = f"Le lecteur NDI a quitté avec le code {player.returncode}. Consulte gestion.log."
                    retry_at = now + 3
                    # A primary player exit must not invalidate the secondary source list.
                stop_player()
            if player and playing_local and media.elapsed():
                media.finished(0)
                stop_player()
            if player and not ready and READY.exists():
                ready = True
                root.withdraw()
            if not display_suspended and not player and now >= retry_at and settings["enabled"] and not (media.enabled and len(displays) > 1):
                if media.enabled:
                    try:
                        command, local_name = media.command(settings)
                        primary = next((o for o in displays if o["id"] == "0"), None)
                        if primary:
                            command[1:1] = ["-left", str(primary["x"]), "-top", str(primary["y"]), "-x", str(primary["width"]), "-y", str(primary["height"])]
                        player = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
                    except OSError as error:
                        print(error, file=log)
                        media.finished(1, error)
                        retry_at = now + 2
                    else:
                        playing_local = ready = True
                        media.play_error = ""
                        root.withdraw()
                elif settings["source"]!=RETURN_SOURCE and settings["source"] in sources:
                    READY.unlink(missing_ok=True)
                    volume = 0 if settings["muted"] else settings["volume"]
                    player = subprocess.Popen([PLAYER, settings["source"], settings["bandwidth"], str(volume), str(READY)],
                                              stdout=log, stderr=subprocess.STDOUT, creationflags=flags,
                                              env={**os.environ, "SOUNDLIVE_DISPLAY_INDEX": "0"} if displays else None)
            sync_extra()
            sync_local_outputs()
            wanted={} if display_suspended else return_wanted(displays,settings,extra_settings,media.enabled,extra_media_settings)
            was_primary="0" in returns.players
            returns.sync(wanted)
            if "0" in wanted:
                ready=returns.ready("0")
                playing_local=False
                if ready:root.withdraw()
            elif was_primary:
                ready=False
            sync_waiting_outputs()
            if not ready:
                show_waiting()
            refresh_identification(now)
            if (not media.enabled or len(displays) > 1) and not discovery and now >= next_probe:
                discovery = work.submit(discover)
                next_probe = now + 5
            if not request and now >= next_poll:
                state = "Arrêté" if not settings["enabled"] else "Lecture" if ready else "En attente"
                source = local_name if playing_local else settings["source"]
                request = work.submit(client.poll, dict(id=identity["id"], boot=BOOT, state=state,
                    sources=sources, active_source=source if ready else None,return_supported=bool(returns.browser),
                    error=failure, can_poweroff=True, can_reboot=True,
                    local_video=playing_local, media_status=media.report(), identification=identification_state,
                    outputs=returns.report(report_outputs(displays, ready, playing_local, extra_players, extra_media_players))),
                    player.pid if state == "Lecture" and player else extra_media_players["0"].process.pid
                    if state == "Lecture" and "0" in extra_media_players and extra_media_players["0"].process else os.getpid())
                next_poll = now + 2
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            failure = str(error)[:240]
            sources = []
        root.after(250, update)

    root.bind("<Escape>", lambda _event: root.quit())
    root.protocol("WM_DELETE_WINDOW", root.quit)
    show_waiting_details(restore_waiting_details(identity, log))
    show_regie_state(REGIE_CHECKING if identity else REGIE_UNPAIRED)
    show_waiting()
    if client:
        root.after(0, update)
    try:
        root.mainloop()
    finally:
        try:
            stop_player()
            returns.close()
            for index in list(extra_players):
                stop_extra(index)
            for local in extra_media_players.values():
                local.close()
            for window, _, _ in extra_waiting.values():
                window.destroy()
        finally:
            work.shutdown(wait=True, cancel_futures=True)
            if client:
                client.close()
            media.close()
            root.destroy()
    return RESTART if restart else 0

if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--configurer-heure"]:
            sys.exit(configure_reader_time())
        if sys.argv[1:] == ["--activer-maintenance-os"]:
            sys.exit(activate_os_maintenance())
        if len(sys.argv) == 3 and sys.argv[1] in ("--apercu-ndi", "--apercu-ndi-hd"):
            sys.stdout.buffer.write(capture_ndi_preview(sys.argv[2], high=sys.argv[1] == "--apercu-ndi-hd"))
        elif len(sys.argv) == 3 and sys.argv[1] == "--capture-sortie":
            x, y, width, height = map(int, sys.argv[2].split())
            if WINDOWS:
                png = display_snapshot_windows(0, True, point=(x + width // 2, y + height // 2))
            else:
                import gi
                gi.require_version("Gdk", "3.0")
                from gi.repository import Gdk
                Gdk.init_check([])
                display = Gdk.Display.get_default()
                if display is None:
                    raise RuntimeError("Session graphique indisponible.")
                for index in range(display.get_n_monitors()):
                    rect = display.get_monitor(index).get_geometry()
                    if (rect.x, rect.y, rect.width, rect.height) == (x, y, width, height):
                        png = display_snapshot_linux(-index-1, True)
                        break
                else:
                    raise RuntimeError("Sortie vidéo introuvable.")
            sys.stdout.buffer.write(png)
        elif len(sys.argv) == 3 and sys.argv[1] in ("--info-ecran", "--capture-ecran"):
            capture = sys.argv[1] == "--capture-ecran"
            backend = display_snapshot_windows if WINDOWS else display_snapshot_linux
            value = backend(int(sys.argv[2]), capture)
            sys.stdout.buffer.write(value if capture else json.dumps(value).encode("utf-8"))
        elif len(sys.argv) == 3 and sys.argv[1] == "--orienter-ecran":
            pid, orientation = sys.argv[2].split()
            backend = orient_desktop_windows if WINDOWS else orient_desktop_linux
            sys.stdout.write("1" if backend(int(pid), orientation) else "0")
        elif len(sys.argv) == 4 and sys.argv[1] == "associer":
            pair(sys.argv[2], sys.argv[3])
        elif len(sys.argv) in (2, 3) and sys.argv[1] == "verifier":
            check_connection(sys.argv[2] if len(sys.argv) == 3 else None)
        elif sys.argv[1:] == ["--audio"] or len(sys.argv)==1 and os.environ.get("SOUNDLIVE_AUDIO_ONLY")=="1":
            if WINDOWS:
                raise ValueError("Mode audio autonome disponible sous Linux.")
            sys.exit(headless_audio())
        elif len(sys.argv) == 1:
            prefer_hdmi_audio()
            sys.exit(windows_desktop() if WINDOWS else desktop())
        else:
            raise ValueError("Usage : ecran.py associer http://ADRESSE_DU_PC:8765 CODE"
                             " ou ecran.py verifier [http://ADRESSE_DU_PC:8765]")
    except (OSError, RuntimeError, ValueError, AttributeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
