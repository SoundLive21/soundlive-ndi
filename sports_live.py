"""Handball roster, manual statistics and explicit preview/program graphics."""
import base64
import copy
import hashlib
from datetime import date, datetime
import json
import math
import re
import secrets
import time
from pathlib import Path

PHOTO_PREFIX="data:image/webp;base64,"
PHOTO_LIMIT=16000
PORTRAIT_MODES=("none","photos","photos_or_avatar","avatars")

def clean_photo(value):
    """Only bounded, locally re-encoded WebP miniatures, never remote URLs."""
    if value=="": return ""
    if not isinstance(value,str) or len(value)>PHOTO_LIMIT or not value.startswith(PHOTO_PREFIX):
        raise ValueError("Photo invalide ou trop volumineuse.")
    try: raw=base64.b64decode(value[len(PHOTO_PREFIX):],validate=True)
    except ValueError: raise ValueError("Photo invalide.")
    if len(raw)<20 or raw[:4]!=b"RIFF" or raw[8:12]!=b"WEBP" or int.from_bytes(raw[4:8],"little")!=len(raw)-8:
        raise ValueError("Photo WebP invalide.")
    # Check chunk boundaries and actual image dimensions without dependencies.
    i=12
    has_image=False
    while i+8<=len(raw):
        kind=raw[i:i+4]; size=int.from_bytes(raw[i+4:i+8],"little"); start=i+8; end=start+size
        if end>len(raw): raise ValueError("Photo WebP invalide.")
        payload=raw[start:end]
        width=height=None
        if kind==b"VP8X" and size==10:
            if payload[0]&2: raise ValueError("Photo animée non autorisée.")
            width=int.from_bytes(payload[4:7],"little")+1; height=int.from_bytes(payload[7:10],"little")+1
        elif kind==b"VP8 " and size>=10 and payload[3:6]==bytes((0x9d,0x01,0x2a)):
            width=int.from_bytes(payload[6:8],"little")&0x3fff; height=int.from_bytes(payload[8:10],"little")&0x3fff; has_image=True
        elif kind==b"VP8L" and size>=5 and payload[0]==0x2f:
            bits=int.from_bytes(payload[1:5],"little")
            width=(bits&0x3fff)+1; height=((bits>>14)&0x3fff)+1; has_image=True
        if width is not None and not (1<=width<=192 and 1<=height<=192):
            raise ValueError("Miniature limitée à 192 × 192 pixels.")
        i=end+(size&1)
    if i!=len(raw) or not has_image: raise ValueError("Photo WebP invalide.")
    return value

POSITIONS=("GB","AG","ARG","DC","ARD","AD","P")
CARD_STATS={"yellow_cards":"Cartons jaunes","red_cards":"Cartons rouges","blue_cards":"Cartons bleus"}
DISCIPLINE_STATS={"suspensions":"Exclusions 2 min",**CARD_STATS}
STATS={"goals":"Buts","shots":"Tirs","assists":"Passes décisives","saves":"Arrêts","steals":"Interceptions",**DISCIPLINE_STATS}
TEAM_STATS={"turnovers":"Pertes de balle","substitutions":"Changements de joueurs","timeouts":"Temps morts"}
SCORE_FIELDS=("home","away","clock","period")
MATCH_RECAP_STATS={
    "possession_summary": ("possession_seconds",),
    "turnover_summary": ("turnovers",),
    "substitution_summary": ("substitutions",),
    "card_summary": ("yellow_cards","red_cards","blue_cards"),
    "timeout_summary": ("timeouts",),
    "keeper_summary": ("goals_conceded","saves"),
    "interception_summary": ("steals",),
    "shot_summary": ("goals","shots"),
}

def default_match_info():
    return {"event":"Match de handball","event_date":date.today().isoformat(),"event_time":"","score_host":""}

