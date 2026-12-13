# SoundLive-NDI
# Auteur : DUVERNOY Matthieu & ChatGPT
# contact@soundlive.fr
# Société SoundLive
from contextlib import contextmanager
from hashlib import sha256
from hmac import digest as hmac_digest
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

DEFAULT_SOURCE = "OBS (Programme)"
APP_NAME = "SoundLive-NDI"
COPYRIGHT = "© 2026 Société SoundLive"
SOFTWARE_VERSION = "1.4.171"
PREVIEW_LIMIT = 160 * 1024
PREVIEW_HD_LIMIT = 2 * 1024 * 1024
PREVIEW_HD_WIDTH = 960
PREVIEW_HD_HEIGHT = 540
ORIENTATIONS = ("landscape", "portrait-left", "portrait-right")
MEDIA_FILE_LIMIT = 256 * 1024 * 1024
MEDIA_TOTAL_LIMIT = 1024 * 1024 * 1024
MEDIA_COUNT_LIMIT = 20
MEDIA_FOLDER_LIMIT = 32
MEDIA_LIBRARY_LIMIT = 128
MEDIA_DISK_PERCENT = 90
MEDIA_CHUNK = 128 * 1024
MEDIA_EXTENSIONS = {
    ".jpg": "image2", ".jpeg": "image2", ".png": "image2",
    ".mp4": "mov", ".m4v": "mov", ".mov": "mov", ".webm": "matroska", ".mkv": "matroska",
}

# Audio indépendant des sorties vidéo. Identifiants opaques, jamais de chemin fourni par le navigateur.
AUDIO_EXTENSIONS = (".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus")
AUDIO_TRACK_LIMIT = 128
AUDIO_LIBRARY_LIMIT = 512
AUDIO_TOTAL_LIMIT = 4 * 1024**3

def audio_name(name, file=False):
    if (not isinstance(name, str) or not name.strip() or len(name) > 180
            or not name.isprintable() or any(ch in name for ch in "/\\")
            or (file and Path(name).suffix.lower() not in AUDIO_EXTENSIONS)):
        raise ValueError("Nom audio invalide.")
    return name.strip()

def audio_item(item):
    if (not isinstance(item, dict) or not isinstance(item.get("id"),str) or not re.fullmatch(r"[a-f0-9]{32}", item["id"])
            or not isinstance(item.get("sha256"),str) or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])
            or type(item.get("size")) is not int or not 0 < item["size"] <= MEDIA_FILE_LIMIT):
        raise ValueError("Fichier audio invalide.")
    return dict(id=item["id"], sha256=item["sha256"], size=item["size"], name=audio_name(item.get("name"), True))

def audio_settings(value):
    if not isinstance(value, dict):
        raise ValueError("Configuration audio invalide.")
    playlist = value.get("playlist","")
    state, repeat = value.get("state","stop"), value.get("repeat","all")
    volume, muted, shuffle = value.get("volume",50), value.get("muted",False), value.get("shuffle",False)
    sink = value.get("sink","")
    command = value.get("command","")
    operation = value.get("operation","")
    track = value.get("track","")
    position = value.get("position",0)
    if (not isinstance(playlist,str) or playlist and not re.fullmatch(r"[a-f0-9]{32}",playlist)
            or state not in ("play","pause","stop") or repeat not in ("off","all","one")
            or type(volume) is not int or not 0 <= volume <= 100
            or type(muted) is not bool or type(shuffle) is not bool
            or not isinstance(sink,str) or len(sink)>256 or any(ord(ch)<32 for ch in sink)
            or not isinstance(command,str) or command and not re.fullmatch(r"[a-f0-9]{32}",command)
            or operation not in ("","next","previous","seek","track","restart")
            or not isinstance(track,str) or track and not re.fullmatch(r"[a-f0-9]{32}",track)
            or type(position) is not int or not 0 <= position <= 86400):
        raise ValueError("Réglages audio invalides.")
    return dict(playlist=playlist,state=state,repeat=repeat,volume=volume,muted=muted,shuffle=shuffle,
                sink=sink,command=command,operation=operation,track=track,position=position)

def audio_configuration(value):
    settings = audio_settings(value)
    items = value.get("items",[])
    if not isinstance(items,list) or len(items)>AUDIO_TRACK_LIMIT:
        raise ValueError("Playlist invalide.")
    items = [audio_item(item) for item in items]
    if len({item["id"] for item in items}) != len(items) or sum(item["size"] for item in items)>AUDIO_TOTAL_LIMIT:
        raise ValueError("Playlist audio trop volumineuse ou fichiers en double.")
    return {**settings,"items":items}


SSH_PAIRING_PREFIX = "sl77_"
SSH_FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")


