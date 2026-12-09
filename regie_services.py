"""Services LAN SoundLive : résolution DNS locale/relayée et horloge SNTP.
Aucun socket ouvert sur toutes les interfaces, aucune récursion depuis Internet.
"""
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import re
import socket
import socketserver
import struct
import threading
import time

PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
NTP_EPOCH = 2208988800


def validate(data):
    if not isinstance(data, dict):
        raise ValueError("Configuration des services LAN invalide.")
    ip, network = IPv4Address(data["ip"]), IPv4Network(data["network"])
    if not any(network.subnet_of(n) for n in PRIVATE) or not network.network_address < ip < network.broadcast_address:
        raise ValueError("Sélectionne une interface IPv4 privée dédiée.")
    name = str(data.get("name", "")).strip().lower().rstrip(".")
    if len(name) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                    for label in name.split(".")):
        raise ValueError("Nom DNS de la régie invalide.")
    upstream = data.get("upstream", [])
    if not isinstance(upstream, list) or len(upstream) > 2:
        raise ValueError("Deux DNS amont maximum.")
    upstream = [IPv4Address(value) for value in upstream]
    if any(value in network or value.is_loopback or value.is_multicast or value.is_unspecified
           or value.is_reserved or value.is_link_local for value in upstream):
        raise ValueError("Les DNS amont doivent être hors du réseau écrans (pas de boucle DNS).")
    dns, ntp = data.get("dns") is True, data.get("ntp") is True
    if not (dns or ntp):
        raise ValueError("Sélectionne au moins un service.")
    return dict(ip=str(ip), network=str(network), name=name, upstream=list(map(str, upstream)), dns=dns, ntp=ntp)


def stamp(now):
    seconds = now + NTP_EPOCH
    return struct.pack("!II", int(seconds) & 0xffffffff, int((seconds % 1) * 2**32))


def ntp_reply(query, received, sent=None):
    if len(query) != 48 or query[0] & 7 != 3 or ((query[0] >> 3) & 7) not in (3, 4):
        return None
    if received < 1704067200:  # Ne pas distribuer une horloge manifestement non initialisée.
        return None
    sent = time.time() if sent is None else sent
    version = (query[0] >> 3) & 7
    # Source locale de secours : stratum 10, pas une prétendue horloge atomique.
    return (bytes([(version << 3) | 4, 10, min(query[2], 10), 0xec])
            + struct.pack("!II", 0, 65536) + b"LOCL" + stamp(received - 1)
            + query[40:48] + stamp(received) + stamp(sent))


def question(packet):
    if len(packet) < 17 or len(packet) > 65535:
        raise ValueError("DNS invalide.")
    ident, flags, count, answers, authority, additional = struct.unpack_from("!6H", packet)
    if flags & 0xf800 or count != 1 or answers or authority:
        raise ValueError("Seules les requêtes DNS standard sont acceptées.")
    i, labels = 12, []
    while True:
        size = packet[i]
        i += 1
        if not size:
            break
        if size > 63 or i + size >= len(packet):
            raise ValueError("Nom DNS invalide.")
        labels.append(packet[i:i+size].decode("ascii").lower())
        i += size
        if i > 267:
            raise ValueError("Nom DNS trop long.")
    if i + 4 > len(packet):
        raise ValueError("Question DNS tronquée.")
    typ, cls = struct.unpack_from("!HH", packet, i)
    return ident, flags, ".".join(labels), typ, cls, i+4


def dns_error(packet, q, code, authoritative=False, answer=b""):
    ident, flags, name, typ, cls, end = q
    flags = 0x8000 | (flags & 0x0100) | 0x0080 | (0x0400 if authoritative else 0) | code
    return struct.pack("!6H", ident, flags, 1, bool(answer), 0, 0) + packet[12:end] + answer


def read_exact(sock, count):
    data = bytearray()
    while len(data) < count:
        part = sock.recv(count-len(data))
        if not part:
            raise OSError("Connexion DNS interrompue.")
        data.extend(part)
    return bytes(data)


def relay(packet, upstream, tcp):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM if tcp else socket.SOCK_DGRAM) as sock:
        sock.settimeout(1.5)
        sock.connect((upstream, 53))
        if tcp:
            sock.sendall(struct.pack("!H", len(packet)) + packet)
            length, = struct.unpack("!H", read_exact(sock, 2))
            return read_exact(sock, length)
        sock.send(packet)
        return sock.recv(65535)


