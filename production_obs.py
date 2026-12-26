"""Private shared production links and downloadable OBS collections."""
import ipaddress
import json
import os
import re
import secrets
import shutil
import threading
import unicodedata
import tempfile
from pathlib import Path
from datetime import datetime, timezone

MAX_COLLECTIONS=20
MAX_COLLECTION_BYTES=750_000
MAX_WEBM_BYTES=128*1024*1024
MAX_WEBM_TOTAL=1024*1024*1024
MAX_WEBM_FILES=100
WEBM_LOCK=threading.Lock()
WEBM_STORED=re.compile(r'([0-9a-f]{32})--(.+\.webm)',re.IGNORECASE)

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



def webm_name(name):
    """Preserve the browser's filename, but reject traversal/control characters."""
    if not isinstance(name,str):
        raise ValueError("Nom de fichier WebM invalide.")
    name=unicodedata.normalize("NFC",name)
    if (not name or name!=name.strip() or len(name.encode("utf-8"))>180 or
            not name.lower().endswith(".webm") or not name[:-5].strip() or
            name.startswith(".") or any(c in name for c in '/\\:*?"<>|') or
            any(unicodedata.category(c).startswith("C") for c in name) or
            re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])",name.split(".")[0])):
        raise ValueError("Sélectionne un fichier .webm avec un nom compatible Windows.")
    return name

def _webm_entries(root):
    if not root.exists(): return []
    entries=[]
    for path in root.iterdir():
        match=WEBM_STORED.fullmatch(path.name)
        if not match or path.is_symlink(): continue
        try:
            if not path.is_file(): continue
            stat=path.stat()
        except FileNotFoundError:
            continue
        entries.append((path,{"id":match[1],"name":match[2],"size":stat.st_size,
                              "created":datetime.fromtimestamp(stat.st_mtime,timezone.utc).isoformat()}))
    return sorted(entries,key=lambda item:(item[1]["name"].casefold(),item[1]["id"]))

def webm_library(root):
    rows=[row for _,row in _webm_entries(root)]
    return {"files":rows,"used":sum(row["size"] for row in rows),
            "max_bytes":MAX_WEBM_BYTES,"max_total":MAX_WEBM_TOTAL,"max_files":MAX_WEBM_FILES}

def _webm_path(root,identifier):
    if not isinstance(identifier,str) or not re.fullmatch(r"[a-f0-9]{32}",identifier):
        raise ValueError("Identifiant de transition invalide.")
    for path,row in _webm_entries(root):
        if row["id"]==identifier: return path,row
    raise FileNotFoundError("Transition introuvable.")

def open_webm(root,identifier):
    path,row=_webm_path(root,identifier)
    # The name passed to the filesystem comes only from the private library.
    return path.open("rb"),row

def delete_webm(root,identifier):
    with WEBM_LOCK:
        path,_=_webm_path(root,identifier)
        path.unlink()

def _webm_header(data):
    """Recognize the EBML header, WebM DocType, and Segment marker; no decoder."""
    def vint(pos,strip):
        if pos>=len(data): raise ValueError("En-tête WebM tronqué.")
        first=data[pos]
        width=next((i for i in range(1,9) if first & (1<<(8-i))),0)
        if not width or pos+width>len(data): raise ValueError("En-tête WebM invalide.")
        value=int.from_bytes(data[pos:pos+width],"big")
        if strip: value &= (1<<(7*width))-1
        return value,pos+width
    if data[:4]!=bytes.fromhex("1a45dfa3"):
        raise ValueError("Ce fichier n’est pas un WebM.")
    size,start=vint(4,True)
    end=start+size
    if end+4>len(data) or data[end:end+4]!=bytes.fromhex("18538067"):
        raise ValueError("En-tête WebM ou segment invalide.")
    found=False
    pos=start
    while pos<end:
        tag,pos=vint(pos,False)
        count,pos=vint(pos,True)
        if pos+count>end: raise ValueError("En-tête WebM invalide.")
        if tag==0x4282:
            if found or data[pos:pos+count]!=b"webm":
                raise ValueError("Le fichier doit utiliser le conteneur WebM.")
            found=True
        pos+=count
    if not found: raise ValueError("Type de conteneur WebM absent.")