def ssh_pairing_proof(code, direction, payload):
    data = json.dumps(["soundlive-ssh-enrollment", direction, payload],
                      sort_keys=True, separators=(",", ":")).encode("ascii")
    return hmac_digest(code.encode("ascii"), data, "sha256").hex()


def ssh_fingerprints(values):
    if (not isinstance(values, list) or not 1 <= len(values) <= 8
            or any(not isinstance(value, str) or not SSH_FINGERPRINT.fullmatch(value) for value in values)
            or len(set(values)) != len(values)):
        raise ValueError("Liste d’empreintes SSH du lecteur invalide.")
    return values


def media_name(name):
    if (not isinstance(name, str) or not 0 < len(name) <= 180 or
            not name.isprintable() or any(char in name for char in "/\\") or
            Path(name).suffix.lower() not in MEDIA_EXTENSIONS):
        raise ValueError("Choisis un fichier JPG, PNG, MP4, MOV, MKV ou WebM.")
    return name


def media_items(items, limit):
    if not isinstance(items, list) or len(items) > limit:
        raise ValueError("Liste de médias invalide.")
    verified = []
    for item in items:
        identifier, checksum, size = item["id"], item["sha256"], item["size"]
        if (not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", identifier) or
                not isinstance(checksum, str) or not re.fullmatch(r"[a-f0-9]{64}", checksum) or
                type(size) is not int or not 0 < size <= MEDIA_FILE_LIMIT):
            raise ValueError("Fichier média invalide.")
        verified.append(dict(id=identifier, sha256=checksum, size=size, name=media_name(item["name"])))
    if len({item["id"] for item in verified}) != len(verified):
        raise ValueError("Liste de médias en double.")
    return verified


def media_timing(value):
    image, video = value.get("image_seconds", 10), value.get("video_seconds", 0)
    if type(image) is not int or not 1 <= image <= 3600 or type(video) is not int or not 0 <= video <= 3600:
        raise ValueError("Durée invalide. Images de 1 à 3600 secondes, vidéos de 0 à 3600 secondes.")
    return {name: seconds for name, seconds, default in
            (("image_seconds", image, 10), ("video_seconds", video, 0)) if seconds != default}


def media_config(value):
    if not isinstance(value, dict) or type(value.get("enabled")) is not bool:
        raise ValueError("Mode de lecture locale invalide.")
    verified = media_items(value.get("items"), MEDIA_COUNT_LIMIT)
    if sum(item["size"] for item in verified) > MEDIA_TOTAL_LIMIT:
        raise ValueError("Liste de médias trop volumineuse.")
    return dict(enabled=value["enabled"] and bool(verified), items=verified, **media_timing(value))


