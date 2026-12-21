"""Private shared production links and downloadable OBS collections."""
import ipaddress
import json
import os
import re
import secrets
import tempfile
from pathlib import Path
from datetime import datetime, timezone

MAX_COLLECTIONS=20
MAX_COLLECTION_BYTES=750_000

def replay_link(value):
    if not isinstance(value,str):
        raise ValueError("Lien Replay invalide.")
    m=re.fullmatch(r"http://([0-9.]{7,15}):8775/(?:monitor)?#([0-9a-f]{32})",value.strip())
    if not m:
        raise ValueError("Colle le lien complet généré par SoundLive Replay (port 8775).")
    try:
        ip=ipaddress.IPv4Address(m[1])
    except ValueError:
        raise ValueError("Adresse IPv4 invalide.")
    if not any(ip in ipaddress.IPv4Network(net) for net in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")):
        raise ValueError("Utilise l’adresse privée du PC OBS sur le réseau de régie.")
    return {"host":str(ip),"token":m[2]}

def read(path):
    if not path.exists():
        return {"replay":None,"collections":{},"notes":""}
    state=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state,dict) or not isinstance(state.get("collections"),dict):
        raise ValueError("Configuration de production invalide.")
    return state

def save(path,state):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    name=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
            name=f.name
            json.dump(state,f,ensure_ascii=False,allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(name,0o600)
        os.replace(name,path)
    finally:
        if name and os.path.exists(name): os.unlink(name)

def public(state):
    replay=state.get("replay")
    return {"replay_host":replay["host"] if replay else None,"notes":state.get("notes",""),
            "collections":[{"id":key,"name":v["name"],"created":v["created"]} for key,v in state["collections"].items()]}

def target(state,monitor=False):
    r=state.get("replay")
    if not r: raise ValueError("Aucun lien Replay enregistré.")
    return f'http://{r["host"]}:8775/{ "monitor" if monitor else ""}#{r["token"]}'

def mutation(state,data):
    action=data.get("action")
    if action=="configure":
        notes=data.get("notes","")
        if not isinstance(notes,str) or len(notes)>2000: raise ValueError("Notes trop longues.")
        link=data.get("link","")
        if not isinstance(link,str): raise ValueError("Lien invalide.")
        if link.strip(): state["replay"]=replay_link(link)
        state["notes"]=notes
    elif action=="clear_replay":
        state["replay"]=None
    elif action=="save_collection":
        row=data.get("collection")
        if not isinstance(row,dict) or not isinstance(row.get("name"),str) or not row["name"].strip() or len(row["name"])>160 or not isinstance(row.get("sources"),list) or not isinstance(row.get("scene_order"),list):
            raise ValueError("Fichier de collection OBS JSON invalide.")
        raw=json.dumps(row,ensure_ascii=False,allow_nan=False)
        if len(raw.encode("utf-8"))>MAX_COLLECTION_BYTES: raise ValueError("Collection trop volumineuse (750 ko maximum).")
        for key,v in state["collections"].items():
            if v["collection"]==row: return key
        if len(state["collections"])>=MAX_COLLECTIONS: raise ValueError("Limite de 20 collections. Supprime une ancienne collection avant de continuer.")
        key=secrets.token_hex(16)
        state["collections"][key]={"name":row["name"],"created":datetime.now(timezone.utc).isoformat(),"collection":row}
        return key
    elif action=="delete_collection":
        key=data.get("id")
        if not isinstance(key,str) or key not in state["collections"]: raise ValueError("Collection introuvable.")
        del state["collections"][key]
    else: raise ValueError("Action invalide.")
    return None


def seven_remote(state,action=None,camera=None):
    """Only the fixed, authenticated OBS LAN endpoint; never relay arbitrary URLs."""
    from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
    from urllib.error import URLError
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs): return None
    r=state.get("replay")
    if not r: raise ValueError("Enregistre le lien Replay dans Production OBS.")
    r=replay_link(f'http://{r["host"]}:8775/#{r["token"]}')
    if action not in (None,"seven_start","seven_direct","seven_angle"): raise ValueError("Action 7 m invalide.")
    if action in ("seven_start","seven_angle") and (type(camera) is not int or not 1<=camera<=2147483647):
        raise ValueError("Caméra invalide.")
    body=None if action is None else json.dumps({"action":action,"value":camera or 0}).encode()
    request=Request(f'http://{r["host"]}:8775/api/'+("state" if action is None else "action"),data=body,
                    headers={"Authorization":"Bearer "+r["token"],"Content-Type":"application/json"})
    try:
        with build_opener(ProxyHandler({}),NoRedirect()).open(request,timeout=2) as response:
            result=json.loads(response.read(65536))
    except (OSError,URLError,ValueError) as error:
        raise ValueError("OBS injoignable · vérifie le lien Replay et le réseau.") from error
    if not isinstance(result,dict) or not isinstance(result.get("sevenCameras"),list):
        raise ValueError("Installe le plugin SoundLive Replay compatible 7 mètres sur le PC OBS.")
    return {key:result.get(key) for key in ("sevenAir","sevenCameras","sevenMessage","sevenBusy","sevenBlocked")}
