"""SoundLive direct switching desk using OBS WebSocket and the existing Replay link.

No media receivers, no passwords or Replay bearer tokens returned to the browser.
"""
import json
import re
import threading
import unicodedata
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
import calibration_obs
import production_obs

LOCK = threading.RLock()
SLOTS = [f"cam{i}" for i in range(1,9)] + [
    "waiting","presenter","interview","match","pause","end","wide_interview",
    "standings","upcoming","clean","timeout","wide_presenter"]
NAMES = {
    "waiting":("attente",), "presenter":("presentateur","intervenant"),
    "interview":("interview","invite"), "pause":("pause","mi temps"),
    "end":("fin","fin du match"), "wide_interview":("plan large + interview",),
    "standings":("classement",), "upcoming":("prochains matchs",),
    "clean":("plan large sans habillage",), "timeout":("temps mort",),
    "wide_presenter":("plan large + presentateur",)}


def norm(name):
    value=unicodedata.normalize("NFKD",str(name)).encode("ascii","ignore").decode().lower()
    return re.sub(r"[^a-z0-9+]+"," ",value).strip()


def protected(name):
    n=norm(name)
    return bool(re.search(r"\breplay\b|\bralenti\b|\b7\s*(?:m\b|metres?\b)",n))


def auto_map(scenes):
    names=[r["name"] for r in scenes if not r["protected"]]
    result={k:"" for k in SLOTS}
    for name in names:
        n=norm(name)
        m=re.match(r"^(?:direct )?(?:camera|cam)\s*([1-8])(?:\b|$)",n)
        if m and not result["cam"+m[1]]:
            result["cam"+m[1]]=name
        for key,aliases in NAMES.items():
            if not result[key] and n in aliases:
                result[key]=name
    if not result["cam1"]:
        result["cam1"]=next((n for n in names if norm(n)=="plan large"),"")
    result["match"]=next((result[f"cam{i}"] for i in range(1,9) if result[f"cam{i}"]),"")
    return result


def read_layout(path, collection, scenes):
    data=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(data,dict):
        raise ValueError("Configuration du pupitre invalide.")
    defaults=auto_map(scenes)
    saved=data.get(collection)
    if not isinstance(saved,dict):
        return defaults
    available={s["name"] for s in scenes if not s["protected"]}
    # Keep a deleted or renamed slot empty, never silently send a different angle.
    return {k:(saved[k] if saved[k] in available else "") if isinstance(saved.get(k),str) else defaults[k] for k in SLOTS}


def save_layout(path, collection, scenes, layout):
    names={s["name"] for s in scenes if not s["protected"]}
    if not isinstance(layout,dict) or set(layout)!=set(SLOTS) or any(
        not isinstance(v,str) or (v and v not in names) for v in layout.values()
    ):
        raise ValueError("Affectation des boutons invalide ou source réservée.")
    data=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(data,dict) or (collection not in data and len(data)>=100):
        raise ValueError("Configuration du pupitre invalide ou pleine.")
    data[collection]=layout
    production_obs.save(path,data)
    return layout


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def replay_status(production, host, scenes):
    replay=production.get("replay")
    special=any(s["protected"] for s in scenes)
    if not replay:
        return ("Replay non configuré : enregistre son lien dans Production OBS." if special else "",False)
    try:
        r=production_obs.replay_link(f'http://{replay["host"]}:8775/#{replay["token"]}')
        if r["host"]!=host:
            return ("Le lien Replay et la connexion OBS désignent deux PC différents.",False)
        req=Request(f'http://{host}:8775/api/state',headers={"Authorization":"Bearer "+r["token"]})
        with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=.8) as response:
            state=json.loads(response.read(65536))
        required=("air","returning","sevenAir","sevenBusy")
        if not isinstance(state,dict) or any(type(state.get(k)) is not bool for k in required):
            return ("Protection Replay indisponible : vérifie la version du plugin.",False)
        if state["air"] or state["returning"]:
            return ("REPLAY À L’ANTENNE / RETOUR DIRECT",True)
        if state["sevenAir"]:
            return ("JET DE 7 MÈTRES À L’ANTENNE",True)
        if state["sevenBusy"]:
            return ("TRANSITION EN COURS",True)
        return ("",True)
    except (OSError,ValueError,TypeError,KeyError):
        return ("Protection Replay indisponible : vérifie le lien et le réseau.",False)


