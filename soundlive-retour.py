#!/usr/bin/env python3
"""SoundLive-Retour : lecteur plateau Chromium, autonome, sans dépendance NDI."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import ssl
import subprocess
import sys
import time
from urllib.parse import urlsplit
from urllib.request import urlopen

WINDOWS = os.name == "nt"
HOME = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) if WINDOWS else Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home()/".config")))
ROOT = HOME/"SoundLive-Retour"
CONFIG = ROOT/"config.json"
PROFILE = ROOT/"browser"

def validate_url(value):
    parsed=urlsplit(value)
    if parsed.scheme not in ("http","https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or not re.fullmatch(r"/retour-ecran/[a-f0-9]{48}",parsed.path):
        raise ValueError("Utilise l'URL de lecture seule copiée depuis la régie.")
    if parsed.scheme=="http" and parsed.hostname not in ("localhost","127.0.0.1","::1"):
        raise ValueError("Utilise HTTPS pour un écran distant.")
    if any(c in value for c in ('\r','\n','"','%',' ')):
        raise ValueError("URL invalide.")
    return value

def save(config):
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    tmp=CONFIG.with_suffix(".tmp")
    with tmp.open("w",encoding="utf-8") as file:
        json.dump(config,file,indent=2)
    if not WINDOWS:
        tmp.chmod(0o600)
    tmp.replace(CONFIG)

def browser_path(custom):
    if custom:
        found=shutil.which(custom) or (custom if Path(custom).is_file() else None)
        if found:
            return str(found)
        raise ValueError("Navigateur introuvable : "+custom)
    for name in ("chromium","chromium-browser","google-chrome","google-chrome-stable","microsoft-edge","msedge","chrome"):
        found=shutil.which(name)
        if found:
            return found
    if WINDOWS:
        for folder in ("PROGRAMFILES","PROGRAMFILES(X86)","LOCALAPPDATA"):
            base=os.environ.get(folder)
            if base:
                for name in ("Google/Chrome/Application/chrome.exe","Microsoft/Edge/Application/msedge.exe"):
                    found=Path(base)/name
                    if found.is_file():
                        return str(found)
    raise ValueError("Installe Chromium, Google Chrome ou Microsoft Edge.")

def autostart(enabled):
    script=str(Path(__file__).resolve())
    args=[sys.executable,script]
    if WINDOWS:
        path=Path(os.environ["APPDATA"])/"Microsoft/Windows/Start Menu/Programs/Startup/SoundLive-Retour.cmd"
        content="@echo off\r\n"+subprocess.list2cmdline(args)+"\r\n"
    else:
        path=HOME/"autostart"/"soundlive-retour.desktop"
        def quote(value):
            return '"'+value.replace("\\","\\\\").replace('"','\\"').replace("$","\\$").replace(chr(96),"\\"+chr(96)).replace("%","%%")+'"'
        content="[Desktop Entry]\nType=Application\nName=SoundLive-Retour\nExec="+" ".join(quote(x) for x in args)+"\nTerminal=false\nX-GNOME-Autostart-enabled=true\n"
    if enabled:
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(content,encoding="utf-8")
    else:
        path.unlink(missing_ok=True)
    print(("Démarrage automatique configuré : " if enabled else "Démarrage automatique retiré : ")+str(path))

def main():
    parser=argparse.ArgumentParser(description="SoundLive-Retour : écran plateau en plein écran")
    parser.add_argument("--url",help="URL de lecture seule fournie par la régie")
    parser.add_argument("--browser",help="Chemin vers Chromium, Chrome ou Edge")
    parser.add_argument("--ca",help="Certificat CA PEM pour la vérification initiale HTTPS ; doit également être approuvé par le navigateur")
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--autostart",action="store_true")
    group.add_argument("--no-autostart",action="store_true")
    parser.add_argument("--configure-only",action="store_true")
    args=parser.parse_args()
    config=json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    if args.url:
        config["url"]=validate_url(args.url)
    if args.browser:
        config["browser"]=args.browser
    if args.ca:
        config["ca"]=str(Path(args.ca).resolve())
    if not config.get("url"):
        parser.error("Configure d'abord --url avec le lien écran de la régie.")
    url=validate_url(config["url"])
    browser=browser_path(config.get("browser"))
    ctx=ssl.create_default_context(cafile=config.get("ca"))
    save(config)
    if args.autostart or args.no_autostart:
        autostart(args.autostart)
    if args.configure_only:
        return
    PROFILE.mkdir(mode=0o700,parents=True,exist_ok=True)
    child=None
    stopping=False
    def stop(*_):
        nonlocal stopping
        stopping=True
        if child and child.poll() is None:
            child.terminate()
    signal.signal(signal.SIGINT,stop)
    if hasattr(signal,"SIGTERM"):
        signal.signal(signal.SIGTERM,stop)
    while not stopping:
        try:
            with urlopen(url+"/state",timeout=5,context=ctx) as response:
                state=json.load(response)
                if "server_time" not in state or "sequences" not in state:
                    raise ValueError("Réponse de régie invalide.")
        except (OSError,ValueError) as error:
            print("Régie indisponible :",error,flush=True)
            time.sleep(3)
            continue
        command=[browser,"--kiosk","--no-first-run","--no-default-browser-check",
                 "--disable-session-crashed-bubble","--disable-features=Translate","--disable-translate",
                 "--user-data-dir="+str(PROFILE),url]
        if os.name!="nt":
            # This isolated kiosk profile never stores user passwords.
            command.insert(1,"--password-store=basic")
        child=subprocess.Popen(command)
        child.wait()
        child=None
        if not stopping:
            time.sleep(3)

if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError) as error:
        sys.exit("SoundLive-Retour : "+str(error))
