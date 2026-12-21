"""Handball roster, manual statistics and explicit preview/program graphics."""
import copy
import json
import re
import secrets
from pathlib import Path

POSITIONS=("GB","AG","ARG","DC","ARD","AD","P")
STATS={"goals":"Buts","shots":"Tirs","assists":"Passes décisives","saves":"Arrêts","steals":"Interceptions","suspensions":"Exclusions 2 min"}
def token(): return secrets.token_hex(24)
def new_state():
    return {"display":token(),"operator":token(),"roster_revision":0,"revision":0,"program_revision":0,
            "teams":[{"name":"Domicile","color":"#1689bb","coach":"","players":[]},{"name":"Extérieur","color":"#c73448","coach":"","players":[]}],
            "preview":None,"program":None}

def read(path):
    if not path.exists():
        state=new_state()
        save(path,state)
        return state
    return json.loads(path.read_text(encoding="utf-8"))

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

def roster(data,state):
    if data.get("roster_revision")!=state["roster_revision"]: raise ValueError("Effectif modifié ailleurs. Recharge avant d'enregistrer.")
    incoming=data.get("teams")
    if not isinstance(incoming,list) or len(incoming)!=2: raise ValueError("Deux équipes sont nécessaires.")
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
            out.append({"id":pid,"number":number,"name":clean(p.get("name"),60,True),"position":pos,"starter":starter,"stats":stats})
        result.append({"name":name,"color":color,"coach":clean(row.get("coach",""),60),"players":out})
    state["teams"]=result
    state["roster_revision"]+=1

def player(state,side,pid):
    if not isinstance(pid,str): raise ValueError("Joueur invalide.")
    p=next((p for p in state["teams"][side]["players"] if p["id"]==pid),None)
    if p is None: raise ValueError("Joueur introuvable.")
    return p

def snapshot(state,data):
    kind=data.get("kind")
    if kind not in ("roster","formation","stats"): raise ValueError("Habillage invalide.")
    side=team_index(data.get("team"))
    team=state["teams"][side]
    if not team["players"]: raise ValueError("Ajoute les joueurs avant de préparer l'habillage.")
    result={"kind":kind,"team":{"name":team["name"],"coach":team["coach"],"color":team["color"]}}
    if kind=="stats": result["player"]=copy.deepcopy(player(state,side,data.get("player")))
    else:
        players=team["players"] if kind=="roster" else [p for p in team["players"] if p["starter"]]
        if kind=="formation" and not players: raise ValueError("Sélectionne les titulaires et leurs postes.")
        result["players"]=[{k:p[k] for k in ("name","number","position","starter")} for p in players]
    return result

def mutate(state,data,operator=False):
    if not isinstance(data,dict): raise ValueError("Requête invalide.")
    action=data.get("action")
    if operator and action!="stat": raise PermissionError("Saisie statistique uniquement.")
    if action=="stat":
        side=team_index(data.get("team"));p=player(state,side,data.get("player"))
        key,delta=data.get("key"),data.get("delta")
        if key not in STATS or type(delta) is not int or delta not in (-1,1): raise ValueError("Statistique invalide.")
        p["stats"][key]=max(0,min(999,p["stats"][key]+delta))
    elif action=="save_teams":
        roster(data,state)
    elif action=="prepare":
        state["preview"]={"id":secrets.token_hex(16),"graphic":snapshot(state,data)}
    elif action=="publish":
        if not state["preview"] or data.get("id")!=state["preview"]["id"]: raise ValueError("Prévisualisation obsolète. Prépare à nouveau.")
        state["program"]=copy.deepcopy(state["preview"]["graphic"])
        state["program_revision"]+=1
    elif action=="hide":
        state["program"]=None
        state["program_revision"]+=1
    elif action=="reset_stats":
        for team in state["teams"]:
            for p in team["players"]: p["stats"]=dict.fromkeys(STATS,0)
        state["preview"]=None # an earlier preview must not be sent accidentally
    elif action=="rotate_operator":
        state["operator"]=token()
    else: raise ValueError("Action invalide.")
    state["revision"]+=1

def view(state,mode):
    if mode=="display": return {"revision":state["program_revision"],"graphic":state["program"]}
    data={k:state[k] for k in ("revision","roster_revision","teams")}
    if mode=="admin":
        data.update(preview=state["preview"],program=state["program"],program_revision=state["program_revision"],display=state["display"],operator=state["operator"])
    return data