def snapshot(obs, host, production, layout_path):
    collection=calibration_obs.collection(obs)
    if not collection:
        raise ValueError("Collection OBS indisponible.")
    listing=obs.call("GetSceneList")
    studio=bool(obs.call("GetStudioModeEnabled").get("studioModeEnabled"))
    scenes=[]
    for row in listing.get("scenes",[]):
        name=row.get("sceneName")
        if isinstance(name,str) and name:
            scenes.append({"name":name,"protected":protected(name)})
    program=listing.get("currentProgramSceneName") or ""
    preview=(listing.get("currentPreviewSceneName") or "") if studio else ""
    if not program or program not in {s["name"] for s in scenes}:
        raise ValueError("Scène programme OBS indisponible.")
    transitions=obs.call("GetSceneTransitionList")
    current=transitions.get("currentSceneTransitionName") or ""
    entries=[{"name":r.get("transitionName"),"kind":r.get("transitionKind")} for r in transitions.get("transitions",[]) if isinstance(r.get("transitionName"),str)]
    choices={k:next((r["name"] for r in entries if r["kind"]==kind),"") for k,kind in (("cut","cut_transition"),("fade","fade_transition"))}
    reason,verified=replay_status(production,host,scenes)
    if not reason:
        try:
            cursor=obs.call("GetCurrentSceneTransitionCursor").get("transitionCursor")
            if isinstance(cursor,(int,float)) and .001<cursor<.999:
                reason="TRANSITION EN COURS"
        except ValueError:
            pass  # Older WebSocket implementations may omit cursor.
    if protected(program):
        reason=reason or "SCÈNE REPLAY / 7 MÈTRES À L’ANTENNE"
    calibration_obs.current(obs,collection)
    return {"configured":True,"host":host,"collection":collection,"studio":studio,"program":program,"preview":preview,
            "scenes":scenes,"slots":read_layout(layout_path,collection,scenes),"transition":current,
            "choices":choices,"locked":bool(reason),"lockReason":reason,"replayVerified":verified}


def execute(calibration_path, production_path, layout_path, data):
    if not isinstance(data,dict):
        raise ValueError("Commande invalide.")
    action=data.get("action")
    if action not in ("status","layout","reset_layout","prepare","take"):
        raise ValueError("Commande inconnue.")
    with LOCK:
        cfg=calibration_obs.read(calibration_path)
        production=production_obs.read(production_path)
        host=cfg.get("host")
        if not host:
            if action=="status":
                return {"configured":False,"host":(production.get("replay") or {}).get("host","")}
            raise ValueError("Configure la connexion WebSocket dans Calibration OBS.")
        with calibration_obs.OBS(host,cfg.get("password","")) as obs:
            state=snapshot(obs,host,production,layout_path)
            if action=="status":
                return state
            if data.get("collection")!=state["collection"]:
                raise ValueError("Collection changée : commande annulée. Actualise le pupitre.")
            if action in ("layout","reset_layout"):
                layout=auto_map(state["scenes"]) if action=="reset_layout" else data.get("slots")
                state["slots"]=save_layout(layout_path,state["collection"],state["scenes"],layout)
                return state
            if state["locked"]:
                raise ValueError(state["lockReason"])
            name=data.get("name")
            if not isinstance(name,str) or name not in {s["name"] for s in state["scenes"] if not s["protected"]}:
                raise ValueError("Scène indisponible ou réservée au Replay / 7 mètres.")
            if data.get("program")!=state["program"] or data.get("studio") is not state["studio"] or (
                    state["studio"] and data.get("preview")!=state["preview"]):
                raise ValueError("OBS a changé depuis le dernier état. Commande annulée.")
            if action=="prepare":
                if state["studio"] and state["preview"]!=name:
                    obs.call("SetCurrentPreviewScene",sceneName=name)
                return snapshot(obs,host,production,layout_path)
            if name==state["program"]:
                return state
            mode=data.get("transition","current")
            if mode not in ("current","cut","fade"):
                raise ValueError("Transition invalide.")
            target=state["transition"] if mode=="current" else state["choices"][mode]
            if not target:
                raise ValueError("Transition OBS indisponible.")
            if protected(target):
                raise ValueError("Transition réservée au Replay / 7 mètres : utilise COUPURE ou FONDU.")
            override=obs.call("GetSceneSceneTransitionOverride",sceneName=name).get("transitionName")
            if override and (protected(override) or (mode!="current" and override!=target)):
                raise ValueError("Cette scène a une transition spécifique incompatible. Vérifie ses paramètres OBS.")
            # Check again immediately before changing the programme. The OBS
            # plugin's separate operator can still act independently.
            reason,_=replay_status(production,host,state["scenes"])
            if reason:
                raise ValueError(reason)
            calibration_obs.current(obs,state["collection"])
            fresh=obs.call("GetSceneList")
            if bool(obs.call("GetStudioModeEnabled").get("studioModeEnabled")) is not state["studio"] or fresh.get("currentProgramSceneName")!=state["program"] or (
                    state["studio"] and fresh.get("currentPreviewSceneName")!=state["preview"]):
                raise ValueError("OBS a changé : transition annulée.")
            current_transition=obs.call("GetSceneTransitionList").get("currentSceneTransitionName")
            if mode=="current" and current_transition!=target:
                raise ValueError("Transition OBS modifiée : commande annulée.")
            if mode!="current" and target!=current_transition:
                obs.call("SetCurrentSceneTransition",transitionName=target)
            if state["studio"]:
                if state["preview"]!=name:
                    obs.call("SetCurrentPreviewScene",sceneName=name)
                obs.call("TriggerStudioModeTransition")
            else:
                obs.call("SetCurrentProgramScene",sceneName=name)
            result=snapshot(obs,host,production,layout_path)
            result["requested"]=name
            return result
