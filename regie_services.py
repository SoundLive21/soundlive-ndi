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
    if len(query) != 48 or query[0] & 7 != 3 or (query[0] >> 3) & 7 not in (3, 4):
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