def dns_reply(packet, config, tcp=False):
    try:
        q = question(packet)
    except (ValueError, IndexError, UnicodeError, struct.error):
        return None
    ident, flags, name, typ, cls, end = q
    if name == config["name"] and cls == 1:
        answer = b""
        if typ in (1, 255):
            answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 60, 4) + IPv4Address(config["ip"]).packed
        # AAAA et autres types : NODATA, sans interrogation du DNS public.
        return dns_error(packet, q, 0, True, answer)
    if cls != 1 or not flags & 0x0100:
        return dns_error(packet, q, 5)
    for upstream in config["upstream"]:
        try:
            response = relay(packet, upstream, tcp)
            if len(response) < 12 or response[:2] != packet[:2] or not response[2] & 0x80:
                continue
            # Bound replies: never send an unsolicited oversized UDP response.
            if not tcp and len(response) > 1232:
                truncated = dns_error(packet, q, 0)
                return truncated[:2] + bytes([truncated[2] | 2]) + truncated[3:]
            return response
        except (OSError, ValueError):
            continue
    return dns_error(packet, q, 2)


class Bounded(socketserver.ThreadingMixIn):
    daemon_threads = True
    allow_reuse_address = False
    def verify_request(self, request, address):
        try:
            return IPv4Address(address[0]) in self.network
        except ValueError:
            return False
    def process_request(self, request, address):
        if not self.slots.acquire(False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise
    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()
    def server_bind(self):
        import sys
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class UDP(Bounded, socketserver.UDPServer):
    max_packet_size = 4096


class TCP(Bounded, socketserver.TCPServer):
    request_queue_size = 16


class Datagram(socketserver.BaseRequestHandler):
    def handle(self):
        packet, sock = self.request
        config = self.server.config
        result = ntp_reply(packet, time.time()) if self.server.ntp else dns_reply(packet, config)
        if result:
            sock.sendto(result, self.client_address)


class Stream(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(4)
        try:
            length, = struct.unpack("!H", read_exact(self.request, 2))
            if not 17 <= length <= 4096:
                return
            result = dns_reply(read_exact(self.request, length), self.server.config, True)
            if result:
                self.request.sendall(struct.pack("!H", len(result)) + result)
        except (OSError, ValueError):
            pass


class Services:
    def __init__(self):
        self.servers = []
        self.config = {}
    def start(self, data, ports=(53, 123)):
        config = validate(data)
        if self.servers:
            raise ValueError("Arrête les services LAN avant de modifier leur configuration.")
        pending = []
        try:
            for cls, handler, port, ntp in (
                    [(UDP, Datagram, ports[0], False), (TCP, Stream, ports[0], False)] if config["dns"] else []
                    ) + ([(UDP, Datagram, ports[1], True)] if config["ntp"] else []):
                server = cls((config["ip"], port), handler)
                server.config, server.ntp = config, ntp
                server.network = IPv4Network(config["network"])
                server.slots = threading.BoundedSemaphore(16)
                pending.append(server)
        except BaseException:
            for server in pending:
                server.server_close()
            raise
        self.servers, self.config = pending, config
        for server in pending:
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .2}, daemon=True).start()
    def stop(self):
        for server in self.servers:
            server.shutdown()
            server.server_close()
        self.servers, self.config = [], {}
    def status(self):
        return dict(running=bool(self.servers), config=dict(self.config))


class WindowsServices(Services):
    """Scope firewall exceptions to the chosen local address and reader subnet."""
    @staticmethod
    def _firewall(config=None):
        import os
        import subprocess
        import sys
        script = """
$ErrorActionPreference='Stop'
$names=@('SoundLive-NDI-LAN-DNS-UDP','SoundLive-NDI-LAN-DNS-TCP','SoundLive-NDI-LAN-NTP')
foreach($n in $names){Get-NetFirewallRule -Name $n -ErrorAction SilentlyContinue | Remove-NetFirewallRule}
if($env:SOUNDLIVE_LAN_IP){
    $common=@{Direction='Inbound';Action='Allow';LocalAddress=$env:SOUNDLIVE_LAN_IP;RemoteAddress=$env:SOUNDLIVE_LAN_NETWORK;Program=$env:SOUNDLIVE_LAN_PROGRAM;Profile='Any'}
    if($env:SOUNDLIVE_LAN_DNS -eq '1'){
        New-NetFirewallRule @common -Name $names[0] -DisplayName $names[0] -Protocol UDP -LocalPort 53 | Out-Null
        New-NetFirewallRule @common -Name $names[1] -DisplayName $names[1] -Protocol TCP -LocalPort 53 | Out-Null
    }
    if($env:SOUNDLIVE_LAN_NTP -eq '1'){
        New-NetFirewallRule @common -Name $names[2] -DisplayName $names[2] -Protocol UDP -LocalPort 123 | Out-Null
    }
}
"""
        config = config or {}
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                env={**os.environ, "SOUNDLIVE_LAN_IP": config.get("ip", ""),
                                     "SOUNDLIVE_LAN_NETWORK": config.get("network", ""),
                                     "SOUNDLIVE_LAN_PROGRAM": sys.executable,
                                     "SOUNDLIVE_LAN_DNS": str(int(bool(config.get("dns")))),
                                     "SOUNDLIVE_LAN_NTP": str(int(bool(config.get("ntp"))))},
                                capture_output=True, text=True, errors="replace", timeout=15)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "Pare-feu Windows : configuration LAN impossible.")

    def start(self, data):
        super().start(data)
        try:
            self._firewall(self.config)
        except BaseException:
            super().stop()
            try:
                self._firewall()
            except Exception:
                pass
            raise

    def stop(self):
        running = bool(self.servers)
        super().stop()
        if running:
            self._firewall()


