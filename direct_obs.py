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
FRAMES_LOCK = threading.Lock()
APPROVE_HOTKEY = "SoundLiveReplay.Approve"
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


def group_buttons(scenes, slots):
    assigned=set(slots.values())
    return SLOTS+["scene:"+s["name"] for s in scenes
                  if not s["protected"] and s["name"] not in assigned]


def default_groups(scenes, slots):
    return [{"id":"cameras","label":"Caméras","buttons":SLOTS[:8],"width":2},
            {"id":"production","label":"Scènes de production","buttons":SLOTS[8:],"width":1},
            {"id":"others","label":"Autres scènes OBS","buttons":group_buttons(scenes,slots)[len(SLOTS):],"width":1}]


def normalize_groups(scenes, slots, groups=None):
    if groups is None:
        return default_groups(scenes,slots)
    if not isinstance(groups,list) or not 1<=len(groups)<=32:
        raise ValueError("Il faut entre 1 et 32 groupes.")
    available=group_buttons(scenes,slots)
    seen=set()
    ids=set()
    result=[]
    for group in groups:
        if not isinstance(group,dict):
            raise ValueError("Groupe invalide.")
        gid,label,buttons=group.get("id"),group.get("label"),group.get("buttons")
        width=group.get("width",2)  # Existing saved layouts keep their full-width panels.
        if type(width) is not int or width not in (1,2):
            raise ValueError("Largeur de groupe invalide.")
        if (not isinstance(gid,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",gid) or gid in ids
                or not isinstance(label,str) or not 1<=len(label.strip())<=60
                or not isinstance(buttons,list) or any(not isinstance(k,str) for k in buttons)):
            raise ValueError("Groupe invalide ou dupliqué.")
        ids.add(gid)
        keys=[]
        for key in buttons:
            if key in available and key not in seen:
                keys.append(key)
                seen.add(key)
        result.append({"id":gid,"label":label.strip(),"buttons":keys,"width":width})
    by_id={g["id"]:g for g in result}
    for key in available:
        if key not in seen:
            gid="cameras" if key in SLOTS[:8] else "production" if key in SLOTS else "others"
            by_id.get(gid,result[-1])["buttons"].append(key)
    return result


def read_config(path, collection, scenes):
    data=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(data,dict):
        raise ValueError("Configuration du pupitre invalide.")
    defaults=auto_map(scenes)
    saved=data.get(collection)
    if not isinstance(saved,dict):
        saved={}
    old=saved.get("slots",saved)
    if not isinstance(old,dict):
        old={}
    available={s["name"] for s in scenes if not s["protected"]}
    # Migration des anciens fichiers (affectations seules).
    slots={k:(old[k] if old[k] in available else "") if isinstance(old.get(k),str) else defaults[k] for k in SLOTS}
    return {"slots":slots,"groups":normalize_groups(scenes,slots,saved.get("groups")),
            "direct_transition":saved.get("direct_transition","")}


def read_layout(path, collection, scenes):
    return read_config(path,collection,scenes)["slots"]


def save_layout(path, collection, scenes, layout, groups=None, direct_transition=None, reset=False):
    names={s["name"] for s in scenes if not s["protected"]}
    if not isinstance(layout,dict) or set(layout)!=set(SLOTS) or any(
        not isinstance(v,str) or (v and v not in names) for v in layout.values()
    ):
        raise ValueError("Affectation des boutons invalide ou source réservée.")
    previous=read_config(path,collection,scenes)
    config={"slots":layout,
            "groups":normalize_groups(scenes,layout,None if reset else groups if groups is not None else previous["groups"]),
            "direct_transition":previous["direct_transition"] if direct_transition is None else direct_transition}
    data=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(data,dict) or (collection not in data and len(data)>=100):
        raise ValueError("Configuration du pupitre invalide ou pleine.")
    data[collection]=config
    production_obs.save(path,data)
    return config


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def replay_status(production, host, scenes):
    replay=production.get("replay")
    special=any(s["protected"] for s in scenes)
    if not replay:
        return ("Replay non configuré : enregistre son lien dans Production OBS." if special else "",False,False)
    try:
        r=production_obs.replay_link(f'http://{replay["host"]}:8775/#{replay["token"]}')
        if r["host"]!=host:
            return ("Le lien Replay et la connexion OBS désignent deux PC différents.",False,False)
        req=Request(f'http://{host}:8775/api/state',headers={"Authorization":"Bearer "+r["token"]})
        with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=.8) as response:
            state=json.loads(response.read(65536))
        required=("air","returning","sevenAir","sevenBusy")
        if not isinstance(state,dict) or any(type(state.get(k)) is not bool for k in required):
            return ("Protection Replay indisponible : vérifie la version du plugin.",False,False)
        if state["air"] or state["returning"]:
            return ("REPLAY À L’ANTENNE / RETOUR DIRECT",True,False)
        if state["sevenAir"]:
            return ("JET DE 7 MÈTRES À L’ANTENNE",True,False)
        if state["sevenBusy"]:
            return ("TRANSITION EN COURS",True,False)
        return ("",True,state.get("ready") is True and state.get("auto") is False)
    except (OSError,ValueError,TypeError,KeyError):
        return ("Protection Replay indisponible : vérifie le lien et le réseau.",False,False)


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
    entries=[r for r in entries if r["name"] and not protected(r["name"])]
    choices={k:next((r["name"] for r in entries if r["kind"]==kind),"") for k,kind in (("cut","cut_transition"),("fade","fade_transition"))}
    reason,verified,ready=replay_status(production,host,scenes)
    if not reason:
        try:
            cursor=obs.call("GetCurrentSceneTransitionCursor").get("transitionCursor")
            if isinstance(cursor,(int,float)) and .001<cursor<.999:
                reason="TRANSITION EN COURS"
        except ValueError:
            pass  # Older WebSocket implementations may omit cursor.
    if protected(program):
        reason=reason or "SCÈNE REPLAY / 7 MÈTRES À L’ANTENNE"
    approve_supported=False
    if ready:
        try:
            approve_supported=APPROVE_HOTKEY in obs.call("GetHotkeyList").get("hotkeys",[])
        except ValueError:
            pass
    calibration_obs.current(obs,collection)
    config=read_config(layout_path,collection,scenes)
    if config["direct_transition"] not in {r["name"] for r in entries}:
        config["direct_transition"]=choices["cut"] or choices["fade"] or (entries[0]["name"] if entries else "")
    return {"configured":True,"host":host,"collection":collection,"studio":studio,"program":program,"preview":preview,
            "scenes":scenes,**config,"transition":current,"transitions":entries,
            "choices":choices,"locked":bool(reason),"lockReason":reason,"replayVerified":verified,
            "replayReady":ready,"replayApprovalSupported":approve_supported}


