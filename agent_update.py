"""Signed desktop-agent updates. Only official publication files are installed."""
import ast
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import time
from urllib.request import Request
from commun import release_number, update_staging_directory, replace_preserving_permissions
from versions_regie import (ARCHIVE, DEFAULT_PUBLICATION_KEY, MAX_ARCHIVE,
                            archive_files, verify_release)

FILES = ("agent-emetteur.py", "agent_update.py", "commun.py", "diagnostic.py",
         "versions_regie.py", "mise_a_jour.py")
WINDOWS_FILES = ("agent-tray.ps1", "agent-update-windows.ps1")
MAX_RESPONSE = ((MAX_ARCHIVE + 16384) * 4 // 3) + 65536

def agent_version(source):
    for entry in ast.parse(source, filename="agent-emetteur.py").body:
        if isinstance(entry, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "VERSION" for t in entry.targets):
            if isinstance(entry.value, ast.Constant) and release_number(entry.value.value):
                return entry.value.value
    raise ValueError("Version agent introuvable.")

def checked_package(archive, signature, release, target, installed):
    if not release_number(release) or not release_number(target) or release_number(target) <= release_number(installed):
        raise ValueError("Version agent invalide ou non supérieure.")
    verify_release(DEFAULT_PUBLICATION_KEY, archive, signature, ARCHIVE)
    files = archive_files(archive, release, ARCHIVE, signature_verified=True)
    required = FILES + WINDOWS_FILES
    if not set(required).issubset(files):
        raise ValueError("Fichiers agent absents de la publication signée.")
    if agent_version(files["agent-emetteur.py"]) != target:
        raise ValueError("La version agent de la publication ne correspond pas à la demande.")
    return {name:files[name] for name in required}

def fetch_package(transport, server, host, token, job):
    body = json.dumps({"host":host,"id":job["id"],"timestamp":int(time.time())},separators=(",",":")).encode()
    signature = hmac.new(bytes.fromhex(token),body,hashlib.sha256).hexdigest()
    request = Request(server.rstrip("/")+"/api/emetteur/update-package",data=body,
                      headers={"Content-Type":"application/json","X-SoundLive-Agent":signature})
    with transport.open(request,timeout=120) as response:
        raw = response.read(MAX_RESPONSE+1)
    if len(raw)>MAX_RESPONSE:
        raise ValueError("Paquet agent trop volumineux.")
    result=json.loads(raw)
    archive=base64.b64decode(result["archive"],validate=True)
    sig=base64.b64decode(result["signature"],validate=True)
    if len(archive)>MAX_ARCHIVE or len(sig)>16384:
        raise ValueError("Paquet agent trop volumineux.")
    return archive,sig

def install_linux(root, files):
    root=Path(root)
    with update_staging_directory(root,prefix=".agent-update-") as stage:
        backup=stage/"backup"
        backup.mkdir()
        for name in FILES:
            target=root/name
            if target.is_symlink() or not target.is_file():
                raise ValueError("Fichier agent invalide : "+name)
            (backup/name).write_bytes(target.read_bytes())
            (backup/name).chmod(target.stat().st_mode & 0o777)
            (stage/name).write_bytes(files[name])
            (stage/name).chmod(target.stat().st_mode & 0o777)
        applied=[]
        try:
            for name in FILES:
                replace_preserving_permissions(stage/name,root/name)
                applied.append(name)
                if (root/name).read_bytes()!=files[name]:
                    raise OSError("Vérification du fichier installé échouée : "+name)
        except Exception:
            for name in reversed(applied):
                replace_preserving_permissions(backup/name,root/name)
            raise

def stage_windows(state_dir, job, archive, signature):
    # Elevated helper copies the untrusted files into its protected directory
    # and verifies the official signature again.
    ident=job["id"]
    if not re.fullmatch(r"[a-f0-9]{32}",ident):
        raise ValueError("Identifiant de mise à jour invalide.")
    state_dir=Path(state_dir)
    state_dir.mkdir(parents=True,exist_ok=True)
    for name,value in (("agent-"+ident+".zip",archive),("agent-"+ident+".zip.sig",signature)):
        tmp=state_dir/(name+".tmp")
        tmp.write_bytes(value)
        os.replace(tmp,state_dir/name)