def match_info(data):
    event=clean(data.get("event"),120,True)
    stamp=data.get("event_date")
    if not isinstance(stamp,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",stamp):
        raise ValueError("Renseigne la date de l’événement.")
    try: date.fromisoformat(stamp)
    except ValueError: raise ValueError("Date de l’événement invalide.")
    event_time=data.get("event_time","")
    if not isinstance(event_time,str) or (event_time and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",event_time)):
        raise ValueError("Heure de l’événement invalide (HH:MM).")
    host=clean(data.get("score_host",""),128).casefold()
    return {"event":event,"event_date":stamp,"event_time":event_time,"score_host":host}

def template_match_info(event,stamp,host,event_time=""):
    # The waiting slate may have its date hidden; use today's date if absent.
    try:
        stamp=date.fromisoformat(stamp).isoformat()
    except (TypeError,ValueError):
        stamp=date.today().isoformat()
    return match_info({"event":event,"event_date":stamp,"event_time":event_time,"score_host":host})

def _template_date(value):
    if not isinstance(value,str): return ""
    value=value.split(" · ",1)[0].strip()
    for parser in (date.fromisoformat,lambda v:datetime.strptime(v,"%d/%m/%Y").date()):
        try: return parser(value.strip()).isoformat()
        except ValueError: pass
    return ""

def _template_time(value):
    if not isinstance(value,str): return ""
    match=re.search(r" · ((?:[01][0-9]|2[0-3]))[h:]([0-5][0-9])$",value.strip())
    return match[1]+":"+match[2] if match else ""

def sport_template_groups(rows):
    """Recover match settings from existing grouped or legacy Sport overlays.

    Do not copy overlay tokens or images to the sport controller. A group
    name keeps the original full event name, including accents and case.
    """
    groups={}
    # Legacy scene names have different truncation lengths. Use the full
    # waiting/halftime event label to rejoin them, but only on a unique match.
    anchors={}
    for row in rows.values():
        if row.get("group_id") or row.get("title","").casefold()!="sport": continue
        for layer in row.get("layout",[]):
            if layer.get("name")=="Événement" and layer.get("kind")=="text":
                event=" ".join(layer.get("text","").split())
                if event: anchors[event.casefold()]=event
    for row in rows.values():
        if row.get("title","").casefold()!="sport": continue
        name=row.get("name","")
        # Ungrouped packs predate the group metadata. Match their generated
        # scene suffixes rather than taking an unrelated overlay.
        prefix=re.split(r" · (?:Attente$|Pause$|Fin$|Direct – caméra |SoundLive Replay$|SoundLive 7 mètres$|Temps mort$|Interview(?:$| – ))",name,maxsplit=1)
        group_id=row.get("group_id")
        if not group_id:
            if len(prefix)!=2: continue
            short=" ".join(prefix[0].split()).casefold()
            matches=[full for full in anchors if full.startswith(short)]
            group_id="legacy:"+(matches[0] if len(matches)==1 else short)
        group=groups.setdefault(group_id,{"id":group_id,"event":"","event_layer":"",
                "date":_template_date(row.get("match_event_date")),"time":"","time_defined":False,"start_date":"","hosts":set()})
        if "match_event_time" in row and not group["time_defined"]:
            value=row["match_event_time"]
            if isinstance(value,str) and (not value or re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",value)):
                group["time"]=value
                group["time_defined"]=True
        label=row.get("group_name","")
        if label.endswith(" · Sport"):
            group["event"]=label[:-len(" · Sport")]
        if not group["event"] and len(prefix)==2:
            group["event"]=prefix[0]
        # An explicit event layer retains text beyond the short overlay name.
        for layer in row.get("layout",[]):
            field=layer.get("name","")
            value=layer.get("text","")
            if field=="Événement" and layer.get("kind")=="text" and isinstance(value,str) and value.strip():
                group["event_layer"]=" ".join(value.split())
            elif field=="Date" and layer.get("kind")=="text":
                group["date"]=_template_date(value) or group["date"]
                parsed_time=_template_time(value)
                if parsed_time: group.update(time=parsed_time,time_defined=True)
            elif name.endswith(" · Attente") and layer.get("kind")=="countdown":
                try: group["start_date"]=datetime.fromisoformat(value.replace("Z","+00:00")).date().isoformat()
                except (ValueError,TypeError,AttributeError): pass
            if layer.get("kind")=="scoreboard" and layer.get("score_field") in SCORE_FIELDS:
                host=layer.get("score_host","")
                if isinstance(host,str) and host.strip(): group["hosts"].add(host.strip().casefold())
        if label.endswith(" · Sport"):
            group["full_name"]=True
    out=[]
    for group in groups.values():
        if not group["hosts"] and not group["event_layer"]: continue
        event=group["event"] or group["event_layer"] or "Match de handball"
        if not group.get("full_name") and group["event_layer"] and len(group["event_layer"])>len(event):
            event=group["event_layer"]
        out.append({"id":group["id"],"event":event[:120],"date":group["date"],
                    "start_date":group["start_date"],"time":group["time"],"time_defined":group["time_defined"],"hosts":sorted(group["hosts"])})
    return out

def resolve_match_context(state,overlays,scoreboards,requested_group=None):
    """Use the selected Sport pack, or the latest matching existing pack.

    A configured camera wins even while disconnected; never mix different
    OCR sources. If no host was configured, select a unique known source.
    """
    match_defaults(state)
    saved=state["match_info"]
    groups=sport_template_groups(overlays)
    ids={g["id"] for g in groups}
    stored_group=state.get("match_group","")
    if requested_group is not None and (not isinstance(requested_group,str) or (requested_group and requested_group not in ids)):
        raise ValueError("Ce groupe Sport n’existe plus. Recharge le pupitre.")
    chosen=requested_group if requested_group is not None else stored_group
    if chosen not in ids:
        if requested_group=="": chosen=""
        else:
            matching=[g for g in groups if g["event"].casefold()==saved["event"].casefold()]
            chosen=(matching or groups)[-1]["id"] if groups else ""
    known=sorted(scoreboards)
    def candidate(g):
        same=g["id"]==stored_group or g["event"].casefold()==saved["event"].casefold()
        stamp=g["date"] or (saved["event_date"] if same and stored_group==g["id"] else "") or g["start_date"] or (saved["event_date"] if same else date.today().isoformat())
        if len(g["hosts"])==1:
            host=g["hosts"][0]
        elif g["hosts"]:
            host=saved["score_host"] if same and saved["score_host"] in g["hosts"] else ""
        else:
            host=(saved["score_host"] if same else "") or (known[0] if len(known)==1 else "")
        event_time=g["time"] if g["time_defined"] else (saved.get("event_time","") if stored_group==g["id"] else "")
        info={"event":g["event"],"event_date":stamp,"event_time":event_time,"score_host":host}
        if g["id"]==stored_group and state.get("match_info_override"):
            info=dict(saved)
        return {"id":g["id"],"info":info,"hosts":g["hosts"]}
    choices=[candidate(g) for g in groups]
    selected=next((g for g in choices if g["id"]==chosen),None)
    info=dict(selected["info"] if selected else saved)
    if not info["score_host"] and (not selected or not selected["hosts"]) and len(known)==1:
        info["score_host"]=known[0]
    return {"info":info,"group":chosen if selected else "","groups":choices,"hosts":selected["hosts"] if selected else known}

def core_scores(raw):
    """Only numeric, validated match fields may be persisted."""
    if not isinstance(raw,dict): return {}
    return {k:v for k in SCORE_FIELDS if type(v:=raw.get(k)) is int
            and 0<=v<=9999 and (k!="clock" or v%100<60)}

def load_scoreboard_cache(path,hosts):
    try:
        raw=json.loads(path.read_text(encoding="utf-8"))
    except (OSError,ValueError):
        return {}
    if not isinstance(raw,dict): return {}
    return {host:values for host in hosts if (values:=core_scores(raw.get(host)))}

def save_scoreboard_cache(path,boards):
    save(path,{host:values for host,board in boards.items() if (values:=core_scores(board))})

def period_conflict(previous,current):
    """An established period may not go backwards or skip a period.

    A new match (or a correction after a missed period) uses an explicit reset.
    """
    return (type(previous) is int and previous>0 and type(current) is int
            and not previous<=current<=previous+1)

def scoreboard_conflict(stored,score):
    if period_conflict(stored.get("period"),score.get("period")):
        return True
    # Some startup/reset packets contain an all-zero placeholder. An
    # established nonzero score cannot become 0-0 at 00:00 in the same match,
    # including at the transition between periods.
    return (any((stored.get(k) or 0)>0 for k in ("home","away")) and
            all(score.get(k)==0 for k in ("home","away","clock")))

def update_scoreboard(stored,score,now):
    # A previous-period packet may carry the previous score and clock, too.
    # Do not let any part of it overwrite the current match.
    if scoreboard_conflict(stored,score):
        return False
    before=core_scores(stored)
    update_exclusion_clocks(stored,score,now)
    stored.update(core_scores(score))
    return core_scores(stored)!=before


def match_defaults(state):
    state.setdefault("program_expires_at",None)
    state.setdefault("auto_sanctions",True)
    state.setdefault("auto_goals",False)
    state.setdefault("auto_timeouts",True)
    state.setdefault("auto_stats",True)
    state.setdefault("stat_edit_revision",0)
    state.setdefault("sanction_queue",[])
    state.setdefault("sanction_revision",0)
    if "match_info" not in state: state["match_info"]=default_match_info()
    state["match_info"].setdefault("event_time","")
    state.setdefault("match_group","")
    state.setdefault("match_info_override",False)
    state.setdefault("suspension_events",[[],[]])
    state.setdefault("suspension_reset_at",0.0)
    state.setdefault("referees",[])
    state.setdefault("officials",[])
    for side,team in enumerate(state["teams"]):
        team.setdefault("staff", [{"name":team["coach"],"role":"Entraîneur principal","photo":""}] if team.get("coach") else [])
        for index,member in enumerate(team["staff"]):
            # Legacy rows have no ID: deterministic on reads until first save.
            if not member.get("id"):
                identity=json.dumps([side,index,member.get("name",""),member.get("role","")],ensure_ascii=False)
                member["id"]="staff-"+hashlib.sha256(identity.encode()).hexdigest()[:24]
            stats=member.setdefault("stats",{})
            for key in DISCIPLINE_STATS: stats.setdefault(key,0)
        for p in team["players"]:
            for key in STATS: p.setdefault("stats",{}).setdefault(key,0)
            p.setdefault("birth_date","")
            p.setdefault("height_cm",None)
            p.setdefault("weight_kg",None)
    state.setdefault("team_stats",[dict.fromkeys(TEAM_STATS,0),dict.fromkeys(TEAM_STATS,0)])
    # Add newly introduced counters to an existing match without resetting its statistics.
    state.setdefault("unassigned_cards",[dict.fromkeys(CARD_STATS,0),dict.fromkeys(CARD_STATS,0)])
    state.setdefault("legacy_seven",[{},{}])
    for side,counts in enumerate(state["team_stats"]):
        for key in TEAM_STATS: counts.setdefault(key,0)
        # Keep old manual 7m records for reference, but never count them
        # together with the authoritative individual shooter counters.
        for key in ("seven_scored","seven_missed"):
            if key in counts: state["legacy_seven"][side][key]=counts.pop(key)
        for key in CARD_STATS:
            # Preserve old team counters, but no new team-level cards.
            legacy=state["unassigned_cards"][side]
            legacy[key]=legacy.get(key,0)+counts.pop(key,0)
    # Legacy totals have no half information. Preserve them as undated
    # events and count them conservatively against the current half.
    if "timeout_events" not in state:
        state["timeout_events"]=[[{"id":f"legacy-{i}-{n}","half":0} for n in range(counts["timeouts"])] for i,counts in enumerate(state["team_stats"])]
    state.setdefault("timeout_half_mode","auto")
    state.setdefault("timeout_last_half",1)
    state.setdefault("seven",{"preview":None,"graphic":None,"revision":0,"default_camera":0})
    for team in state["teams"]:
        for p in team["players"]: p.setdefault("seven_stats",dict.fromkeys(("scored","missed","saved","conceded"),0))
    state.setdefault("possession",{"seconds":[0.0,0.0],"active":None,"started_at":None})

def timeout_half(state,scoreboards=None,match_context=None):
    """Use only the server's chosen OCR source, with a manual override."""
    mode=state["timeout_half_mode"]
    if mode in (1,2): return mode,"manual"
    host=(match_context["info"] if match_context else state["match_info"]).get("score_host","")
    known=scoreboards or {}
    if not host and not match_context and len(known)==1: host=next(iter(known))
    detected=known.get(host,{}).get("period")
    if isinstance(detected,str) and detected in ("1","2"): detected=int(detected)
    last=state["timeout_last_half"]
    if type(detected) is int and detected in (1,2) and detected>=last:
        return detected,"ocr"
    return last,"fallback"

def timeout_status(state,scoreboards=None,match_context=None):
    half,source=timeout_half(state,scoreboards,match_context)
    teams=[]
    for events in state["timeout_events"]:
        first=sum(e["half"]==1 for e in events)
        second=sum(e["half"]==2 for e in events)
        unknown=len(events)-first-second
        total=len(events)
        used_half=(first if half==1 else second)+unknown
        remaining=max(0,min(3-total,2-used_half))
        # Unused first-half opportunities are not carried into the second.
        match_remaining=max(0,3-total) if half==1 else remaining
        teams.append({"total":total,"first":first,"second":second,"unknown":unknown,
                      "remaining":remaining,"match_remaining":match_remaining})
    return {"half":half,"source":source,"mode":state["timeout_half_mode"],"teams":teams}

def possession_view(state,now=None):
    """Server-authoritative, manual possession clock; neutral time is excluded."""
    match_defaults(state)
    now=time.time() if now is None else now
    clock=state["possession"]
    seconds=list(clock["seconds"])
    active=clock["active"]
    if active is not None and clock["started_at"] is not None:
        seconds[active]+=max(0.0,now-clock["started_at"])
    return {"seconds":seconds,"active":active}

def settle_possession(state,now):
    clock=state["possession"]
    clock["seconds"]=possession_view(state,now)["seconds"]
    clock["started_at"]=now if clock["active"] is not None else None
    return clock

def seven_team_totals(team):
    return {"seven_scored":sum(p.get("seven_stats",{}).get("scored",0) for p in team["players"]),
            "seven_missed":sum(p.get("seven_stats",{}).get("missed",0) for p in team["players"])}

def match_snapshot(state):
    possession=possession_view(state)
    teams=[]
    for i,team in enumerate(state["teams"]):
        totals={key:sum(p["stats"].get(key,0) for p in team["players"]) for key in STATS}
        for key in DISCIPLINE_STATS:
            totals[key]+=sum(p["stats"].get(key,0) for p in team["staff"])
        for key in CARD_STATS:
            totals[key]+=state["unassigned_cards"][i][key]
        teams.append({"name":team["name"],"color":team["color"],"stats":totals,
                      "collective":{**state["team_stats"][i],**seven_team_totals(team)},
                      "possession_seconds":max(0,int(possession["seconds"][i]))})
    return {"kind":"match","teams":teams}

def seven_summary_snapshot(state):
    """Sum each shooter’s 7m outcomes; keeper counters never count twice."""
    match_defaults(state)
    return {"kind":"seven_summary","teams":[
        {"name":team["name"],"color":team["color"],
         "collective":seven_team_totals(team)}
        for i,team in enumerate(state["teams"])]}

def suspension_summary_snapshot(state):
    """Match-wide recorded two-minute suspensions, including completed ones.

    Use the player and staff counters, not the active OCR
    timers or the event log used to associate timers with jersey numbers.
    """
    match_defaults(state)
    return {"kind":"suspension_summary","teams":[
        {"name":team["name"],"color":team["color"],
         "suspensions":sum(p["stats"].get("suspensions",0) for p in team["players"]+team["staff"])}
        for team in state["teams"]]}

def collective_recap_snapshot(state,kind):
    """Statistical recaps use the same manual match counters."""
    match=match_snapshot(state)
    teams=[]
    for i,team in enumerate(match["teams"]):
        stats=team["stats"]
        other=match["teams"][1-i]["stats"]
        values={**stats,**team["collective"],"goals_conceded":other["goals"],"possession_seconds":team["possession_seconds"]}
        teams.append({"name":team["name"],"color":team["color"],
                      "stats":{key:values[key] for key in MATCH_RECAP_STATS[kind]}})
    return {"kind":kind,"teams":teams}

def score_summary_snapshot(state,data,scoreboards,match_context=None):
    supplied={k:data[k] for k in ("event","event_date","event_time","score_host") if k in data}
    info=match_info({**(match_context["info"] if match_context else state["match_info"]),**supplied})
    if not info["score_host"]:
        raise ValueError("Sélectionne la caméra OCR du tableau de marque.")
    board=(scoreboards or {}).get(info["score_host"],{})
    # The server supplies the last accepted readings, never a browser payload.
    # A missing reading remains unknown; manual goals are not substituted.
    values={k:board.get(k,"—") for k in SCORE_FIELDS}
    if match_context is not None:
        previous_group=state.get("match_group","")
        state["match_group"]=match_context["group"]
        state["match_info_override"]=bool(supplied) or (previous_group==state["match_group"] and state.get("match_info_override",False))
    state["match_info"]=info
    return {"kind":"score_summary","event":info["event"],"event_date":info["event_date"],"event_time":info["event_time"],
            "teams":[{"name":team["name"],"color":team["color"]} for team in state["teams"]],
            "scores":values}

def token(): return secrets.token_hex(24)
def new_state():
    return {"match_info":default_match_info(),"referees":[],"officials":[],"suspension_events":[[],[]],"suspension_reset_at":0.0,"display":token(),"operator":token(),"roster_revision":0,"revision":0,"stat_edit_revision":0,"program_revision":0,"sanction_revision":0,"auto_sanctions":True,"auto_goals":False,"auto_stats":True,"sanction_queue":[],
            "teams":[{"name":"Domicile","color":"#1689bb","coach":"","staff":[],"players":[]},{"name":"Extérieur","color":"#c73448","coach":"","staff":[],"players":[]}],
            "preview":None,"program":None,"program_expires_at":None,"seven":{"preview":None,"graphic":None,"revision":0,"default_camera":0},
            "team_stats":[dict.fromkeys(TEAM_STATS,0),dict.fromkeys(TEAM_STATS,0)],
            "unassigned_cards":[dict.fromkeys(CARD_STATS,0),dict.fromkeys(CARD_STATS,0)],
            "possession":{"seconds":[0.0,0.0],"active":None,"started_at":None}}

def read(path):
    if not path.exists():
        state=new_state()
        save(path,state)
        return state
    state=json.loads(path.read_text(encoding="utf-8"))
    match_defaults(state)
    changed=expire_program(state)
    if expire_sanctions(state) or changed: save(path,state)
    return state

def suspension_log(path):
    """Read an atomic snapshot, without creating/updating the sport state.

    The caller holds the emitter lock. Do not acquire the sport lock here;
    the sport state uses atomic replacement, so a plain read is sufficient.
    """
    try:
        state=json.loads(path.read_text(encoding="utf-8"))
        return state.get("suspension_events",[[],[]]),state.get("suspension_reset_at",0.0)
    except (OSError,ValueError):
        return None

def update_exclusion_clocks(stored,score,now):
    """Keep OCR exclusions until zero or verified end of playing time.

    A countdown cannot jump upwards (e.g. 21 misread as 27).
    Use only observed, plausible changes of the match clock, never wall time
    or a missing/paused match clock, as a fallback for a blank final frame.
    """
    tracker=stored.setdefault("_penalty_clock_tracking",{})
    clock=score.get("clock")
    period=score.get("period")
    elapsed=0
    if period is not None and tracker.get("period")!=period:
        tracker.clear()
        tracker["period"]=period
    if clock is not None:
        seconds=(clock//100)*60+clock%100
        previous=tracker.get("seconds")
        seen=tracker.get("seen",now)
        gap=max(0,now-seen)
        direction=tracker.get("direction",0)
        if previous is None or gap>10:
            tracker.update(seconds=seconds,direction=0)
        else:
            delta=seconds-previous
            # Reject a clock jump/reset as elapsed playing time. A small
            # opposite-direction OCR wobble must not be counted twice.
            if abs(delta)>max(2,gap+2):
                tracker.update(seconds=seconds,direction=0)
            elif delta and (not direction or delta*direction>0):
                elapsed=abs(delta)
                tracker.update(seconds=seconds,direction=1 if delta>0 else -1)
        tracker["seen"]=now
    budgets=stored.setdefault("_penalty_end_budget",{})
    expired=stored.setdefault("_penalty_expired",set())
    for team in ("home","away"):
        for slot in range(1,4):
            key=f"penalty_{team}_{slot}"
            old=stored.get(key)
            reading=score.get(key)
            old_seconds=(old//100)*60+old%100 if old is not None else -1
            new_seconds=(reading//100)*60+reading%100 if reading is not None else -1
            if key in expired and 0<new_seconds<30:
                # A stale misread must not resurrect an expired slot.
                reading=None
            restart=0<old_seconds<=10 and new_seconds>=105
            # A genuine countdown cannot rise at ANY point. Reject 21 -> 27,
            # 42 -> 47, 11 -> 17, etc.; only a new sanction may restart it.
            if old_seconds>0 and new_seconds>old_seconds and not restart:
                reading=None
            if reading==0:
                if old_seconds>0:
                    expired.add(key)
            elif reading is not None and (old_seconds<=0 or restart):
                expired.discard(key)
                if old_seconds>0:
                    for meta in ("_penalty_links","_penalty_correction_floor"):
                        stored.get(meta,{}).pop(key,None)
                stored.setdefault("_penalty_started",{})[key]=now
                budgets[key]=new_seconds+1
            elif old_seconds>0:
                # Every exclusion has an independent shadow countdown, from
                # observed playing time only. A pause or missing clock never
                # advances it. The one-second grace is reserved for expiry.
                remaining=budgets.get(key,old_seconds+1)-elapsed
                if reading is not None and new_seconds<old_seconds:
                    # An OCR reading can correct a previously overestimated
                    # remaining duration, but never extend the deadline.
                    remaining=min(remaining,new_seconds+1)
                budgets[key]=remaining
                if remaining<=0:
                    reading=0
                    expired.add(key)
                else:
                    inferred=max(1,remaining-1)
                    if reading is not None:
                        inferred=min(inferred,new_seconds)
                    reading=(inferred//60)*100+inferred%60
            if reading==0:
                budgets.pop(key,None)
                for meta in ("_penalty_links","_penalty_started","_penalty_correction_floor"):
                    stored.get(meta,{}).pop(key,None)
            if reading is not None:
                stored[key]=reading


def suspension_numbers(log,stored,now):
    """Associate one distinct, recent manual sanction with each live OCR slot.

    Slots are stable until expiry; no jersey number is read by OCR.
    Store associations per camera so that several views cannot consume the
    same event twice on that camera, or change another team's association.
    """
    links=stored.setdefault("_penalty_links",{})
    started=stored.setdefault("_penalty_started",{})
    used=stored.setdefault("_penalty_used",set())
    if log is None:
        return {key:link["number"] for key,link in links.items()}
    events,reset_at=log
    if stored.get("_penalty_reset_at",0.0)!=reset_at:
        links.clear()
        used.clear()
        stored["_penalty_reset_at"]=reset_at
    for side,team in enumerate(("home","away")):
        keys=[f"penalty_{team}_{i}" for i in range(1,4)]
        active=[key for key in keys if type(stored.get(key)) is int and stored[key]>0]
        by_id={event["id"]:event for event in events[side]}
        # A correction can remove the player from an active clock. A later
        # corrected event may be attached; do not fall back to older events.
        correction_floor=stored.setdefault("_penalty_correction_floor",{})
        for key in keys:
            if key not in active:
                links.pop(key,None)
                started.pop(key,None)
                correction_floor.pop(key,None)
            elif key in links and links[key]["id"] not in by_id:
                correction_floor[key]=links[key]["at"]
                links.pop(key)
        # When multiple new slots appear together, the longest remaining
        # clock belongs to the newest sanction (each event used at most once).
        for key in sorted(active,key=lambda k:stored[k],reverse=True):
            if key in links:
                continue
            began=started.setdefault(key,now)
            if began<reset_at:
                continue
            eligible=[e for e in events[side] if e["id"] not in used
                      and abs(e["at"]-began)<=120
                      and e["at"]>=correction_floor.get(key,0.0)]
            if eligible:
                event=eligible[-1]
                links[key]=event.copy()
                used.add(event["id"])
    return {key:link["number"] for key,link in links.items()}

SANCTION_SECONDS=5
SANCTION_LABELS={"goals":"BUT","suspensions":"EXCLUSION 2 MIN","yellow_cards":"CARTON JAUNE","red_cards":"CARTON ROUGE","blue_cards":"CARTON BLEU"}

def expire_sanctions(state,now=None):
    """Advance the independent, wall-clock timed sanction banner queue."""
    now=time.time() if now is None else now
    queue=state.setdefault("sanction_queue",[])
    removed=False
    while queue and queue[0]["expires_at"]<=now:
        queue.pop(0)
        removed=True
    if removed:
        state["sanction_revision"]+=1
        state["revision"]+=1
    return removed

def sanction_view(state,now=None):
    now=time.time() if now is None else now
    # Keep views read-only, even if a direct caller has not expired the queue.
    item=next((item for item in state.get("sanction_queue",[]) if item["starts_at"]<=now<item["expires_at"]),None)
    return {"sanction_revision":state.get("sanction_revision",0),"sanction":item["graphic"] if item else None,
            "sanction_remaining":max(0,item["expires_at"]-now) if item else None}

def clear_sanctions(state,goals=None,key=None):
    """Cancel all banners, or just goals/sanctions when one toggle changes."""
    now=time.time()
    expire_sanctions(state,now)
    queue=state["sanction_queue"]
    if not queue: return
    if goals is None and key is None:
        queue.clear()
        state["sanction_revision"]+=1
        return
    def matches(item):
        kind=item["graphic"]["key"]
        if key is not None: return kind==key
        return kind=="goals" if goals else kind in DISCIPLINE_STATS
    remaining=[item for item in queue if not matches(item)]
    if len(remaining)==len(queue): return
    preserve=bool(remaining and remaining[0] is queue[0])
    if not preserve: state["sanction_revision"]+=1
    starts=remaining[0]["expires_at"] if preserve else now
    for item in remaining[1 if preserve else 0:]:
        item.update(starts_at=starts,expires_at=starts+SANCTION_SECONDS)
        starts=item["expires_at"]
    queue[:]=remaining

def enqueue_banner(state,side,graphic,event_id=None):
    now=time.time()
    expire_sanctions(state,now)
    queue=state["sanction_queue"]
    if len(queue)>=30: return
    starts=max(now,queue[-1]["expires_at"]) if queue else now
    if not queue: state["sanction_revision"]+=1
    queue.append({"side":side,"graphic":graphic,"event_id":event_id,"starts_at":starts,"expires_at":starts+SANCTION_SECONDS})

def enqueue_sanction(state,side,p,is_staff,key):
    if not state["auto_goals" if key=="goals" else "auto_sanctions"]: return
    team=state["teams"][side]
    graphic={"kind":"sanction","key":key,"label":SANCTION_LABELS[key],
             "team":{"name":team["name"],"color":team["color"]},
             "person":{"id":p["id"],"name":p["name"],"staff":is_staff,
                       **({"role":p["role"]} if is_staff else {"number":p["number"]})}}
    if key=="goals":
        # Snapshot the player's totals after the validated shot has updated
        # both counters. Queued goals retain the totals at their own event.
        graphic["stats"]={k:p["stats"][k] for k in ("goals","shots")}
    enqueue_banner(state,side,graphic)

def undo_banner(state,match):
    now=time.time()
    expire_sanctions(state,now)
    queue=state["sanction_queue"]
    for i in range(len(queue)-1,-1,-1):
        if match(queue[i]):
            queue.pop(i)
            if i==0: state["sanction_revision"]+=1
            starts=queue[i-1]["expires_at"] if i else now
            for item in queue[i:]:
                item.update(starts_at=starts,expires_at=starts+SANCTION_SECONDS)
                starts=item["expires_at"]
            break

def undo_sanction_banner(state,side,p,key):
    undo_banner(state,lambda item:item.get("side")==side and item["graphic"]["key"]==key
                and item["graphic"].get("person",{}).get("id")==p["id"])

def change_timeout(state,side,delta,scoreboards=None,match_context=None):
    status=timeout_status(state,scoreboards,match_context)
    half=status["half"]
    events=state["timeout_events"][side]
    if delta==1:
        if status["teams"][side]["remaining"]<=0:
            raise ValueError("Plus de temps mort disponible pour cette équipe dans cette mi-temps.")
        event={"id":secrets.token_hex(8),"half":half}
        events.append(event)
        state["team_stats"][side]["timeouts"]=len(events)
        if state["auto_timeouts"]:
            now_status=timeout_status(state,scoreboards,match_context)["teams"][side]
            team=state["teams"][side]
            enqueue_banner(state,side,{"kind":"timeout","key":"timeouts","label":"TEMPS MORT",
                "team":{"name":team["name"],"color":team["color"]},"number":len(events),
                "half":half,"remaining":now_status["match_remaining"],
                "remaining_half":now_status["remaining"]},event["id"])
    elif events:
        event=events.pop()
        state["team_stats"][side]["timeouts"]=len(events)
        undo_banner(state,lambda item:item.get("side")==side and item["graphic"]["key"]=="timeouts" and item.get("event_id")==event["id"])
    state["timeout_last_half"]=half

def expire_program(state,now=None):
    """Expire only the currently published graphic, not a later publication."""
    deadline=state.get("program_expires_at")
    if deadline is None or (time.time() if now is None else now)<deadline: return False
    state["program"]=None
    state["program_expires_at"]=None
    state["program_revision"]+=1
    state["revision"]+=1
    return True

def program_remaining(state):
    deadline=state.get("program_expires_at")
    return None if deadline is None else max(0.0,deadline-time.time())

def save(path,state):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    with tmp.open("w",encoding="utf-8") as f:
        json.dump(state,f,ensure_ascii=False)
    tmp.chmod(0o600)
    tmp.replace(path)

def clean(value,limit,required=False):
    if not isinstance(value,str) or len(value)>limit or (value and not value.isprintable()) or (required and not value.strip()):
        raise ValueError("Texte invalide.")
    return value.strip()

def team_index(value):
    if type(value) is not int or value not in (0,1):
        raise ValueError("Équipe invalide.")
    return value

def birth_date(value):
    if value=="": return ""
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value):
        raise ValueError("Date de naissance invalide.")
    try: born=date.fromisoformat(value)
    except ValueError: raise ValueError("Date de naissance invalide.")
    if born>date.today() or born.year<1900: raise ValueError("Date de naissance invalide.")
    return value

def height_cm(value):
    """Optional integer measurement in centimetres."""
    if value is None or value=="": return None
    if type(value) is not int or not 50<=value<=250:
        raise ValueError("Taille invalide : indique une taille en centimètres (50 à 250).")
    return value

def weight_kg(value):
    """Optional weight in kilograms, with up to one decimal place."""
    if value is None or value=="": return None
    if type(value) not in (int,float) or not 1<=value<=500 or not math.isfinite(value) or round(value,1)!=value:
        raise ValueError("Poids invalide : indique un poids en kg (1 à 500, une décimale maximum).")
    return value

def age_at(value,today=None):
    if not value: return None
    today=today or date.today()
    born=date.fromisoformat(value)
    return today.year-born.year-((today.month,today.day)<(born.month,born.day))

def people(rows,limit):
    if not isinstance(rows,list) or len(rows)>limit:
        raise ValueError(f"Maximum {limit} personnes.")
    result=[]
    for person in rows:
        if not isinstance(person,dict): raise ValueError("Personne invalide.")
        result.append({"name":clean(person.get("name"),60,True),
                       "role":clean(person.get("role",""),45),
                       "photo":clean_photo(person.get("photo",""))})
    return result

def staff_members(rows,previous):
    """Stable identity and server-owned discipline counters on roster edits."""
    cleaned=people(rows,8)
    old={member["id"]:member for member in previous}
    used=set()
    for raw,member in zip(rows,cleaned):
        pid=raw.get("id","")
        if pid:
            if not isinstance(pid,str) or pid not in old or pid in used:
                raise ValueError("Identifiant membre du staff invalide.")
        else:
            # Backward compatibility for editors which do not send staff IDs.
            pid=next((pid for pid,p in old.items() if pid not in used
                      and p["name"]==member["name"] and p["role"]==member["role"]),None)
            if pid is None: pid="staff-"+secrets.token_hex(12)
        used.add(pid)
        member["id"]=pid
        member["stats"]=copy.deepcopy(old[pid]["stats"]) if pid in old else dict.fromkeys(DISCIPLINE_STATS,0)
    return cleaned

def roster(data,state):
    if data.get("roster_revision")!=state["roster_revision"]: raise ValueError("Effectif modifié ailleurs. Recharge avant d'enregistrer.")
    incoming=data.get("teams")
    if not isinstance(incoming,list) or len(incoming)!=2: raise ValueError("Deux équipes sont nécessaires.")
    match_defaults(state)
    referees=people(data.get("referees",state["referees"]),4)
    officials=people(data.get("officials",state["officials"]),12)
    result=[]
    for index,row in enumerate(incoming):
        if not isinstance(row,dict): raise ValueError("Équipe invalide.")
        name=clean(row.get("name"),60,True)
        color=row.get("color")
        if not isinstance(color,str) or not re.fullmatch(r"#[a-fA-F0-9]{6}",color): raise ValueError("Couleur invalide.")
        old={p["id"]:p for p in state["teams"][index]["players"]}
        players=row.get("players")
        if not isinstance(players,list) or len(players)>20: raise ValueError("Maximum 20 joueurs par équipe.")
        ids=set();numbers=set();starters=set();out=[]
        for p in players:
            if not isinstance(p,dict): raise ValueError("Joueur invalide.")
            pid=p.get("id","")
            if pid and (not isinstance(pid,str) or pid not in old or pid in ids): raise ValueError("Identifiant joueur invalide.")
            if not pid: pid=secrets.token_hex(8)
            ids.add(pid)
            number=p.get("number")
            if type(number) is not int or not 0<=number<=99 or number in numbers: raise ValueError("Numéro joueur invalide ou en double.")
            numbers.add(number)
            pos=p.get("position","")
            if pos not in (*POSITIONS,""): raise ValueError("Poste invalide.")
            starter=p.get("starter",False)
            if type(starter) is not bool: raise ValueError("Titulaire invalide.")
            if starter:
                if not pos or pos in starters: raise ValueError("Un seul titulaire par poste (7 maximum).")
                starters.add(pos)
            stats=copy.deepcopy(old[pid]["stats"]) if pid in old else dict.fromkeys(STATS,0)
            photo=clean_photo(p.get("photo",old.get(pid,{}).get("photo","")))
            born=birth_date(p.get("birth_date",old.get(pid,{}).get("birth_date","")))
            height=height_cm(p.get("height_cm",old.get(pid,{}).get("height_cm")))
            weight=weight_kg(p.get("weight_kg",old.get(pid,{}).get("weight_kg")))
            out.append({"id":pid,"number":number,"name":clean(p.get("name"),60,True),"position":pos,"starter":starter,"stats":stats,"seven_stats":copy.deepcopy(old.get(pid,{}).get("seven_stats",dict.fromkeys(("scored","missed","saved","conceded"),0))),"photo":photo,"birth_date":born,"height_cm":height,"weight_kg":weight})
        old_team=state["teams"][index]
        staff=staff_members(row.get("staff",old_team["staff"]),old_team["staff"])
        if "staff" in row:
            coach=next((m["name"] for m in staff if m["role"].casefold() in
                        ("entraîneur principal","entraineur principal","coach","entraîneur","entraineur")), "")
        else:
            coach=clean(row.get("coach",old_team.get("coach","")),60)
            if not staff and coach: staff=staff_members([{"name":coach,"role":"Entraîneur principal","photo":""}],old_team["staff"])
        result.append({"name":name,"color":color,"coach":coach,"staff":staff,"players":out})
    state["teams"]=result
    state["referees"]=referees
    state["officials"]=officials
    state["roster_revision"]+=1

def player(state,side,pid):
    if not isinstance(pid,str): raise ValueError("Joueur invalide.")
    p=next((p for p in state["teams"][side]["players"] if p["id"]==pid),None)
    if p is None: raise ValueError("Joueur introuvable.")
    return p

def stat_subject(state,side,pid):
    if not isinstance(pid,str): raise ValueError("Personne invalide.")
    for member in state["teams"][side]["staff"]:
        if member["id"]==pid: return member,True
    return player(state,side,pid),False

def snapshot(state,data,scoreboards=None,match_context=None):
    kind=data.get("kind")
    if kind=="match": return match_snapshot(state)
    if kind=="seven_summary": return seven_summary_snapshot(state)
    if kind=="suspension_summary": return suspension_summary_snapshot(state)
    if kind in MATCH_RECAP_STATS: return collective_recap_snapshot(state,kind)
    if kind=="score_summary": return score_summary_snapshot(state,data,scoreboards,match_context)
    if kind not in ("roster","formation","stats","staff","referees","officials","comparison","seven"): raise ValueError("Habillage invalide.")
    mode=data.get("portrait_mode","none")
    if mode not in PORTRAIT_MODES: raise ValueError("Mode portrait invalide.")
    show_age=data.get("show_age",False)
    if type(show_age) is not bool: raise ValueError("Affichage de l’âge invalide.")
    show_height=data.get("show_height",True)
    if type(show_height) is not bool: raise ValueError("Affichage de la taille invalide.")
    show_weight=data.get("show_weight",False)
    if type(show_weight) is not bool: raise ValueError("Affichage du poids invalide.")
    def photo_fields(person):
        return {"photo":person["photo"]} if mode in ("photos","photos_or_avatar") and person.get("photo") else {}
    def portrait(p):
        fields={k:p[k] for k in ("name","number","position","starter")}
        if show_age and p.get("birth_date"): fields["age"]=age_at(p["birth_date"])
        if show_height and p.get("height_cm") is not None: fields["height_cm"]=p["height_cm"]
        if show_weight and p.get("weight_kg") is not None: fields["weight_kg"]=p["weight_kg"]
        return {**fields,**photo_fields(p)}
    def person(p): return {"name":p["name"],"role":p["role"],**photo_fields(p)}
    def team_info(t): return {"name":t["name"],"coach":t["coach"],"color":t["color"]}
    def stat_player(p): return {**portrait(p),"id":p["id"],"stats":copy.deepcopy(p["stats"]),"seven_stats":copy.deepcopy(p["seven_stats"])}
    result={"kind":kind,"portrait_mode":mode}
    if kind in ("referees","officials"):
        label="arbitres" if kind=="referees" else "officiels"
        if not state[kind]: raise ValueError(f"Ajoute les {label} avant de préparer l’habillage.")
        return {**result,"people":[person(p) for p in state[kind]]}
    if kind=="seven":
        side=team_index(data.get("team"))
        shooter=player(state,side,data.get("shooter"));keeper=player(state,1-side,data.get("keeper"))
        if keeper["position"] not in ("GB",""): raise ValueError("Sélectionne un gardien adverse (ou renseigne son poste).")
        return {**result,"players":[{"team":team_info(state["teams"][i]),"player":{**portrait(p),"id":p["id"],"seven_stats":copy.deepcopy(p["seven_stats"])}} for i,p in ((side,shooter),(1-side,keeper))]}
    if kind=="comparison":
        return {**result,"players":[{"team":team_info(state["teams"][side]),
                     "player":stat_player(player(state,side,data.get(key)))}
                     for side,key in ((0,"home_player"),(1,"away_player"))]}
    side=team_index(data.get("team"))
    team=state["teams"][side]
    result["team"]=team_info(team)
    if kind=="staff":
        if not team["staff"]: raise ValueError("Ajoute le staff avant de préparer l’habillage.")
        return {**result,"people":[person(p) for p in team["staff"]]}
    if kind=="stats":
        subject,is_staff=stat_subject(state,side,data.get("player"))
        if is_staff:
            result["staff_member"]=True
            result["player"]={**person(subject),"id":subject["id"],"stats":copy.deepcopy(subject["stats"])}
        else:
            result["player"]=stat_player(subject)
    else:
        if not team["players"]: raise ValueError("Ajoute les joueurs avant de préparer l'habillage.")
        players=team["players"] if kind=="roster" else [p for p in team["players"] if p["starter"]]
        if kind=="formation" and not players: raise ValueError("Sélectionne les titulaires et leurs postes.")
        result["players"]=[portrait(p) for p in players]
    return result

# Refresh counters only. Keep the published identities, titles, photos and
# presentation choices independent of roster edits and operator selections.
def refresh_statistics(state,graphic):
    if not graphic or not state.get("auto_stats",True): return graphic
    kind=graphic["kind"]
    if kind in ("stats","comparison","seven"):
        subjects={p["id"]:p for t in state["teams"] for p in t["players"]+t["staff"]}
        keys=("seven_stats",) if kind=="seven" else ("stats","seven_stats")
        def updated(p):
            source=subjects.get(p.get("id"),{})
            return {**p,**{key:dict(source[key]) for key in keys if key in source}}
        if kind=="stats": return {**graphic,"player":updated(graphic["player"])}
        return {**graphic,"players":[{**item,"player":updated(item["player"])} for item in graphic["players"]]}
    if kind=="match": fresh=match_snapshot(state)
    elif kind=="seven_summary": fresh=seven_summary_snapshot(state)
    elif kind=="suspension_summary": fresh=suspension_summary_snapshot(state)
    elif kind in MATCH_RECAP_STATS: fresh=collective_recap_snapshot(state,kind)
    else: return graphic # notably the OCR score recap is a deliberate snapshot
    return {**graphic,"teams":[{**old,**{k:v for k,v in current.items() if k not in ("name","color")}}
                               for old,current in zip(graphic["teams"],fresh["teams"])]}

def refresh_preview(state,preview):
    return {**preview,"graphic":refresh_statistics(state,preview["graphic"])} if preview else None

def sync_statistics(state):
    """Persist the latest values on writes, without creating a publication."""
    state["preview"]=refresh_preview(state,state["preview"])
    state["program"]=refresh_statistics(state,state["program"])
    seven=state["seven"]
    seven["preview"]=refresh_preview(state,seven["preview"])
    updated=refresh_statistics(state,seven["graphic"])
    if updated!=seven["graphic"]:
        seven["graphic"]=updated
        seven["revision"]+=1

def stats_signature(graphic):
    """Small fingerprint of the counters, not photos or static presentation."""
    if not graphic: return ""
    kind=graphic["kind"]
    def counters(p): return {key:p[key] for key in ("stats","seven_stats") if key in p}
    if kind=="stats": values=counters(graphic["player"])
    elif kind=="comparison": values=[counters(x["player"]) for x in graphic["players"]]
    elif kind=="seven": values=[x["player"]["seven_stats"] for x in graphic["players"]]
    elif kind in ("match","seven_summary","suspension_summary") or kind in MATCH_RECAP_STATS:
        values=[{k:v for k,v in t.items() if k not in ("name","color")} for t in graphic["teams"]]
    else: return ""
    return hashlib.sha256(json.dumps(values,sort_keys=True,separators=(",",":")).encode()).hexdigest()[:24]


# Counter edits have their own revision: publishing an overlay or switching
# possession must not prevent undoing the last confirmed statistical event.
STAT_EDIT_ACTIONS=frozenset(("stat","shot","team_stat","seven_stat","seven_event","assign_card","reset_stats","save_teams","possession_adjust"))

def change_shot(state,side,p,result,delta):
    if result not in ("goal","miss") or type(delta) is not int or delta not in (-1,1):
        raise ValueError("Tir invalide.")
    stats=p["stats"]; shots,goals=stats["shots"],stats["goals"]
    if delta==1:
        if shots>=999 or (result=="goal" and goals>=999):
            raise ValueError("Compteur de tirs maximal atteint.")
    elif shots<=0 or (result=="goal" and goals<=0) or (result=="miss" and shots<=goals):
        raise ValueError("Aucun tir de ce type à retirer.")
    stats["shots"]+=delta
    if result=="goal":
        stats["goals"]+=delta
        if delta==1: enqueue_sanction(state,side,p,False,"goals")
        else: undo_sanction_banner(state,side,p,"goals")

def change_seven_event(state,side,p,key,delta):
    if key not in ("scored","missed","saved","conceded") or type(delta) is not int or delta not in (-1,1):
        raise ValueError("Statistique 7 m invalide.")
    seven=p["seven_stats"]; value=seven[key]+delta
    if not 0<=value<=999: raise ValueError("Compteur 7 m hors limites.")
    # Validate both counters before making any change. An opposing goal is
    # already counted on the shooter; never count it again on the keeper.
    if key in ("scored","missed"):
        change_shot(state,side,p,"goal" if key=="scored" else "miss",delta)
    elif key=="saved":
        saves=p["stats"]["saves"]+delta
        if not 0<=saves<=999: raise ValueError("Compteur d’arrêts hors limites.")
        p["stats"]["saves"]=saves
    seven[key]=value

def mutate(state,data,operator=False,scoreboards=None,match_context=None):
    if not isinstance(data,dict): raise ValueError("Requête invalide.")
    action=data.get("action")
    if operator and action not in ("stat","shot","team_stat","timeout_half","possession","possession_adjust","seven_stat","seven_event","assign_card"): raise PermissionError("Saisie statistique uniquement.")
    match_defaults(state)
    if "expected_stat_revision" in data:
        expected=data["expected_stat_revision"]
        if action not in STAT_EDIT_ACTIONS or type(expected) is not int or expected!=state["stat_edit_revision"]:
            raise ValueError("Statistiques modifiées depuis cette saisie : actualise et corrige manuellement.")
    if action=="stat":
        side=team_index(data.get("team"));p,is_staff=stat_subject(state,side,data.get("player"))
        key,delta=data.get("key"),data.get("delta")
        if key not in (DISCIPLINE_STATS if is_staff else STATS) or type(delta) is not int or delta not in (-1,1): raise ValueError("Statistique invalide.")
        previous=p["stats"][key]
        p["stats"][key]=max(0,min(999,previous+delta))
        if key in DISCIPLINE_STATS and p["stats"][key]!=previous:
            if delta==1: enqueue_sanction(state,side,p,is_staff,key)
            else: undo_sanction_banner(state,side,p,key)
        if key=="goals" and p["stats"][key]<previous:
            undo_sanction_banner(state,side,p,key)
        if key=="suspensions" and p["stats"][key]!=previous:
            events=state["suspension_events"][side]
            if delta==1:
                events.append({"id":secrets.token_hex(8),"player":p["id"],"number":"STAFF" if is_staff else p["number"],"at":time.time()})
            else:
                # A correction undoes the last recorded sanction of this player.
                for i in range(len(events)-1,-1,-1):
                    if events[i]["player"]==p["id"]:
                        del events[i]
                        break
    elif action=="assign_card":
        # Move one old unassigned team card to a person without increasing
        # the team's recap total. No new cards can be entered at team level.
        side=team_index(data.get("team"));p,_=stat_subject(state,side,data.get("player"))
        key=data.get("key")
        if key not in CARD_STATS or state["unassigned_cards"][side][key]<=0 or p["stats"][key]>=999:
            raise ValueError("Aucun carton non attribué disponible.")
        state["unassigned_cards"][side][key]-=1
        p["stats"][key]+=1
    elif action=="seven_stat":
        p=player(state,team_index(data.get("team")),data.get("player"))
        key,delta=data.get("key"),data.get("delta")
        if key not in ("scored","missed","saved","conceded") or type(delta) is not int or delta not in (-1,1): raise ValueError("Statistique 7 m invalide.")
        p["seven_stats"][key]=max(0,min(999,p["seven_stats"][key]+delta))
    elif action=="shot":
        side=team_index(data.get("team"));p=player(state,side,data.get("player"))
        change_shot(state,side,p,data.get("result"),data.get("delta"))
    elif action=="seven_event":
        side=team_index(data.get("team"));p=player(state,side,data.get("player"))
        change_seven_event(state,side,p,data.get("key"),data.get("delta"))
    elif action=="team_stat":
        side=team_index(data.get("team"))
        key,delta=data.get("key"),data.get("delta")
        if key not in TEAM_STATS or type(delta) is not int or delta not in (-1,1):
            raise ValueError("Statistique collective invalide.")
        if key=="timeouts":
            change_timeout(state,side,delta,scoreboards,match_context)
        else:
            counts=state["team_stats"][side]
            counts[key]=max(0,min(999,counts[key]+delta))
    elif action=="timeout_half":
        mode=data.get("mode")
        if mode!="auto" and (type(mode) is not int or mode not in (1,2)):
            raise ValueError("Mi-temps invalide.")
        state["timeout_half_mode"]=mode
        state["timeout_last_half"]=timeout_half(state,scoreboards,match_context)[0]
    elif action=="possession":
        side=data.get("team")
        if side is not None: side=team_index(side)
        now=time.time()
        clock=settle_possession(state,now)
        clock["active"]=side
        clock["started_at"]=now if side is not None else None
    elif action=="possession_adjust":
        side=team_index(data.get("team")); delta=data.get("delta")
        if type(delta) is not int or delta not in (-5,5): raise ValueError("Correction de possession invalide.")
        clock=settle_possession(state,time.time())
        clock["seconds"][side]=max(0.0,clock["seconds"][side]+delta)
    elif action=="save_teams":
        roster(data,state)
    elif action=="seven_prepare":
        state["seven"]["preview"]={"id":secrets.token_hex(16),"graphic":snapshot(state,{**data,"kind":"seven"})}
    elif action=="seven_default":
        camera=data.get("camera")
        if type(camera) is not int or not 1<=camera<=2147483647: raise ValueError("Caméra invalide.")
        state["seven"]["default_camera"]=camera
    elif action=="prepare":
        if data.get("kind")=="seven": raise ValueError("Utilise le pupitre dédié 7 m.")
        state["preview"]={"id":secrets.token_hex(16),"graphic":snapshot(state,data,scoreboards,match_context)}
    elif action=="publish":
        if not state["preview"] or data.get("id")!=state["preview"]["id"]: raise ValueError("Prévisualisation obsolète. Prépare à nouveau.")
        duration=data.get("duration",0)
        if type(duration) is not int or duration not in (0,3,5,10): raise ValueError("Durée de diffusion invalide.")
        state["program"]=copy.deepcopy(refresh_statistics(state,state["preview"]["graphic"]))
        state["program_expires_at"]=time.time()+duration if duration else None
        state["program_revision"]+=1
    elif action=="hide":
        clear_sanctions(state)
        state["program"]=None
        state["program_expires_at"]=None
        state["program_revision"]+=1
    elif action=="auto_stats":
        enabled=data.get("enabled")
        if type(enabled) is not bool: raise ValueError("Réglage d’actualisation invalide.")
        if state["auto_stats"] and not enabled:
            sync_statistics(state) # freeze the values currently shown, including possession
        state["auto_stats"]=enabled
    elif action in ("auto_sanctions","auto_goals","auto_timeouts"):
        enabled=data.get("enabled")
        if type(enabled) is not bool: raise ValueError("Réglage de diffusion automatique invalide.")
        state[action]=enabled
        if not enabled:
            if action=="auto_timeouts": clear_sanctions(state,key="timeouts")
            else: clear_sanctions(state,goals=action=="auto_goals")
    elif action=="reset_stats":
        clear_sanctions(state)
        state["suspension_events"]=[[],[]]
        state["suspension_reset_at"]=time.time()
        for team in state["teams"]:
            for p in team["players"]:
                p["stats"]=dict.fromkeys(STATS,0)
                p["seven_stats"]=dict.fromkeys(("scored","missed","saved","conceded"),0)
            for member in team["staff"]: member["stats"]=dict.fromkeys(DISCIPLINE_STATS,0)
        state["unassigned_cards"]=[dict.fromkeys(CARD_STATS,0),dict.fromkeys(CARD_STATS,0)]
        state["seven"]["preview"]=None
        state["team_stats"]=[dict.fromkeys(TEAM_STATS,0),dict.fromkeys(TEAM_STATS,0)]
        state["legacy_seven"]=[{},{}]
        state["timeout_events"]=[[],[]]
        state["timeout_half_mode"]="auto"
        state["timeout_last_half"]=1
        state["possession"]={"seconds":[0.0,0.0],"active":None,"started_at":None}
        state["preview"]=None # an earlier preview must not be sent accidentally
    elif action=="rotate_operator":
        state["operator"]=token()
    else: raise ValueError("Action invalide.")
    if state["auto_stats"]: sync_statistics(state)
    if action in STAT_EDIT_ACTIONS: state["stat_edit_revision"]+=1
    state["revision"]+=1

def view(state,mode,scoreboards=None,match_context=None):
    match_defaults(state)
    if mode in ("display","seven"):
        seven=mode=="seven"
        publication=state["seven"]["revision"] if seven else state["program_revision"]
        graphic=refresh_statistics(state,state["seven"]["graphic"] if seven else state["program"])
        revision=publication+state["sanction_revision"]
        signature=stats_signature(graphic)
        data={"revision":revision,"poll_revision":f"{revision}:{signature}",
              "program_revision":publication,"stats_revision":signature,"graphic":graphic,**sanction_view(state)}
        if not seven: data["program_remaining"]=program_remaining(state)
        return data
    possession=possession_view(state)
    data={k:state[k] for k in ("revision","roster_revision","stat_edit_revision","teams","team_stats","unassigned_cards")}
    data["possession"]=possession
    data["auto_sanctions"]=state["auto_sanctions"]
    data["auto_goals"]=state["auto_goals"]
    data["auto_timeouts"]=state["auto_timeouts"]
    data["auto_stats"]=state["auto_stats"]
    data["timeouts"]=timeout_status(state,scoreboards,match_context)
    period_signature=f'{data["timeouts"]["half"]}:{data["timeouts"]["source"]}'
    data["poll_revision"]=f'{state["revision"]}:{period_signature}'
    if mode=="operator":
        data["teams"]=[{k:v for k,v in t.items() if k not in ("staff","players")} | {"players":[{k:v for k,v in p.items() if k not in ("photo","birth_date","weight_kg")} for p in t["players"]],
                        "staff":[{k:v for k,v in p.items() if k not in ("photo",)} for p in t["staff"]]} for t in state["teams"]]
    if mode=="admin":
        preview=refresh_preview(state,state["preview"])
        program=refresh_statistics(state,state["program"])
        seven={**state["seven"],"preview":refresh_preview(state,state["seven"]["preview"]),
               "graphic":refresh_statistics(state,state["seven"]["graphic"])}
        preview_sig=stats_signature(preview["graphic"] if preview else None)
        program_sig=stats_signature(program)
        data["poll_revision"]=f'{state["revision"]}:{period_signature}:{preview_sig}:{program_sig}'
        data.update(**sanction_view(state),match_info=state["match_info"],seven=seven,referees=state["referees"],officials=state["officials"],preview=preview,program=program,preview_stats_revision=preview_sig,stats_revision=program_sig,program_revision=state["program_revision"],program_remaining=program_remaining(state),display=state["display"],operator=state["operator"])
    return data
