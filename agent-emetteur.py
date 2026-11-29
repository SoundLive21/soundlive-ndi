#!/usr/bin/env python3
"""Agent de diagnostic en lecture seule SoundLive NDI, Windows/Linux."""
import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import platform
import re
import socket
import sys
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

from diagnostic import Diagnostic

VERSION = "1.0.0"

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def run(config):
    server = config["server"].rstrip("/")
    url = urlsplit(server)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.path or url.query or url.fragment:
        raise ValueError("Adresse de régie invalide.")
    token = config["token"]
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        raise ValueError("Jeton invalide.")
    host = config.get("host") or socket.gethostname()
    if not isinstance(host,str) or not 1 <= len(host) <= 128 or not host.isprintable():
        raise ValueError("Nom d'émetteur invalide.")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    diag = Diagnostic()
    latency = None
    while True:
        started = time.monotonic()
        try:
            data = diag.sample(server)
            data = {k:data.get(k) for k in ("cpu_pct","ram_total","ram_used","disk_total","disk_used","disk_free","interfaces","os","architecture")}
            payload = json.dumps({"host":host,"version":VERSION,"timestamp":int(time.time()),"latency_ms":latency,"diagnostic":data},allow_nan=False).encode()
            signature = hmac.new(bytes.fromhex(token),payload,hashlib.sha256).hexdigest()
            request = Request(server+"/api/emetteur/poll",data=payload,headers={"Content-Type":"application/json","X-SoundLive-Agent":signature})
            before = time.monotonic()
            with opener.open(request,timeout=5) as response:
                response.read(1024)
            latency = round((time.monotonic()-before)*1000,1)
        except Exception as exc:
            print("Diagnostic non transmis : "+str(exc),file=sys.stderr,flush=True)
            latency = None
        time.sleep(max(0.25,3-(time.monotonic()-started)))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--config",type=Path,required=True)
    args=parser.parse_args()
    if sys.platform != "win32" and not sys.platform.startswith("linux"):
        parser.error("Windows et Linux uniquement.")
    run(json.loads(args.config.read_text(encoding="utf-8-sig")))

if __name__ == "__main__":
    main()