# On Linux, keep the configured clock and resolver available during a reboot
# of the graphical launcher. The service runs with no root filesystem access
# and only the capability needed to bind low ports.
SYSTEM_DIR = Path("/usr/local/lib/soundlive-ndi-lan")
SYSTEM_CONFIG = Path("/etc/soundlive-ndi-lan.json")
UNIT_PATH = Path("/etc/systemd/system/soundlive-ndi-lan.service")
UNIT_NAME = "soundlive-ndi-lan.service"
UNIT = """[Unit]
Description=SoundLive NDI - Services DNS et NTP du réseau écrans
Wants=network-online.target
After=network-online.target
[Service]
Type=simple
ExecStart=/usr/bin/python3 -I /usr/local/lib/soundlive-ndi-lan/regie_services.py /etc/soundlive-ndi-lan.json
DynamicUser=yes
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
RestrictAddressFamilies=AF_INET AF_UNIX
Restart=on-failure
RestartSec=5
[Install]
WantedBy=multi-user.target
"""


def system_status():
    import subprocess
    try:
        config = validate(json.loads(SYSTEM_CONFIG.read_text(encoding="utf-8")))
        result = subprocess.run(["/usr/bin/systemctl", "is-active", UNIT_NAME],
                                capture_output=True, text=True, timeout=3)
        return dict(running=result.returncode == 0, config={**config, "enabled": True}, persistent=True,
                    error="" if result.returncode == 0 else "Service arrêté ou interface indisponible.")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return dict(running=False, config={}, persistent=True)


class LinuxServices:
    def __init__(self, source):
        self.source = source

    @staticmethod
    def _run(*args, check=True):
        import subprocess
        result = subprocess.run(["/usr/bin/systemctl", *args], capture_output=True, text=True, timeout=15)
        if check and result.returncode:
            raise RuntimeError(result.stderr.strip() or "Erreur systemd : " + " ".join(args))
        return result

    @staticmethod
    def _write(path, data, mode=0o644):
        import os
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile(dir=path.parent, delete=False) as output:
            tmp = Path(output.name)
            try:
                output.write(data)
                output.flush()
                os.fchmod(output.fileno(), mode)
                os.fsync(output.fileno())
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)

    def start(self, data):
        import subprocess
        config = validate(data)
        if self.status()["running"]:
            raise ValueError("Arrête les services LAN avant de modifier leur configuration.")
        # Validate availability before changing the persistent configuration.
        probe = Services()
        probe.start(config)
        probe.stop()
        SYSTEM_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
        if SYSTEM_DIR.is_symlink() or SYSTEM_DIR.stat().st_uid != 0:
            raise ValueError("Dossier système SoundLive non sûr.")
        self._write(SYSTEM_DIR / "regie_services.py", self.source.encode("utf-8"))
        self._write(SYSTEM_CONFIG, json.dumps(config).encode("utf-8"))
        self._write(UNIT_PATH, UNIT.encode("utf-8"))
        try:
            self._run("daemon-reload")
            self._run("enable", "--now", UNIT_NAME)
            time.sleep(.6)
            if not self.status()["running"]:
                raise RuntimeError("Services LAN non démarrés. Consulte journalctl -u " + UNIT_NAME)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            self._run("disable", "--now", UNIT_NAME, check=False)
            raise

    def stop(self):
        if UNIT_PATH.is_file():
            self._run("disable", "--now", UNIT_NAME)
        SYSTEM_CONFIG.unlink(missing_ok=True)

    def status(self):
        return system_status()


if __name__ == "__main__":
    import sys
    service = Services()
    service.start(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        while True:
            time.sleep(3600)
    finally:
        service.stop()