def store_webm(root,name,stream,length):
    name=webm_name(name)
    if type(length) is not int or not 0<length<=MAX_WEBM_BYTES:
        raise ValueError("Envoie un fichier WebM non vide de 128 Mio maximum.")
    with WEBM_LOCK:
        root.mkdir(mode=0o700,parents=True,exist_ok=True)
        library=webm_library(root)
        if len(library["files"])>=MAX_WEBM_FILES or library["used"]+length>MAX_WEBM_TOTAL:
            raise ValueError("Bibliothèque WebM pleine. Supprime une transition inutilisée.")
        # Leave space for the OS and live recording. Stream independently of OBS control.
        if length>max(0,shutil.disk_usage(root).free-256*1024*1024):
            raise ValueError("Espace disque insuffisant sur la régie.")
        staged=None
        try:
            with tempfile.NamedTemporaryFile(dir=root,prefix=".upload-",delete=False) as out:
                staged=Path(out.name)
                head=stream.read(min(length,65536))
                if len(head)!=min(length,65536): raise ValueError("Transfert WebM interrompu.")
                _webm_header(head)
                out.write(head)
                remaining=length-len(head)
                while remaining:
                    chunk=stream.read(min(remaining,1024*1024))
                    if not chunk: raise ValueError("Transfert WebM interrompu.")
                    out.write(chunk)
                    remaining-=len(chunk)
                out.flush()
                os.fsync(out.fileno())
            identifier=secrets.token_hex(16)
            os.replace(staged,root/(identifier+"--"+name))
            return identifier
        finally:
            if staged is not None: staged.unlink(missing_ok=True)

def replay_control(state, command=None):
    """Authenticated, fixed LAN replay control. Media still travels directly
    from OBS to the operator's monitor; do not proxy arbitrary URLs or HTML.
    """
    from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs): return None
    r=state.get("replay")
    if not r: raise ValueError("Enregistre le lien Replay dans Production OBS.")
    r=replay_link(f'http://{r["host"]}:8775/#{r["token"]}')
    data=None
    if command is not None:
        if not isinstance(command,dict):
            raise ValueError("Commande Replay invalide.")
        action,value=command.get("action"),command.get("value",0)
        if not isinstance(action,str) or len(action)>240 or type(value) is not int:
            raise ValueError("Commande Replay invalide.")
        values={"arm":{0,1},"capture":{5,10,15,20,30,45,60},"angle":set(range(8)),
                "speed":{25,50,75,100},"offset":{-5,-1,1,5},"step":{-1,1},
                "preview":{0},"air":{0},"restart":{0},"direct":{0},"seek_begin":{0}}
        if action in values:
            valid=value in values[action]
        elif action in ("seek","seek_end"):
            valid=0<=value<=1000
        elif action.startswith("sync_step:") and action[10:]:
            valid=value in {-100,-40,-10,10,40,100}
        elif action.startswith("sync_set:") and action[9:]:
            valid=-2000<=value<=2000
        else:
            valid=False
        if not valid:
            raise ValueError("Commande Replay non autorisée.")
        data=json.dumps({"action":action,"value":value},ensure_ascii=False).encode("utf-8")
    request=Request(f'http://{r["host"]}:8775/api/'+("state" if data is None else "action"),data=data,
                    headers={"Authorization":"Bearer "+r["token"],"Content-Type":"application/json"})
    try:
        with build_opener(ProxyHandler({}),NoRedirect()).open(request,timeout=1.8) as response:
            result=json.loads(response.read(65536))
    except (OSError,ValueError) as error:
        raise ValueError("OBS injoignable · vérifie le lien Replay et le réseau.") from error
    if not isinstance(result,dict) or not isinstance(result.get("angles"),list):
        raise ValueError("État Replay invalide.")
    # Return only fields used by the controller; no credentials or arbitrary upstream headers.
    fields=("armed","air","playing","ready","auto","hasClip","canCapture","angles","angle","angleAvailable",
            "angleStatus","canSelectAngle","canSeek","canRestart","canPlayback","canAir","returning","scrubbing",
            "seek","positionMs","durationMs","bufferSeconds","speed","message","info","syncCameras","canSync","syncLimit")
    return {k:result[k] for k in fields if k in result}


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

def association_view(screens,agent_keys,now):
    """Expose pending installation codes only; never enrolled reader credentials."""
    readers=[]
    for row in screens.values():
        code=row.get("pairing")
        expiry=row.get("pairing_until",0)
        if "token" in row or not code or expiry<=now:
            continue
        network=row.get("installation_network") or {}
        try: regie=str(ipaddress.IPv4Address(network.get("regie","")))
        except ValueError: regie=""
        readers.append({"name":row["name"],"kind":row.get("kind"),"reader_mode":row.get("reader_mode","av"),
                        "code":code,"expires_at":expiry,"fingerprint":row.get("installation_fingerprint"),
                        "regie":regie,"installation":network.get("installation","basic")})
    return {"readers":sorted(readers,key=lambda r:r["name"].casefold()),"agents":sorted(agent_keys)}
