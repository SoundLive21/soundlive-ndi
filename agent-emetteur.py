#!/usr/bin/env python3
"""Agent de diagnostic en lecture seule SoundLive NDI, Windows/Linux."""
import argparse
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import platform
import re
import socket
import sys
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

from diagnostic import Diagnostic, battery_info
from commun import RegieTransport

VERSION = "1.1.2"
LOGGER = logging.getLogger("emetteur")

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def run(config, status_path=None, cache_path=None):
    opener = None
    previous_transport = None
    previous_state = None
    def status(state, detail="", last_success=None):
        nonlocal previous_state
        if state != previous_state:
            labels = {"connecting": "Connexion à la régie en cours", "online": "Agent connecté à la régie", "offline": "Connexion à la régie perdue"}
            LOGGER.log(logging.WARNING if state == "offline" else logging.INFO,
                       "%s%s", labels.get(state, state), f" : {detail}" if detail else "")
            previous_state = state
        if status_path is None:
            return
        try:
            tmp = status_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"state":state,"detail":detail,"last_success":last_success,"version":VERSION,"updated":time.time(),"transport":opener.active_kind if opener else None,"address":opener.active_address if opener else None}), encoding="utf-8")
            tmp.replace(status_path)
        except OSError:
            pass
    last_success = None
    status("connecting")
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
    opener = RegieTransport(server, host, token, "agent", cache_path=cache_path)
    diag = Diagnostic()
    latency = None
    while True:
        started = time.monotonic()
        try:
            profile = opener.discover()
            data = diag.sample(profile.get("private") or server)
            data = {k:data.get(k) for k in ("cpu_pct","ram_total","ram_used","disk_total","disk_used","disk_free","interfaces","os","architecture")}
            data.update(battery_info())
            payload = json.dumps({"host":host,"version":VERSION,"timestamp":int(time.time()),"latency_ms":latency,"diagnostic":data},allow_nan=False).encode()
            signature = hmac.new(bytes.fromhex(token),payload,hashlib.sha256).hexdigest()
            request = Request(server+"/api/emetteur/poll",data=payload,headers={"Content-Type":"application/json","X-SoundLive-Agent":signature})
            before = time.monotonic()
            with opener.open(request,timeout=5) as response:
                response.read(1024)
            latency = round((time.monotonic()-before)*1000,1)
            last_success = time.time()
            current_transport = (opener.active_kind, opener.active_address)
            if current_transport != previous_transport:
                LOGGER.info("Transport HTTPS : %s — %s", "ACME/public" if opener.active_kind == "public" else "privé SoundLive", opener.active_address)
                previous_transport = current_transport
            status("online", last_success=last_success)
        except Exception as exc:
            print("Diagnostic non transmis : "+str(exc),file=sys.stderr,flush=True)
            latency = None
            status("offline", str(exc), last_success)
        time.sleep(max(0.25,3-(time.monotonic()-started)))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--config",type=Path,required=True)
    parser.add_argument("--status",type=Path)
    parser.add_argument("--log",type=Path)
    args=parser.parse_args()
    if sys.platform != "win32" and not sys.platform.startswith("linux"):
        parser.error("Windows et Linux uniquement.")
    if args.log:
        from logging.handlers import RotatingFileHandler
        handler = RotatingFileHandler(args.log, maxBytes=512_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s.%(msecs)03d [%(levelname)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"))
        class LogStream:
            def write(self, message):
                if message.strip():
                    logger.error(message.strip())
            def flush(self):
                pass
        logger = LOGGER
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        sys.stderr = LogStream()
        logger.info("Agent démarré")
    try:
        run(json.loads(args.config.read_text(encoding="utf-8-sig")), args.status,
            (args.status.parent if args.status else args.config.parent) / "transport.json")
    except Exception:
        if args.log:
            logger.exception("Arrêt de l’agent")
        raise

if __name__ == "__main__":
    main()