def scene_frames(calibration_path, data):
    """Two low-resolution scene thumbnails, never a new NDI receiver.
    Independent connection; if another poll is capturing, skip this refresh.
    """
    collection,program,preview=(data.get(k) for k in ("collection","program","preview"))
    if not all(isinstance(v,str) for v in (collection,program,preview)) or not program:
        raise ValueError("Aperçu de scènes invalide.")
    if not FRAMES_LOCK.acquire(blocking=False):
        return {"collection":collection,"program":program,"preview":preview,"skipped":True}
    try:
        cfg=calibration_obs.read(calibration_path)
        if not cfg.get("host"):
            raise ValueError("Configure la connexion WebSocket OBS.")
        with calibration_obs.OBS(cfg["host"],cfg.get("password","")) as obs:
            calibration_obs.current(obs,collection)
            listing=obs.call("GetSceneList")
            if listing.get("currentProgramSceneName")!=program:
                raise ValueError("Programme modifié : aperçu à actualiser.")
            names={r.get("sceneName") for r in listing.get("scenes",[])}
            if program not in names or (preview and (preview not in names or protected(preview))):
                raise ValueError("Scène d’aperçu indisponible ou réservée.")
            images={}
            for name in {program,preview}-{""}:
                try:
                    image=obs.call("GetSourceScreenshot",sourceName=name,imageFormat="jpg",
                                   imageWidth=480,imageCompressionQuality=60).get("imageData","")
                    if isinstance(image,str) and image.startswith(("data:image/jpeg;base64,","data:image/jpg;base64,")) and len(image)<=300000:
                        images[name]=image
                except ValueError:
                    pass  # A missing thumbnail must not interrupt the switching desk.
            calibration_obs.current(obs,collection)
            if obs.call("GetSceneList").get("currentProgramSceneName")!=program:
                raise ValueError("Programme modifié : aperçu à actualiser.")
            return {"collection":collection,"program":program,"preview":preview,
                    "programImage":images.get(program,""),"previewImage":images.get(preview,"")}
    finally:
        FRAMES_LOCK.release()