def media_revision(config):
    return sha256(json.dumps(config, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def media_disk(path):
    total, used, free = shutil.disk_usage(path)
    return dict(total=total, used=used, free=free)


def media_available(disk):
    return max(0, min(disk["free"], disk["total"] * MEDIA_DISK_PERCENT // 100 - disk["used"]))


@contextmanager
def client_lock(path):
    with path.open("a+b") as handle:
        if sys.platform == "win32":
            import msvcrt
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                yield False
                return
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
        yield True


def release_number(value):
    if isinstance(value, str) and len(value) <= 20:
        parts = value.split(".")
        if len(parts) == 3 and all(part.isascii() and part.isdecimal() for part in parts):
            return tuple(map(int, parts))
    return ()

def options(value):
    source = value["source"]
    mode = value["bandwidth"]
    volume = value["volume"]
    orientation = value.get("orientation", "landscape")
    if not isinstance(source, str) or not 0 < len(source.strip()) <= 256 or any(ord(c) < 32 for c in source):
        raise ValueError("Saisis le nom complet d’une source NDI.")
    if mode not in ("0", "1"):
        raise ValueError("Sélectionne Low ou High.")
    if type(volume) is not int or not 0 <= volume <= 100:
        raise ValueError("Le volume doit être compris entre 0 et 100.")
    if orientation not in ORIENTATIONS:
        raise ValueError("Orientation de l’écran invalide.")
    for key in ("enabled", "muted"):
        if type(value[key]) is not bool:
            raise ValueError("État audio ou lecture invalide.")
    return dict(source=source.strip(), bandwidth=mode, volume=volume, orientation=orientation,
                enabled=value["enabled"], muted=value["muted"])


@contextmanager
def update_staging_directory(parent, prefix=".soundlive-stage-"):
    """Stage executable updates with the application directory's inherited ACL."""
    if sys.platform != "win32":
        with TemporaryDirectory(dir=parent, prefix=prefix) as folder:
            yield Path(folder)
        return
    # Python 3.13 mkdir(0700) (used by tempfile.mkdtemp) gives Windows
    # staging directories a restrictive ACL. A rename retains that ACL.
    # Normal mkdir inherits the application directory's existing DACL.
    folder = Path(parent) / (prefix + uuid4().hex)
    folder.mkdir()
    try:
        yield folder
    finally:
        shutil.rmtree(folder)


def replace_preserving_permissions(source, destination):
    """Atomically replace a file without discarding its existing Windows DACL."""
    source, destination = Path(source), Path(destination)
    if sys.platform != "win32" or not destination.exists():
        os.replace(source, destination)
        return
    import ctypes
    from ctypes import wintypes
    replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
    replace.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                        wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID)
    replace.restype = wintypes.BOOL
    # Do not ignore ACL merge errors. ReplaceFileW preserves the destination
    # DACL, unlike a simple MoveFileEx/os.replace of a staged file.
    if not replace(str(destination), str(source), None, 0, None, None):
        raise ctypes.WinError(ctypes.get_last_error())


# Authenticated transport discovery. No bearer token is sent during discovery.
def transport_proof(token, purpose, value):
    import hmac
    data = json.dumps([purpose, value], sort_keys=True, separators=(",", ":")).encode("ascii")
    return hmac.new(token.encode("utf-8"), data, "sha256").hexdigest()


def local_transport_ip(address):
    """Return a literal LAN IPv4, never resolve a hostname."""
    from ipaddress import IPv4Address, IPv4Network
    from urllib.parse import urlsplit
    try:
        ip = IPv4Address(urlsplit(address).hostname)
    except (ValueError, TypeError):
        return None
    if any(ip in IPv4Network(network) for network in
           ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8")):
        return str(ip)
    return None


def configure_windows_time(server):
    """Use a reachable LAN NTP source on a dedicated, non-domain Windows reader."""
    import ctypes
    import socket
    import subprocess
    ip = local_transport_ip(server)
    if not ip or not ctypes.windll.shell32.IsUserAnAdmin():
        raise ValueError("Adresse NTP locale et terminal administrateur requis.")
    # Do not replace domain time policy or a working source when the LAN clock is off.
    query = bytes([0x23]) + bytes(39) + os.urandom(8)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(2)
        sock.connect((ip, 123))
        sock.send(query)
        reply = sock.recv(512)
    if (len(reply) < 48 or reply[0] & 7 != 4 or reply[0] >> 6 == 3
            or not 1 <= reply[1] <= 15 or reply[24:32] != query[40:48]):
        raise ValueError("Réponse NTP de la régie invalide.")
    script = ("$ErrorActionPreference='Stop'; "
              "if ((Get-CimInstance Win32_ComputerSystem).PartOfDomain) {throw 'Horloge gérée par le domaine'}; "
              "Set-Service W32Time -StartupType Automatic; Start-Service W32Time; "
              "& w32tm /config ('/manualpeerlist:'+$env:SOUNDLIVE_NTP+',0x8') /syncfromflags:manual /update; "
              "if ($LASTEXITCODE) {exit $LASTEXITCODE}; "
              "& w32tm /resync /rediscover; exit $LASTEXITCODE")
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                   env={**os.environ, "SOUNDLIVE_NTP": ip}, check=True, timeout=30)
    print("Synchronisation horaire locale configurée :", ip)


class RegieTransport:
    """Discover authenticated TLS endpoints and retain private access offline."""
    def __init__(self, server, identity, token, kind, cache_path=None):
        self.server = server.rstrip("/")
        self.identity, self.token, self.kind = identity, token, kind
        self.cache_path = Path(cache_path) if cache_path else None
        self.profile = None
        self.checked = 0
        self.secured = False
        self.active_address = None
        self.active_kind = None
        self.public_retry_at = 0
        self._load_cache()

    def lan_only(self):
        return local_transport_ip(self.server) is not None

    def _load_cache(self):
        import hmac
        if self.cache_path is None:
            return
        try:
            cached = json.loads(self.cache_path.read_text(encoding="utf-8"))
            signature = cached.pop("signature")
            if (cached.get("server"), cached.get("identity"), cached.get("kind")) != (self.server, self.identity, self.kind):
                return
            if hmac.compare_digest(signature, transport_proof(self.token, "transport-cache", cached)):
                profile = cached["profile"]
                if profile.get("private") and profile.get("ca"):
                    self.profile = profile
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def _save_cache(self):
        from tempfile import NamedTemporaryFile
        if self.cache_path is None or not self.profile.get("private"):
            return
        cached = dict(server=self.server, identity=self.identity, kind=self.kind, profile=self.profile)
        cached["signature"] = transport_proof(self.token, "transport-cache", cached)
        temporary = None
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache_path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(cached, stream)
            replace_preserving_permissions(temporary, self.cache_path)
        except OSError:
            pass
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def discover(self):
        import secrets
        import time
        import hmac
        from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler, HTTPSHandler
        from urllib.error import HTTPError, URLError
        from urllib.parse import urlsplit
        import ssl
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None
        now = time.monotonic()
        if self.profile is not None and now < self.checked:
            return self.profile
        challenge = dict(kind=self.kind, identity=self.identity, nonce=secrets.token_hex(32))
        proof = transport_proof(self.token, "transport-request", challenge)
        payload = json.dumps(dict(challenge, proof=proof)).encode()
        candidates = []
        # The discovery message contains only a nonce and an HMAC, no bearer
        # token. Prefer the LAN HTTP discovery endpoint; it can recover a new
        # private CA after a control-room restart or certificate renewal.
        parsed = urlsplit(self.server)
        local = local_transport_ip(self.server)
        cached_private = self.profile.get("private") if self.profile else None
        cached_ip = local_transport_ip(cached_private) if cached_private else None
        if local:
            port = parsed.port if parsed.scheme == "http" and parsed.port else 8765
            candidates.append((f"http://{local}:{port}", None))
        if cached_ip:
            candidates.append((f"http://{cached_ip}:8765", None))
            candidates.append((cached_private, self.profile["ca"]))
        if not local:
            candidates.append((self.server, None))
        candidates = list(dict.fromkeys(candidates))
        last = None
        for address, ca in candidates:
            try:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT) if ca else None
                if ca:
                    context.load_verify_locations(cadata=ca)
                elif address.startswith("https://"):
                    context = ssl.create_default_context()
                request = Request(address + "/api/transport", payload,
                                  {"Content-Type": "application/json"}, method="POST")
                with build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=context)).open(request, timeout=3) as response:
                    data = json.loads(response.read(32768))
                signed = data.pop("proof", "")
                if data.get("nonce") != challenge["nonce"] or not hmac.compare_digest(
                        signed, transport_proof(self.token, "transport-response", data)):
                    raise ValueError("Profil HTTPS de la régie non authentifié.")
                if self.lan_only() and not (local_transport_ip(data.get("private", "")) and data.get("ca")):
                    raise ValueError("Profil HTTPS privé indisponible sur la régie.")
                if not data.get("private") and not data.get("public"):
                    raise ValueError("HTTPS indisponible sur la régie.")
                self.profile, self.checked = data, now + 60
                self._save_cache()
                return data
            except (URLError, OSError) as error:
                last = error
        if self.profile is not None:
            # Discovery failure is not a reason to discard authenticated TLS
            # endpoints. TLS still validates the certificate on every request.
            self.checked = now + 15
            return self.profile
        raise OSError("Découverte de la régie impossible. Vérifie son adresse IP locale." + (f" ({last})" if last else "")) from last

    def open(self, request, timeout=5):
        import ssl
        import time
        from urllib.request import Request, build_opener, ProxyHandler, HTTPSHandler, HTTPRedirectHandler
        from urllib.error import HTTPError, URLError
        from urllib.parse import urlsplit
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None
        profile = self.discover()
        original = urlsplit(request.full_url)
        suffix = original.path + (("?" + original.query) if original.query else "")
        last = None
        errors = []
        # LAN management must not wait for DNS or Internet. Prefer the
        # authenticated private endpoint whenever one is available.
        order = ("private",) if self.lan_only() else ("private", "public")
        for kind in order:
            address = profile.get(kind)
            if not address:
                continue
            if kind == "private" and self.lan_only() and not local_transport_ip(address):
                errors.append("Adresse HTTPS privée non numérique")
                continue
            if kind == "public" and profile.get("private") and time.monotonic() < self.public_retry_at:
                continue
            if urlsplit(address).scheme != "https":
                raise ValueError("Adresse HTTPS invalide.")
            context = ssl.create_default_context() if kind == "public" else ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            if kind == "private":
                context.load_verify_locations(cadata=profile["ca"])
            outgoing = Request(address.rstrip("/") + suffix, data=request.data,
                               headers=dict(request.header_items()), method=request.get_method())
            try:
                response = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=context)).open(outgoing, timeout=timeout)
                self.secured = True
                self.active_address, self.active_kind = address, kind
                if kind == "public":
                    self.public_retry_at = 0
                return response
            except HTTPError:
                raise
            except (URLError, OSError) as error:
                last = error
                errors.append(f"{kind}: {error}")
                if kind == "public":
                    self.public_retry_at = time.monotonic() + 30
        # Do not keep a stale CA/profile after the LAN listener changes.
        self.checked = 0  # Refresh the signed profile on the next attempt.
        raise OSError("Connexion HTTPS à la régie impossible." + (" " + " ; ".join(errors) if errors else "")) from last
