#!/usr/bin/env python3
"""Regression: no DNS/public HTTPS for locally paired readers."""
import json
from pathlib import Path
import sys
from unittest.mock import patch
from urllib.error import URLError
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from commun import RegieTransport, transport_proof, local_transport_ip

LAN = "http://192.168.10.20:8765"
PRIVATE = "https://192.168.10.20:8766"
PUBLIC = "https://ndi.example.fr:8766"
TOKEN = "test-token"
calls = []
private_up = True
discovery_up = True
ca = "fake CA 1"

class Response:
    def __init__(self, value):
        self.value = value
    def read(self, size=None):
        return json.dumps(self.value).encode()
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        pass

class Context:
    minimum_version = None
    def load_verify_locations(self, *, cadata):
        assert cadata == ca

class Opener:
    def open(self, request, timeout):
        url = request.full_url
        calls.append(url)
        assert "ndi.example.fr" not in url, "DNS public sollicité sur un LAN"
        if url.endswith("/api/transport"):
            assert request.get_header("Authorization") is None
            if not discovery_up:
                raise URLError("découverte momentanément indisponible")
            assert url.startswith(LAN)
            challenge = json.loads(request.data)
            proof = challenge.pop("proof")
            assert proof == transport_proof(TOKEN, "transport-request", challenge)
            profile = dict(nonce=challenge["nonce"], private=PRIVATE, public=PUBLIC, ca=ca)
            return Response({**profile, "proof": transport_proof(TOKEN, "transport-response", profile)})
        assert url == PRIVATE + "/api/poll"
        assert request.get_header("Authorization") == "Bearer " + TOKEN
        if not private_up:
            raise URLError("connexion momentanément indisponible")
        return Response({"ok": True})

assert local_transport_ip(LAN) == "192.168.10.20"
assert local_transport_ip(PUBLIC) is None

with patch("urllib.request.build_opener", return_value=Opener()), \
     patch("ssl.SSLContext", return_value=Context()), \
     patch("ssl.create_default_context", return_value=Context()), \
     patch("urllib.request.HTTPSHandler", return_value=object()), \
     patch("socket.getaddrinfo", side_effect=AssertionError("Résolution DNS interdite")):
    reader = RegieTransport(LAN, "reader", TOKEN, "reader")
    request = Request(LAN + "/api/poll", b"{}", {"Authorization": "Bearer " + TOKEN})
    assert json.loads(reader.open(request).read())["ok"]
    assert calls == [LAN + "/api/transport", PRIVATE + "/api/poll"]
    private_up = False
    try:
        reader.open(request)
    except OSError:
        pass
    else:
        raise AssertionError("Une coupure a été ignorée")
    assert reader.checked == 0
    # The next heartbeat gets the renewed private CA via signed HTTP.
    ca = "fake CA 2"
    private_up = True
    assert json.loads(reader.open(request).read())["ok"]
    assert reader.profile["ca"] == ca
    assert calls[-2:] == [LAN + "/api/transport", PRIVATE + "/api/poll"]
    # A cached private profile remains usable during a discovery failure.
    discovery_up = False
    reader.checked = 0
    assert json.loads(reader.open(request).read())["ok"]
print("OK: connexion LAN, absence de DNS public, reprise après coupure et renouvellement CA.")
