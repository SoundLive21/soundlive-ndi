#!/usr/bin/env python3
"""DNS, NTP et DHCP LAN : tests isolés, sans privilèges ni Internet."""
import os
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
import socket
import struct
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from regie_services import Services, dns_reply, ntp_reply, validate, read_exact
from regie_dhcp import Packet, Settings, HEADER, COOKIE, ZERO, OFFER

ip = "10.10.2.1"
config = validate(dict(ip=ip, network="10.10.2.0/24", name="ndi.soundlive.fr",
                       upstream=["1.1.1.1"], dns=True, ntp=True))
def query(name, typ=1):
    return struct.pack("!6H", 12345, 0x0100, 1, 0, 0, 0) + b"".join(
        bytes([len(part)]) + part.encode() for part in name.split(".")) + b"\0" + struct.pack("!HH", typ, 1)

local = query("NDI.SoundLive.fr")
with patch("regie_services.relay", side_effect=AssertionError("DNS public utilisé pour le nom local")):
    response = dns_reply(local, config)
    assert response[:2] == local[:2] and response[-4:] == IPv4Address(ip).packed
    assert struct.unpack_from("!H", response, 6)[0] == 1
    aaaa = dns_reply(query("ndi.soundlive.fr", 28), config)
    assert aaaa[3] & 15 == 0 and struct.unpack_from("!H", aaaa, 6)[0] == 0
assert dns_reply(b"malforme", config) is None
external = query("example.org")
with patch("regie_services.relay", side_effect=TimeoutError):
    assert dns_reply(external, config)[3] & 15 == 2
with patch("regie_services.relay", return_value=external[:2] + b"\x81\x80" + external[4:]) as upstream:
    assert dns_reply(external, config)[3] & 15 == 0
    upstream.assert_called_once_with(external, "1.1.1.1", False)

q = bytes([0x23])+bytes(39)+os.urandom(8)
now = time.time()
ntp = ntp_reply(q, now, now+.001)
assert len(ntp) == 48 and ntp[0] & 7 == 4 and ntp[1] == 10
assert ntp[24:32] == q[40:48]
assert abs(struct.unpack_from("!I", ntp, 40)[0] - 2208988800 - now) < 2
assert ntp_reply(bytes(48), now) is None
assert ntp_reply(q, 0) is None

for bad in (dict(config, ip="0.0.0.0"), dict(config, network="0.0.0.0/0"),
            dict(config, upstream=[ip]), dict(config, upstream=["127.0.0.1"])):
    try:
        validate(bad)
    except ValueError:
        pass
    else:
        raise AssertionError("Configuration non LAN acceptée")

# Real UDP and TCP loopback sockets on ephemeral ports, no external traffic.
services = Services()
loop = dict(config, ip="127.0.0.1", network="127.0.0.0/8", upstream=[])
with patch("regie_services.validate", return_value=loop):
    services.start(loop, ports=(0, 0))
try:
    udp_dns, tcp_dns, udp_ntp = services.servers
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        sock.sendto(local, udp_dns.server_address)
        assert sock.recv(512)[-4:] == socket.inet_aton("127.0.0.1")
        sock.sendto(q, udp_ntp.server_address)
        assert sock.recv(512)[24:32] == q[40:48]
    with socket.create_connection(tcp_dns.server_address, timeout=3) as sock:
        sock.sendall(struct.pack("!H", len(local)) + local)
        length, = struct.unpack("!H", read_exact(sock, 2))
        assert read_exact(sock, length)[-4:] == socket.inet_aton("127.0.0.1")
finally:
    services.stop()
assert not services.status()["running"]

settings = Settings(dict(ip=ip), IPv4Network(config["network"]), IPv4Address("10.10.2.100"),
                    IPv4Address("10.10.2.200"), IPv4Address(ip), (IPv4Address("9.9.9.9"),), 480)
header = (1, 1, 6, 0, 123, 0, 0, ZERO, ZERO, ZERO, ZERO, bytes(16), bytes(64), bytes(128))
packet = Packet(header, {53: b"\x01"})
def options(raw):
    i = HEADER.size + len(COOKIE)
    result = {}
    while raw[i] != 255:
        tag, size = raw[i:i+2]
        result[tag] = raw[i+2:i+2+size]
        i += size+2
    return result
active = options(packet.reply(OFFER, settings, settings.first, {"running": True, "config": config}))
assert active[6] == active[42] == IPv4Address(ip).packed
inactive = options(packet.reply(OFFER, settings, settings.first))
assert inactive[6] == IPv4Address("9.9.9.9").packed and 42 not in inactive
print("OK: DNS local sans Internet, relais, NTP, TCP/UDP et options DHCP 6/42.")