def execute(calibration_path, production_path, layout_path, data):
    if not isinstance(data,dict):
        raise ValueError("Commande invalide.")
    action=data.get("action")
    if action=="frames":
        return scene_frames(calibration_path,data)
    if action not in ("status","layout","reset_layout","direct_transition","prepare","take","approve_replay"):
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
            if action in ("layout","reset_layout","direct_transition"):
                target=state["direct_transition"]
                if action=="direct_transition":
                    target=data.get("name")
                    if not isinstance(target,str) or target not in {r["name"] for r in state["transitions"]}:
                        raise ValueError("Transition indisponible ou réservée.")
                layout=auto_map(state["scenes"]) if action=="reset_layout" else data.get("slots") if action=="layout" else state["slots"]
                groups=data.get("groups") if action=="layout" else state["groups"]
                state.update(save_layout(layout_path,state["collection"],state["scenes"],layout,groups,target,reset=action=="reset_layout"))
                return state
            if state["locked"]:
                raise ValueError(state["lockReason"])
            if action=="approve_replay":
                if not state["replayReady"] or not state["replayApprovalSupported"]:
                    raise ValueError("Aucun replay en attente de validation ou plugin Replay à mettre à jour.")
                if data.get("program")!=state["program"]:
                    raise ValueError("Programme OBS modifié : validation annulée.")
                reason,verified,ready=replay_status(production,host,state["scenes"])
                if reason or not verified or not ready:
                    raise ValueError(reason or "La proposition Replay n’est plus disponible.")
                calibration_obs.current(obs,state["collection"])
                if obs.call("GetSceneList").get("currentProgramSceneName")!=state["program"]:
                    raise ValueError("Programme OBS modifié : validation annulée.")
                obs.call("TriggerHotkeyByName",hotkeyName=APPROVE_HOTKEY)
                return snapshot(obs,host,production,layout_path)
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
            if mode not in ("current","cut","fade","named"):
                raise ValueError("Transition invalide.")
            target=state["transition"] if mode=="current" else data.get("transition_name") if mode=="named" else state["choices"][mode]
            if not isinstance(target,str) or not target:
                raise ValueError("Transition OBS indisponible.")
            if protected(target):
                raise ValueError("Transition réservée au Replay / 7 mètres : utilise COUPURE ou FONDU.")
            if target not in {r["name"] for r in state["transitions"]}:
                raise ValueError("Transition OBS indisponible.")
            override=obs.call("GetSceneSceneTransitionOverride",sceneName=name).get("transitionName")
            if override and (protected(override) or (mode!="current" and override!=target)):
                raise ValueError("Cette scène a une transition spécifique incompatible. Vérifie ses paramètres OBS.")
            # Check again immediately before changing the programme. The OBS
            # plugin's separate operator can still act independently.
            reason,_,_=replay_status(production,host,state["scenes"])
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
