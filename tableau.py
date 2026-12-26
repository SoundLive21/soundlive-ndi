#!/usr/bin/env python3
# SoundLive-NDI
# Auteur : DUVERNOY Matthieu & ChatGPT
# contact@soundlive.fr
# Société SoundLive
import argparse
from base64 import b64decode, b64encode
from contextlib import contextmanager
from getpass import getuser
from hashlib import sha256
import hmac
from html import escape
from ipaddress import IPv4Address
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import CookieError, SimpleCookie
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import templates_obs
import production_obs
import direct_obs
import calibration_obs
import sports_live
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, quote, urlsplit
from zipfile import ZipFile

from acces_regie import (PORT as REMOTE_PORT, SESSION_COOKIE, SESSION_WARNING, USERNAME,
                         RemoteConnections, RemoteDashboard, prepare_access, change_console_lock, is_local_ip)
from commun import (transport_proof, replace_preserving_permissions, APP_NAME, MEDIA_CHUNK, MEDIA_COUNT_LIMIT, MEDIA_DISK_PERCENT, MEDIA_FILE_LIMIT, MEDIA_FOLDER_LIMIT,
                    MEDIA_LIBRARY_LIMIT, MEDIA_TOTAL_LIMIT,
                    ORIENTATIONS, PREVIEW_LIMIT, PREVIEW_HD_LIMIT, PREVIEW_HD_WIDTH, PREVIEW_HD_HEIGHT, SOFTWARE_VERSION as CLIENT_VERSION, SSH_PAIRING_PREFIX,
                    media_available, media_config, media_disk, media_name, media_revision, media_timing,
                    options, release_number, ssh_fingerprints, ssh_pairing_proof)
from commun import (AUDIO_EXTENSIONS, AUDIO_TRACK_LIMIT, AUDIO_LIBRARY_LIMIT, AUDIO_TOTAL_LIMIT,
                    audio_name, audio_item, audio_settings, audio_configuration)
from diagnostic import Diagnostic, NetworkRates, OsUpdateCheck, desktop_protocol, desktop_services, network_info, os_update_report
from certificats_acme import configure_certificate, disable_certificate
from gestion_acme_powerdns import RenewalService, get_config, disable_automatic
from deploiement_lecteur import Deployments, validate_ipv4
from page_ssh import render as render_ssh_page
from installation_lecteur import KEYS_PATH, installation_keys, prepare_installations, ssh_access_public
from mise_a_jour import (CLIENT_UPDATE_ISSUES, ENGINE_ASSETS, OS_NAMESPACE, SAFE_ID, OpenSSHError, contents,
                         digest, engine_name, full_contents, maintenance_manifest, package, prepare_key, sign_manifest)
from qrencoder import QRCode, QRErrorCorrectLevel
from terminal_ssh import GROUP_LIMIT, USER as SSH_USER, HostKeyCheck, Terminals
from versions_regie import PublicationStatus, download, verify_release, DEFAULT_PUBLICATION_KEY, DEFAULT_REPOSITORY, MAX_ARCHIVE, ARCHIVE
from versions_regie import TV_RELEASE, TV_ABIS, tv_cache_path, tv_cached, cache_tv_release
from agent_update import agent_version

ROOT = Path(__file__).resolve().parent
SOFTWARE_VERSION = "1.4.354"
REGIE_LOG = ROOT / "regie.log"
LOGGER = logging.getLogger("soundlive.regie")

def setup_regie_log():
    if not LOGGER.handlers:
        handler = RotatingFileHandler(REGIE_LOG, maxBytes=512_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
        LOGGER.addHandler(handler)
        LOGGER.setLevel(logging.INFO)
        LOGGER.propagate = False
    return REGIE_LOG

# Publication : arrêt indépendant des sorties vidéo.
RESOLUTION_CONTROLS_ENABLED = False
PREVIEW_AUTO_INTERVAL = 30
DATA = ROOT / "ecrans.json"
SCREEN_ORDER_FILE = ROOT / "disposition-ecrans.json"
MEDIA_ROOT = ROOT / ".soundlive-medias"
MEDIA_WRITE_LOCK = threading.Lock()
CONSOLE_LOCK = threading.Lock()
LOCAL_CONSOLE = {"connected_at": time.time()}

MEDIA_DEFAULT_FOLDER = "general"
MEDIA_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".mp4": "video/mp4",
    ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".mkv": "video/x-matroska",
}
REMOTE_ACCESS = ROOT / ".soundlive-acces"
PAGE = ((ROOT / "tableau.html").read_bytes()
        .replace(b"__SOFTWARE_VERSION__", SOFTWARE_VERSION.encode("ascii"))
        .replace(b"__CLIENT_VERSION__", CLIENT_VERSION.encode("ascii"))
        .replace(b"__MEDIA_DISK_PERCENT__", str(MEDIA_DISK_PERCENT).encode("ascii"))
        .replace(b"__RESOLUTION_CONTROLS_ENABLED__", str(RESOLUTION_CONTROLS_ENABLED).lower().encode("ascii"))
        .replace(b"__PREVIEW_INTERVAL__", str(PREVIEW_AUTO_INTERVAL).encode("ascii")))
LOGIN_PAGE = (ROOT / "acces-refuse.html").read_text(encoding="utf-8")
PERSONAL_ROOT = ROOT / ".soundlive-personal-medias"

# Habillage OBS : brouillon local au navigateur, publication explicite et URL de lecture seule.
OVERLAY_FILE = REMOTE_ACCESS / "overlays.json"
OVERLAY_LOCK = threading.RLock()
PRODUCTION_OBS_FILE = REMOTE_ACCESS / "production-obs.json"
CALIBRATION_OBS_FILE = REMOTE_ACCESS / "calibration-obs.json"
DIRECT_OBS_FILE = REMOTE_ACCESS / "direct-obs.json"
PRODUCTION_WEBM_ROOT = REMOTE_ACCESS / "production-obs-webm"
PRODUCTION_OBS_LOCK = threading.RLock()
TEMPLATE_CONFIG_FILE = REMOTE_ACCESS / "templates-obs-configs.json"
TEMPLATE_CONFIG_LOCK = threading.RLock()
FFHB_STANDINGS = templates_obs.FFHBStandingsCache(REMOTE_ACCESS / "ffhb-classements.json")
FFHB_FIXTURES = templates_obs.FFHBFixturesCache(REMOTE_ACCESS / "ffhb-calendrier.json")
SPORT_LIVE_FILE = REMOTE_ACCESS / "sport-live.json"
SPORT_LIVE_LOCK = threading.RLock()
SEVEN_CONTROL_LOCK = threading.Lock()
OVERLAY_DEFAULT = {"name":"Ticker INFO","title":"INFO","text":"Bienvenue !","background":"#111111",
                   "accent":"#d50925","foreground":"#ffffff","title_foreground":"#ffffff","speed":130,"size":34,"clock":False,"date":False,"visible":True,
                   "scroll":True,"logo":"","logo_visible":False,"logo_size":180}

# Coordonnées de référence OBS 1920 × 1080, ordre du fond vers le premier plan.
def overlay_default_layout(value):
    width = value.get("logo_size",180)
    return [
        {"id":"ticker","kind":"legacy-ticker","name":"Bandeau principal","x":0,"y":999,"w":1920,"h":81,
         "opacity":100,"locked":False,"transition":"none","font":"Arial","bold":True,"italic":False,"align":"left"},
        {"id":"logo","kind":"legacy-logo","name":"Logo principal","x":1880-width,"y":40,"w":width,"h":440,
         "opacity":100,"locked":False,"transition":"none","font":"Arial","bold":True,"italic":False,"align":"left"},
    ]

def overlay_validate_layout(value, original):
    if value is None:
        return overlay_default_layout(original)
    if not isinstance(value,list) or not 2<=len(value)<=40:
        raise ValueError("Nombre de calques invalide (maximum 40).")
    result, ids, image_total = [], set(), 0
    for layer in value:
        if not isinstance(layer,dict):
            raise ValueError("Calque invalide.")
        key, kind = layer.get("id"), layer.get("kind")
        if not isinstance(key,str) or not re.fullmatch(r"(ticker|logo|e[0-9a-f]{16})",key) or key in ids:
            raise ValueError("Identifiant de calque invalide.")
        ids.add(key)
        expected = {"ticker":"legacy-ticker","logo":"legacy-logo"}.get(key)
        if (expected and kind!=expected) or (not expected and kind not in ("text","ticker","shape","clock","date","image","scoreboard","countdown","scene-countdown")):
            raise ValueError("Type de calque invalide.")
        item = {"id":key,"kind":kind}
        name = layer.get("name")
        if not isinstance(name,str) or not name.strip() or len(name)>80:
            raise ValueError("Nom de calque invalide.")
        item["name"] = name
        for field,lo,hi in (("x",0,1900),("y",0,1060),("w",20,1920),("h",20,1080),("opacity",0,100)):
            v = layer.get(field)
            if type(v) is not int or not lo<=v<=hi:
                raise ValueError("Position ou dimension invalide : "+field)
            item[field] = v
        if item["x"]+item["w"]>1920 or item["y"]+item["h"]>1080:
            raise ValueError("Le calque doit rester dans la zone vidéo.")
        for field,allowed in (("transition",("none","fade","slide")),("font",("Arial","Verdana","Georgia","Tahoma","monospace")),("align",("left","center","right"))):
            if layer.get(field) not in allowed:
                raise ValueError("Style de calque invalide.")
            item[field] = layer[field]
        for field in ("locked","bold","italic"):
            if type(layer.get(field)) is not bool:
                raise ValueError("Option de calque invalide.")
            item[field] = layer[field]
        if not expected:
            for field in ("visible","fill"):
                if type(layer.get(field)) is not bool:
                    raise ValueError("Visibilité invalide.")
                item[field] = layer[field]
            for field in ("foreground","background"):
                v = layer.get(field)
                if not isinstance(v,str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",v):
                    raise ValueError("Couleur de calque invalide.")
                item[field] = v
            for field,lo,hi in (("size",12,180),("speed",20,400)):
                v = layer.get(field)
                if type(v) is not int or not lo<=v<=hi:
                    raise ValueError("Taille ou vitesse invalide.")
                item[field] = v
            content = layer.get("text","")
            if not isinstance(content,str) or len(content)>4000:
                raise ValueError("Texte de calque invalide.")
            if kind=="scene-countdown" and (not re.fullmatch(r"[0-9]{1,3}",content) or not 1<=int(content)<=180):
                raise ValueError("Durée du compte à rebours : 1 à 180 minutes.")
            item["text"] = content
            if kind == "scoreboard":
                host=layer.get("score_host","")
                field=layer.get("score_field","home")
                if not isinstance(host,str) or len(host)>128 or (host and not host.isprintable()):
                    raise ValueError("Identité de la caméra invalide.")
                if field not in ("home","away","clock","period","penalty_home","penalty_away"):
                    raise ValueError("Champ du tableau invalide.")
                item["score_host"]=host.strip().casefold()
                item["score_field"]=field
            asset = layer.get("image","")
            if not isinstance(asset,str) or len(asset)>350_000 or (asset and kind!="image"):
                raise ValueError("Image de calque invalide.")
            if asset:
                if not asset.startswith("data:image/webp;base64,"):
                    raise ValueError("Format image invalide.")
                raw = b64decode(asset.partition(",")[2],validate=True)
                if not 16<=len(raw)<=256*1024 or raw[:4]!=b"RIFF" or raw[8:12]!=b"WEBP":
                    raise ValueError("Image WebP invalide.")
                image_total += len(asset)
            item["image"] = asset
        result.append(item)
    if not {"ticker","logo"}<=ids or image_total>700_000:
        raise ValueError("Calques principaux manquants ou images trop volumineuses.")
    return result

def overlay_read():
    if not OVERLAY_FILE.exists():
        return {}
    rows = json.loads(OVERLAY_FILE.read_text(encoding="utf-8"))
    return {key:{**OVERLAY_DEFAULT,"title_foreground":value.get("foreground","#ffffff"),
                 "layout":overlay_default_layout(value),**value} for key,value in rows.items()}

def overlay_save(rows):
    OVERLAY_FILE.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    tmp = OVERLAY_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows,ensure_ascii=False),encoding="utf-8")
    replace_preserving_permissions(tmp,OVERLAY_FILE)

def overlay_validate(value):
    out = {}
    for key,limit in (("name",80),("title",30),("text",4000)):
        v = value.get(key)
        if not isinstance(v,str) or len(v)>limit or (key!="text" and not v.strip()):
            raise ValueError("Champ invalide : "+key)
        out[key] = v
    for key in ("background","accent","foreground","title_foreground"):
        v = value.get(key)
        if not isinstance(v,str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",v):
            raise ValueError("Couleur invalide.")
        out[key] = v
    for key,lo,hi in (("speed",20,400),("size",18,64),("logo_size",60,480)):
        v = value.get(key)
        if type(v) is not int or not lo<=v<=hi:
            raise ValueError("Valeur hors limites : "+key)
        out[key] = v
    for key in ("clock","visible","scroll","logo_visible"):
        if type(value.get(key)) is not bool:
            raise ValueError("Option invalide.")
        out[key] = value[key]
    if type(value.get("date", False)) is not bool:
        raise ValueError("Option de date invalide.")
    out["date"] = value.get("date", False)
    logo = value.get("logo","")
    if not isinstance(logo,str) or len(logo)>350_000:
        raise ValueError("Logo trop volumineux.")
    if logo:
        if not logo.startswith("data:image/webp;base64,"):
            raise ValueError("Format de logo invalide.")
        raw = b64decode(logo.partition(",")[2],validate=True)
        if not 16<=len(raw)<=256*1024 or raw[:4]!=b"RIFF" or raw[8:12]!=b"WEBP":
            raise ValueError("Image WebP invalide.")
    out["logo"] = logo
    out["layout"] = overlay_validate_layout(value.get("layout"),out)
    return out

def overlay_mutate(data):
    with OVERLAY_LOCK:
        rows = overlay_read()
        action = data.get("action")
        key = data.get("id")
        if action == "create":
            if len(rows)>=50:
                raise ValueError("Limite de 50 overlays atteinte.")
            key = secrets.token_hex(24)
            rows[key] = {**OVERLAY_DEFAULT,"name":"Overlay "+str(len(rows)+1),"visible":False,
                         "layout":overlay_default_layout(OVERLAY_DEFAULT)}
        elif action == "group":
            ids = data.get("ids")
            name = data.get("name")
            if not isinstance(ids,list) or not 2<=len(ids)<=50 or not all(isinstance(i,str) and i in rows and not rows[i].get("group_id") for i in ids) or len(set(ids))!=len(ids):
                raise ValueError("Sélectionne au moins deux overlays non regroupés.")
            if not isinstance(name,str) or not name.strip() or len(name)>100 or not name.isprintable():
                raise ValueError("Nom du groupe invalide.")
            group_id = secrets.token_hex(16)
            for i in ids:
                rows[i].update(group_id=group_id,group_name=name.strip())
            key = ids[0]
        elif action == "delete_group":
            group_id = data.get("group_id")
            if not isinstance(group_id,str) or not re.fullmatch(r"[a-f0-9]{32}",group_id):
                raise ValueError("Groupe invalide.")
            members = [i for i,row in rows.items() if row.get("group_id")==group_id]
            if not members:
                raise ValueError("Groupe introuvable.")
            for i in members:
                del rows[i]
            key = None
        elif not isinstance(key,str) or key not in rows:
            raise ValueError("Overlay introuvable.")
        elif action == "publish":
            metadata = {k:rows[key][k] for k in ("group_id","group_name","ffhb_url","ffhb_page","ffhb_fixtures_url","ffhb_fixtures_page","match_event_date","match_event_time") if k in rows[key]}
            rows[key] = {**overlay_validate(data.get("settings") or {}),**metadata}
        elif action == "duplicate":
            if len(rows)>=50:
                raise ValueError("Limite de 50 overlays atteinte.")
            copy = {**rows[key],"name":rows[key]["name"][:70]+" (copie)"}
            key = secrets.token_hex(24)
            rows[key] = copy
        elif action == "delete":
            del rows[key]
        else:
            raise ValueError("Action invalide.")
        overlay_save(rows)
        return {"id":key,"overlays":rows}

OVERLAY_CSS = r"""
.stage{position:relative;overflow:hidden;container-type:inline-size;background:transparent}
.ticker{position:absolute;bottom:0;left:0;right:0;height:4.2cqw;min-height:1px;display:flex;align-items:stretch;
  background:var(--bg,#111);color:var(--fg,#fff);border-top:.25cqw solid var(--accent,#d50925);box-sizing:border-box;
  font:700 1.77cqw Arial,sans-serif;overflow:hidden}
.ticker[hidden]{display:none}
.badge{display:flex;align-items:center;padding:0 1.15cqw;background:var(--accent,#d50925);color:var(--title-fg,var(--fg,#fff));white-space:nowrap;max-width:35%;overflow:hidden}
.window{flex:1;min-width:0;overflow:hidden;position:relative;display:flex;align-items:center}
.track{display:flex;align-items:center;white-space:nowrap;position:absolute;left:0;will-change:transform}
.segment{display:flex;align-items:center;flex:none;white-space:pre}
.diamond{display:inline-block;color:var(--accent,#d50925);padding:0 1.4cqw;font-size:.65em}
.clock{display:flex;align-items:center;background:var(--accent,#d50925);padding:0 .9cqw;font-variant-numeric:tabular-nums}
.clock[hidden]{display:none}
.stage .overlay-logo{position:absolute;top:2.1cqw;right:2.1cqw;width:9.375cqw;height:auto;max-height:23cqw;object-fit:contain;object-position:top right;z-index:2;pointer-events:none}
.stage .overlay-logo[hidden]{display:none}
.track.fixed{position:relative;width:100%;padding:0 1.15cqw;box-sizing:border-box;overflow:hidden;will-change:auto}
.track.fixed .segment{display:block;min-width:0;width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.graphic-layer{position:absolute;overflow:hidden;display:flex;align-items:center;box-sizing:border-box;pointer-events:none;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.15}
.graphic-layer[hidden]{display:none}
.graphic-layer[data-penalty="true"]{align-items:flex-start}.graphic-layer .penalty-list{display:flex;flex-direction:column;gap:.12cqw;width:100%;padding:0}.penalty-list span{display:block;background:var(--penalty-bg);line-height:1.25;text-align:center}
.graphic-layer img{width:100%;height:100%;object-fit:contain;display:block}
.graphic-layer .layer-content{min-width:0;width:100%;padding:0 .4cqw}
.graphic-layer .layer-scroll{white-space:nowrap;width:max-content;flex:none;padding:0 .8cqw;will-change:transform}
.stage .overlay-logo{max-height:none;object-fit:contain}
"""

OVERLAY_MARKUP = """<img class="overlay-logo" alt="" hidden><div class="ticker" hidden><div class="badge"></div><div class="window"><div class="track"></div></div><div class="clock" hidden></div></div>"""
OVERLAY_RENDER = r"""
function makeSceneCountdown(now=()=>performance.now()){
 let started=null;
 return {
  active(on){if(on){if(started===null)started=now();}else started=null;},
  value(minutes){const n=Number(minutes);if(!Number.isInteger(n)||n<1||n>180)return '--:--';
   const seconds=Math.max(0,Math.ceil(n*60-(started===null?0:(now()-started)/1000)));
   return String(Math.floor(seconds/60)).padStart(2,'0')+':'+String(seconds%60).padStart(2,'0');
  }
 };
}
function makeGraphics(stage){
 const bar=stage.querySelector('.ticker'),logo=stage.querySelector('.overlay-logo');
 const nodes=new Map(),visible=new Map(),appearances=new Map(),sceneCountdown=makeSceneCountdown();
 let scoreValues=Object.create(null);
 function penaltyField(field){return field==='penalty_home'||field==='penalty_away';}
 function scoreText(node,value){const span=node.firstChild;if(!span)return;if(!penaltyField(node.dataset.scoreField)){const text=value??'—';span.textContent=node.dataset.scoreField==='period'&&/^\d+$/.test(text)?text+'P':text;return;}const text=value&&value!=='—'?value:'';if(span._scoreText===text)return;span._scoreText=text;span.replaceChildren();for(const line of text.split('\n').filter(Boolean)){const row=document.createElement('span');row.textContent=line;span.append(row);}}
 function updateScores(values){scoreValues=values||Object.create(null);for(const [id,node] of nodes)if(node.dataset.kind==='scoreboard'&&node.firstChild)scoreText(node,Object.hasOwn(scoreValues,id)?scoreValues[id]:'—');}
 function formattedTime(kind){const now=new Date();return kind==='date'?now.toLocaleDateString('fr-FR',{day:'2-digit',month:'2-digit',year:'numeric'}):now.toLocaleTimeString('fr-FR',{hour:'2-digit',minute:'2-digit'});}
 function countdownValue(target){const end=Date.parse(target);if(!Number.isFinite(end))return '--:--';const sec=Math.max(0,Math.ceil((end-Date.now())/1000));const pad=n=>String(n).padStart(2,'0');return (sec>=3600?pad(Math.floor(sec/3600))+':':'')+pad(Math.floor(sec/60)%60)+':'+pad(sec%60);}
 function updateTime(){for(const node of nodes.values())if(['clock','date','countdown','scene-countdown'].includes(node.dataset.kind)&&node.firstChild)node.firstChild.textContent=node.dataset.kind==='scene-countdown'?sceneCountdown.value(node.dataset.target):node.dataset.kind==='countdown'?countdownValue(node.dataset.target):formattedTime(node.dataset.kind);}
 setInterval(updateTime,1000);
 function style(node,l,z){Object.assign(node.style,{left:(l.x/19.2)+'%',top:(l.y/10.8)+'%',width:(l.w/19.2)+'%',height:(l.h/10.8)+'%',right:'auto',bottom:'auto',opacity:l.opacity/100,zIndex:String(z+1),fontFamily:l.font,fontWeight:l.bold?'700':'400',fontStyle:l.italic?'italic':'normal',textAlign:l.align});}
 function reveal(node,l,shown){
  const was=visible.get(l.id);visible.set(l.id,shown);
  if(!shown||(!was&&shown)){appearances.get(l.id)?.cancel();appearances.delete(l.id);}
  if(shown&&!was&&l.transition!=='none'&&node.animate){
   const end=l.opacity/100;
   const frames=l.transition==='slide'?[{opacity:0,transform:'translateY(100%)'},{opacity:end,transform:'translateY(0)'}]:[{opacity:0},{opacity:end}];
   const animation=node.animate(frames,{duration:450,easing:'ease-out',fill:'backwards'});
   appearances.set(l.id,animation);
   animation.onfinish=()=>{if(appearances.get(l.id)===animation)appearances.delete(l.id);};
  }
 }
 function reset(){for(const animation of appearances.values())animation.cancel();appearances.clear();visible.clear();}
 function drawLayers(s,force=false){
  const layers=s.layout||[];const wanted=new Set(layers.map(l=>l.id));
  for(const [id,node] of nodes)if(!wanted.has(id)){appearances.get(id)?.cancel();appearances.delete(id);node.remove();nodes.delete(id);visible.delete(id);}
  for(const [z,l] of layers.entries()){
   if(l.id==='ticker'||l.id==='logo'){
    const node=l.id==='ticker'?bar:logo;style(node,l,z);
    if(l.id==='ticker'){node.querySelector('.window').style.justifyContent=l.align==='center'?'center':l.align==='right'?'flex-end':'flex-start';}
    reveal(node,l,l.id==='ticker'?!!s.visible:!!(s.logo_visible&&s.logo));continue;
   }
   let node=nodes.get(l.id);if(!node){node=document.createElement('div');node.className='graphic-layer';stage.append(node);nodes.set(l.id,node);}
   style(node,l,z);node.hidden=!l.visible;node.dataset.kind=l.kind;node.dataset.target=l.text;node.dataset.scoreField=l.score_field||"";node.dataset.penalty=String(l.kind==="scoreboard"&&penaltyField(l.score_field));node.style.setProperty("--penalty-bg",l.fill&&l.background.toLowerCase()!=="#ad5620"?l.background:"#d50925");node.style.color=l.foreground;node.style.background=node.dataset.penalty==="true"?"transparent":l.fill||l.kind==='shape'?l.background:'transparent';node.style.fontSize=(l.size/19.2)+'cqw';
   const key=JSON.stringify([l.kind,l.text,l.image,l.speed,l.size,l.font,l.bold,l.italic,l.w,l.h,l.score_field]);
   if(node._key!==key||force){
    node._key=key;node.replaceChildren();
    if(l.kind==='image'){if(l.image){const img=document.createElement('img');img.alt='';img.src=l.image;node.append(img);}}
    else if(l.kind!=='shape'){
     const span=document.createElement('div');span.className=l.kind==='ticker'?'layer-scroll':'layer-content';span.textContent=['clock','date'].includes(l.kind)?formattedTime(l.kind):l.kind==='scene-countdown'?sceneCountdown.value(l.text):l.kind==='countdown'?countdownValue(l.text):l.kind==='scoreboard'?(Object.hasOwn(scoreValues,l.id)?scoreValues[l.id]:'—'):l.text;node.append(span);if(l.kind==='scoreboard'){if(penaltyField(l.score_field))span.className='penalty-list';scoreText(node,Object.hasOwn(scoreValues,l.id)?scoreValues[l.id]:'—');}
     if(l.kind==='ticker'&&l.text){const distance=node.clientWidth+span.scrollWidth;span.animate([{transform:'translateX('+node.clientWidth+'px)'},{transform:'translateX(-'+span.scrollWidth+'px)'}],{duration:Math.max(100,distance/(Math.max(1,l.speed*stage.clientWidth/1920))*1000),iterations:Infinity,easing:'linear'});}
    }
   }
   reveal(node,l,l.visible);
  }
 }
 drawLayers.reset=reset;
 drawLayers.updateScores=updateScores;
 drawLayers.clearPenalties=()=>{for(const node of nodes.values())if(penaltyField(node.dataset.scoreField))scoreText(node,'');};
 drawLayers.sceneActive=on=>{sceneCountdown.active(on);updateTime();};
 return drawLayers;
}
function makeTicker(stage){
 const bar=stage.querySelector('.ticker'), track=stage.querySelector('.track'), win=stage.querySelector('.window'), badge=stage.querySelector('.badge'), clock=stage.querySelector('.clock'), logo=stage.querySelector('.overlay-logo');
 const graphics=makeGraphics(stage);
 let current='',animation=null,settings=null;
 function time(){if(!settings)return;const now=new Date();clock.textContent=[settings.date?now.toLocaleDateString('fr-FR',{day:'2-digit',month:'2-digit',year:'numeric'}):'',settings.clock?now.toLocaleTimeString('fr-FR',{hour:'2-digit',minute:'2-digit'}):''].filter(Boolean).join(' · ');}
 function draw(s,force=false){
  const key=JSON.stringify(s);if(key===current&&!force)return;current=key;settings=s;
  if(animation)animation.cancel();track.replaceChildren();bar.hidden=!s.visible;
  logo.hidden=!(s.logo_visible&&s.logo);if(logo.hidden){logo.removeAttribute("src");}else{if(logo.getAttribute("src")!==s.logo)logo.src=s.logo;logo.style.width=((s.logo_size||180)/19.2)+"cqw";}
  track.classList.toggle("fixed",s.scroll===false);
  graphics(s,force);
  if(!s.visible)return;
  bar.style.setProperty('--bg',s.background);bar.style.setProperty('--accent',s.accent);bar.style.setProperty('--fg',s.foreground);bar.style.setProperty('--title-fg',s.title_foreground||s.foreground);
  bar.style.fontSize=(s.size/19.2)+'cqw';badge.textContent=s.title;clock.hidden=!(s.clock||s.date);time();
  const lines=s.text.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
  if(!lines.length)return;
  const seg=document.createElement('span');seg.className='segment';
  for(const [index,line] of lines.entries()){const t=document.createElement('span');t.textContent=line;seg.append(t);if(s.scroll!==false||index<lines.length-1){const d=document.createElement('span');d.className='diamond';d.textContent='◆';seg.append(d);}}
  track.append(seg);if(s.scroll===false){const ratio=seg.clientWidth/Math.max(1,seg.scrollWidth);bar.style.fontSize=Math.max(0.55,(s.size/19.2)*Math.min(1,ratio))+'cqw';return;}const width=seg.getBoundingClientRect().width;
  if(!width)return;
  const copies=Math.min(300,Math.ceil(win.clientWidth/width)+2);for(let i=1;i<copies;i++)track.append(seg.cloneNode(true));
  const speed=s.speed*stage.clientWidth/1920;
  animation=track.animate([{transform:'translateX(0px)'},{transform:'translateX(-'+width+'px)'}],{duration:Math.max(100,width/Math.max(1,speed)*1000),iterations:Infinity,easing:'linear'});
 }
 new ResizeObserver(()=>{if(settings)draw(settings,true)}).observe(stage);setInterval(time,1000);
 draw.replay=()=>{graphics.reset();if(settings)draw(settings,true);};
 draw.updateScores=graphics.updateScores;
 draw.clearPenalties=graphics.clearPenalties;
 draw.sceneActive=graphics.sceneActive;
 return draw;
}
"""
OVERLAY_OUTPUT = ("""<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SoundLive · Overlay OBS</title><style>html,body{margin:0;width:100%;height:100%;overflow:hidden;background:transparent}.stage{width:100%;height:100%}"""
 + OVERLAY_CSS + """</style><div class="stage">""" + OVERLAY_MARKUP + """</div><script>""" + OVERLAY_RENDER + r"""
const draw=makeTicker(document.querySelector('.stage'));let busy=false,loaded=false,pendingReplay=false,frame=0,lastReplay=-Infinity;
let obsActive=null,obsVisible=null,lastScene=null;
const countdownScene=new URLSearchParams(location.search).get('scene');
function syncSceneCountdown(){draw.sceneActive(countdownScene?lastScene===countdownScene:obsActive===true);}
function queueReplay(){
 pendingReplay=true;
 if(!loaded||document.hidden||frame||obsActive===false||obsVisible===false)return;
 frame=requestAnimationFrame(()=>{frame=0;if(!pendingReplay||document.hidden||obsActive===false||obsVisible===false)return;pendingReplay=false;
  if(performance.now()-lastReplay<120)return;
  lastReplay=performance.now();draw.replay();
 });
}
function suspendReplay(){lastReplay=-Infinity;pendingReplay=true;if(frame){cancelAnimationFrame(frame);frame=0;}}
function activeChanged(active){
 if(typeof active!=='boolean'||active===obsActive)return;obsActive=active;syncSceneCountdown();
 if(active)queueReplay();else suspendReplay();
}
function visibleChanged(visible){
 if(typeof visible!=='boolean'||visible===obsVisible)return;obsVisible=visible;
 if(!visible){suspendReplay();return;}
 if(obsActive!==false)queueReplay();
}
window.addEventListener('obsSourceActiveChanged',e=>activeChanged(e.detail?.active));
window.addEventListener('obsSourceVisibleChanged',e=>visibleChanged(e.detail?.visible));
window.addEventListener('obsSceneChanged',e=>{const name=e.detail?.name;if(typeof name!=='string'||name===lastScene)return;lastScene=name;syncSceneCountdown();if(obsActive!==false&&obsVisible!==false)queueReplay();});
if(window.obsstudio){window.obsstudio.onActiveChange=activeChanged;window.obsstudio.onVisibilityChange=visibleChanged;if(countdownScene&&typeof window.obsstudio.getCurrentScene==='function')window.obsstudio.getCurrentScene(scene=>{if(lastScene===null&&typeof scene?.name==='string'){lastScene=scene.name;syncSceneCountdown();}});}
document.addEventListener('visibilitychange',()=>{if(document.hidden)suspendReplay();else queueReplay();});
async function refresh(){if(busy)return;busy=true;try{const r=await fetch(location.pathname+'/state',{cache:'no-store'});if(r.status===404){draw({visible:false});draw.updateScores({});loaded=false;return;}if(r.ok){const state=await r.json(),scores=state.score_values;delete state.score_values;draw(state);draw.updateScores(scores);if(!loaded){loaded=true;if(pendingReplay)queueReplay();}}else if(r.status>=400&&r.status<500)draw.updateScores({});}catch(e){/* Keep last confirmed scores and exclusions during a transient outage. */}finally{busy=false;}}
refresh();setInterval(refresh,500);
</script></html>""").encode("utf-8")

OVERLAY_MANAGER = (r"""<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Gestion des overlays · SoundLive NDI</title><style>
*{box-sizing:border-box}body{margin:0;background:#171319;color:#f5f0f3;font:15px system-ui}header{padding:18px 24px;background:#231a23;border-bottom:1px solid #55404b;display:flex;gap:20px;align-items:center;flex-wrap:wrap}a{color:#ffb6c3}main{max-width:1500px;margin:auto;padding:20px;display:grid;grid-template-columns:minmax(290px,380px) minmax(0,1fr);gap:20px}article{padding:18px;background:#231c25;border:1px solid #55404b;border-radius:12px;min-width:0}h1,h2{margin:0 0 15px}label{display:block;margin:11px 0 4px}input,textarea,select,button{font:inherit;color:inherit;background:#302631;border:1px solid #775766;border-radius:6px;padding:9px}input:not([type=checkbox]),textarea,select{width:100%}textarea{resize:vertical;min-height:110px}input[type=color]{height:42px;padding:3px;cursor:pointer}button{cursor:pointer;font-weight:700}#removeGroup{background:#832037;border-color:#bf4963}#groupExisting{margin:12px 0;padding:10px;border:1px solid #55404b;border-radius:6px}#groupExisting summary{cursor:pointer;font-weight:700}#groupChoices label{margin:6px 0}#groupInfo{color:#ffcb77;font-weight:700}button:disabled{opacity:.5;cursor:default}.primary{background:#c91b3a;border-color:#e04360;font-weight:700}.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.row>*{flex:1}.colors{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.stage{width:100%;aspect-ratio:16/9;border:1px solid #70505c;background:#080808}.stage img.ndi-background{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}.small{color:#c6aeba;font-size:13px}.url{display:flex;gap:8px;margin:12px 0}.url input{min-width:0}.dirty{color:#ffcb77}#status{min-height:1.6em}.live{color:#ffa7b5;font-weight:bold}.graph-panel{margin:18px 0;padding:14px;border:1px solid #55404b;border-radius:8px}.graph-panel fieldset{margin-top:12px;border:1px solid #55404b;min-width:0}.geometry{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px}.graph-panel select[size]{height:auto}.graph-panel [hidden]{display:none!important}#draft{touch-action:none;cursor:crosshair}#draft .alignment-guide{position:absolute;z-index:101;pointer-events:none;background:#36e6ff;box-shadow:0 0 3px #000b}#draft .alignment-guide[hidden]{display:none}#draft .alignment-guide.vertical{top:0;bottom:0;width:1px}#draft .alignment-guide.horizontal{left:0;right:0;height:1px}#draft .distance-line{position:absolute;z-index:102;pointer-events:none;color:#ffd36c;filter:drop-shadow(0 1px 1px #000c)}#draft .distance-line[hidden],#draft .distance-label[hidden]{display:none}#draft .distance-line.horizontal{height:0;border-top:1px solid currentColor}#draft .distance-line.vertical{width:0;border-left:1px solid currentColor}#draft .distance-line::before,#draft .distance-line::after{content:'';position:absolute;background:currentColor}#draft .distance-line.horizontal::before,#draft .distance-line.horizontal::after{width:1px;height:7px;top:-4px}#draft .distance-line.horizontal::before{left:0}#draft .distance-line.horizontal::after{right:0}#draft .distance-line.vertical::before,#draft .distance-line.vertical::after{width:7px;height:1px;left:-4px}#draft .distance-line.vertical::before{top:0}#draft .distance-line.vertical::after{bottom:0}#draft .distance-label{position:absolute;z-index:103;pointer-events:none;transform:translate(-50%,-50%);white-space:nowrap;font:600 11px system-ui;line-height:1.3;padding:2px 4px;border:1px solid #ffd36c;border-radius:4px;background:#231a23;color:#ffd36c}.selection-box{position:absolute;z-index:100;outline:2px solid #ff8da5;pointer-events:none;box-sizing:border-box}.selection-box[hidden]{display:none}.resize-handle{position:absolute;right:0;bottom:0;width:18px;height:18px;background:#ff8da5;border:2px solid #261920;pointer-events:auto;cursor:nwse-resize}.selection-box.locked{outline-style:dashed}.selection-box.locked .resize-handle{display:none}#overlayConfirm{width:min(490px,92vw);padding:22px;border:1px solid #775766;border-radius:12px;background:#231c25;color:#f5f0f3;box-shadow:0 12px 48px #0009}#overlayConfirm::backdrop{background:#0009}#overlayConfirm h2{font-size:1.2rem;margin:0 0 12px}#overlayConfirm p{line-height:1.5;overflow-wrap:anywhere;white-space:pre-line}#overlayConfirm .row{justify-content:flex-end;margin-top:20px}#overlayConfirm .row>*{flex:0 1 auto}#overlayConfirm .row [hidden]{display:none!important}#overlayConfirmDiscard,#create,#duplicate,#remove,#removeLogo,#cancel,#addLayer,#layerFront,#layerBack,#layerCopy,#layerDelete,#layerClipboardPaste,#layerImageRemove{background:#c91b3a;border-color:#e04360;color:#fff;font-weight:700}@media(max-width:850px){main{grid-template-columns:1fr}}
""" + OVERLAY_CSS + r"""</style><header><strong>SoundLive-NDI · Habillage OBS</strong><button type="button" id="returnRegie" class="primary">← Retour à la régie</button></header><main><article><h1>Gestion des overlays</h1><label for="list">Overlay</label><select id="list"></select><div class="row"><button id="create">+ Nouveau</button><button id="duplicate">Dupliquer</button><button id="removeGroup" disabled>Supprimer le groupe</button><button id="remove">Supprimer</button></div><p id="groupInfo" hidden></p><details id="groupExisting"><summary>Regrouper des overlays existants</summary><label for="groupName">Nom du groupe</label><input id="groupName" maxlength="100"><div id="groupChoices" style="max-height:200px;overflow:auto"></div><button id="createGroup">Créer le groupe</button></details><form id="form"><fieldset id="fields" style="border:0;padding:0;margin:0"><label for="name">Nom de l'overlay</label><input id="name" maxlength="80" required><label for="title">Titre fixe</label><input id="title" maxlength="30" required><label for="text">Messages (un par ligne)</label><textarea id="text" maxlength="4000"></textarea><div class="colors"><label>Fond<input type="color" id="background"></label><label>Accent<input type="color" id="accent"></label><label>Texte du message<input type="color" id="foreground"></label><label>Texte du titre<input type="color" id="title_foreground"></label></div><label><input type="checkbox" id="scroll"> Faire défiler le texte (sinon texte fixe)</label><label>Vitesse (px/s à 1920 px)<input type="range" id="speed" min="20" max="400"><output id="speedValue"></output></label><label>Taille du texte (px)<input type="range" id="size" min="18" max="64"><output id="sizeValue"></output></label><label><input type="checkbox" id="clock"> Horloge</label><label><input type="checkbox" id="date"> Date</label><label><input type="checkbox" id="visible"> Afficher le bandeau</label><hr><h2>Logo en haut à droite</h2><label><input type="checkbox" id="logo_visible"> Afficher le logo</label><label for="logoFile">Importer une image PNG, JPEG ou WebP</label><input type="file" id="logoFile" accept="image/png,image/jpeg,image/webp"><input type="hidden" id="logo"><button type="button" id="removeLogo">Retirer le logo</button><label>Largeur du logo (px à 1920 px)<input type="range" id="logo_size" min="60" max="480"><output id="logoSizeValue"></output></label><div class="row"><button type="submit" class="primary">Valider / diffuser</button><button type="button" id="cancel">Annuler</button></div></fieldset></form><p id="status" role="status"></p><p class="small">Les modifications restent dans l'aperçu jusqu'à validation. URL OBS confidentielle : toute personne qui la possède peut lire le bandeau, mais pas le modifier.</p></article><article><h2>Préparation <span id="dirty" class="dirty"></span></h2><label for="source">Fond NDI (captures, hors diffusion OBS)</label><div class="row"><select id="source"><option value="">Aucun fond</option></select><button id="sources">Actualiser la liste</button><button id="capture">Capturer</button></div><label for="previewQuality">Qualité de l’aperçu NDI</label><select id="previewQuality"><option value="hd" selected>Haute qualité · jusqu’à 960 × 540</option><option value="standard">Standard · 240 × 135</option></select><label><input type="checkbox" id="auto"> Actualiser le fond toutes les 30 s</label><p class="small" id="ndiStatus">Sélectionne un flux détecté par un lecteur en ligne.</p><div class="row"><label><input type="checkbox" id="alignmentGuides" checked> Repères d’alignement</label><label><input type="checkbox" id="alignmentSnap" checked> Magnétisme</label><label><input type="checkbox" id="alignmentDistances" checked> Distances (px)</label></div><p class="small">Repères cyan : alignement. Cotes jaunes : distances aux calques voisins ou aux bords du cadre (1920 × 1080). Maintiens Alt pour déplacer librement, sans aides.</p><div class="stage" id="draft" tabindex="0" aria-label="Éditeur graphique : sélectionner, déplacer et redimensionner les calques"><img class="ndi-background" alt="Aperçu de la source NDI" hidden>""" + OVERLAY_MARKUP + r"""</div><section id="graphPanel" class="graph-panel"><h2>Éditeur graphique · Calques</h2><p class="small">Sélectionne un calque puis déplace-le sur l’aperçu. Tire le carré en bas à droite pour le redimensionner. Les positions sont en pixels (1920 × 1080).</p><div class="row"><select id="layerType"><option value="text">Texte</option><option value="ticker">Ticker</option><option value="shape">Rectangle</option><option value="clock">Horloge</option><option value="date">Date</option><option value="image">Image</option><option value="scoreboard">Tableau sportif</option><option value="countdown">Compte à rebours (date)</option><option value="scene-countdown">Compte à rebours (activation OBS)</option></select><button id="addLayer">+ Ajouter</button></div><label>Calques (premier plan en haut)<select id="layerList" size="5"></select></label><div class="row"><button id="layerFront">Monter ↑</button><button id="layerBack">Descendre ↓</button><button id="layerCopy">Dupliquer</button><button id="layerDelete">Supprimer</button></div><div class="row"><button id="layerClipboardCopy" type="button">Copier le calque</button><button id="layerClipboardPaste" type="button" disabled>Coller le calque</button></div><p class="small" id="layerClipboardInfo" role="status">Copie un calque puis change d’overlay pour le coller.</p><fieldset id="layerFields"><legend>Propriétés du calque</legend><label>Nom<input id="layerName" maxlength="80"></label><div class="geometry"><label>X<input type="number" id="layerX" min="0" max="1900"></label><label>Y<input type="number" id="layerY" min="0" max="1060"></label><label>Largeur<input type="number" id="layerW" min="20" max="1920"></label><label>Hauteur<input type="number" id="layerH" min="20" max="1080"></label></div><label>Opacité<input type="range" id="layerOpacity" min="0" max="100"><output id="layerOpacityValue"></output></label><div class="row"><label><input type="checkbox" id="layerVisible"> Visible</label><label><input type="checkbox" id="layerLocked"> Verrouiller la position</label></div><label>Animation d’apparition<select id="layerTransition"><option value="none">Aucune</option><option value="fade">Fondu</option><option value="slide">Glissement</option></select></label><div id="layerTypography"><label>Police<select id="layerFont"><option>Arial</option><option>Verdana</option><option>Georgia</option><option>Tahoma</option><option>monospace</option></select></label><div class="row"><label><input type="checkbox" id="layerBold"> Gras</label><label><input type="checkbox" id="layerItalic"> Italique</label></div><label>Alignement<select id="layerAlign"><option value="left">Gauche</option><option value="center">Centré</option><option value="right">Droite</option></select></label></div><div id="layerExtra"><label id="layerTextLabel">Texte<textarea id="layerText" maxlength="4000"></textarea></label><div id="layerScoreArea" hidden><label>Caméra OCR (nom de l’agent)<input id="layerScoreHost" maxlength="128" list="scoreHosts" autocomplete="off"></label><datalist id="scoreHosts"></datalist><label>Donnée<select id="layerScoreField"><option value="home">Score domicile</option><option value="away">Score extérieur</option><option value="clock">Chronomètre</option><option value="period">Période</option><option value="penalty_home">Exclusions 2 min domicile</option><option value="penalty_away">Exclusions 2 min extérieur</option></select></label><p class="small" id="scoreStatus">—</p></div><div class="colors"><label>Texte<input type="color" id="layerForeground"></label><label>Fond<input type="color" id="layerBackground"></label></div><label><input type="checkbox" id="layerFill"> Fond coloré</label><label>Taille du texte<input type="number" id="layerSize" min="12" max="180"></label><label id="layerSpeedLabel">Vitesse<input type="range" id="layerSpeed" min="20" max="400"></label></div><div id="layerImageArea" hidden><label>Image PNG, JPEG, WebP<input type="file" id="layerImage" accept="image/png,image/jpeg,image/webp"></label><button id="layerImageRemove">Retirer l’image</button></div></fieldset></section><h2 style="margin-top:20px">Diffusion validée <span class="live">· PROGRAMME</span></h2><div class="stage" id="program"><img class="ndi-background" alt="Aperçu de la source NDI" hidden>""" + OVERLAY_MARKUP + r"""</div><label for="url">URL de la source navigateur OBS (1920 × 1080, 60 FPS)</label><div class="url"><input id="url" readonly><button id="copy">Copier</button></div><p class="small">La sortie OBS est transparente hors des calques visibles. Le fond NDI sert seulement à la prévisualisation.</p></article></main><dialog id="overlayConfirm" aria-labelledby="overlayConfirmTitle" aria-describedby="overlayConfirmText"><h2 id="overlayConfirmTitle"></h2><p id="overlayConfirmText"></p><form method="dialog" class="row"><button id="overlayConfirmCancel" value="cancel" autofocus>Annuler</button><button id="overlayConfirmDiscard" value="discard" hidden>Abandonner</button><button id="overlayConfirmOk" class="primary" value="ok">Valider / diffuser</button></form></dialog><script>""" + OVERLAY_RENDER + r"""
const q=id=>document.getElementById(id);
const draft=makeTicker(q('draft')),program=makeTicker(q('program'));
const fields=['name','title','text','background','accent','foreground','title_foreground','speed','size','clock','date','visible','scroll','logo_visible','logo_size','logo'];
let rows={},selected='',baseline=null,working=false,capturing=false,previous='',sourceEpoch=0,layout=[],activeLayer='',drag=null,layerImageEpoch=0,layerClipboard=null;
function read(){const o={};for(const k of fields){const e=q(k);o[k]=e.type==='checkbox'?e.checked:e.type==='range'?Number(e.value):e.value;}o.layout=layout;return o;}
let scoreboards=Object.create(null),scoreboardFresh=Object.create(null);
function scoreFor(layers){const result=Object.create(null);for(const l of layers||[])if(l.kind==='scoreboard'){const host=(l.score_host||'').trim().toLowerCase();result[l.id]=Object.hasOwn(scoreboards,host)?(scoreboards[host][l.score_field]??'—'):'—';}return result;}
function updateScorePreviews(){draft.updateScores(scoreFor(layout));program.updateScores(scoreFor(baseline?.layout));const l=layout.find(x=>x.id===activeLayer);if(l?.kind==='scoreboard'){const host=(l.score_host||'').trim().toLowerCase(),value=scoreFor([l])[l.id];const fresh=Object.hasOwn(scoreboardFresh,host)&&scoreboardFresh[host][l.score_field]===true;q('scoreStatus').textContent=value==='—'?'Aucune valeur reçue':(fresh?'Valeur reçue : ':'Dernière valeur conservée : ')+value;}}
function edit(){if(!selected)return;const s=read();q('speedValue').textContent=s.speed;q('sizeValue').textContent=s.size;q('logoSizeValue').textContent=s.logo_size;q('speed').disabled=!s.scroll;draft(s);updateScorePreviews();outline();q('dirty').textContent=!same(s,baseline)?' · Non validé':'';}
function same(a,b){return !!b&&fields.every(k=>a[k]===b[k])&&JSON.stringify(a.layout)===JSON.stringify(b.layout);}
function changed(){return !!selected&&!same(read(),baseline);}
const draftStorageKey='soundlive.overlays.recovery.v1';
let draftOwner=null;
function forgetDraftRecovery(){try{sessionStorage.removeItem(draftStorageKey);}catch(e){}}
function rememberDraft(){
 if(draftOwner===null||leavingForSession||approvedNavigation)return;
 if(!changed()){forgetDraftRecovery();return;}
 try{sessionStorage.setItem(draftStorageKey,JSON.stringify({owner:draftOwner,id:selected,baseline,settings:read(),activeLayer}));}
 catch(e){/* Browser storage unavailable or quota exceeded: native warning still works. */}
}
function loadDraftRecovery(){
 try{
  const saved=JSON.parse(sessionStorage.getItem(draftStorageKey)||'null');
  if(!saved||saved.owner!==draftOwner||!rows[saved.id]||!saved.settings||!Array.isArray(saved.settings.layout)||same(saved.settings,rows[saved.id])){forgetDraftRecovery();return null;}
  return saved;
 }catch(e){forgetDraftRecovery();return null;}
}
function restoreDraft(saved){
 for(const k of fields){const e=q(k);if(e.type==='checkbox')e.checked=!!saved.settings[k];else e.value=saved.settings[k];}
 layout=JSON.parse(JSON.stringify(saved.settings.layout));activeLayer=layout.some(l=>l.id===saved.activeLayer)?saved.activeLayer:layout[0]?.id||'';
 syncLayers();edit();rememberDraft();
}
function status(s,tone='success'){q('status').textContent=s;if(s&&tone)window.showToast?.(tone==='error'?'Action impossible':'Gestion des overlays',tone,s);}
const confirmDialog=q('overlayConfirm');
let decisionPending=false;
async function overlayAction(title,message){if(working||decisionPending||leavingForSession)return false;decisionPending=true;try{return await overlayDecision(title,message)==='ok'&&!leavingForSession;}finally{decisionPending=false;}}
function overlayDecision(title,message,{ok='Confirmer',cancel='Annuler',discard=''}={}){
 if(confirmDialog.open||leavingForSession)return Promise.resolve('cancel');
 q('overlayConfirmTitle').textContent=title;q('overlayConfirmText').textContent=message;
 q('overlayConfirmOk').textContent=ok;q('overlayConfirmCancel').textContent=cancel;
 q('overlayConfirmDiscard').hidden=!discard;q('overlayConfirmDiscard').textContent=discard||'Abandonner';
 confirmDialog.returnValue='cancel';
 return new Promise(resolve=>{confirmDialog.addEventListener('close',()=>resolve(confirmDialog.returnValue||'cancel'),{once:true});confirmDialog.showModal();q('overlayConfirmCancel').focus();});
}
let leavingForSession=false,sessionCheckRunning=false;
function leaveForSession(path){if(leavingForSession)return;leavingForSession=true;forgetDraftRecovery();if(confirmDialog.open)confirmDialog.close('cancel');document.querySelector('main').inert=true;location.replace(path);}
async function api(path,body){
 const r=await fetch(path,body===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 const d=await r.json().catch(()=>({}));
 if(r.status===401){leaveForSession('/connexion?etat=expiree');throw Error('Session fermée.');}
 if(r.status===403&&d.code==='remote_blocked'){leaveForSession('/connexion');throw Error('Accès bloqué.');}
 if((r.status===423&&d.code==='console_locked')||(r.status===403&&d.code==='overlay_forbidden')){leaveForSession('/');throw Error(d.error||'Accès au gestionnaire indisponible.');}
 if(!r.ok)throw Error(d.error||'Erreur '+r.status);return d;
}
async function checkOverlaySession(){if(sessionCheckRunning||leavingForSession)return;sessionCheckRunning=true;try{const data=await api('/api/overlays/session');scoreboards=data.scoreboards||Object.create(null);scoreboardFresh=data.scoreboard_fresh||Object.create(null);q('scoreHosts').replaceChildren(...Object.keys(scoreboards).map(host=>new Option(host,host)));updateScorePreviews();}catch(e){scoreboardFresh=Object.create(null);if(leavingForSession)scoreboards=Object.create(null);updateScorePreviews();if(!leavingForSession)status('Vérification de session : '+e.message,'error');}finally{sessionCheckRunning=false;}}
setInterval(checkOverlaySession,1000);
window.addEventListener('focus',checkOverlaySession);
window.addEventListener('pageshow',checkOverlaySession);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)checkOverlaySession();});
function show(id){forgetDraftRecovery();logoEpoch++;layerImageEpoch++;drag=null;clearAlignmentGuides();selected=id&&rows[id]?id:'';baseline=selected?rows[selected]:null;q('list').value=selected;q('fields').disabled=!selected||working;q('remove').disabled=!selected||working;syncGroupButtons();q('url').value=selected?location.origin+'/overlay/'+selected:'';q('copy').disabled=!selected;q('duplicate').disabled=!selected;layout=baseline?JSON.parse(JSON.stringify(baseline.layout||[])):[];activeLayer=layout[0]?.id||'';syncLayers();
 if(!baseline){draft({visible:false});program({visible:false});q('dirty').textContent='';return;}
 for(const k of fields){const e=q(k);if(e.type==='checkbox')e.checked=baseline[k];else e.value=baseline[k];}
 q('logoFile').value='';syncLayerPanel();program(baseline);edit();}
function groupMembers(g){return Object.entries(rows).filter(([k,s])=>s.group_id===g);}
function syncGroupButtons(){
 const g=rows[selected]?.group_id, info=q('groupInfo');
 q('removeGroup').disabled=working||!g;info.hidden=!g;
 info.textContent=g?rows[selected].group_name+' · '+groupMembers(g).length+' overlays':'';
 q('createGroup').disabled=working||q('groupChoices').querySelectorAll('input:checked').length<2||!q('groupName').value.trim();
 q('groupChoices').querySelectorAll('input').forEach(e=>e.disabled=working);q('groupName').disabled=working;
}
function list(id){
 q('list').replaceChildren(new Option('Sélectionner un overlay',''));
 const groups=new Map(), singles=document.createElement('optgroup');singles.label='Overlays indépendants';
 q('groupChoices').replaceChildren();
 for(const [k,s] of Object.entries(rows)){
  if(s.group_id){if(!groups.has(s.group_id)){const group=document.createElement('optgroup');group.label=(s.group_name||'Groupe')+' ('+groupMembers(s.group_id).length+') · '+s.group_id.slice(0,6);groups.set(s.group_id,group);}groups.get(s.group_id).append(new Option(s.name,k));}
  else {singles.append(new Option(s.name,k));const label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.value=k;label.append(check,document.createTextNode(' '+s.name));q('groupChoices').append(label);}
 }
 for(const group of groups.values())q('list').append(group);if(singles.children.length)q('list').append(singles);
 show(id);
}
q('groupChoices').onchange=q('groupName').oninput=syncGroupButtons;
async function mutate(action,settings,extra={}){if(working||leavingForSession)return false;working=true;q('create').disabled=true;q('list').disabled=true;q('fields').disabled=true;q('remove').disabled=true;q('duplicate').disabled=true;q('graphPanel').inert=true;syncGroupButtons();
 try{const r=await api('/api/overlays',{action,id:selected,settings,...extra});rows=r.overlays;list(action==='delete'||action==='delete_group'?'':r.id);status(action==='publish'?'Modifications diffusées.':action==='create'?'Overlay créé, masqué jusqu’à validation.':action==='duplicate'?'Overlay dupliqué.':action==='group'?'Groupe créé.':action==='delete_group'?'Groupe supprimé.':'Overlay supprimé.');return true;}
 catch(e){status(e.message,'error');return false;}finally{working=false;q('create').disabled=false;q('list').disabled=false;q('fields').disabled=!selected;q('remove').disabled=!selected;q('duplicate').disabled=!selected;q('graphPanel').inert=!selected;syncGroupButtons();}}
let logoEpoch=0;
q('logoFile').onchange=async()=>{const file=q('logoFile').files[0],id=selected,epoch=++logoEpoch;if(!file)return;
 if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>10*1024*1024){status('Choisis une image PNG, JPEG ou WebP de moins de 10 Mo.','error');q('logoFile').value='';return;}
 try{const img=await createImageBitmap(file);try{const scale=Math.min(1,512/Math.max(img.width,img.height)),canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(img.width*scale));canvas.height=Math.max(1,Math.round(img.height*scale));canvas.getContext('2d').drawImage(img,0,0,canvas.width,canvas.height);let uri='';for(const quality of [.9,.75,.55,.35]){uri=canvas.toDataURL('image/webp',quality);if(uri.length<=349500)break;}if(!uri.startsWith('data:image/webp;base64,')||uri.length>349500)throw Error('Logo trop volumineux ou conversion WebP indisponible.');if(selected!==id||epoch!==logoEpoch||working)return;q('logo').value=uri;q('logo_visible').checked=true;const mainLogo=layout.find(x=>x.id==='logo');if(mainLogo&&!mainLogo.locked){mainLogo.h=clamp(mainLogo.w*img.height/img.width,20,1080-mainLogo.y);}syncLayerPanel();edit();status('Logo préparé. Valide pour le diffuser.');}finally{img.close();}}
 catch(e){if(selected===id&&epoch===logoEpoch)status(e.message,'error');}finally{if(epoch===logoEpoch)q('logoFile').value='';}};
q('removeLogo').onclick=async()=>{if(!await overlayAction('Retirer le logo ?','Le logo sera retiré du brouillon.'))return;logoEpoch++;q('logo').value='';q('logo_visible').checked=false;q('logoFile').value='';syncLayerPanel();edit();status('Logo retiré du brouillon.');};
q('form').addEventListener('input',e=>{if(e.target.id==='logo_size'){const l=layout.find(x=>x.id==='logo');if(l&&!l.locked){l.w=Number(q('logo_size').value);l.x=Math.min(l.x,1920-l.w);}}syncLayerPanel();edit();});q('form').addEventListener('submit',async e=>{e.preventDefault();if(working||decisionPending||!selected)return;decisionPending=true;try{
 const choice=await overlayDecision('Valider les modifications ?','Les modifications de « '+q('name').value+' » seront enregistrées et diffusées immédiatement dans OBS.',{ok:'Valider / diffuser',cancel:'Continuer les modifications'});
 if(choice==='ok'&&!leavingForSession)await mutate('publish',read());
 }finally{decisionPending=false;}});
let approvedNavigation=false;
async function withDraftChoice(action,{cancel='Rester sur cet overlay',message='Veux-tu les enregistrer et les diffuser avant de continuer ?'}={}){
 if(working||decisionPending||leavingForSession)return;
 decisionPending=true;
 try{
  if(changed()){
   const choice=await overlayDecision('Modifications non enregistrées','L’overlay « '+(baseline?.name||q('name').value)+' » contient des modifications non validées.\n'+message,{ok:'Valider / diffuser',discard:'Abandonner les modifications',cancel});
   if(leavingForSession||choice==='cancel')return;
   if(choice==='ok'){if(!q('form').reportValidity()||!await mutate('publish',read()))return;}
   else if(choice!=='discard')return;
  }
  if(!leavingForSession)await action();
 }finally{decisionPending=false;}
}
q('list').onchange=()=>{const id=q('list').value;q('list').value=selected;if(id!==selected)withDraftChoice(()=>show(id));};
q('cancel').onclick=async()=>{if(working||decisionPending||!changed())return;decisionPending=true;try{if(await overlayDecision('Annuler les modifications ?','Le brouillon sera abandonné. La diffusion validée ne changera pas.',{ok:'Abandonner',cancel:'Continuer les modifications'})==='ok'){show(selected);status('Modifications abandonnées.');}}finally{decisionPending=false;}};
// Browsers only allow their own generic confirmation for tab closure,
// address-bar navigation and reloads not handled by this page.
window.addEventListener('beforeunload',e=>{
 if(leavingForSession||approvedNavigation)return;
 rememberDraft();
 if(changed()||working){e.preventDefault();e.returnValue='';}
});
window.addEventListener('pagehide',rememberDraft);
document.addEventListener('visibilitychange',()=>{if(document.hidden)rememberDraft();});
function approvedReload(){
 approvedNavigation=true;forgetDraftRecovery();location.reload();
}
window.addEventListener('keydown',e=>{
 const refresh=e.key==='F5'||((e.ctrlKey||e.metaKey)&&!e.altKey&&e.key.toLowerCase()==='r');
 if(!refresh||leavingForSession)return;
 if(!confirmDialog.open&&document.activeElement?.matches('input,textarea,select'))document.activeElement.blur();
 if(!changed()&&!working&&!decisionPending)return;
 e.preventDefault();
 if(e.repeat||working||decisionPending)return;
 withDraftChoice(approvedReload,{cancel:'Continuer les modifications',message:'Veux-tu les enregistrer et les diffuser avant d’actualiser la page ?'});
},{capture:true});
q('returnRegie').onclick=()=>withDraftChoice(()=>{approvedNavigation=true;forgetDraftRecovery();location.href='/';});
q('create').onclick=async()=>{if(await overlayAction('Créer un overlay ?','Un nouvel overlay sera ajouté.'))withDraftChoice(()=>mutate('create'));};
q('duplicate').onclick=async()=>{if(selected&&await overlayAction('Dupliquer cet overlay ?','Une copie de l’overlay sera créée.'))withDraftChoice(()=>mutate('duplicate'));};
q('remove').onclick=async()=>{if(!selected||working||decisionPending)return;decisionPending=true;try{
 if(await overlayDecision('Supprimer cet overlay ?','L’overlay « '+(baseline?.name||q('name').value)+' » sera supprimé définitivement. Son URL OBS ne fonctionnera plus.'+(changed()?'\nLes modifications non enregistrées seront également perdues.':''),{ok:'Supprimer',cancel:'Annuler'})==='ok'&&!leavingForSession)await mutate('delete');
 }finally{decisionPending=false;}};
q('removeGroup').onclick=async()=>{const group_id=rows[selected]?.group_id;if(!group_id||working||decisionPending)return;decisionPending=true;try{
 const members=groupMembers(group_id);
 if(await overlayDecision('Supprimer tout le groupe ?', 'Le groupe « '+rows[selected].group_name+' » et ses '+members.length+' overlays seront supprimés définitivement :\n'+members.map(([k,s])=>s.name).join('\n')+'\nLes URL OBS correspondantes ne fonctionneront plus.'+(changed()?'\nLe brouillon sera perdu.':''),{ok:'Supprimer le groupe',cancel:'Annuler'})==='ok'&&!leavingForSession)await mutate('delete_group',null,{group_id});
 }finally{decisionPending=false;}};
q('createGroup').onclick=()=>{const name=q('groupName').value.trim(),ids=Array.from(q('groupChoices').querySelectorAll('input:checked'),e=>e.value);if(!name||ids.length<2)return;withDraftChoice(async()=>{if(await mutate('group',null,{name,ids})){q('groupName').value='';q('groupExisting').open=false;syncGroupButtons();}});};
const selectionBox=document.createElement('div');selectionBox.className='selection-box';selectionBox.hidden=true;selectionBox.innerHTML='<span class="resize-handle" aria-label="Redimensionner"></span>';q('draft').append(selectionBox);
const guideX=document.createElement('div'),guideY=document.createElement('div');
guideX.className='alignment-guide vertical';guideY.className='alignment-guide horizontal';
for(const guide of [guideX,guideY]){guide.hidden=true;guide.setAttribute('aria-hidden','true');q('draft').append(guide);}
const distanceMarks=Array.from({length:4},(_,i)=>{
 const line=document.createElement('div'),label=document.createElement('span');
 line.className='distance-line '+(i<2?'horizontal':'vertical');label.className='distance-label';
 for(const node of [line,label]){node.hidden=true;node.setAttribute('aria-hidden','true');q('draft').append(node);}
 return {line,label};
});
function clearDistanceGuides(){for(const {line,label} of distanceMarks)line.hidden=label.hidden=true;}
function clearAlignmentGuides(){guideX.hidden=guideY.hidden=true;clearDistanceGuides();}
// Measure edge-to-edge gaps to the nearest visible neighbour sharing the
// perpendicular span. If there is no such neighbour, use the video frame.
function measureLayerGaps(l,others){
 const right=l.x+l.w,bottom=l.y+l.h,midX=l.x+l.w/2,midY=l.y+l.h/2;
 const gaps=[
  {axis:'x',start:0,end:l.x,cross:midY,distance:l.x},
  {axis:'x',start:right,end:1920,cross:midY,distance:1920-right},
  {axis:'y',start:0,end:l.y,cross:midX,distance:l.y},
  {axis:'y',start:bottom,end:1080,cross:midX,distance:1080-bottom}
 ];
 function offer(i,start,end,cross){
  const distance=end-start;
  if(distance>=0&&distance<=gaps[i].distance)gaps[i]={axis:gaps[i].axis,start,end,cross,distance};
 }
 for(const o of others){
  const r=o.x+o.w,b=o.y+o.h;
  const top=Math.max(l.y,o.y),low=Math.min(bottom,b);
  if(top<low){
   if(r<=l.x)offer(0,r,l.x,(top+low)/2);
   if(o.x>=right)offer(1,right,o.x,(top+low)/2);
  }
  const left=Math.max(l.x,o.x),far=Math.min(right,r);
  if(left<far){
   if(b<=l.y)offer(2,b,l.y,(left+far)/2);
   if(o.y>=bottom)offer(3,bottom,o.y,(left+far)/2);
  }
 }
 return gaps;
}
function drawDistanceGuides(l,others){
 const stage=q('draft'),w=Math.max(1,stage.clientWidth),h=Math.max(1,stage.clientHeight);
 const bounded=(value,half,size)=>Math.max(Math.min(half,size/2),Math.min(size-Math.min(half,size/2),value));
 const occupied=[];
 for(const [i,g] of measureLayerGaps(l,others).entries()){
  const {line,label}=distanceMarks[i],horizontal=g.axis==='x';
  line.hidden=false;
  Object.assign(line.style,horizontal?{left:g.start/19.2+'%',top:g.cross/10.8+'%',width:g.distance/19.2+'%',height:'0'}:{left:g.cross/19.2+'%',top:g.start/10.8+'%',width:'0',height:g.distance/10.8+'%'});
  label.textContent=Math.round(g.distance)+' px';label.hidden=false;
  const halfW=label.offsetWidth/2+2,halfH=label.offsetHeight/2+2;
  const x=(horizontal?(g.start+g.end)/2:g.cross)*w/1920;
  const y=(horizontal?g.cross:(g.start+g.end)/2)*h/1080;
  const candidates=horizontal?[[0,-15],[0,15],[-halfW, -15],[halfW,15]]:[[halfW+5,0],[-halfW-5,0],[halfW+5,-20],[-halfW-5,20]];
  let chosen=null;
  for(const [dx,dy] of candidates){
   const cx=bounded(x+dx,halfW,w),cy=bounded(y+dy,halfH,h);
   const box={left:cx-halfW,right:cx+halfW,top:cy-halfH,bottom:cy+halfH};
   if(!occupied.some(b=>box.left<b.right&&box.right>b.left&&box.top<b.bottom&&box.bottom>b.top)){chosen={cx,cy,box};break;}
  }
  if(!chosen){label.hidden=true;continue;}
  occupied.push(chosen.box);label.style.left=chosen.cx+'px';label.style.top=chosen.cy+'px';
 }
}
function showAlignmentGuides(x,y){
 guideX.hidden=x===null;guideY.hidden=y===null;
 if(x!==null)guideX.style.left='min('+x/19.2+'%, calc(100% - 1px))';
 if(y!==null)guideY.style.top='min('+y/10.8+'%, calc(100% - 1px))';
}
q('alignmentGuides').onchange=clearAlignmentGuides;
q('alignmentSnap').onchange=clearAlignmentGuides;
q('alignmentDistances').onchange=clearAlignmentGuides;
// Choose the closest valid alignment independently for each axis.
function nearestAlignment(position,size,targets,min,max,tolerance){
 let best=null;
 for(const offset of [0,size/2,size])for(const target of targets){
  const next=Math.round(target-offset),distance=Math.abs(target-(position+offset));
  if(next<min||next>max||distance>tolerance)continue;
  if(!best||distance<best.distance)best={position:next,line:target,distance};
 }
 return best;
}
function alignMovingLayer(l,e){
 if(e.altKey){clearAlignmentGuides();return;}
 const guides=q('alignmentGuides').checked,snap=q('alignmentSnap').checked,distances=q('alignmentDistances').checked;
 if(!guides&&!snap&&!distances){clearAlignmentGuides();return;}
 const others=layout.filter(other=>other.id!==l.id&&visibleLayer(other)&&(other.id!=='logo'||!!q('logo').value));
 const xs=[0,960,1920],ys=[0,540,1080];
 for(const other of others){
  xs.push(other.x,other.x+other.w/2,other.x+other.w);
  ys.push(other.y,other.y+other.h/2,other.y+other.h);
 }
 const stage=q('draft'),radius=snap?6:1;
 const ax=nearestAlignment(l.x,l.w,xs,0,1920-l.w,radius*1920/Math.max(1,stage.clientWidth));
 const ay=nearestAlignment(l.y,l.h,ys,0,1080-l.h,radius*1080/Math.max(1,stage.clientHeight));
 if(snap){if(ax)l.x=ax.position;if(ay)l.y=ay.position;}
 if(guides)showAlignmentGuides(ax?ax.line:null,ay?ay.line:null);else guideX.hidden=guideY.hidden=true;
 if(distances)drawDistanceGuides(l,others);else clearDistanceGuides();
}
const layer=()=>layout.find(l=>l.id===activeLayer);
const builtin=l=>!!l&&(l.id==='ticker'||l.id==='logo');
const visibleLayer=l=>l.id==='ticker'?q('visible').checked:l.id==='logo'?q('logo_visible').checked:l.visible;
const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,Math.round(Number(v)||0)));
function fit(l){l.w=clamp(l.w,l.id==='logo'?60:20,l.id==='logo'?480:1920);l.h=clamp(l.h,20,1080);l.x=clamp(l.x,0,1920-l.w);l.y=clamp(l.y,0,1080-l.h);}
function outline(){const l=layer();selectionBox.hidden=!l||!selected;if(!l)return;Object.assign(selectionBox.style,{left:l.x/19.2+'%',top:l.y/10.8+'%',width:l.w/19.2+'%',height:l.h/10.8+'%'});selectionBox.classList.toggle('locked',l.locked);}
function syncLayers(){q('layerList').replaceChildren();for(const l of [...layout].reverse())q('layerList').append(new Option((l.locked?'🔒 ':'')+l.name,l.id));q('layerList').value=activeLayer;q('graphPanel').inert=!selected||working;syncLayerPanel();}
function syncLayerPanel(){const l=layer();q('logo_size').disabled=!!layout.find(x=>x.id==='logo')?.locked;q('layerFields').disabled=!l;const i=layout.indexOf(l);q('layerFront').disabled=!l||i===layout.length-1;q('layerBack').disabled=!l||i===0;q('layerDelete').disabled=!l||builtin(l);q('layerCopy').disabled=!l||builtin(l)||layout.length>=40;q('addLayer').disabled=layout.length>=40||!selected;syncLayerClipboard();if(!l){outline();return;}
 const vals={layerName:l.name,layerX:l.x,layerY:l.y,layerW:l.w,layerH:l.h,layerOpacity:l.opacity,layerTransition:l.transition,layerFont:l.font,layerAlign:l.align,layerText:l.text||'',layerScoreHost:l.score_host||'',layerScoreField:l.score_field||'home',layerForeground:l.foreground||'#ffffff',layerBackground:l.background||'#111111',layerSize:l.size||48,layerSpeed:l.speed||130};
 for(const [k,v] of Object.entries(vals))if(document.activeElement!==q(k))q(k).value=v;
 q('layerOpacityValue').textContent=l.opacity+' %';for(const [k,v] of Object.entries({layerVisible:visibleLayer(l),layerLocked:l.locked,layerBold:l.bold,layerItalic:l.italic,layerFill:l.fill}))q(k).checked=!!v;
 for(const k of ['layerX','layerY','layerW','layerH'])q(k).disabled=l.locked;
 q('layerTypography').hidden=['image','shape','legacy-logo'].includes(l.kind);q('layerExtra').hidden=builtin(l)||l.kind==='image';q('layerForeground').parentElement.hidden=l.kind==='shape';q('layerFill').parentElement.hidden=l.kind==='shape';q('layerSize').parentElement.hidden=l.kind==='shape';q('layerTextLabel').hidden=!['text','ticker','countdown','scene-countdown'].includes(l.kind);q('layerText').placeholder=l.kind==='scene-countdown'?'Durée en minutes : 15':l.kind==='countdown'?'Date ISO : 2027-01-01T20:00:00+01:00':'';q('layerScoreArea').hidden=l.kind!=='scoreboard';q('layerSpeedLabel').hidden=l.kind!=='ticker';q('layerImageArea').hidden=l.kind!=='image';outline();
}
function selectLayer(id){clearAlignmentGuides();activeLayer=id;layerImageEpoch++;q('layerImage').value='';syncLayers();}
function changeLayer(){syncLayerPanel();edit();}
q('layerList').onchange=()=>selectLayer(q('layerList').value);
q('addLayer').onclick=async()=>{if(!selected||layout.length>=40||!await overlayAction('Ajouter un calque ?','Un nouveau calque sera ajouté au brouillon.'))return;const kind=q('layerType').value,id='e'+Array.from(crypto.getRandomValues(new Uint8Array(8)),n=>n.toString(16).padStart(2,'0')).join('');const l={id,kind,name:({text:'Texte',ticker:'Ticker',shape:'Rectangle',clock:'Horloge',date:'Date',image:'Image',scoreboard:'Tableau sportif',countdown:'Compte à rebours','scene-countdown':'Compte à rebours (activation OBS)'})[kind]+' '+(layout.length-1),x:100,y:100,w:kind==='ticker'?900:kind==='image'?300:500,h:kind==='image'?240:90,opacity:100,locked:false,transition:'none',font:'Arial',bold:true,italic:false,align:'left',visible:true,fill:kind==='shape',foreground:'#ffffff',background:'#111111',size:48,speed:130,text:kind==='scene-countdown'?'15':kind==='text'||kind==='ticker'?'Votre texte':'',image:''};if(kind==='scoreboard'){l.score_host='';l.score_field='home';}layout.push(l);selectLayer(id);edit();status('Calque ajouté au brouillon : '+l.name);};
q('layerFront').onclick=async()=>{const i=layout.indexOf(layer());if(i<0||i===layout.length-1||!await overlayAction('Monter le calque ?','Modifier l’ordre des calques du brouillon.'))return;[layout[i],layout[i+1]]=[layout[i+1],layout[i]];syncLayers();edit();status('Calque avancé dans le brouillon.');};
q('layerBack').onclick=async()=>{const i=layout.indexOf(layer());if(i<=0||!await overlayAction('Descendre le calque ?','Modifier l’ordre des calques du brouillon.'))return;[layout[i],layout[i-1]]=[layout[i-1],layout[i]];syncLayers();edit();status('Calque reculé dans le brouillon.');};
q('layerCopy').onclick=async()=>{const l=layer();if(!l||builtin(l)||layout.length>=40||!await overlayAction('Dupliquer le calque ?','Une copie du calque sera ajoutée au brouillon.'))return;const id='e'+Array.from(crypto.getRandomValues(new Uint8Array(8)),n=>n.toString(16).padStart(2,'0')).join('');if(layout.reduce((sum,x)=>sum+(x.image||'').length,0)+(l.image||'').length>700000){status('Limite totale des images atteinte.','error');return;}const c={...l,id,name:l.name.slice(0,70)+' (copie)',x:l.x+20,y:l.y+20,locked:false};fit(c);layout.push(c);selectLayer(id);edit();status('Calque dupliqué dans le brouillon.');};
const clipboardFields={ticker:['title','text','background','accent','foreground','title_foreground','speed','size','clock','date','visible','scroll'],logo:['logo','logo_visible','logo_size']};
function syncLayerClipboard(){
 q('layerClipboardCopy').disabled=!selected||!layer();
 const target=layerClipboard&&layout.find(l=>l.id===layerClipboard.layer.id);
 q('layerClipboardPaste').disabled=!selected||!layerClipboard||(builtin(layerClipboard.layer)?!target||target.locked:layout.length>=40);
 q('layerClipboardInfo').textContent=layerClipboard?'Presse-papiers : '+layerClipboard.layer.name+' · '+layerClipboard.overlayName+(builtin(layerClipboard.layer)?' (remplace le calque principal correspondant)':''):'Copie un calque puis change d’overlay pour le coller.';
}
q('layerClipboardCopy').onclick=()=>{
 const l=layer();if(!selected||!l||working||decisionPending)return;
 const settings=read(),shared={};
 for(const k of clipboardFields[l.id]||[])shared[k]=settings[k];
 layerClipboard={layer:JSON.parse(JSON.stringify(l)),shared,overlayName:settings.name};
 syncLayerClipboard();status('Calque copié : '+l.name);
};
q('layerClipboardPaste').onclick=async()=>{
 if(!selected||!layerClipboard||working||decisionPending)return;
 const clip=layerClipboard,c=JSON.parse(JSON.stringify(clip.layer)),targetId=selected;
 if(builtin(c)){
  const index=layout.findIndex(l=>l.id===c.id);
  if(index<0||layout[index].locked)return;
  decisionPending=true;
  try{
   const choice=await overlayDecision('Remplacer le calque principal ?','Le calque « '+layout[index].name+' » du brouillon sera remplacé par « '+c.name+' ».',{ok:'Remplacer',cancel:'Annuler'});
   if(choice!=='ok'||leavingForSession||selected!==targetId||working)return;
   for(const [k,v] of Object.entries(clip.shared)){const el=q(k);if(el.type==='checkbox')el.checked=v;else el.value=v;}
   layout[index]=c;
   if(c.id==='logo')q('logo_size').value=c.w;
  }finally{decisionPending=false;}
 }else{
  if(!await overlayAction('Coller le calque ?','Une copie de « '+c.name+' » sera ajoutée au brouillon.')||selected!==targetId)return;
  if(layout.length>=40){status('Limite de 40 calques atteinte.','error');return;}
  if(layout.reduce((sum,l)=>sum+(l.image||'').length,0)+(c.image||'').length>700000){status('Limite totale des images atteinte.','error');return;}
  c.id='e'+Array.from(crypto.getRandomValues(new Uint8Array(8)),n=>n.toString(16).padStart(2,'0')).join('');
  layout.push(c);
 }
 selectLayer(c.id);edit();status('Calque collé dans le brouillon : '+c.name);
};
q('layerDelete').onclick=async()=>{const l=layer();if(!l||builtin(l)||!await overlayAction('Supprimer le calque ?','Le calque « '+l.name+' » sera supprimé du brouillon.'))return;layout=layout.filter(x=>x.id!==l.id);selectLayer(layout[layout.length-1]?.id||'');edit();status('Calque supprimé du brouillon.');};
q('layerName').onchange=()=>{const l=layer();if(l){l.name=q('layerName').value.trim().slice(0,80)||l.name;syncLayers();edit();}};
for(const [id,k] of Object.entries({layerX:'x',layerY:'y',layerW:'w',layerH:'h'})){q(id).onchange=()=>{const l=layer();if(!l||l.locked)return;l[k]=Number(q(id).value);fit(l);q(id).value=l[k];if(l.id==='logo')q('logo_size').value=l.w;changeLayer();};}
for(const [id,k] of Object.entries({layerOpacity:'opacity',layerSize:'size',layerSpeed:'speed',layerForeground:'foreground',layerBackground:'background',layerText:'text',layerTransition:'transition',layerFont:'font',layerAlign:'align',layerBold:'bold',layerItalic:'italic',layerFill:'fill'})){q(id).oninput=()=>{const l=layer(),e=q(id);if(!l)return;l[k]=e.type==='checkbox'?e.checked:e.type==='range'||e.type==='number'?clamp(e.value,Number(e.min),Number(e.max)):e.value;changeLayer();};}
q('layerScoreHost').oninput=()=>{const l=layer();if(l?.kind==='scoreboard'){l.score_host=q('layerScoreHost').value.trim().toLowerCase();edit();}};
q('layerScoreField').onchange=()=>{const l=layer();if(l?.kind==='scoreboard'){l.score_field=q('layerScoreField').value;edit();}};
q('layerVisible').onchange=()=>{const l=layer();if(!l)return;if(l.id==='ticker')q('visible').checked=q('layerVisible').checked;else if(l.id==='logo')q('logo_visible').checked=q('layerVisible').checked;else l.visible=q('layerVisible').checked;changeLayer();};
q('layerLocked').onchange=()=>{const l=layer();if(l){l.locked=q('layerLocked').checked;syncLayers();edit();}};
q('layerImageRemove').onclick=async()=>{const l=layer();if(l&&l.kind==='image'&&await overlayAction('Retirer l’image ?','L’image sera retirée du calque.')){layerImageEpoch++;l.image='';edit();status('Image retirée du brouillon.');}};
q('layerImage').onchange=async()=>{const l=layer(),file=q('layerImage').files[0],epoch=++layerImageEpoch;if(!l||l.kind!=='image'||!file)return;try{if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>10*1024*1024)throw Error('Image PNG, JPEG ou WebP de moins de 10 Mo requise.');const img=await createImageBitmap(file);let uri='';try{const scale=Math.min(1,768/Math.max(img.width,img.height)),canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(img.width*scale));canvas.height=Math.max(1,Math.round(img.height*scale));canvas.getContext('2d').drawImage(img,0,0,canvas.width,canvas.height);for(const quality of [.9,.75,.55,.35]){uri=canvas.toDataURL('image/webp',quality);if(uri.length<=349500)break;}}finally{img.close();}if(!uri.startsWith('data:image/webp;base64,')||uri.length>349500)throw Error('Image trop volumineuse.');if(epoch!==layerImageEpoch||working||layer()!==l)return;const total=layout.reduce((sum,x)=>sum+(x===l?uri.length:(x.image||'').length),0);if(total>700000)throw Error('Limite totale des images de cet overlay atteinte.');l.image=uri;l.visible=true;changeLayer();status('Image préparée, à valider.');}catch(e){if(epoch===layerImageEpoch)status(e.message,'error');}finally{if(epoch===layerImageEpoch)q('layerImage').value='';}};
function point(e){const stage=q('draft'),r=stage.getBoundingClientRect();return {x:(e.clientX-r.left-stage.clientLeft)*1920/Math.max(1,stage.clientWidth),y:(e.clientY-r.top-stage.clientTop)*1080/Math.max(1,stage.clientHeight)};}
q('draft').addEventListener('pointerdown',e=>{if(!selected||working||e.button!==0)return;const p=point(e),resize=e.target.classList.contains('resize-handle');let l=resize?layer():[...layout].reverse().find(x=>visibleLayer(x)&&p.x>=x.x&&p.x<=x.x+x.w&&p.y>=x.y&&p.y<=x.y+x.h);if(!l)return;selectLayer(l.id);if(l.locked)return;e.preventDefault();q('draft').setPointerCapture(e.pointerId);drag={id:l.id,pointer:e.pointerId,resize,start:p,x:l.x,y:l.y,w:l.w,h:l.h};});
q('draft').addEventListener('pointermove',e=>{if(!drag||drag.pointer!==e.pointerId)return;const l=layer();if(!l||l.id!==drag.id)return;const p=point(e),dx=p.x-drag.start.x,dy=p.y-drag.start.y;if(drag.resize){l.w=clamp(drag.w+dx,l.id==='logo'?60:20,Math.min(1920-drag.x,l.id==='logo'?480:1920));l.h=clamp(drag.h+dy,20,1080-drag.y);}else{l.x=clamp(drag.x+dx,0,1920-l.w);l.y=clamp(drag.y+dy,0,1080-l.h);alignMovingLayer(l,e);}if(l.id==='logo')q('logo_size').value=l.w;changeLayer();});
for(const event of ['pointerup','pointercancel','lostpointercapture'])q('draft').addEventListener(event,e=>{if(drag&&drag.pointer!==e.pointerId)return;drag=null;clearAlignmentGuides();});
q('draft').addEventListener('keydown',e=>{if(working||!selected)return;const l=layer(),delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];if(!l||l.locked||!delta)return;e.preventDefault();const step=e.shiftKey?10:1;l.x+=step*delta[0];l.y+=step*delta[1];fit(l);changeLayer();});
q('copy').onclick=async()=>{try{await navigator.clipboard.writeText(q('url').value);status('URL copiée.');}catch(e){q('url').select();status('Sélectionne et copie l’adresse.','error');}};
async function sources(manual=false){try{const d=await api('/api/monitoring-sources'),old=q('source').value;q('source').replaceChildren(new Option('Aucun fond',''));for(const s of d.sources)if(s.preview)q('source').append(new Option(s.name,s.name));q('source').value=old;if(q('source').value!==old)clearSource();if(manual)status('Liste des sources actualisée.');}catch(e){q('ndiStatus').textContent=e.message;status(e.message,'error');}}
function clearSource(){sourceEpoch++;previous='';for(const img of document.querySelectorAll('.stage .ndi-background')){img.hidden=true;img.removeAttribute('src');}q('ndiStatus').textContent=q('source').value?'Prêt à capturer.':'Aucun fond sélectionné.';}
q('source').onchange=()=>{clearSource();capture(false);};q('previewQuality').onchange=()=>{clearSource();capture(false);};q('sources').onclick=()=>sources(true);q('capture').onclick=()=>capture(false);
async function capture(automatic){const source=q('source').value,quality=q('previewQuality').value;if(!source||capturing)return;capturing=true;q('capture').disabled=true;const epoch=sourceEpoch;q('ndiStatus').textContent='Capture NDI en cours…';
 try{let p=await api('/api/preview',{source,quality,previous,automatic});const end=Date.now()+18000;
 while(p.state==='pending'&&Date.now()<end&&epoch===sourceEpoch){await new Promise(r=>setTimeout(r,950));p=await api('/api/preview?'+new URLSearchParams({source,quality}));}
 if(epoch!==sourceEpoch)return;if(p.state!=='ready'||!p.image)throw Error(p.error||'Capture indisponible.');
 previous=p.id;for(const img of document.querySelectorAll('.stage .ndi-background')){img.src='data:image/png;base64,'+p.image;img.hidden=false;}q('ndiStatus').textContent='Capture NDI · '+(p.width&&p.height?p.width+' × '+p.height+' px · ':'')+new Date(p.captured*1000).toLocaleTimeString('fr-FR')+(quality==='hd'&&!p.high?' · lecteur HD indisponible, qualité standard':'')+' · image fixe';if(!automatic)status('Capture NDI actualisée.');
 }catch(e){if(epoch===sourceEpoch){q('ndiStatus').textContent=e.message;if(!automatic)status(e.message,'error');}}finally{capturing=false;q('capture').disabled=false;if(epoch!==sourceEpoch&&q('source').value)capture(false);}}
setInterval(()=>{if(q('auto').checked&&!document.hidden)capture(true);},30000);
q('auto').onchange=()=>{if(q('auto').checked)capture(true);};
(async()=>{try{
 const data=await api('/api/overlays');rows=data.overlays;draftOwner=typeof data.username==='string'?data.username:null;
 const saved=draftOwner===null?null:loadDraftRecovery();
 list(saved?saved.id:Object.keys(rows)[0]);
 if(saved){
  const conflict=!same(saved.baseline,baseline);
  restoreDraft(saved);
  decisionPending=true;
  try{
   const choice=await overlayDecision('Modifications non enregistrées','Le brouillon de « '+(baseline?.name||q('name').value)+' » a été récupéré après la fermeture ou l’actualisation de la page.'+(conflict?'\nAttention : la version diffusée a changé depuis la création de ce brouillon. Une validation remplacera ces changements.':'')+'\nVeux-tu le diffuser, l’abandonner ou continuer à le modifier ?',{ok:'Valider / diffuser',discard:'Abandonner les modifications',cancel:'Continuer les modifications'});
   if(!leavingForSession&&choice==='ok'&&q('form').reportValidity())await mutate('publish',read());
   else if(!leavingForSession&&choice==='discard')show(selected);
  }finally{decisionPending=false;}
 }
 await sources();
}catch(e){status(e.message,'error');}})();
</script></html>""").encode("utf-8")



# Retour plateau : conduite indépendante, horloges pilotées par la régie.
RETURN_FILE = REMOTE_ACCESS / "retour.json"
RETURN_LOCK = threading.RLock()

def return_save(state):
    RETURN_FILE.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    tmp = RETURN_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state,ensure_ascii=False),encoding="utf-8")
    replace_preserving_permissions(tmp,RETURN_FILE)

def return_read():
    if RETURN_FILE.exists():
        state = json.loads(RETURN_FILE.read_text(encoding="utf-8"))
        # Stable IDs for conductors editing an existing rundown created in 1.4.239.
        changed = False
        for row in state["sequences"]:
            if "id" not in row:
                row["id"] = secrets.token_hex(8)
                changed = True
        if changed:
            return_save(state)
        return state
    state = {"display":secrets.token_hex(24),"control":secrets.token_hex(24),
             "title":"Retour plateau","sequences":[],"current":-1,"running":False,
             "total":0,"sequence":0,"started":None,"message":"","priority":"normal",
             "revision":0,"elapsed_total":0,"sequence_adjustments":{},"sequence_overruns":{}}
    return_save(state)
    return state

def return_public(state,admin=False,conductor=False,now=None):
    now = time.time() if now is None else now
    elapsed = max(0,now-state["started"]) if state["running"] and state["started"] is not None else 0
    data = {k:v for k,v in state.items() if k not in ("display","control","started")}
    data.update(total=state["total"]-elapsed,sequence=state["sequence"]-elapsed,server_time=now,
                elapsed_total=state.get("elapsed_total",0)+elapsed,
                sequence_adjustments=state.get("sequence_adjustments",{}),
                sequence_overruns=state.get("sequence_overruns",{}))
    if admin or conductor:
        data["display_url"] = "/retour-ecran/"+state["display"]
    if admin:
        data["control_url"] = "/retour-conduite/"+state["control"]
    return data

def return_text(value,limit,required=False):
    if not isinstance(value,str) or len(value)>limit or (required and not value.strip()):
        raise ValueError("Texte invalide.")
    return value.strip()

def return_duration(value,minimum=1,maximum=86400):
    if type(value) is not int or not minimum<=value<=maximum:
        raise ValueError("Durée invalide (en secondes).")
    return value

def return_apply(state,data,now=None,admin=False):
    now = time.time() if now is None else now
    action = data.get("action")
    if type(data.get("revision")) is not int or data["revision"]!=state["revision"]:
        raise ValueError("La conduite a changé : actualise les informations.")
    if state["running"]:
        elapsed = max(0,now-state["started"])
        state["total"] -= elapsed
        state["sequence"] -= elapsed
        state["elapsed_total"] = state.get("elapsed_total",0)+elapsed
        state["started"] = now
    seq = state["sequences"]
    adjustments = state.setdefault("sequence_adjustments", {})
    overruns = state.setdefault("sequence_overruns", {})
    if 0 <= state["current"] < len(seq) and state["sequence"] < 0:
        key = seq[state["current"]]["id"]
        overruns[key] = max(overruns.get(key, 0), -state["sequence"])
    if action=="configure":
        title = return_text(data.get("title"),100,True)
        rows = data.get("sequences")
        if not isinstance(rows,list) or len(rows)>100:
            raise ValueError("Maximum 100 séquences.")
        prepared = []
        ids = set()
        for row in rows:
            if not isinstance(row,dict):
                raise ValueError("Séquence invalide.")
            identifier = row.get("id")
            if not isinstance(identifier,str) or not re.fullmatch(r"[a-f0-9]{16}",identifier) or identifier in ids:
                raise ValueError("Identifiant de séquence invalide.")
            ids.add(identifier)
            prepared.append({"id":identifier,"title":return_text(row.get("title"),120,True),
                             "notes":return_text(row.get("notes",""),500),
                             "duration":return_duration(row.get("duration"))})
        current = state["current"]
        if 0<=current<len(seq):
            active = seq[current]
            index = next((i for i,row in enumerate(prepared) if row["id"]==active["id"]),None)
            if index is None:
                raise ValueError("Passe à une autre séquence avant de supprimer la séquence active.")
            # Keep elapsed time and manual adjustments; only planned durations change.
            state["sequence"] += prepared[index]["duration"]-active["duration"]
            state["total"] += sum(row["duration"] for row in prepared[index:])-sum(row["duration"] for row in seq[current:])
            state["current"] = index
        elif current<0:
            state["total"] += sum(row["duration"] for row in prepared)-sum(row["duration"] for row in seq)
        else:
            state["current"] = len(prepared)
        state.update(title=title,sequences=prepared,
                     sequence_adjustments={k:v for k,v in adjustments.items() if k in ids},
                     sequence_overruns={k:v for k,v in overruns.items() if k in ids})
    elif action=="start":
        if not seq:
            raise ValueError("Prépare le déroulé avant de démarrer.")
        if state["current"]==-1:
            state.update(current=0,sequence=seq[0]["duration"])
        if state["current"]>=len(seq):
            raise ValueError("Conduite terminée. Réinitialise ou reviens à une séquence.")
        state.update(running=True,started=now)
    elif action=="pause":
        state.update(running=False,started=None)
    elif action in ("next","previous","goto"):
        if not seq:
            raise ValueError("Aucune séquence.")
        index = state["current"] + (1 if action=="next" else -1) if action!="goto" else data.get("index")
        if type(index) is not int or not 0<=index<=len(seq) or (action=="goto" and index==len(seq)):
            raise ValueError("Séquence indisponible.")
        state["current"]=index
        state["sequence"]=seq[index]["duration"] if index<len(seq) else 0
        if index==len(seq):
            state.update(running=False,started=None)
    elif action=="reset":
        state.update(current=-1,running=False,started=None,total=sum(row["duration"] for row in seq),sequence=0,message="",priority="normal",elapsed_total=0,sequence_adjustments={},sequence_overruns={})
    elif action=="adjust":
        target=data.get("target")
        if target not in ("total","sequence") or (target=="sequence" and not 0<=state["current"]<len(seq)):
            raise ValueError("Chronomètre indisponible.")
        delta=return_duration(data.get("delta"),-3600,3600)
        before=state[target]
        state[target]=max(-8640000,min(8640000,before+delta))
        if target=="sequence":
            key=seq[state["current"]]["id"]
            adjustments[key]=adjustments.get(key,0)+state[target]-before
    elif action=="message":
        priority=data.get("priority","normal")
        if priority not in ("normal","urgent"):
            raise ValueError("Priorité invalide.")
        state.update(message=return_text(data.get("message"),500),priority=priority)
    elif action=="rotate":
        if not admin:
            raise ValueError("Administration uniquement.")
        target=data.get("target")
        if target not in ("display","control"):
            raise ValueError("Lien invalide.")
        state[target]=secrets.token_hex(24)
    else:
        raise ValueError("Action invalide.")
    state["revision"]+=1
    return state

RETURN_STYLE = r"""
*{box-sizing:border-box}html,body{margin:0;width:100%;height:100%;font-family:system-ui,sans-serif;background:#101014;color:#fff}
.plateau{width:100%;height:100%;display:grid;grid-template-rows:16% minmax(0,1fr);gap:1%;padding:1%;overflow:hidden;container-type:size}
.announcement{display:flex;align-items:center;justify-content:center;text-align:center;background:#25242b;border-radius:8px;padding:0 2%;font-weight:750;font-size:3.3cqw;line-height:1.13;white-space:pre-wrap;overflow-wrap:anywhere;overflow:hidden}
.announcement.urgent{background:#a61330;color:white}.announcement.empty{color:#999;font-size:2cqw}
.plateau-body{display:grid;grid-template-columns:25% minmax(0,1fr);gap:1%;min-height:0}
.timers{display:grid;grid-template-rows:repeat(4,minmax(0,1fr));gap:2%;min-width:0}
.timer{background:#22212a;display:flex;flex-direction:column;align-items:center;justify-content:center;border-radius:8px;min-width:0}
.timer span{font-size:1.7cqw;text-transform:uppercase;letter-spacing:.04em;color:#d4d1db;text-align:center}
.timer strong{font-size:4.1cqw;font-variant-numeric:tabular-nums;line-height:1.2;color:#fff;white-space:nowrap}
.timer strong.long{font-size:2.9cqw}
.timer strong.warning{color:#ffb13b;animation:return-blink 1s steps(1,end) infinite}
.timer strong.critical{color:#ff354c;animation:return-blink .55s steps(1,end) infinite}
.timer.clock:not(.near):not(.overdue){background:#fff}.timer.clock:not(.near):not(.overdue) span,.timer.clock:not(.near):not(.overdue) strong{color:#171319}.timer.safe{background:#183c2b}.timer.near{background:#9b581b}.timer.near span,.timer.near strong,.timer.safe span,.timer.safe strong{color:#fff}.timer.overdue{background:#a61330}.timer.overdue span,.timer.overdue strong{color:#fff}.timer.flashing{animation:timer-pulse 1s ease-in-out infinite alternate}.timer.overdue.flashing{animation:timer-red-pulse .6s ease-in-out infinite alternate}@keyframes timer-pulse{to{background:#e76b27}}@keyframes timer-red-pulse{to{background:#ef304c}}@media(prefers-reduced-motion:reduce){.timer.flashing,.timer.overdue.flashing{animation:none}}
@keyframes return-blink{0%,100%{opacity:1}50%{opacity:.15}}
@media(prefers-reduced-motion:reduce){.timer strong.warning,.timer strong.critical{animation:none}}
.rundown{background:#1b1921;border-radius:8px;padding:2%;display:flex;flex-direction:column;min-height:0;overflow:hidden}
.rundown-heading{display:flex;align-items:baseline;justify-content:space-between;gap:2%;flex:none}.rundown-heading h1{min-width:0}.life-count{font-size:1.55cqw;font-weight:700;white-space:nowrap;color:#e4dae4}.life-track{display:flex;gap:2px;height:clamp(7px,1.3cqw,20px);margin:0 0 2%;flex:none;overflow:hidden;border-radius:4px;background:#171319}.life-track span{min-width:1px;background:#514b58;border-radius:2px}.life-track span[data-state=done]{background:#419767}.life-track span[data-state=active]{background:#548fc4}.life-track span[data-state=ready],.life-track span[data-state=next]{background:#e5a041}.life-track span[data-state=late]{background:#d52b47}.life-track span[data-alert=orange]{background:#e5a041;animation:life-pulse 1s ease-in-out infinite alternate}.life-track span[data-alert=red]{background:#e42c49;animation:life-pulse .6s ease-in-out infinite alternate}@keyframes life-pulse{to{opacity:.35}}@media(prefers-reduced-motion:reduce){.life-track span[data-alert]{animation:none}}.life-manager .life-count{font-size:14px}.life-manager .life-track{height:12px;margin:8px 0 12px}.rundown h1{font-size:2.1cqw;margin:0 0 1%;color:#e4dae4;overflow-wrap:anywhere}
.rundown-list{overflow:hidden;flex:1;min-height:0;display:flex;flex-direction:column;gap:1.4%}
.rundown-list.completed{align-items:center;justify-content:center;gap:0;padding:2%;text-align:center}
.rundown-complete{width:min(94%,64cqw);max-height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:min(2.2cqw,3cqh);padding:min(3cqw,4cqh);border:1px solid #70e1a166;border-radius:clamp(8px,1.3cqw,24px);background:radial-gradient(ellipse at 50% 0%,#246044 0%,#183b2c 46%,#142820 100%);box-shadow:0 0 3cqw #70e1a112,inset 0 1px 0 #ffffff12}
.rundown-complete-icon{display:grid;place-items:center;flex:none;width:min(9cqw,15cqh);height:min(9cqw,15cqh);border-radius:50%;border:2px solid #70e1a1;background:#70e1a119;color:#a6f5c5;box-shadow:0 0 2cqw #70e1a125}
.rundown-complete-icon svg{width:55%;height:55%;fill:none;stroke:currentColor;stroke-width:2.5;stroke-linecap:round;stroke-linejoin:round}
.rundown-complete-title{font-size:clamp(16px,min(5.3cqw,9cqh),112px);font-weight:800;line-height:1.08;letter-spacing:-.025em;color:#f5fff8;margin:0;text-wrap:balance}
.rundown-complete-subtitle{font-size:clamp(11px,min(1.9cqw,3.8cqh),38px);font-weight:500;line-height:1.25;color:#afe3c3;margin:0}
@supports not (font-size:1cqw){.rundown-complete{width:94%;gap:2vw;padding:3vw;border-radius:12px}.rundown-complete-icon{width:8vw;height:8vw}.rundown-complete-title{font-size:5vw}.rundown-complete-subtitle{font-size:1.9vw}}
.cue{background:#302d37;padding:1% 2%;border-left:.45cqw solid #77717d;border-radius:5px;flex-shrink:0;min-width:0}
.cue[data-state="active"]{background:#233447;border-color:#81b9ee}.cue[data-state="done"]{background:#183c2b;border-color:#70e1a1}.cue[data-state="ready"],.cue[data-state="next"],.cue[data-state="soon"]{background:#57351d;border-color:#ffb13b}.cue[data-state="late"]{background:#641e2b;border-color:#ff5165}.cue[data-state="soon"]{animation:cue-pulse 1s ease-in-out infinite alternate}@keyframes cue-pulse{to{background:#9b581b;border-color:#ffd093}}@media(prefers-reduced-motion:reduce){.cue[data-state="soon"]{animation:none}}
.cue .headline{display:flex;gap:2%;justify-content:space-between;font-size:2.3cqw;font-weight:700;line-height:1.18}
.cue .headline span:first-child{min-width:0;overflow-wrap:anywhere}.cue .headline span:last-child{white-space:nowrap;font-variant-numeric:tabular-nums}
.cue[data-alert=orange],.sequence-action[data-alert=orange]{animation:timer-pulse 1s ease-in-out infinite alternate;background:#9b581b;border-color:#ffb13b}.cue[data-alert=red],.sequence-action[data-alert=red]{animation:timer-red-pulse .6s ease-in-out infinite alternate;background:#a61330;border-color:#ff5165}.cue[data-alert=red] .cue-overrun,.sequence-action[data-alert=red] .sequence-overrun{color:#fff;animation:return-blink 1s steps(1,end) infinite}@media(prefers-reduced-motion:reduce){.cue[data-alert],.sequence-action[data-alert],.cue[data-alert=red] .cue-overrun,.sequence-action[data-alert=red] .sequence-overrun{animation:none}}.cue-overrun{font-size:1.6cqw;color:#ffb0bb;font-weight:750}.cue-overrun[hidden]{display:none}.cue .notes{font-size:1.6cqw;color:#e5e0e6;white-space:pre-wrap;overflow-wrap:anywhere;max-height:4.5em;overflow:hidden}
.connection{font-size:1.2cqw;color:#ffcf74;text-align:right;min-height:1.3em}
@supports not (font-size:1cqw){.announcement{font-size:3.3vw}.announcement.empty{font-size:2vw}.timer span{font-size:1.7vw}.timer strong{font-size:4.1vw}.timer strong.long{font-size:2.9vw}.rundown h1{font-size:2.1vw}.cue{border-left-width:.45vw}.cue .headline{font-size:2.3vw}.cue .notes{font-size:1.6vw}.connection{font-size:1.2vw}}
"""
RETURN_MARKUP = r"""
<div class="plateau"><div class="announcement empty" id="announcement">Aucun message</div><div class="plateau-body"><div class="timers">
<div class="timer"><span>Heure</span><strong id="wallClock">--:--:--</strong></div>
<div class="timer"><span>Temps total écoulé</span><strong id="elapsedClock">00:00:00</strong></div>
<div class="timer"><span>Temps total restant</span><strong id="totalClock">--:--:--</strong></div>
<div class="timer clock"><span>Temps séquence</span><strong id="sequenceClock">--:--:--</strong></div>
</div><div class="rundown"><div class="rundown-heading"><h1 id="showTitle">Retour plateau</h1><span class="life-count" id="lifeCount"></span></div><div class="life-track" id="lifeTrack" role="group" aria-label="Avancement des séquences"></div><div id="rundown" class="rundown-list"></div><div class="connection" id="connection">Connexion à la régie…</div></div></div></div>
"""
RETURN_RENDER = r"""
const q=id=>document.getElementById(id);
let live=null,receivedAt=0,clockOffset=0,connected=false;
function duration(value){
 const n=value<0?Math.floor(-value):Math.ceil(value),pad=v=>String(v).padStart(2,'0');
 return (value<0?'-':'')+pad(Math.floor(n/3600))+':'+pad(Math.floor(n/60)%60)+':'+pad(n%60);
}
function sequenceActionState(index,current,count,remaining){
 if(current<0&&index===0)return 'ready';
 if(index<current)return 'done';
 if(index===current)return 'active';
 if(current>=0&&current<count&&index===current+1)return remaining<0?'late':'next';
 return 'waiting';
}
function updateSequenceActions(){
 const direct=q('sequenceActions');if(!direct||!live)return;
 const elapsed=live.running?Math.max(0,(performance.now()-receivedAt)/1000):0;
 const remaining=live.sequence-elapsed;
 for(const line of direct.children){
  const index=Number(line.dataset.sequenceIndex);
  const state=sequenceActionState(index,live.current,live.sequences.length,remaining);
  line.dataset.state=state;
  line.dataset.alert=state==='active'&&remaining<=30?(remaining<0?'red':'orange'):'';
  const go=line.querySelector('.sequence-go');if(go){go.textContent=state==='done'?'Revenir':state==='active'?'En cours':'Aller';go.disabled=state==='active'||busy||!connected;}
  const badge=line.querySelector('.sequence-state');
  if(badge){
   const label=state==='done'?'Terminée':state==='active'?'En cours':state==='late'?'En retard +'+duration(Math.ceil(-remaining)):state==='ready'?'':state==='soon'||state==='next'?'Prochaine':'';
   if(badge.textContent!==label)badge.textContent=label;
   badge.hidden=!label;
  }
 }
}
function updateLife(remaining){
 const count=live.sequences.length,current=live.current,completed=Math.max(0,Math.min(current,count));
 const position=count?Math.max(0,Math.min(current+1,count)):0;
 const percent=count?Math.round(completed/count*100):0;
 const label='Séquence '+position+' / '+count+' · '+percent+' % terminées';
 const signature=JSON.stringify(live.sequences.map(row=>[row.id,row.title,row.duration]));
 for(const [countId,trackId] of [['lifeCount','lifeTrack'],['managerLifeCount','managerLifeTrack']]){
  const counter=q(countId),track=q(trackId);if(!counter||!track)continue;
  if(counter.textContent!==label)counter.textContent=label;
  if(track.dataset.signature!==signature){track.dataset.signature=signature;track.replaceChildren();live.sequences.forEach((row,i)=>{const segment=document.createElement('span');segment.style.flex=String(Math.max(1,row.duration))+' 1 0%';segment.title=(i+1)+'. '+row.title+' · '+duration(row.duration);track.append(segment);});}
  Array.from(track.children).forEach((segment,i)=>{const state=sequenceActionState(i,current,count,remaining),alert=state==='active'&&remaining<=30?(remaining<0?'red':'orange'):'';if(segment.dataset.state!==state)segment.dataset.state=state;if(segment.dataset.alert!==alert)segment.dataset.alert=alert;});
 }
}
function tick(){
 q('wallClock').textContent=new Date(Date.now()+clockOffset).toLocaleTimeString('fr-FR',{timeZone:'Europe/Paris',hour12:false});
 if(!live)return;
 const elapsed=live.running?Math.max(0,(performance.now()-receivedAt)/1000):0;
 const totalElapsed=(live.elapsed_total||0)+elapsed,totalRemaining=live.total-elapsed;
 q('elapsedClock').textContent=duration(Math.floor(totalElapsed));
 updateLife(live.sequence-elapsed);
 const plannedTotal=live.sequences.reduce((sum,row)=>sum+row.duration,0);
 for(const [id,left] of [['elapsedClock',plannedTotal-totalElapsed],['totalClock',totalRemaining]]){const card=q(id).parentElement;card.classList.toggle('safe',id==='totalClock'&&left>600);card.classList.toggle('near',left>300&&left<=600);card.classList.toggle('overdue',left<=300);card.classList.toggle('flashing',left<0);}
 const activeRow=live.sequences[live.current];
 const overrun=activeRow?Math.max(live.sequence_overruns?.[activeRow.id]||0,elapsed-live.sequence):0;
 const direct=q('sequenceActions');if(direct&&activeRow){const line=Array.from(direct.children).find(x=>x.dataset.sequenceId===activeRow.id);if(line){const badge=line.querySelector('.sequence-overrun');badge.textContent=overrun>0?'Dépassement +'+duration(Math.ceil(overrun)):'';badge.hidden=overrun<=0;}}
 updateSequenceActions();
 for(const cue of q('rundown').querySelectorAll('.cue[data-index]')){const i=Number(cue.dataset.index),row=live.sequences[i];cue.dataset.state=sequenceActionState(i,live.current,live.sequences.length,live.sequence-elapsed);cue.dataset.alert=i===live.current&&live.sequence-elapsed<=30?(live.sequence-elapsed<0?'red':'orange'):'';const extra=cue.querySelector('.cue-overrun');const over=i===live.current?overrun:(live.sequence_overruns?.[row.id]||0);const late=cue.dataset.state==='late'?Math.max(0,elapsed-live.sequence):0;extra.hidden=over<=0&&late<=0;extra.textContent=late>0?'En retard +'+duration(Math.ceil(late)):over>0?'Dépassement +'+duration(Math.ceil(over)):'';}
 for(const [id,value] of [['totalClock',live.total-elapsed],['sequenceClock',live.sequence-elapsed]]){
  const node=q(id);node.textContent=value<0?'+'+duration(Math.ceil(-value)):duration(value);node.classList.toggle('long',node.textContent.length>8);
  const started=live.current>=0&&live.current<live.sequences.length;
  node.classList.toggle('warning',false);
  node.classList.toggle('critical',false);
  const card=node.parentElement;
  if(id==='sequenceClock'){card.classList.toggle('near',started&&value>10&&value<=30);card.classList.toggle('overdue',started&&value<=10);card.classList.toggle('flashing',started&&value<=30);}

 }
}
function render(data,latency=0){
 const previous=live;live=data;receivedAt=performance.now()-latency/2;clockOffset=data.server_time*1000-Date.now()+latency/2;
 connected=true;q('connection').textContent=data.running?'EN COURS':data.current>=data.sequences.length&&data.sequences.length?'TERMINÉ':data.current<0?'EN ATTENTE':'EN PAUSE';
 if(!previous||previous.revision!==data.revision){
  const msg=q('announcement');msg.textContent=data.message||'Aucun message';msg.className='announcement '+(!data.message?'empty':data.priority==='urgent'?'urgent':'');
  q('showTitle').textContent=data.title;
  const list=q('rundown');list.replaceChildren();
  const finished=data.sequences.length>0&&data.current>=data.sequences.length;
  list.classList.toggle('completed',finished);
  if(finished){
   const panel=document.createElement('div');panel.className='rundown-complete';panel.setAttribute('role','status');
   const icon=document.createElement('div');icon.className='rundown-complete-icon';icon.setAttribute('aria-hidden','true');
   icon.innerHTML='<svg viewBox="0 0 24 24"><path d="m5 12 4 4 10-10"/></svg>';
   const title=document.createElement('div');title.className='rundown-complete-title';title.textContent='Déroulé terminé';
   const subtitle=document.createElement('p');subtitle.className='rundown-complete-subtitle';subtitle.textContent='Toutes les séquences sont terminées.';
   panel.append(icon,title,subtitle);list.append(panel);
  }else{
  const start=Math.max(0,Math.min(data.current<0?0:data.current-1,data.sequences.length-1));
  data.sequences.forEach((row,i)=>{
   if(i<start)return;
   const box=document.createElement('div');box.className='cue';box.dataset.index=String(i);box.dataset.state=sequenceActionState(i,data.current,data.sequences.length,data.sequence);
   const title=document.createElement('div');title.className='headline';
   const label=document.createElement('span');label.textContent=(i+1)+'. '+row.title+(data.current<0?'':i<data.current?' · TERMINÉE':i===data.current?' · EN COURS':i===data.current+1?' · SUIVANT':'');
   const time=document.createElement('span');time.textContent=duration(row.duration);title.append(label,time);box.append(title);const extra=document.createElement('div');extra.className='cue-overrun';extra.hidden=true;box.append(extra);
   if(row.notes){const notes=document.createElement('div');notes.className='notes';notes.textContent=row.notes;box.append(notes);}
   list.append(box);
  });
  if(!data.sequences.length)list.textContent='En attente du déroulé';
  }
 }
 tick();
}
setInterval(tick,100);
"""
RETURN_SCREEN = (r"""<!doctype html><html lang="fr" translate="no"><meta charset="utf-8"><meta name="google" content="notranslate"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer"><title>SoundLive-Retour · Plateau</title><style>""" + RETURN_STYLE + """</style><body>""" + RETURN_MARKUP + """<script>""" + RETURN_RENDER + r"""
let busy=false;
async function poll(){
 if(busy)return;busy=true;const start=performance.now();const controller=new AbortController();const timeout=setTimeout(()=>controller.abort(),4500);
 try{const response=await fetch(location.pathname+'/state',{cache:'no-store',signal:controller.signal});if(!response.ok)throw Error('HTTP '+response.status);render(await response.json(),performance.now()-start);}
 catch(e){connected=false;q('connection').textContent='Connexion régie interrompue · dernière conduite conservée';}
 finally{clearTimeout(timeout);busy=false;}
}
poll();setInterval(poll,500);
</script></body></html>""").encode("utf-8")
RETURN_MANAGER = (r"""<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer"><title>SoundLive-Retour · Conduite</title><style>""" + RETURN_STYLE + r"""
body{background:#171319;color:#f5f0f3;height:auto}header{padding:18px 24px;background:#231a23;border-bottom:1px solid #55404b;display:flex;gap:20px;align-items:center;flex-wrap:wrap}a{color:#ffb6c3}main{max-width:1600px;margin:auto;padding:20px;display:grid;grid-template-columns:minmax(320px,420px) minmax(0,1fr);gap:20px}article{padding:18px;background:#231c25;border:1px solid #55404b;border-radius:12px;min-width:0}h1,h2{margin:0 0 14px}h2{font-size:1.2rem}label{display:block;margin:10px 0 4px}input,textarea,select,button{font:inherit;color:inherit;background:#302631;border:1px solid #775766;border-radius:6px;padding:9px}input,textarea{width:100%}textarea{resize:vertical;min-height:60px}button{cursor:pointer}button:disabled{opacity:.45;cursor:default}.primary{background:#c91b3a;border-color:#e04360;font-weight:700}.go{background:#c91b3a;border-color:#e04360;font-weight:700}.row{display:flex;flex-wrap:wrap;gap:8px;margin:9px 0;align-items:center}.row>*{flex:1}.small{color:#c6aeba;font-size:13px}.preview{aspect-ratio:16/9;background:#080808;border:1px solid #70505c}.edit-cue{padding:10px;margin:8px 0;border:1px solid #775766;border-radius:8px}.edit-cue .row>*{min-width:0}.sequence-action{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:6px;margin:6px 0;align-items:center;padding:8px;border:1px solid #55404b;border-radius:8px}.sequence-action .seq-meta{display:flex;flex-direction:column;gap:4px;min-width:0}.sequence-action[data-state="done"]{background:#183c2b;border-color:#70e1a1}.sequence-action[data-state="active"]{background:#233447;border-color:#81b9ee}.sequence-action[data-state="ready"],.sequence-action[data-state="next"],.sequence-action[data-state="soon"]{background:#57351d;border-color:#ffb13b}.sequence-action[data-state="late"]{background:#641e2b;border-color:#ff5165}.sequence-action[data-state="soon"]{animation:sequence-pulse 1s ease-in-out infinite alternate}@keyframes sequence-pulse{to{background:#9b581b;border-color:#ffd093}}@media(prefers-reduced-motion:reduce){.sequence-action[data-state="soon"]{animation:none}}.sequence-state{font-size:.85rem;font-weight:750}.sequence-action[data-state="done"] .sequence-state{color:#a6f5c5}.sequence-action[data-state="active"] .sequence-state{color:#afd8ff}.sequence-action[data-state="ready"] .sequence-state,.sequence-action[data-state="next"] .sequence-state,.sequence-action[data-state="soon"] .sequence-state{color:#ffd093}.sequence-action[data-state="late"] .sequence-state{color:#ffb0bb}.sequence-state[hidden]{display:none}.sequence-adjustment,.sequence-overrun{color:#ff858f;font-weight:700;font-size:.85rem}.sequence-adjustment.negative{color:#9edbb8}.edit-cue{background:#2b2530;border-left:4px solid #92738f}.edit-cue[open]{border-color:#d6a5bd;background:#332a37}.edit-cue.active{border-left-color:#70e1a1}.edit-cue summary{cursor:pointer;display:flex;gap:10px;align-items:center;justify-content:space-between;font-weight:650}.edit-cue summary .cue-caption{flex:1;overflow-wrap:anywhere}.edit-cue summary .cue-time{font-size:.85rem;color:#d4c3cf}.cue-grip{cursor:grab;color:#d4c3cf;padding:4px;user-select:none}.edit-cue.drop-target{outline:2px solid #ffbdde}.danger-action,#pause,#reset,#add,#reload,#editor .row button.danger-action,#sequenceActions button:not(.sequence-edit),#discard{background:#c91b3a;border-color:#e04360;color:#fff;font-weight:700}#fullscreen,#exitFullscreen{display:inline-flex;align-items:center;gap:6px}#fullscreen[hidden],#exitFullscreen[hidden]{display:none!important}#fullscreen svg,#exitFullscreen svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.7;vertical-align:middle}#exitFullscreen{position:fixed;bottom:8px;right:8px;z-index:9;padding:6px;border-radius:8px;background:#231c25;opacity:.85}#exitFullscreen:hover{opacity:1}html:fullscreen{overflow:auto}html:fullscreen main{width:96vw;max-width:none}.edit-cue input:focus{outline:2px solid #d6a5bd}@media(max-width:600px){.sequence-action{grid-template-columns:1fr 1fr}.sequence-action .seq-meta{grid-column:1/-1}}.sequence-action.active{background:#233447;border-radius:6px}.sequence-action[data-state=active][data-alert=orange]{background:#9b581b;border-color:#ffb13b}.sequence-action[data-state=active][data-alert=red]{background:#a61330;border-color:#ff5165}#sequenceActions .sequence-action[data-state="active"] button.sequence-go{background:#233447;border-color:#81b9ee;color:#afd8ff;opacity:1}#status{min-height:1.5em;color:#ffcb77}dialog{background:#231c25;color:#fff;border:1px solid #775766;border-radius:10px;max-width:90vw}dialog::backdrop{background:#0009}@media(max-width:900px){main{grid-template-columns:1fr}}
</style><body><header><strong>SoundLive-Retour · Conduite plateau</strong><button type="button" id="fullscreen"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3H3v6m12-6h6v6M3 15v6h6m12-6v6h-6"/></svg> Plein écran</button><button type="button" class="primary" id="back">← Retour à la régie</button></header><button type="button" id="exitFullscreen" title="Quitter le plein écran (Échap)" aria-label="Quitter le plein écran (Échap)" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 9h6V3m12 6h-6V3M9 21v-6H3m12 6v-6h6"/></svg> Quitter le plein écran</button><main><article><h1>Conduite</h1><div id="status" role="status">Connexion…</div><h2>Message plateau</h2><textarea id="message" maxlength="500" placeholder="Message à envoyer au plateau"></textarea><div class="row"><select id="priority"><option value="normal">Normal</option><option value="urgent">Urgent · rouge</option></select><button class="primary" id="send">Envoyer</button><button id="clear">Effacer</button></div><hr><h2>Chronomètres et séquences</h2><div class="row"><button id="start" class="go">Démarrer / reprendre</button><button id="pause">Pause</button></div><div class="row"><button id="previous">← Précédente</button><button id="next">Suivante →</button></div><div class="row"><button id="reset">Réinitialiser la conduite</button></div><label>Ajuster le temps total</label><div class="row" id="totalAdjust"><button data-delta="-60">− 1 min</button><button data-delta="-10">− 10 s</button><button data-delta="10">+ 10 s</button><button data-delta="60">+ 1 min</button></div><label>Ajuster le temps de la séquence</label><div class="row" id="sequenceAdjust"><button data-delta="-60">− 1 min</button><button data-delta="-10">− 10 s</button><button data-delta="10">+ 10 s</button><button data-delta="60">+ 1 min</button></div><h2>Accès plateau</h2><label>Écran (lecture seule)</label><input id="displayUrl" readonly><div class="row"><button id="copyDisplay">Copier</button><button id="openDisplay">Ouvrir l’écran</button></div><div id="adminLinks" hidden><label>Conduite dédiée</label><p class="small" id="controlHint"></p><input id="controlUrl" readonly><div class="row"><button id="copyControl">Copier</button><button id="rotateControl" class="danger-action">Révoquer le lien</button></div><button id="rotateDisplay" class="danger-action">Renouveler le lien écran</button></div><p class="small">Les écrans se synchronisent sur la régie. Les dépassements apparaissent en rouge. Les séquences ne s’enchaînent pas automatiquement.</p></article><article><h2>Aperçu plateau · DIRECT</h2><div class="preview">""" + RETURN_MARKUP + r"""</div><h2 style="margin-top:20px">Séquences · actions directes</h2><div class="life-manager"><span class="life-count" id="managerLifeCount"></span><div class="life-track" id="managerLifeTrack" role="group" aria-label="Avancement des séquences"></div></div><div id="sequenceActions"></div><hr><h2>Préparation du déroulé <span id="dirty" class="small"></span></h2><label>Nom du déroulé<input id="title" maxlength="100"></label><p class="small">Durées en heures:minutes:secondes. Modifiable en direct : le temps écoulé reste acquis. La séquence active doit être conservée.</p><div id="editor"></div><div class="row"><button id="add">+ Ajouter une séquence</button><button id="save" class="primary">Enregistrer le déroulé</button><button id="reload">Annuler les modifications</button></div></article></main><dialog id="confirm"><h2>Confirmer l’action</h2><p id="confirmText"></p><form method="dialog" class="row"><button value="cancel">Annuler</button><button value="discard" id="discard" hidden>Abandonner</button><button value="ok" id="confirmOk" class="primary">Confirmer</button></form></dialog><script>""" + RETURN_RENDER + r"""
const admin=location.pathname==='/retour',endpoint=admin?'/api/retour':location.pathname+'/state';
q('back').hidden=!admin;q('adminLinks').hidden=!admin;
let busy=false,polling=false,dirty=false,editorRevision=-1,editorSignature='',editorRows=[],leaving=false;
function status(text,tone='success'){q('status').textContent=text;if(text&&tone)window.showToast?.(tone==='error'?'Action impossible':'Gestion des Retours',tone,text);}
function mark(){dirty=true;q('dirty').textContent=' · Non enregistré';}
function decision(text,{ok='Confirmer',discard=false}={}){const dialog=q('confirm');if(dialog.open)return Promise.resolve('cancel');q('confirmText').textContent=text;q('confirmOk').textContent=ok;q('discard').hidden=!discard;dialog.returnValue='cancel';return new Promise(resolve=>{dialog.addEventListener('close',()=>resolve(dialog.returnValue||'cancel'),{once:true});dialog.showModal();dialog.querySelector('[value=cancel]').focus();});}
async function confirmAction(text){return await decision(text)==='ok';}
const full=q('fullscreen'),exitFull=q('exitFullscreen');function syncFullscreen(){full.hidden=!!document.fullscreenElement;exitFull.hidden=!document.fullscreenElement;}full.disabled=!document.fullscreenEnabled||!document.documentElement.requestFullscreen;if(full.disabled)full.title='Plein écran indisponible dans ce navigateur';full.onclick=async()=>{try{await document.documentElement.requestFullscreen();}catch(e){status('Plein écran indisponible : '+e.message,'error');}};exitFull.onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();}catch(e){status(e.message,'error');}};document.addEventListener('fullscreenchange',syncFullscreen);syncFullscreen();
function parseDuration(text){const p=text.trim().split(':');if(p.length!==3||p.some(x=>!/^\d+$/.test(x))||+p[1]>59||+p[2]>59)return NaN;return +p[0]*3600+ +p[1]*60+ +p[2];}
function fillEditor(data){editorRows=data.sequences.map(x=>({...x,durationText:duration(x.duration)}));q('title').value=data.title;editorRevision=data.revision;editorSignature=JSON.stringify([data.title,data.sequences]);dirty=false;q('dirty').textContent='';drawEditor();}
function drawEditor(){
 const editor=q('editor'),opened=new Set([...editor.querySelectorAll('details[open]')].map(x=>x.dataset.sequenceId));editor.replaceChildren();
 let dragged=null;
 editorRows.forEach((row,i)=>{
  const box=document.createElement('details');box.className='edit-cue';box.dataset.sequenceId=row.id;box.open=opened.has(row.id);box.classList.toggle('active',live?.sequences[live.current]?.id===row.id);
  const summary=document.createElement('summary'),grip=document.createElement('span'),caption=document.createElement('span'),cueTime=document.createElement('span');
  grip.className='cue-grip';grip.textContent='⠿';grip.title='Glisser pour déplacer';grip.draggable=true;grip.onclick=e=>e.preventDefault();
  caption.className='cue-caption';caption.textContent=(i+1)+'. '+row.title;cueTime.className='cue-time';cueTime.textContent=row.durationText;summary.append(grip,caption,cueTime);box.append(summary);
  grip.ondragstart=e=>{dragged=row.id;e.dataTransfer.setData('text/plain',row.id);e.dataTransfer.effectAllowed='move';};
  grip.ondragend=()=>{dragged=null;for(const item of editor.children)item.classList.remove('drop-target');};
  box.ondragover=e=>{if(dragged&&dragged!==row.id){e.preventDefault();e.dataTransfer.dropEffect='move';box.classList.add('drop-target');}};
  box.ondragleave=e=>{if(!box.contains(e.relatedTarget))box.classList.remove('drop-target');};
  box.ondrop=e=>{if(!dragged)return;e.preventDefault();box.classList.remove('drop-target');const from=editorRows.findIndex(x=>x.id===dragged),to=editorRows.findIndex(x=>x.id===row.id);if(from<0||to<0||from===to)return;const [moved]=editorRows.splice(from,1);editorRows.splice(to,0,moved);dragged=null;mark();drawEditor();status('Séquence déplacée dans le brouillon.');};
  for(const [key,caption,limit] of [['title','Séquence '+(i+1),120],['durationText','Durée HH:MM:SS',8],['notes','Informations plateau',500]]){
   const label=document.createElement('label');label.textContent=caption;const input=document.createElement(key==='notes'?'textarea':'input');input.maxLength=limit;input.value=row[key];input.oninput=()=>{row[key]=input.value;caption.textContent=(i+1)+'. '+row.title;cueTime.textContent=row.durationText;mark();};label.append(input);box.append(label);
  }
  const actions=document.createElement('div');actions.className='row';
  for(const [caption,offset] of [['Monter ↑',-1],['Descendre ↓',1],['Supprimer',0]]){
   const b=document.createElement('button');b.textContent=caption;if(!offset)b.classList.add('danger-action');b.disabled=offset!==0&&(i+offset<0||i+offset>=editorRows.length);b.onclick=async()=>{if(offset){if(!await confirmAction('Déplacer « '+row.title+' » ?'))return;[editorRows[i],editorRows[i+offset]]=[editorRows[i+offset],editorRows[i]];}else{if(live?.sequences[live.current]?.id===row.id){status('Passe à une autre séquence avant de supprimer la séquence active.','error');return;}if(!await confirmAction('Supprimer « '+row.title+' » du brouillon ?'))return;editorRows.splice(i,1);}mark();drawEditor();status(offset?'Séquence déplacée dans le brouillon.':'Séquence supprimée du brouillon.');};actions.append(b);
  }box.append(actions);editor.append(box);
 });
 updateButtons();
}
function updateButtons(){
 const has=!!live,seq=has?live.sequences.length:0,current=has?live.current:-1;
 for(const id of ['send','clear','reset'])q(id).disabled=!has||busy||!connected;
 q('start').disabled=!has||busy||!connected||!seq||live.running||current>=seq;
 q('pause').disabled=!has||busy||!connected||!live.running;
 q('previous').disabled=!has||busy||!connected||current<=0;
 q('next').disabled=!has||busy||!connected||!seq||current>=seq;
 const editable=has&&!busy&&connected;
 q('editor').inert=!editable;q('title').disabled=!editable;q('add').disabled=!editable||editorRows.length>=100;q('save').disabled=!editable||!dirty;q('reload').disabled=!has||!dirty||busy;
 for(const b of q('totalAdjust').querySelectorAll('button'))b.disabled=!has||!connected||busy;
 for(const b of q('sequenceAdjust').querySelectorAll('button'))b.disabled=!has||!connected||busy||current<0||current>=seq;
 for(const b of q('sequenceActions').querySelectorAll('button'))b.disabled=!has||!connected||busy||(b.classList.contains('sequence-go')&&Number(b.closest('.sequence-action').dataset.sequenceIndex)===current);
 if(admin){q('rotateControl').disabled=!has||busy||!connected;q('rotateDisplay').disabled=!has||busy||!connected;}
}
function update(data,latency=0){
 const changed=!live||live.revision!==data.revision;render(data,latency);
 q('displayUrl').value=(data.access_origin||location.origin)+data.display_url;
 if(admin){q('controlUrl').value=(data.control_available?(data.access_origin||location.origin):location.origin)+data.control_url;q('controlHint').textContent=data.control_available?'Lien confidentiel donnant le droit de pilotage.':'Accès web distant désactivé : active-le pour une conduite depuis un autre poste.';}
 if(!dirty&&editorSignature!==JSON.stringify([data.title,data.sequences]))fillEditor(data);
 if(changed){
  for(const item of q('editor').children)item.classList.toggle('active',data.sequences[data.current]?.id===item.dataset.sequenceId);
  const box=q('sequenceActions');box.replaceChildren();data.sequences.forEach((row,index)=>{
   const line=document.createElement('div');line.className='sequence-action '+(index===data.current?'active':'');line.dataset.sequenceId=row.id;line.dataset.sequenceIndex=String(index);
   const meta=document.createElement('div');meta.className='seq-meta';const text=document.createElement('span');text.textContent=(index+1)+'. '+row.title+' · '+duration(row.duration);const stateBadge=document.createElement('span');stateBadge.className='sequence-state';stateBadge.hidden=true;meta.append(text,stateBadge);
   const adjust=data.sequence_adjustments?.[row.id]||0;if(adjust){const badge=document.createElement('span');badge.className='sequence-adjustment'+(adjust<0?' negative':'');badge.textContent='Ajustement '+(adjust>0?'+':'−')+duration(Math.abs(adjust));meta.append(badge);}
   const over=data.sequence_overruns?.[row.id]||0,overBadge=document.createElement('span');overBadge.className='sequence-overrun';overBadge.textContent=over>0?'Dépassement +'+duration(Math.ceil(over)):'';overBadge.hidden=over<=0;meta.append(overBadge);
   const button=document.createElement('button');button.className='sequence-go';button.textContent='Aller';button.onclick=async()=>{if(await confirmAction('Passer à « '+row.title+' » ?'))command('goto',{index});};
   const editButton=document.createElement('button');editButton.className='sequence-edit';editButton.textContent='Modifier';editButton.onclick=()=>{const target=Array.from(q('editor').children).find(x=>x.dataset.sequenceId===row.id);if(!target){status('Séquence absente du brouillon.','error');return;}target.open=true;target.scrollIntoView({behavior:'smooth',block:'center'});target.querySelector('input')?.focus({preventScroll:true});};line.append(meta,button,editButton);box.append(line);
  });
 }updateSequenceActions();updateButtons();
}
async function poll(){
 if(busy||polling)return;polling=true;const start=performance.now();
 try{const response=await fetch(endpoint,{cache:'no-store',signal:AbortSignal.timeout(4500)});if(!response.ok)throw Error('HTTP '+response.status);const data=await response.json();if(!busy&&(!live||data.revision>=live.revision))update(data,performance.now()-start);if(q('status').textContent==='Connexion…')status('Régie connectée',null);else if(q('status').textContent.startsWith('Connexion interrompue'))status('Régie reconnectée.');}
 catch(e){connected=false;q('connection').textContent='Connexion interrompue';status('Connexion interrompue : '+e.message,'error');updateButtons();}
 finally{polling=false;}
}
async function command(action,extra={}){
 if(!live||busy||!connected)return false;
 
 busy=true;updateButtons();
 try{
  const response=await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,revision:live.revision,...extra}),signal:AbortSignal.timeout(8000)});
  const data=await response.json();if(!response.ok)throw Error(data.error||'HTTP '+response.status);
  if(action==='configure')dirty=false;update(data);if(action==='configure')fillEditor(data);const messages={configure:'Déroulé enregistré et diffusé.',start:'Chronomètres démarrés.',pause:'Chronomètres en pause.',next:'Séquence suivante activée.',previous:'Séquence précédente activée.',goto:'Séquence activée.',reset:'Conduite réinitialisée.',adjust:'Chronomètre '+(extra.target==='total'?'total':'séquence')+' ajusté.',message:extra.message?'Message diffusé.':'Message effacé.',rotate:'Lien renouvelé.'};status(messages[action]||'Action enregistrée.');return true;
 }catch(e){status(e.message,'error');return false;}finally{busy=false;updateButtons();poll();}
}
q('title').oninput=()=>{mark();updateButtons();};q('editor').addEventListener('input',updateButtons);
q('add').onclick=async()=>{if(!await confirmAction('Ajouter une séquence au brouillon ?'))return;editorRows.push({id:Array.from(crypto.getRandomValues(new Uint8Array(8)),n=>n.toString(16).padStart(2,'0')).join(''),title:'Nouvelle séquence',durationText:'00:05:00',notes:''});mark();drawEditor();const last=q('editor').lastElementChild;if(last){last.open=true;last.scrollIntoView({behavior:'smooth',block:'center'});last.querySelector('input')?.focus({preventScroll:true});}status('Séquence ajoutée au brouillon.');};
async function saveDraft(){const sequences=editorRows.map(row=>({id:row.id,title:row.title,notes:row.notes,duration:parseDuration(row.durationText)}));if(sequences.some(row=>!Number.isInteger(row.duration)||row.duration<1||row.duration>86400)){status('Vérifie les durées HH:MM:SS.','error');return false;}if(editorSignature!==JSON.stringify([live.title,live.sequences])){status('Le déroulé a changé sur une autre console. Annule tes modifications avant de reprendre.','error');return false;}return command('configure',{title:q('title').value,sequences});}
q('save').onclick=async()=>{if(await confirmAction('Enregistrer et diffuser le nouveau déroulé ?'))await saveDraft();};
async function leave(action){if(busy)return;if(dirty){const choice=await decision('Le déroulé contient des modifications non enregistrées. Les enregistrer avant de quitter ?', {ok:'Enregistrer / diffuser',discard:true});if(choice==='cancel')return;if(choice==='ok'&&!await saveDraft())return;}leaving=true;action();}
q('back').onclick=()=>leave(()=>location.href='/');
window.addEventListener('keydown',e=>{if((e.key==='F5'||((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='r'))&&dirty){e.preventDefault();if(!e.repeat)leave(()=>location.reload());}},{capture:true});
q('reload').onclick=async()=>{if(await confirmAction('Abandonner les modifications du déroulé ?')){fillEditor(live);status('Modifications abandonnées.');}};
q('send').onclick=async()=>{if(await confirmAction('Diffuser ce message sur les écrans plateau ?'))command('message',{message:q('message').value,priority:q('priority').value});};
q('clear').onclick=async()=>{if(await confirmAction('Effacer le message actuellement diffusé ?')&&await command('message',{message:'',priority:'normal'}))q('message').value='';};
for(const [action,label] of [['start','Démarrer / reprendre les chronomètres'],['pause','Mettre les chronomètres en pause'],['next','Passer à la séquence suivante'],['previous','Revenir à la séquence précédente']])q(action).onclick=async()=>{if(await confirmAction(label+' ?'))command(action);};
q('reset').onclick=async()=>{if(await confirmAction('Réinitialiser les chronomètres et revenir au début ?'))command('reset');};
for(const target of ['total','sequence'])q(target+'Adjust').onclick=async e=>{if(!e.target.dataset.delta)return;const delta=Number(e.target.dataset.delta);if(await confirmAction('Ajuster le temps '+(target==='total'?'total':'de la séquence')+' de '+(delta>0?'+':'−')+Math.abs(delta)+' s ?'))command('adjust',{target,delta});};
async function copy(id){try{await navigator.clipboard.writeText(q(id).value);status('Lien copié.');}catch(e){q(id).select();status('Copie le lien sélectionné.','error');}}
q('copyDisplay').onclick=()=>copy('displayUrl');q('copyControl').onclick=()=>copy('controlUrl');
q('openDisplay').onclick=()=>{if(live)window.open(q('displayUrl').value,'_blank','noopener,noreferrer');};
for(const [id,target] of [['rotateControl','control'],['rotateDisplay','display']])q(id).onclick=async()=>{if(await confirmAction('Révoquer le lien existant ? Les appareils utilisant ce lien seront déconnectés.'))command('rotate',{target});};
window.addEventListener('beforeunload',e=>{if(dirty&&!leaving){e.preventDefault();e.returnValue='';}});
poll();setInterval(poll,500);
</script></body></html>""").encode("utf-8")


def personal_directory(owner):
    if not isinstance(owner, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", owner):
        raise ValueError("Utilisateur invalide.")
    return PERSONAL_ROOT / sha256(owner.encode("utf-8")).hexdigest()

def personal_catalog(owner):
    directory = personal_directory(owner)
    path = directory / "catalog.json"
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("owner") != owner:
            raise ValueError("Espace média invalide.")
        return directory, data
    return directory, {"owner":owner,"folders":{"general":{"name":"Général","items":[]}}}

def save_personal(directory, data):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = directory / "catalog.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    replace_preserving_permissions(tmp, directory / "catalog.json")

def personal_copy_prefix(owner):
    return "personal-" + sha256(owner.encode("utf-8")).hexdigest()[:32] + "-"

PERSONAL_MEDIA_PAGE = """<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Médias personnels · SoundLive NDI</title><style>__SHARED_STYLE__</style><header><span class="mark"></span><strong>SoundLive-NDI</strong><span id="count"></span><span class="connected-user">Connecté : <strong>__CONNECTED_USER__</strong></span><a href="/">Retour à la régie</a></header><main><div class="heading"><h1>Médias personnels</h1></div><article><label>Utilisateur<select id="owner"></select></label><label>Dossier<select id="folder"></select></label><div class="actions"><button id="create">Créer un dossier</button><button id="rename">Renommer le dossier</button><button id="remove">Supprimer le dossier</button></div><label>Images et vidéos<input type="file" id="files" multiple accept=".jpg,.jpeg,.png,.mp4,.m4v,.mov,.webm,.mkv"></label><button class="primary" id="upload">Déposer les fichiers</button><p id="message" role="status"></p><div id="items"></div><label>Écran de destination<select id="screen"></select></label><button class="primary" id="play">Diffuser ce dossier</button><p class="small">La diffusion transfère une copie du dossier vers le lecteur.</p></article></main><script>
const q=id=>document.getElementById(id);let state,busy=false;
async function api(path,data,raw=false){const r=await fetch(path,data===undefined?{}:{method:"POST",headers:{"Content-Type":raw?"application/octet-stream":"application/json"},body:raw?data:JSON.stringify(data)});if(r.status===401){location.href="/connexion";throw Error("Session expirée")}const v=await r.json();if(!r.ok)throw Error(v.error||r.status);return v}
const query=(extra={})=>new URLSearchParams({owner:q("owner").value,folder:q("folder").value,...extra});
const act=(action,extra={})=>api("/api/personal-media",{owner:q("owner").value,folder:q("folder").value,action,...extra});
const message=(text,error=false)=>{q("message").textContent=text;window.showToast?.(error?"Action impossible":"Médias personnels",error?"error":"success",text)};
const run=f=>async()=>{if(busy)return;busy=true;const controls=[...document.querySelectorAll("button,select,input")];controls.forEach(x=>x.disabled=true);try{q("message").textContent="Traitement en cours…";const result=await f();if(result!==false){await load();message("Modifications enregistrées.")}else q("message").textContent=""}catch(e){message(e.message,true)}finally{busy=false;controls.forEach(x=>x.disabled=false)}};
function options(node,items,previous){node.replaceChildren(...items.map(([v,n])=>new Option(n,v)));if(items.some(x=>x[0]===previous))node.value=previous}
async function load(){const owner=q("owner").value,folder=q("folder").value,screen=q("screen").value;state=await api("/api/personal-media?"+new URLSearchParams({owner}));options(q("owner"),state.owners.map(x=>[x,x]),state.owner);options(q("folder"),Object.entries(state.folders).map(([id,f])=>[id,f.name]),folder);options(q("screen"),Object.entries(state.screens),screen);draw()}
function draw(){const box=q("items");box.replaceChildren();for(const item of state.folders[q("folder").value]?.items||[]){const row=document.createElement("div");row.className="row";const name=document.createElement("a");name.textContent=item.name;name.href="/api/personal-media/file?"+query({file:item.id});name.target="_blank";name.rel="noopener";const rename=document.createElement("button"),remove=document.createElement("button");rename.textContent="Renommer";remove.textContent="Supprimer";rename.onclick=run(async()=>{const n=prompt("Nouveau nom",item.name);if(!n)return false;await act("rename-file",{file:item.id,name:n})});remove.onclick=run(async()=>{if(!confirm("Supprimer "+item.name+" ?"))return false;await act("remove-file",{file:item.id})});row.append(name,rename,remove);box.append(row)}}
q("owner").onchange=()=>load().catch(e=>message(e.message,true));q("folder").onchange=draw;
q("create").onclick=run(async()=>{const name=prompt("Nom du dossier");if(!name)return false;await act("create",{name})});q("rename").onclick=run(async()=>{const name=prompt("Nouveau nom",state.folders[q("folder").value]?.name);if(!name)return false;await act("rename",{name})});q("remove").onclick=run(async()=>{if(!confirm("Supprimer le dossier et ses fichiers ?"))return false;await act("remove-folder")});
q("upload").onclick=run(async()=>{if(!q("files").files.length)return false;for(const file of q("files").files){q("message").textContent="Envoi : "+file.name;await api("/api/personal-media/upload?"+query({name:file.name}),file,true)}q("files").value=""});
q("play").onclick=run(async()=>{if(!q("screen").value)throw Error("Aucun écran autorisé.");await act("play",{screen:q("screen").value})});load().catch(e=>message(e.message,true));
</script></html>"""
SHARED_ACTION_DIALOG = """<style>#sl-action[data-state="success"] .dialog-heading svg{background:#20362a;color:var(--green)}#sl-action .dialog-heading path{display:none}#sl-action[data-state="confirm"] .icon-confirm,#sl-action[data-state="success"] .icon-success,#sl-action[data-state="error"] .icon-error{display:inline}</style><dialog id="sl-action" aria-labelledby="sl-title" aria-describedby="sl-detail">
  <form class="dialog-body" method="dialog">
    <div class="dialog-heading">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path class="icon-confirm" d="M12 3 2.8 20h18.4L12 3Z M12 9v4 m0 3h.01"/>
        <path class="icon-busy" d="M21 12a9 9 0 1 1-9-9"/>
        <path class="icon-success" d="m5 12 4 4L19 6"/>
        <path class="icon-error" d="M6 6l12 12M18 6 6 18"/>
      </svg>
      <h2 id="sl-title"></h2>
    </div>
    <p id="sl-detail" role="status"></p>
    <label id="sl-field" hidden>Nom<input id="sl-value" maxlength="180" autocomplete="off"></label>
    <div class="actions">
      <button id="sl-cancel" name="cancel" value="cancel" autofocus>Annuler</button>
      <button value="accept" class="primary" id="sl-accept"></button>
    </div>
  </form>
</dialog><script>{
 const d=document.getElementById("sl-action"),form=d.querySelector("form"),title=d.querySelector("#sl-title"),detail=d.querySelector("#sl-detail"),field=d.querySelector("#sl-field"),input=d.querySelector("#sl-value"),accept=d.querySelector("#sl-accept"),cancel=d.querySelector("#sl-cancel");
 let queue=Promise.resolve();
 function show(t,message,mode,value,actionKind=""){const task=()=>new Promise(resolve=>{d.dataset.state=mode;d.dataset.actionKind=actionKind;title.textContent=t;detail.textContent=message||"";field.hidden=value===undefined;input.required=value!==undefined;input.value=value??"";accept.textContent=mode==="confirm"?(value===undefined?"Confirmer":"Enregistrer"):"Fermer";cancel.hidden=mode!=="confirm";d.returnValue="cancel";d.addEventListener("close",()=>resolve(d.returnValue==="accept"?(value===undefined?true:input.value.trim()):null),{once:true});d.showModal();if(value!==undefined){input.focus();input.select()}else if(mode!=="confirm")accept.focus();else cancel.focus()});const next=queue.then(task);queue=next.catch(()=>{});return next}
 cancel.type="button";cancel.onclick=()=>d.close("cancel");d.addEventListener("close",()=>{if(!d.open)delete d.dataset.actionKind});
 window.slConfirm=(message,title="Confirmation",actionKind="")=>show(title,message,"confirm",undefined,actionKind);
 window.slPrompt=(message,value="")=>show(message,"Renseigne le nom souhaité.","confirm",value);
 window.slResult=(message,error=false)=>{const notify=typeof showToast==="function"?showToast:window.showToast;notify(error?"Action impossible":"Action effectuée",error?"error":"success",message)};
}</script>"""
PERSONAL_MEDIA_DIALOG = """<dialog id="personal-media-dialog" aria-labelledby="pm-title" style="width:min(920px,94vw)"><div class="dialog-body"><div class="media-heading"><h2 id="pm-title">Images et vidéos · Médias personnels</h2></div><label id="pm-owner-label">Utilisateur<select id="pm-owner"></select></label><section id="pm-owner-section" hidden><h3>Utilisateurs · stockage des médias</h3><div class="media-disks" id="pm-owner-cards"></div></section><div class="media-disks" id="pm-disks"></div><section><h3>Diffusion actuelle par écran</h3><div class="media-output-cards" id="pm-outputs"></div></section><h3>Bibliothèque de médias</h3><label>Dossier<select id="pm-folder"></select></label><div class="actions"><button id="pm-create">Créer un nouveau dossier</button><button id="pm-rename">Renommer le dossier</button><button id="pm-empty">Vider le dossier en cours</button><button id="pm-remove" class="remove">Supprimer le dossier</button></div><label>Écran de destination<select id="pm-screen"></select></label><div class="actions"><button class="primary" id="pm-play">Lancer ce dossier</button><button id="pm-ndi">Revenir à la diffusion NDI</button></div><div class="actions"><label>Durée des images (s)<input id="pm-images" type="number" min="1" max="3600" value="10"></label><label>Durée max. des vidéos (s)<input id="pm-videos" type="number" min="0" max="3600" value="0"></label><button id="pm-timing" style="padding:6px 12px;align-self:flex-end;min-height:0">Enregistrer les durées</button></div><p class="small">0 = lire la vidéo jusqu’à la fin.</p><div class="media-grid"><div><label>Images et vidéos<input type="file" id="pm-files" multiple accept=".jpg,.jpeg,.png,.mp4,.m4v,.mov,.webm,.mkv"></label><button id="pm-upload">Envoyer les fichiers</button><div class="media-progress" id="pm-progress" hidden><span id="pm-progress-text" class="small"></span><progress max="100" value="0"></progress></div><div class="media-bulk"><label class="check"><input type="checkbox" id="pm-all"> Tout sélectionner</label><button class="button-red" id="pm-bulk-remove">Supprimer</button></div><ol class="media-list" id="pm-items"></ol></div><section class="media-preview"><p id="pm-hint" class="small">Choisis un fichier pour l’afficher.</p><div id="pm-player"></div><div id="pm-file-actions" hidden><div class="action-row"><a class="media-download" id="pm-download" download>Télécharger</a><button id="pm-file-rename">Renommer</button><button id="pm-file-remove" class="button-red">Supprimer</button></div><label>Déplacer vers<select id="pm-move"></select></label><button id="pm-move-go">Déplacer</button></div></section></div><p id="pm-message" role="status" class="small"></p><div class="actions"><button class="primary" id="pm-close">Fermer</button></div></div></dialog><script>{
const dialog=document.getElementById("personal-media-dialog"),q=id=>document.getElementById("pm-"+id);let state,busy=false,selected="",checked=new Set();
async function api(path,data){const r=await fetch(path,data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});if(r.status===401){location.href="/connexion";throw Error("Session expirée")}const v=await r.json();if(!r.ok)throw Error(v.error||r.status);return v}
const query=(extra={})=>new URLSearchParams({owner:q("owner").value,folder:q("folder").value,...extra});
const act=(action,extra={})=>api("/api/personal-media",{owner:q("owner").value,folder:q("folder").value,action,...extra});
const run=f=>async()=>{if(busy)return;busy=true;const controls=[...dialog.querySelectorAll("button,select,input")];controls.forEach(x=>x.disabled=true);try{const result=await f();if(result!==false){await load();slResult("Modifications enregistrées.")}}catch(e){q("message").textContent=e.message;slResult(e.message,true)}finally{busy=false;controls.forEach(x=>x.disabled=false);q("progress").hidden=true;sync()}};
function options(node,items,previous){node.replaceChildren(...items.map(([v,n])=>new Option(n,v)));if(items.some(x=>x[0]===previous))node.value=previous}
const items=()=>state?.folders[q("folder").value]?.items||[];
const current=()=>items().find(i=>i.id===selected);
const size=n=>{n=Number(n)||0;const units=["o","Kio","Mio","Gio","Tio"];let i=0;while(n>=1024&&i<units.length-1){n/=1024;i++}return n.toLocaleString("fr-FR",{maximumFractionDigits:i?2:0})+" "+units[i]};
function ownerCards(){q("owner-section").hidden=!state.admin;q("owner-label").hidden=!!state.admin;const box=q("owner-cards");box.replaceChildren();if(!state.admin)return;for(const owner of state.owners){const usage=state.owner_usage?.[owner]||{},card=document.createElement("div"),title=document.createElement("strong"),details=document.createElement("p"),button=document.createElement("button");card.className="disk-card";title.textContent=owner;details.className="small";details.textContent=(usage.images||0)+" image(s) · "+size(usage.image_bytes)+" | "+(usage.videos||0)+" vidéo(s) · "+size(usage.video_bytes)+" | Total : "+size(usage.total_bytes)+" · "+(usage.folders||0)+" dossier(s)";button.type="button";button.textContent=owner===state.owner?"Bibliothèque sélectionnée":"Gérer les médias";button.setAttribute("aria-pressed",String(owner===state.owner));button.disabled=owner===state.owner||busy;button.onclick=()=>{q("owner").value=owner;q("owner").onchange()};card.append(title,details,button);box.append(card)}}
async function load(){const owner=q("owner").value,folder=q("folder").value,screen=q("screen").value;state=await api("/api/personal-media?"+new URLSearchParams({owner}));options(q("owner"),state.owners.map(x=>[x,x]),state.owner);ownerCards();options(q("folder"),Object.entries(state.folders).map(([id,f])=>[id,f.name]),folder);options(q("screen"),Object.entries(state.screens),screen);q("disks").textContent=state.disk?"Espace disponible sur la régie : "+size(state.disk):"";q("outputs").replaceChildren();for(const [id,o] of Object.entries(state.outputs||{})){const card=document.createElement("div");card.className="disk-card";const title=document.createElement("strong");title.textContent=state.screens[id];const p=document.createElement("p");p.textContent=o.mode;const b=document.createElement("button");b.textContent="Revenir au NDI";b.disabled=!o.local;b.onclick=run(async()=>{if(!await slConfirm("Revenir au NDI sur "+title.textContent+" ?"))return false;await act("ndi",{screen:id})});card.append(title,p,b);q("outputs").append(card)}draw()}
function sync(){if(state?.admin)for(const button of q("owner-cards").querySelectorAll("button"))button.disabled=busy||button.getAttribute("aria-pressed")==="true";const ids=items().map(i=>i.id);q("all").checked=!!ids.length&&ids.every(id=>checked.has(id));q("all").indeterminate=!q("all").checked&&ids.some(id=>checked.has(id));q("bulk-remove").disabled=!checked.size;q("play").disabled=!ids.length||!q("screen").value;q("ndi").disabled=!q("screen").value;q("remove").disabled=q("folder").value==="general"}
function preview(){const item=current();q("player").replaceChildren();q("file-actions").hidden=!item;q("hint").hidden=!!item;if(!item)return;const url="/api/personal-media/file?"+query({file:item.id}),video=/[.](mp4|m4v|mov|webm|mkv)$/i.test(item.name);const el=document.createElement(video?"video":"img");if(video){el.controls=true;el.preload="metadata"}else el.alt=item.name;el.src=url;const name=document.createElement("h3");name.textContent=item.name;const meta=document.createElement("p");meta.className="small media-preview-meta";meta.textContent=size(item.size);q("player").append(name,meta,el);q("download").href=url;q("download").download=item.name;options(q("move"),Object.entries(state.folders).filter(([id])=>id!==q("folder").value).map(([id,f])=>[id,f.name]));q("move-go").disabled=!q("move").value}
function draw(){const folder=state.folders[q("folder").value];q("images").value=folder?.timing?.image_seconds??10;q("videos").value=folder?.timing?.video_seconds??0;checked=new Set([...checked].filter(id=>items().some(i=>i.id===id)));if(!current())selected="";const box=q("items");box.replaceChildren();for(const item of items()){const row=document.createElement("li"),check=document.createElement("input"),icon=document.createElement("span"),handle=document.createElement("button"),name=document.createElement("button");check.type="checkbox";check.checked=checked.has(item.id);check.onchange=()=>{if(check.checked)checked.add(item.id);else checked.delete(item.id);sync()};icon.textContent=/[.](jpg|jpeg|png)$/i.test(item.name)?"▧":"▷";handle.textContent="⠿";handle.className="drag-handle";handle.draggable=true;handle.ondragstart=e=>e.dataTransfer.setData("text/plain",item.id);row.ondragover=e=>e.preventDefault();row.ondrop=e=>{e.preventDefault();const file=e.dataTransfer.getData("text/plain");if(file&&file!==item.id)run(()=>act("reorder",{file,anchor:item.id}))()};name.textContent=item.name;const meta=document.createElement("small");meta.className="small";meta.style.display="block";meta.textContent=size(item.size);name.append(meta);name.style.whiteSpace="normal";name.style.textAlign="left";name.setAttribute("aria-pressed",String(selected===item.id));name.onclick=()=>{selected=item.id;draw()};row.append(check,icon,handle,name);box.append(row)}preview();sync()}
q("owner").onchange=()=>{selected="";checked.clear();load().catch(e=>slResult(e.message,true))};q("folder").onchange=()=>{selected="";checked.clear();draw()};q("screen").onchange=sync;q("all").onchange=()=>{checked=new Set(q("all").checked?items().map(i=>i.id):[]);draw()};
q("create").onclick=run(async()=>{const name=await slPrompt("Nom du dossier");if(!name)return false;await act("create",{name})});q("rename").onclick=run(async()=>{const name=await slPrompt("Nouveau nom",state.folders[q("folder").value]?.name);if(!name)return false;await act("rename",{name})});q("remove").onclick=run(async()=>{if(!await slConfirm("Supprimer le dossier et ses fichiers ?"))return false;await act("remove-folder")});q("empty").onclick=run(async()=>{if(!await slConfirm("Vider ce dossier ?"))return false;await act("empty-folder")});q("timing").onclick=run(()=>act("timing",{image_seconds:Number(q("images").value),video_seconds:Number(q("videos").value)}));
q("file-rename").onclick=run(async()=>{const item=current();if(!item)return false;const name=await slPrompt("Nouveau nom",item.name);if(!name)return false;await act("rename-file",{file:item.id,name})});q("file-remove").onclick=run(async()=>{if(!current()||!await slConfirm("Supprimer "+current().name+" ?"))return false;await act("remove-file",{file:selected})});q("bulk-remove").onclick=run(async()=>{if(!checked.size||!await slConfirm("Supprimer "+checked.size+" fichier(s) ?"))return false;await act("remove-files",{files:[...checked]});checked.clear()});q("move-go").onclick=run(()=>act("move",{file:selected,destination:q("move").value}));
q("upload").onclick=run(async()=>{const files=[...q("files").files];if(!files.length)return false;q("progress").hidden=false;const bar=q("progress").querySelector("progress");let done=0,total=files.reduce((n,f)=>n+f.size,0);for(const file of files){await new Promise((resolve,reject)=>{const xhr=new XMLHttpRequest();xhr.open("POST","/api/personal-media/upload?"+query({name:file.name}));xhr.setRequestHeader("Content-Type","application/octet-stream");xhr.upload.onprogress=e=>{bar.value=100*(done+e.loaded)/total;q("progress-text").textContent=file.name+" · "+Math.round(bar.value)+" %"};xhr.onload=()=>{if(xhr.status>=200&&xhr.status<300)resolve();else{let msg="Envoi impossible";try{msg=JSON.parse(xhr.responseText).error||msg}catch{}reject(Error(msg))}};xhr.onerror=()=>reject(Error("Transfert interrompu"));xhr.send(file)});done+=file.size}q("files").value=""});
q("play").onclick=run(async()=>{if(!await slConfirm("Diffuser ce dossier sur l’écran sélectionné ?"))return false;await act("play",{screen:q("screen").value})});q("ndi").onclick=run(async()=>{if(!await slConfirm("Revenir à la diffusion NDI ?"))return false;await act("ndi",{screen:q("screen").value})});
const open=()=>{if(dialog.open)return;dialog.showModal();load().catch(e=>slResult(e.message,true))};document.querySelectorAll("[data-personal-media]").forEach(b=>b.addEventListener("click",open));q("close").onclick=()=>{if(!busy)dialog.close()};dialog.addEventListener("cancel",e=>{if(busy)e.preventDefault()});dialog.addEventListener("close",()=>q("player").replaceChildren());
}</script>"""


USERS_PAGE = """<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Utilisateurs · SoundLive NDI</title><style>body{background:#171319;color:#fff;font:16px system-ui;margin:24px}button,input,select{font:inherit;padding:8px;margin:4px;background:#302631;color:white;border:1px solid #806070;border-radius:6px}a{color:#ffc0cd}fieldset{margin:12px 0;border:1px solid #604a59}label{display:inline-block;margin:4px}table{border-collapse:collapse}td,th{padding:6px;text-align:left}#matrix{overflow:auto}button{cursor:pointer}</style><a href="/">← Régie</a><h1>Utilisateurs et groupes</h1><p>Les droits directs et ceux des groupes se cumulent. Le compte regie reste administrateur.</p><select id="kind"><option value="users">Utilisateurs</option><option value="groups">Groupes</option></select><select id="existing"></select><form id="editor"><label>Identifiant <input id="name" required pattern="[A-Za-z0-9_.-]{1,32}"></label><section id="userfields"><label>Mot de passe <input id="password" type="password" autocomplete="new-password"></label><label><input id="enabled" type="checkbox" checked> Actif</label><div id="members"></div></section><h2>Droits par écran</h2><div id="matrix"></div><button>Enregistrer</button><button type="button" id="remove">Supprimer</button></form><p id="message" role="status"></p><script>
const q=id=>document.getElementById(id), rights={view:"Voir",preview:"Aperçu",play:"Lecture/arrêt",source:"Source/qualité",audio:"Audio",media:"Diffuser médias",identify:"Identifier",maintenance:"Maintenance",configuration:"Orientation"};let db;
function message(text,error=false){q("message").textContent=text;window.showToast?.(error?"Action impossible":"Utilisateurs et groupes",error?"error":"success",text)}
async function api(path,data){const r=await fetch(path,data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});const v=await r.json();if(!r.ok)throw Error(v.error||r.status);return v}
function draw(){const kind=q("kind").value,n=q("existing").value,entry=db[kind][n]||{};q("name").value=n;q("name").readOnly=!!n;q("password").value="";q("enabled").checked=entry.enabled!==false;q("userfields").hidden=kind!=="users";q("members").replaceChildren();for(const g of Object.keys(db.groups)){const l=document.createElement("label"),i=document.createElement("input");i.type="checkbox";i.value=g;i.checked=(entry.groups||[]).includes(g);l.append(i,g);q("members").append(l)}const table=document.createElement("table"),head=table.insertRow();for(const title of ["Écran",...Object.values(rights)]){const th=document.createElement("th");th.textContent=title;head.append(th)}for(const [id,name] of Object.entries(db.screens)){const row=table.insertRow();row.insertCell().textContent=name;for(const p of Object.keys(rights)){const i=document.createElement("input");i.type="checkbox";i.dataset.screen=id;i.value=p;i.checked=(entry.grants?.[id]||[]).includes(p);i.setAttribute("aria-label",name+" "+rights[p]);row.insertCell().append(i)}}q("matrix").replaceChildren(table);q("remove").disabled=!n}
async function load(){db=await api("/api/users");q("existing").replaceChildren(new Option("Nouveau",""),...Object.keys(db[q("kind").value]).map(x=>new Option(x,x)));draw()}
q("kind").onchange=()=>load().catch(e=>message(e.message,true));q("existing").onchange=draw;
q("editor").onsubmit=async e=>{e.preventDefault();try{const grants={};for(const i of q("matrix").querySelectorAll("input:checked"))(grants[i.dataset.screen]??=[]).push(i.value);await api("/api/users",{kind:q("kind").value,name:q("name").value,password:q("password").value,enabled:q("enabled").checked,groups:[...q("members").querySelectorAll("input:checked")].map(i=>i.value),grants});await load();message("Modifications enregistrées.")}catch(e){message(e.message,true)}};
q("remove").onclick=async()=>{if(!confirm("Supprimer cet élément ?"))return;try{await api("/api/users",{kind:q("kind").value,name:q("existing").value,delete:true});await load();message("Élément supprimé.")}catch(e){message(e.message,true)}};load().catch(e=>message(e.message,true));
</script></html>"""
OPERATOR_PAGE = """<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>SoundLive NDI · Opérateur</title><style>__SHARED_STYLE__
.operator-controls{display:grid;gap:8px}.operator-controls label{margin:8px 0}.operator-preview img{display:block;width:100%;max-height:280px;object-fit:contain;border-radius:8px;background:#100d12}.operator-preview img[hidden]{display:none}.operator-output{margin-top:16px}.operator-output legend{font-weight:600}.operator-output .actions{margin-top:8px}.operator-header-statuses{display:flex;gap:6px;flex-wrap:wrap;margin:10px 0}.operator-preview{margin:8px 0}.operator-preview button{width:100%}.operator-card h2{min-width:0}.operator-card .badge{white-space:nowrap}.operator-controls button{white-space:normal}
</style><header><span class="mark" aria-hidden="true"></span><strong>SoundLive-NDI</strong><span class="release">v__OP_VERSION__</span><span id="count"></span><button type="button" data-personal-media>Mes médias</button><button type="button" id="operator-audio-manager" data-audio-manager aria-haspopup="dialog" hidden>Gestion audio</button><span class="connected-user">Connecté : <strong>__CONNECTED_USER__</strong></span><button id="logout">Me déconnecter</button></header><main><div class="heading"><h1>Gestion des écrans NDI</h1><div class="heading-actions"><button id="personal-groups">Organiser les écrans</button><button id="group-action">Actions de groupe</button><button type="button" id="identify-manager-open" aria-haspopup="dialog" disabled>Identifier les écrans…</button></div></div><details class="preview-section" id="source-previews" open hidden><summary>Aperçu des sources NDI disponibles <small id="source-count"></small></summary><div class="reader-search" style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:12px 0"><label for="source-search">Rechercher un flux NDI</label><input type="search" id="source-search" placeholder="Nom du flux…" style="flex:1;min-width:180px;max-width:520px"><span id="source-search-result" role="status"></span></div><label class="check"><input type="checkbox" id="auto-previews" checked> Actualiser automatiquement les aperçus visibles</label><p id="source-empty" class="muted" hidden>Aucune source NDI détectée par les lecteurs connectés.</p><div class="preview-grid" id="source-grid"></div></details><p id="message" role="status"></p><div class="reader-search" style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:12px 0"><label for="reader-search">Rechercher un lecteur</label><input type="search" id="reader-search" placeholder="Nom du lecteur, écran ou groupe…" style="flex:1;min-width:180px;max-width:520px"><span id="reader-search-result" role="status"></span></div><div id="screens"></div></main><footer class="project-credits">© 2026 Société SoundLive · Auteur : DUVERNOY Matthieu &amp; ChatGPT · <a href="mailto:contact@soundlive.fr">contact@soundlive.fr</a></footer><dialog id="personal-groups-dialog" aria-labelledby="personal-groups-title" style="width:min(680px,94vw)"><div class="dialog-body"><h2 id="personal-groups-title">Mes groupes d’écrans</h2><p class="small">Les modifications concernent uniquement ton compte.</p><fieldset class="group-targets"><legend>Écrans à déplacer</legend><div class="group-controls"><button id="pg-all">Tout sélectionner</button><button id="pg-none">Tout désélectionner</button></div><div id="pg-list" class="group-choices"></div></fieldset><label>Groupe de destination<select id="pg-target"></select></label><label id="pg-new-label" hidden>Nom du nouveau groupe<input id="pg-new" maxlength="80"></label><div class="actions"><button id="pg-rename">Renommer un groupe</button><button id="pg-remove">Supprimer un groupe</button></div><div class="actions"><button id="pg-close">Fermer</button><button id="pg-save" class="primary">Enregistrer</button></div></div></dialog><dialog id="group-dialog" aria-labelledby="group-title">
  <form id="group-form" class="dialog-body">
    <h2 id="group-title">Actions de groupe</h2>
    <fieldset class="group-targets">
      <legend>Écrans</legend>
      <div class="group-controls">
        <button type="button" data-select-screens="all">Tout sélectionner</button>
        <button type="button" data-select-screens="none">Tout désélectionner</button>
      </div>
      <div class="group-choices" id="group-screens"></div>
    </fieldset>
    <label>Action<select name="operation" id="group-operation">
      <option value="source">Changer la source NDI</option>

      <option value="mute">Couper le son</option>
      <option value="unmute">Rétablir le son</option>
      <option value="stop">Arrêter la diffusion</option>
      <option value="play">Reprendre la diffusion</option>
      <option value="volume">Régler le volume</option>
      <option value="bandwidth">Régler la qualité NDI</option>
      <option value="orientation">Changer l’orientation des écrans</option>






    </select></label>
    <div id="group-source">
      <label>Sources NDI détectées<select id="group-sources"></select></label>
      <label>Nom complet de la source NDI<input name="source" maxlength="256"></label>
    </div>
    <label id="group-volume" hidden>
      <span>Volume <output id="group-volume-value" for="group-volume-input">50 %</output></span>
      <input id="group-volume-input" name="volume" type="range" min="0" max="100" value="50" disabled>
    </label>
    <label id="group-bandwidth" hidden>Qualité<select name="bandwidth" disabled><option value="0">High - 720p/1080p/4K (flux prod)</option><option value="1">Low 360p (flux preview)</option></select></label>
    <label id="group-orientation" hidden>Orientation de l’écran<select name="orientation" disabled><option value="landscape">Paysage</option><option value="portrait-left">Portrait gauche</option><option value="portrait-right">Portrait droite</option></select></label>
    <p class="small" id="group-help"></p>
    <div class="actions"><button type="button" id="group-close">Fermer</button><button type="submit" class="primary" id="group-submit">Continuer</button></div>
  </form>
</dialog><dialog id="identify-manager" aria-labelledby="identify-manager-title">
  <div class="dialog-body">
    <h2 id="identify-manager-title">Identifier les écrans</h2>
    <p>Affiche le nom et le groupe sur les écrans physiques pour les repérer dans la salle.
       L’identification reste visible tant qu’elle est activée.</p>
    <div class="actions">
      <button type="button" id="identify-select-all">Tout sélectionner</button>
      <button type="button" id="identify-unselect-all">Tout désélectionner</button>
    </div>
    <div id="identify-manager-list" role="group" aria-label="Liste des écrans"
         style="display:grid;gap:8px;max-height:45vh;overflow:auto;margin:12px 0"></div>
    <p id="identify-manager-message" class="small" role="status"></p>
    <div class="actions">
      <button type="button" class="primary" id="identify-selected-show">Afficher sur la sélection</button>
      <button type="button" id="identify-selected-hide">Masquer sur la sélection</button>
      <button type="button" id="identify-hide-all">Tout masquer</button>
      <button type="button" id="identify-manager-close">Fermer</button>
    </div>
  </div>
</dialog>__SHARED_TEMPLATES__<script>
const q=id=>document.getElementById(id);let cards=new Map(),latestRows=[];
async function api(path,data){const r=await fetch(path,data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});if(r.status===401){location.href="/connexion";throw Error("Session expirée")}const v=await r.json();if(!r.ok){const error=Error(v.error||r.status);if(r.status!==401&&r.status!==423)window.showToast?.("Erreur","error",error.message);throw error}return v}
const run=f=>async()=>{try{const result=await f();q("message").textContent="";if(result!==undefined)await slResult("La commande a été transmise.")}catch(e){q("message").textContent=e.message;await slResult(e.message,true)}};
function build(s){
 const a=q("card").content.querySelector(".primary-output").cloneNode(true),title=a.querySelector("legend"),caption=document.createElement("span");
 caption.className="output-title";title.replaceChildren(caption);
 if(s.headless){a.replaceChildren(title);const label=document.createElement("p");label.textContent="Lecteur audio autonome · "+s.status;a.append(label);if(s.rights.includes("audio")){const b=document.createElement("button");b.type="button";b.className="primary full-action";b.textContent="Gestion audio";b.setAttribute("aria-haspopup","dialog");b.onclick=()=>window.openAudioManager(s.id);a.append(b);}return {a,title:caption};}
 const has=p=>s.rights.includes(p),act=(action,data={})=>api("/api/operator/action",{id:s.id,output:s.output,action,...data}),patch=changes=>act("settings",{changes}),get=c=>a.querySelector(c),hide=c=>get(c)?.remove();
 const values=(node,items,current)=>{node.replaceChildren(...items.map(x=>new Option(x[1],x[0])));node.value=String(current??"")};
 const extraButton=(label,fn)=>{const b=document.createElement("button");b.type="button";b.className="full-action";b.textContent=label;b.onclick=run(fn);a.append(b);return b};
 hide(".resolution-controls");
 if(has("source")){const source=get(".source"),detected=get(".detected-sources");source.value=s.settings.source||"";source.required=false;values(detected,[["","Choisir une source"],...s.sources.map(x=>[x,x])],source.value);detected.onchange=()=>{source.value=detected.value};get(".bandwidth").value=String(s.settings.bandwidth??"0")}else{hide(".ndi-sources");get(".bandwidth").closest("label").remove()}
 if(has("configuration"))get(".orientation").value=s.settings.orientation||"landscape";else get(".orientation").closest("label").remove();
 if(has("audio")){
  const label=document.createElement("label"),route=document.createElement("select");label.className="audio-route";label.append("Sortie audio",route);values(route,[["","Automatique"],...s.audio_devices.map(d=>[d.id,d.label])],s.audio_route);route.onchange=run(()=>act("audio",{target:route.value}));
  const vol=get(".volume");vol.closest("label").before(label);vol.value=s.settings.volume??0;const update=()=>get("output").textContent=vol.value+" %";vol.oninput=update;update();get(".muted").checked=!!s.settings.muted;
 }else{get(".volume").closest("label").remove();get(".muted").closest("label").remove()}
 const apply=get(".action-row .primary");apply.type="button";apply.onclick=run(async()=>{const changes={};if(has("source")){changes.source=get(".source").value;changes.bandwidth=get(".bandwidth").value}if(has("configuration"))changes.orientation=get(".orientation").value;if(has("audio")){changes.volume=Number(get(".volume").value);changes.muted=get(".muted").checked}if(Object.keys(changes).length&&await slConfirm("Appliquer les réglages à "+s.name+" ?","Modifier les réglages"))return patch(changes)});
 if(!["source","configuration","audio"].some(has))apply.remove();
 const toggle=get(".toggle");if(has("play")){toggle.textContent=s.settings.enabled?"Stop":"Reprendre";toggle.onclick=run(async()=>{if(await slConfirm((s.settings.enabled?"Arrêter":"Reprendre")+" la diffusion sur "+s.name+" ?"))return patch({enabled:!s.settings.enabled})})}else toggle.remove();
 if(!get(".action-row").children.length)hide(".action-row");
 if(has("media")){const label=document.createElement("label"),folder=document.createElement("select");label.append("Dossier média",folder);values(folder,Object.entries(s.folders),Object.keys(s.folders)[0]);a.append(label);extraButton("Diffuser le dossier",async()=>{if(await slConfirm("Diffuser le dossier sur "+s.name+" ?"))return act("media",{folder:folder.value,enabled:true})});const ret=get(".return-ndi");ret.hidden=false;ret.onclick=run(async()=>{if(await slConfirm("Revenir à la diffusion NDI sur "+s.name+" ?"))return act("media",{folder:folder.value,enabled:false})});a.append(ret)}else hide(".return-ndi");
 if(has("preview")){const v=makeOperatorPreview("Capture de l’écran",{screen:s.id,output:s.output},s.display_capture,s.capture_consent);title.after(v.el)}

 if(s.audio_supported&&has("audio")&&s.output==="0"){const b=document.createElement("button");b.type="button";b.className="primary full-action";b.textContent="Gestion audio";b.setAttribute("aria-haspopup","dialog");b.onclick=()=>window.openAudioManager(s.id);a.append(b);}
 if(s.maintenance){extraButton("Redémarrer",async()=>{if(await slConfirm("Redémarrer le lecteur ?"))return act("reboot")});extraButton("Éteindre",async()=>{if(await slConfirm("Éteindre le lecteur ?"))return act("poweroff")})}
 return {a,title:caption}
}
function makeOperatorPreview(title,target,available=true,consent=false){
 const el=q("preview-template").content.firstElementChild.cloneNode(true),img=el.querySelector("img"),button=el.querySelector("button"),status=el.querySelector("p"),placeholder=el.querySelector(".preview-placeholder");
 el.querySelector("strong").textContent=title;button.disabled=!available;button.textContent=consent?"Autoriser la capture":"Capturer un aperçu";if(!available)placeholder.querySelector("span").textContent="Aperçu indisponible";
 const v={el,img,button,status,placeholder,target,available,consent,next:0,pending:false};button.onclick=()=>captureSource(v);return v
}
const previewViews=new Map();
function normalizeReaderSearch(value){return String(value??"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase().trim()}
function filterSourceCards(){const term=normalizeReaderSearch(q("source-search").value);let count=0;for(const [name,v] of previewViews){const show=!term||normalizeReaderSearch(name).includes(term);v.el.hidden=!show;if(show)count++}q("source-count").textContent=" · "+previewViews.size+" flux disponible(s)";q("source-search-result").textContent=term?count+" / "+previewViews.size+" flux":""}
q("source-search").addEventListener("input",filterSourceCards);
function sourceGallery(rows){
 const names=new Set(rows.flatMap(s=>s.preview_sources||[])),canPreview=rows.some(s=>s.rights.includes("preview"));q("source-previews").hidden=false;q("source-empty").hidden=names.size>0;
 for(const [name,v] of previewViews)if(!names.has(name)||v.available!==canPreview){v.el.remove();previewViews.delete(name)}
 for(const name of [...names].sort())if(!previewViews.has(name)){
  const v=makeOperatorPreview(name,{source:name},canPreview);if(!canPreview)v.placeholder.querySelector("span").textContent="Droit d’aperçu requis";previewViews.set(name,v);q("source-grid").append(v.el);
 }
 filterSourceCards();
}
async function captureSource(v,automatic=false){if(v.pending||!v.available||automatic&&v.consent)return;v.pending=true;v.button.disabled=true;v.status.textContent="Capture en cours…";try{let p=await api("/api/preview",{...v.target,previous:v.previous,automatic});const end=Date.now()+(p.consent?92000:18000);while(p.state==="pending"&&Date.now()<end){await new Promise(r=>setTimeout(r,950));p=await api("/api/preview?"+new URLSearchParams(v.target))}if(p.state!=="ready"||!p.image)throw Error(p.error||"Capture indisponible");v.previous=p.id;v.img.src="data:image/png;base64,"+p.image;v.img.hidden=false;v.placeholder.hidden=true;v.status.textContent="Image capturée à "+new Date(p.captured*1000).toLocaleTimeString("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"}).replace(/^(\\d{2}):(\\d{2}):(\\d{2})$/,"$1h$2s$3");v.button.textContent="Actualiser l’aperçu";v.next=Date.now()+10000}catch(e){v.status.textContent=e.message;v.next=Date.now()+30000}finally{v.pending=false;v.button.disabled=!v.available}}
setInterval(()=>{if(!q("source-previews").open||!q("auto-previews").checked||[...previewViews.values()].some(v=>v.pending))return;const v=[...previewViews.values()].find(v=>!v.el.hidden&&v.available&&v.next<=Date.now()&&v.el.getBoundingClientRect().bottom>0&&v.el.getBoundingClientRect().top<innerHeight);if(v)captureSource(v,true)},3000);
function badge(node,state,label=""){node.className="badge"+(state==="Lecture"?" online":state==="Arrêté"?" stopped":(state==="En attente"||state==="Démarrage")?" waiting":"");node.textContent=label+state}
const groups=new Map(), readerCards=new Map();
let layout={groups:[],screens:{}},layoutLoaded=false,layoutQueue=Promise.resolve();
const saveLayout=()=>{const snapshot=JSON.parse(JSON.stringify(layout));layoutQueue=layoutQueue.catch(()=>{}).then(()=>api("/api/operator/layout",{layout:snapshot})).catch(e=>slResult(e.message,true));return layoutQueue};
function rank(order,key){const i=order.indexOf(key);return i<0?1e9:i}
function reorder(){for(const [name,g] of [...groups].sort((a,b)=>rank(layout.groups,a[0])-rank(layout.groups,b[0])))q("screens").append(g.section);for(const [name,g] of groups){const order=layout.screens[name]||[];for(const r of [...readerCards.values()].filter(r=>r.group===name).sort((a,b)=>rank(order,a.key)-rank(order,b.key)))g.grid.append(r.el)}}
function move(order,source,dest){const a=order.indexOf(source),b=order.indexOf(dest);if(a<0||b<0)return order;const copy=[...order];copy.splice(a,1);copy.splice(b,0,source);return copy}
let dragging=null;
function dragHandle(target,key,scope,group=""){
 const b=document.createElement("button");b.type="button";b.className="drag-handle";b.textContent="⠿";b.title="Déplacer · glisser-déposer ou flèches";b.draggable=true;
 const keys=()=>scope==="groups"?[...q("screens").children].map(e=>e.dataset.orderKey):[...groups.get(group).grid.children].map(e=>e.dataset.orderKey);
 const apply=(from,to)=>{const list=move(keys(),from,to);if(scope==="groups")layout.groups=list;else layout.screens[group]=list;saveLayout();reorder();};
 b.ondragstart=e=>{dragging={key,scope,group};e.dataTransfer.setData("text/plain",key);e.dataTransfer.effectAllowed="move"};b.ondragend=()=>{dragging=null;target.classList.remove("drop-target")};
 target.dataset.orderKey=key;target.ondragover=e=>{if(dragging&&dragging.scope===scope&&dragging.group===group){e.preventDefault();target.classList.add("drop-target")}};target.ondragleave=()=>target.classList.remove("drop-target");target.ondrop=e=>{if(dragging&&dragging.scope===scope&&dragging.group===group){e.preventDefault();e.stopPropagation();apply(dragging.key,key);dragging=null}target.classList.remove("drop-target")};
 b.onkeydown=e=>{if(!["ArrowUp","ArrowDown","ArrowLeft","ArrowRight"].includes(e.key))return;e.preventDefault();const k=keys(),i=k.indexOf(key)+(e.key==="ArrowUp"||e.key==="ArrowLeft"?-1:1);if(k[i]!==undefined)apply(key,k[i])};return b;
}

const groupRights={play:"play",stop:"play",mute:"audio",unmute:"audio",volume:"audio",source:"source",bandwidth:"source",orientation:"configuration"};
const groupDialog=q("group-dialog"),groupForm=q("group-form"),groupList=q("group-screens");let groupBusy=false;
const groupSelection=()=>[...groupList.querySelectorAll(".screen-choice:checked")].map(x=>x.value);
function syncGroupChoice(section){const boxes=[...section.querySelectorAll(".screen-choice")],choice=section.querySelector(".group-choice"),count=boxes.filter(x=>x.checked).length;choice.checked=!!boxes.length&&count===boxes.length;choice.indeterminate=count>0&&count<boxes.length}
function groupFields(){const op=q("group-operation").value;for(const name of ["source","volume","bandwidth","orientation"]){const block=q("group-"+name),field=groupForm.elements.namedItem(name);block.hidden=field.disabled=op!==name;field.required=op===name}const ids=groupSelection();q("group-help").textContent=ids.length+" sélectionné(s) · Les écrans hors ligne recevront ce réglage à leur prochaine connexion.";q("group-submit").disabled=groupBusy||!ids.length;const field=groupForm.elements.namedItem("source"),source=q("group-sources"),names=[...new Set(latestRows.filter(s=>ids.includes(s.id+":"+s.output)).flatMap(s=>s.sources))].sort();source.replaceChildren(new Option("Choisir une source",""),...names.map(n=>new Option(n,n)));source.value=names.includes(field.value)?field.value:""}
function groupChoices(initial=false){const op=q("group-operation").value,previous=new Set(groupSelection()),eligible=latestRows.filter(s=>s.rights.includes(groupRights[op])),groups=new Map();for(const s of eligible){const name=s.group||"";if(!groups.has(name))groups.set(name,[]);groups.get(name).push(s)}const sections=[];for(const [name,members] of [...groups.entries()].sort((a,b)=>a[0].localeCompare(b[0],"fr"))){const section=document.createElement("fieldset"),legend=document.createElement("legend"),groupLabel=document.createElement("label"),checkbox=document.createElement("input");section.className="group-section";groupLabel.className="check";checkbox.type="checkbox";checkbox.className="group-choice";groupLabel.append(checkbox,name||"Sans groupe");legend.append(groupLabel);section.append(legend);for(const row of members){const label=document.createElement("label"),input=document.createElement("input");label.className="check";input.type="checkbox";input.className="screen-choice";input.value=row.id+":"+row.output;input.checked=initial||previous.has(input.value);label.append(input,row.name+" · "+(row.status==="Hors ligne"?"Hors ligne":"En ligne"));section.append(label)}section.onchange=e=>{if(e.target===checkbox)section.querySelectorAll(".screen-choice").forEach(x=>x.checked=checkbox.checked);syncGroupChoice(section);groupFields()};syncGroupChoice(section);sections.push(section)}groupList.replaceChildren(...sections);groupFields()}
q("group-action").onclick=()=>{groupForm.reset();const opts=[...q("group-operation").options];for(const o of opts)o.disabled=!latestRows.some(s=>s.rights.includes(groupRights[o.value]));if(q("group-operation").selectedOptions[0]?.disabled)q("group-operation").value=opts.find(o=>!o.disabled)?.value||"";q("group-volume-value").textContent="50 %";groupChoices(true);groupDialog.showModal()};
q("group-operation").onchange=()=>groupChoices();q("group-close").onclick=()=>{if(!groupBusy)groupDialog.close()};groupDialog.addEventListener("cancel",e=>{if(groupBusy)e.preventDefault()});groupDialog.querySelectorAll("[data-select-screens]").forEach(b=>b.onclick=()=>{groupList.querySelectorAll(".screen-choice").forEach(x=>x.checked=b.dataset.selectScreens==="all");groupList.querySelectorAll(".group-section").forEach(syncGroupChoice);groupFields()});q("group-sources").onchange=()=>{groupForm.elements.namedItem("source").value=q("group-sources").value};q("group-volume-input").oninput=()=>q("group-volume-value").textContent=q("group-volume-input").value+" %";
groupForm.onsubmit=async e=>{e.preventDefault();if(groupBusy)return;const op=q("group-operation").value,ids=groupSelection(),form=new FormData(groupForm);if(!ids.length)return;const changes=op==="play"?{enabled:true}:op==="stop"?{enabled:false}:op==="mute"?{muted:true}:op==="unmute"?{muted:false}:op==="volume"?{volume:Number(form.get("volume"))}:op==="source"?{source:form.get("source").trim()}:op==="bandwidth"?{bandwidth:form.get("bandwidth")}:{orientation:form.get("orientation")};const names=latestRows.filter(s=>ids.includes(s.id+":"+s.output)).map(s=>s.name).join(", ");groupBusy=true;groupFields();try{if(!await slConfirm(ids.length+" écran(s) · "+names,q("group-operation").selectedOptions[0].textContent))return;await api("/api/operator/group",{ids,changes});groupDialog.close();await refresh();slResult("Les réglages de groupe ont été transmis.")}catch(e){slResult(e.message,true)}finally{groupBusy=false;groupFields()}};


const pg=q("personal-groups-dialog");let pgBusy=false;
function pgDraw(){const list=q("pg-list");list.replaceChildren();const names=[...new Set(latestRows.map(s=>s.group||""))].sort((a,b)=>a.localeCompare(b,"fr"));for(const name of names){const field=document.createElement("fieldset"),legend=document.createElement("legend"),label=document.createElement("label"),all=document.createElement("input");field.className="group-section";label.className="check";all.type="checkbox";all.className="group-choice";label.append(all,name||"Sans groupe");legend.append(label);field.append(legend);for(const row of latestRows.filter(s=>(s.group||"")===name)){const l=document.createElement("label"),box=document.createElement("input");l.className="check";box.type="checkbox";box.className="screen-choice";box.value=row.id+":"+row.output;l.append(box,row.name);field.append(l)}field.onchange=e=>{if(e.target===all)field.querySelectorAll(".screen-choice").forEach(b=>b.checked=all.checked);syncGroupChoice(field)};list.append(field)}q("pg-target").replaceChildren(new Option("Sans groupe","none"),...names.filter(Boolean).map(n=>new Option(n,"group:"+n)),new Option("Nouveau groupe…","new"),new Option("Organisation de la régie","default"));q("pg-new-label").hidden=true}
q("personal-groups").onclick=()=>{pgDraw();pg.showModal()};q("pg-close").onclick=()=>{if(!pgBusy)pg.close()};pg.addEventListener("cancel",e=>{if(pgBusy)e.preventDefault()});q("pg-target").onchange=()=>q("pg-new-label").hidden=q("pg-target").value!=="new";for(const [id,on] of [["pg-all",true],["pg-none",false]])q(id).onclick=()=>{q("pg-list").querySelectorAll(".screen-choice").forEach(b=>b.checked=on);q("pg-list").querySelectorAll(".group-section").forEach(syncGroupChoice)};
async function pgApply(action,extra){if(pgBusy)return;pgBusy=true;try{await layoutQueue;layout=await api("/api/operator/layout",{action,...extra});await refresh();pgDraw();slResult("Organisation personnelle enregistrée.")}catch(e){slResult(e.message,true)}finally{pgBusy=false}}
q("pg-save").onclick=async()=>{const ids=[...q("pg-list").querySelectorAll(".screen-choice:checked")].map(b=>b.value),target=q("pg-target").value;if(!ids.length)return slResult("Sélectionne au moins un écran.",true);const name=target==="new"?q("pg-new").value.trim():target.startsWith("group:")?target.slice(6):"";if(target==="new"&&!name)return slResult("Renseigne le nom du groupe.",true);if(await slConfirm("Déplacer "+ids.length+" écran(s) dans "+(target==="default"?"l’organisation de la régie":name||"Sans groupe")+" ?"))await pgApply("assign",{ids,name,reset:target==="default"})};
q("pg-rename").onclick=async()=>{const target=q("pg-target").value;if(!target.startsWith("group:"))return slResult("Choisis un groupe existant.",true);const old=target.slice(6),name=await slPrompt("Renommer le groupe",old);if(name&&name!==old)await pgApply("rename",{old,name})};q("pg-remove").onclick=async()=>{const target=q("pg-target").value;if(!target.startsWith("group:"))return slResult("Choisis un groupe existant.",true);const old=target.slice(6);if(await slConfirm("Supprimer le groupe "+old+" et déplacer ses écrans dans Sans groupe ?"))await pgApply("rename",{old,name:""})};
function getGroup(name){let g=groups.get(name);if(!g){const section=document.createElement("details"),title=document.createElement("summary"),count=document.createElement("small"),grid=document.createElement("div");section.className="screen-group";section.open=true;title.className="screen-group-title";title.textContent=name||"Sans groupe";grid.className="grid";section.append(title,grid);q("screens").append(section);g={section,grid,count};groups.set(name,g);title.append(count,dragHandle(section,name,"groups"))}return g}
function filterReaderCards(){const term=normalizeReaderSearch(q("reader-search").value);let count=0;for(const [name,g] of groups){let matches=0;for(const card of g.grid.children){const show=!term||normalizeReaderSearch(card.dataset.readerSearch).includes(term);card.hidden=!show;if(show)matches++}g.section.hidden=!!term&&!matches;if(term&&matches)g.section.open=true;count+=matches}q("reader-search-result").textContent=term?count+" résultat(s)":""}
q("reader-search").addEventListener("input",filterReaderCards);
function renderReaderHealth(r,s){
 const el=r.el, h=s.health||{}, d=h.diagnostic||{}, online=h.online;
 const set=(selector,value,level)=>{const n=el.querySelector(selector);n.dataset.level=level;n.querySelector("strong").textContent=value};
 const finite=Number.isFinite, severity=(v,a,b)=>!finite(v)?"unknown":v<a?"good":v<b?"warn":"bad", pct=v=>finite(v)?Math.round(v)+" %":"—";
 const load=(used,total)=>finite(used)&&total>0?100*used/total:null;
 el.querySelector(".device-kind").textContent=({pi:"Raspberry Pi",ubuntu:"PC Ubuntu",windows:"PC Windows","android-tv":"Android TV"})[h.kind]||"";
 el.querySelector(".address").textContent=h.ip||"";
 el.querySelector(".client-release").textContent=h.version?"Lecteur v"+h.version:"";
 el.querySelector(".metrics").hidden=false;
 set(".connection",online?(finite(h.latency)?Math.round(h.latency)+" ms":"—"):"Hors ligne",online?severity(h.latency,30,100):"bad");
 const cpu=online?d.cpu_pct:null,ram=online?load(d.ram_used,d.ram_total):null,disk=online?load(d.disk_used,d.disk_total):null;
 set(".cpu",pct(cpu),severity(cpu,65,85));set(".ram",pct(ram),severity(ram,65,85));set(".disk",pct(disk),severity(disk,h.disk_limit-10,h.disk_limit));
 el.querySelector(".disk-free").textContent=online&&finite(d.disk_free)?(d.disk_free/2**30).toLocaleString("fr-FR",{maximumFractionDigits:1})+" Gio libres":"";
 const links=online?(d.interfaces||[]):[],link=links.find(i=>i.to_regie)||links[0];
 el.querySelector(".screen-traffic").hidden=false;
 for(const [cls,field,dir] of [[".rate-rx","rx_mbps","rx"],[".rate-tx","tx_mbps","tx"]]){const v=link?.[field];set(cls,finite(v)?v.toLocaleString("fr-FR",{maximumFractionDigits:2})+" Mbit/s":"—",finite(v)?dir:"unknown")}
 const caption=el.querySelector(".traffic-interface-label");caption.dataset.kind=link?.kind||"";caption.querySelector("span").textContent=!online?"Hors ligne":link?[link.name,link.kind==="wifi"?"Wi-Fi":link.kind==="ethernet"?"Ethernet":"",link.ssid].filter(Boolean).join(" · "):"Mesure indisponible";
}
function getReader(s){
 const key=JSON.stringify([s.group||"",s.id]);let r=readerCards.get(key);
 if(!r){
  const el=q("card").content.firstElementChild.cloneNode(true),head=el.querySelector(".card-heading"),title=head.querySelector("h2"),badge=head.querySelector(".badge"),statuses=document.createElement("div"),details=el.querySelector(".screen-controls"),body=el.querySelector(".config");
  el.classList.add("operator-card");head.querySelector(".rename-reader").remove();statuses.className="header-statuses";head.append(statuses);
  for(const child of [...el.children])if(![head,details].includes(child)&&!child.matches(".device-meta,.metrics,.screen-traffic,.reader-audio-status"))child.remove();
   const target=el.querySelector(".identify");target.hidden=!s.identify;target.onclick=async()=>{if(identifyBusy)return;const current=latestRows.find(x=>x.id===s.id&&x.identify);if(!current)return;identifyBusy=true;target.disabled=true;try{await api("/api/operator/identify",{ids:[s.id],enabled:!current.identified});slResult(current.identified?"Identification masquée.":"Identification activée.");await refresh()}catch(e){slResult(e.message,true)}finally{identifyBusy=false;target.disabled=false;await refresh().catch(()=>{})}};for(const b of el.querySelectorAll(".metrics button,.screen-traffic button")){const d=document.createElement("div");d.className=b.className;d.innerHTML=b.innerHTML;b.replaceWith(d)}
  for(const child of [...details.children])if(child!==body&&child.tagName!=="SUMMARY")child.remove();
  details.open=false;body.replaceChildren();body.onsubmit=e=>e.preventDefault();
  getGroup(s.group||"").grid.append(el);r={el,title,badge,statuses,body,key,group:s.group||""};readerCards.set(key,r);head.insertBefore(dragHandle(el,key,"screens",r.group),badge)
 }return r
}
async function refresh(){if(!layoutLoaded){layout=await api("/api/operator/layout");layoutLoaded=true}const rows=await api("/api/operator/screens"),keys=new Set(),activeReaders=new Map();latestRows=rows;const audioLink=q("operator-audio-manager");if(audioLink)audioLink.hidden=!rows.some(s=>s.rights.includes("audio"));sourceGallery(rows);q("identify-manager-open").disabled=identifyBusy||!identifyRows().length;if(q("identify-manager").open&&!identifyBusy)renderIdentifyManager();q("group-action").disabled=!rows.some(s=>s.rights.some(p=>Object.values(groupRights).includes(p)));q("personal-groups").disabled=!rows.length;q("count").textContent=rows.filter(s=>s.status!=="Hors ligne").length+" / "+rows.length+" écrans connecté(s)";for(const s of rows){const k=s.id+":"+s.output;keys.add(k);const r=getReader(s);if(!activeReaders.has(r.key))activeReaders.set(r.key,[]);activeReaders.get(r.key).push(s);const signature=JSON.stringify([s.headless,s.audio_supported,s.rights,s.sources,s.audio_devices,s.folders,s.identify,s.identified,s.maintenance,s.settings,s.audio_route,s.display_capture,s.capture_consent]);let c=cards.get(k);if(!c||c.signature!==signature&&!c.a.contains(document.activeElement)){const n=build(s);n.signature=signature;if(c)c.a.replaceWith(n.a);cards.set(k,n);c=n}if(c.a.parentElement!==r.body)r.body.append(c.a);c.title.textContent=s.headless?"Lecteur audio autonome":"Écran "+(Number(s.output)+1)+(s.output_name?" · "+s.output_name:"")+(s.width&&s.height?" · "+s.width+" × "+s.height:"")+" "}
for(const [k,c] of cards)if(!keys.has(k)){c.a.remove();cards.delete(k)}
for(const [k,r] of readerCards){const outputs=activeReaders.get(k);if(!outputs){r.el.remove();readerCards.delete(k);continue}r.title.textContent=outputs[0].reader_name;r.el.dataset.readerSearch=[r.group,outputs[0].reader_name,...outputs.flatMap(s=>[s.id,s.output_name,"Écran "+(Number(s.output)+1)])].join(" ");const target=r.el.querySelector(".identify"),ident=outputs.find(s=>s.identify);target.hidden=!ident;target.disabled=identifyBusy||!ident;target.setAttribute("aria-pressed",String(!!ident?.identified));target.title=(ident?.identified?"Masquer l’identification de ":"Identifier ")+r.title.textContent;target.setAttribute("aria-label",target.title);renderReaderHealth(r,outputs[0]);const audioRow=outputs.find(s=>s.audio_status),audioBox=r.el.querySelector(".reader-audio-status");audioBox.hidden=!audioRow;if(audioRow){const a=audioRow.audio_status,st=!audioRow.health.online?"offline":a.state==="play"&&a.muted?"muted":a.state||"stop";audioBox.dataset.state=st;audioBox.querySelector(".audio-state").textContent="Audio · "+({play:"En diffusion",muted:"En lecture · son coupé",pause:"En pause",stop:"Arrêté",loading:"Chargement",error:"Erreur",offline:"Hors ligne"}[st]||"En attente");audioBox.querySelector(".audio-title").textContent=["play","muted","pause","loading"].includes(st)?a.title||"":"";audioBox.querySelector(".audio-detail").textContent=audioRow.health.online?a.error||a.device_error||"":"";}const summaryStatuses=r.el.querySelector(".summary-statuses");summaryStatuses.hidden=outputs.length<=1;summaryStatuses.replaceChildren(...(outputs.length>1?outputs.map(s=>{const b=document.createElement("span");badge(b,s.status,"Écran "+(Number(s.output)+1)+" : ");return b}):[]));r.badge.hidden=outputs.length>1;r.statuses.hidden=outputs.length===1;badge(r.badge,outputs[0].status);r.statuses.replaceChildren(...outputs.map(s=>{const b=document.createElement("span");badge(b,s.status,"Écran "+(Number(s.output)+1)+" : ");return b}))}
for(const [name,g] of groups)if(!g.grid.children.length){g.section.remove();groups.delete(name)}
const empty=q("screens").querySelector(".empty");if(rows.length){empty?.remove()}else if(!empty){const box=document.createElement("div");box.className="empty";box.textContent="Aucun écran associé à ton compte. Contacte la régie pour obtenir un accès aux écrans.";q("screens").append(box)}
for(const [name,g] of groups){const members=rows.filter(s=>(s.group||"")===name);const total=new Set(members.map(s=>s.id)).size,online=new Set(members.filter(s=>s.status!=="Hors ligne").map(s=>s.id)).size;g.count.textContent=online+" / "+total+" lecteur(s) actif(s) · "+members.length+" écran(s)"}
filterReaderCards();
if(!dragging&&!document.activeElement?.closest(".operator-card"))reorder();
}
let identifyBusy=false;
function identifyRows(){const readers=new Map();for(const s of latestRows){if(!s.identify)continue;const row=readers.get(s.id);if(!row||s.output==="0")readers.set(s.id,s)}return [...readers.values()]}
function renderIdentifyManager(){const rows=identifyRows(),list=q("identify-manager-list"),selected=new Set([...list.querySelectorAll("input:checked")].map(x=>x.value)),first=!list.hasChildNodes();list.replaceChildren(...rows.map(s=>{const wrapper=document.createElement("label");wrapper.className="check";wrapper.style.cssText="display:flex;justify-content:space-between;align-items:center;gap:14px;padding:8px 12px;border:1px solid #526076;border-radius:7px";const left=document.createElement("span"),box=document.createElement("input"),name=document.createElement("strong"),status=document.createElement("small");box.type="checkbox";box.value=s.id;box.checked=first||selected.has(s.id);box.disabled=identifyBusy;name.textContent=s.reader_name;left.append(box," ",name);status.textContent=s.status==="Hors ligne"?"Hors ligne":s.identified?"Identification activée":"En ligne";status.style.color=s.identified?"#a1e8b4":"#c5d1df";wrapper.append(left,status);return wrapper}));q("identify-manager").querySelectorAll("button").forEach(b=>b.disabled=identifyBusy);q("identify-manager-open").disabled=identifyBusy||!rows.length}
q("identify-manager-open").onclick=()=>{q("identify-manager-list").replaceChildren();q("identify-manager-message").textContent="";q("identify-manager").showModal();renderIdentifyManager()};
q("identify-manager-close").onclick=()=>q("identify-manager").close();
q("identify-manager").addEventListener("cancel",e=>{if(identifyBusy)e.preventDefault()});
for(const [id,on] of [["identify-select-all",true],["identify-unselect-all",false]])q(id).onclick=()=>q("identify-manager-list").querySelectorAll("input").forEach(x=>x.checked=on);
async function identifySelection(enabled,all=false){if(identifyBusy)return;const ids=all?identifyRows().map(s=>s.id):[...q("identify-manager-list").querySelectorAll("input:checked")].map(x=>x.value);if(!ids.length){slResult("Sélectionne au moins un écran.",true);return}identifyBusy=true;renderIdentifyManager();try{const result=await api("/api/operator/identify",{ids,enabled});q("identify-manager-message").textContent=result.count+" lecteur(s) modifié(s).";slResult(result.count+" lecteur(s) modifié(s).");await refresh()}catch(e){q("identify-manager-message").textContent=e.message;slResult(e.message,true)}finally{identifyBusy=false;renderIdentifyManager()}}
q("identify-selected-show").onclick=()=>identifySelection(true);q("identify-selected-hide").onclick=()=>identifySelection(false);q("identify-hide-all").onclick=()=>identifySelection(false,true);
q("logout").onclick=run(async()=>{if(!await slConfirm("Tu reviendras à la page de connexion de la régie.","Me déconnecter","logout"))return;await api("/api/session/deconnexion",{});location.href="/connexion?etat=fermee"});refresh().catch(e=>{q("message").textContent=e.message;window.showToast?.("Erreur de communication","error",e.message)});setInterval(()=>refresh().catch(e=>{q("message").textContent=e.message;window.showToast?.("Erreur de communication","error",e.message)}),3000);
</script></html>"""
_dashboard_markup = (ROOT / "tableau.html").read_text(encoding="utf-8")
def shared_dashboard_template(name):
    start = _dashboard_markup.index('<template id="' + name + '">')
    end = _dashboard_markup.index("</template>", start) + len("</template>")
    return _dashboard_markup[start:end]
OPERATOR_TOASTS = """<div id="toasts" popover="manual" hidden></div>
<template id="toast-template">
  <div class="toast">
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path class="toast-warning" d="M12 3 2.8 20h18.4L12 3Zm0 6v4m0 3h.01"/>
      <path class="toast-check" d="m5 12 4 4L19 6"/>
    </svg>
    <div><strong class="toast-title"></strong><p class="toast-detail"></p></div>
  </div>
</template><script>{const select=(node,selector)=>node.querySelector(selector);const toastStack = document.querySelector("#toasts");
const toastTemplate = document.querySelector("#toast-template");
const visibleToasts = new Map();
const recentErrorToasts = new Map();
function dismissToast(key) {
  const toast = visibleToasts.get(key);
  if (!toast) return;
  clearTimeout(toast.timer);
  toast.element.remove();
  visibleToasts.delete(key);
  if (!visibleToasts.size) {
    if (toastStack.hidePopover && toastStack.matches(":popover-open")) toastStack.hidePopover();
    toastStack.hidden = true;
  }
}
function showToast(title, tone, detail = "") {
  const key = tone === "error" && detail ? JSON.stringify(["error",detail]) : JSON.stringify([title,tone,detail]);
  if(tone==="error"){const now=Date.now();for(const [k,t] of recentErrorToasts)if(now-t>=30000)recentErrorToasts.delete(k);if(recentErrorToasts.has(key))return;recentErrorToasts.set(key,now)}
  let toast = visibleToasts.get(key);
  if (!toast) {
    if (visibleToasts.size >= 4) dismissToast(visibleToasts.keys().next().value);
    const element = toastTemplate.content.firstElementChild.cloneNode(true);
    element.dataset.tone = tone;
    element.setAttribute("role", tone === "success" ? "status" : "alert");
    select(element,".toast-title").textContent = title;
    select(element,".toast-detail").textContent = detail;
    toast = {element};
    visibleToasts.set(key, toast);
    toastStack.append(element);
    toastStack.hidden = false;
    if (toastStack.showPopover && toastStack.matches(":popover-open")) toastStack.hidePopover();
    toastStack.showPopover?.();
  }
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => dismissToast(key), 7000);
}
window.showToast=showToast;}</script>"""
# Standalone managers reuse exactly the dashboard toast markup, styling and timing.
def management_toasts(page):
    binary = isinstance(page, bytes)
    if binary:
        page = page.decode("utf-8")
    style = _dashboard_markup.split("<style>", 1)[1].split("</style>", 1)[0]
    toast_css = "\n".join(line for line in style.splitlines() if line.startswith(("#toasts", ".toast")))
    toast_css += "\n#toasts{z-index:10000}"
    page = page.replace("<script>", "<style>" + toast_css + "</style>" + OPERATOR_TOASTS + "<script>", 1)
    return page.encode("utf-8") if binary else page


OVERLAY_MANAGER = management_toasts(OVERLAY_MANAGER)
RETURN_MANAGER = management_toasts(RETURN_MANAGER)
PERSONAL_MEDIA_PAGE = management_toasts(PERSONAL_MEDIA_PAGE)
USERS_PAGE = management_toasts(USERS_PAGE)

OPERATOR_PAGE = OPERATOR_PAGE.replace("</html>", OPERATOR_TOASTS + SHARED_ACTION_DIALOG + PERSONAL_MEDIA_DIALOG + "</html>").replace("__SHARED_STYLE__", _dashboard_markup.split("<style>", 1)[1].split("</style>", 1)[0]).replace("__OP_VERSION__", SOFTWARE_VERSION).replace("__SHARED_TEMPLATES__", shared_dashboard_template("card") + shared_dashboard_template("preview-template"))
CONSOLE_UI = r"""<style>
#console-lock-dialog{width:min(440px,92vw)}#console-lock-dialog label{display:block;margin:12px 0}#console-lock-dialog [hidden]{display:none!important}#console-lock-dialog input{width:100%}#console-lock-state{color:#ffc56c;font-weight:700}
</style><dialog id="console-lock-dialog"><form class="dialog-body" id="console-lock-form"><h2 id="console-lock-title"></h2><p id="console-lock-info"></p><label>Code (6 à 12 chiffres)<input id="console-pin" type="password" inputmode="numeric" pattern="[0-9]{6,12}" required autocomplete="off"></label><label id="console-confirm-label">Confirmer le code<input id="console-pin-confirm" type="password" inputmode="numeric" autocomplete="off"></label><p id="console-lock-error" role="alert"></p><div class="actions"><button type="button" id="console-cancel">Annuler</button><button class="primary" id="console-submit">Valider</button></div></form></dialog><script>
(()=>{const q=id=>document.getElementById(id),header=document.querySelector("header"),dialog=q("console-lock-dialog");if(!header)return;
const lock=document.createElement("button"),monitor=document.createElement("button"),state=document.createElement("span");lock.type="button";lock.textContent="Verrouiller";monitor.type="button";let monitorWindow=null;monitor.onclick=()=>{try{if(monitorWindow&&!monitorWindow.closed){monitorWindow.focus();return}const width=Math.min(1500,screen.availWidth),height=Math.min(1000,screen.availHeight);monitorWindow=window.open("/monitoring","soundlive-monitoring","popup=yes,width="+width+",height="+height+",resizable=yes,scrollbars=yes");if(monitorWindow){monitorWindow.focus();return}}catch{}alert("La fenêtre Monitoring a été bloquée par le navigateur. Autorise les fenêtres popup pour cette adresse, puis réessaie.")};monitor.textContent="Monitoring";state.id="console-lock-state";if(location.pathname!=="/monitoring"){const anchor=document.getElementById("open-connections");if(anchor){anchor.after(monitor,lock);header.append(state);}else header.append(monitor,lock,state);}else header.append(state);
let current={locked:false},ready=false;const originalFetch=window.fetch.bind(window);
async function request(path,data){const r=await originalFetch(path,data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});const v=await r.json();if(!r.ok)throw Error(v.error||"Requête refusée");return v}
function update(v){current={...current,...v};ready=true;document.body.classList.toggle("console-locked",current.locked);lock.textContent=current.locked?"Déverrouiller":"Verrouiller";state.textContent=current.locked?"Console verrouillée":""}
function show(){if(dialog.open)return;q("console-lock-title").textContent=current.locked?"Déverrouiller la console":"Verrouiller la console";q("console-lock-info").textContent="Connecté : "+(current.username||"regie")+(current.connected_at?" · depuis "+new Date(current.connected_at*1000).toLocaleDateString("fr-FR",{timeZone:"Europe/Paris",day:"2-digit",month:"2-digit",year:"numeric"})+" à "+new Date(current.connected_at*1000).toLocaleTimeString("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"}).replace(/^(\d{2}):(\d{2}):(\d{2})$/,"$1h$2s$3"):"");q("console-confirm-label").hidden=current.locked;q("console-pin-confirm").required=!current.locked;q("console-pin").value=q("console-pin-confirm").value="";q("console-lock-error").textContent="";dialog.showModal()}
lock.onclick=show;q("console-cancel").onclick=()=>dialog.close();
q("console-lock-form").onsubmit=async e=>{e.preventDefault();const code=q("console-pin").value;if(!current.locked&&code!==q("console-pin-confirm").value){q("console-lock-error").textContent="Les codes diffèrent.";window.showToast?.("Verrouillage","error","Les codes diffèrent.");return}try{update(await request(current.locked?"/api/console/unlock":"/api/console/lock",{code}));dialog.close()}catch(e){q("console-lock-error").textContent=e.message;window.showToast?.("Console","error",e.message)}};
window.fetch=async (...args)=>{const r=await originalFetch(...args);if(r.status===423){update({locked:true});show()}return r};
document.addEventListener("click",e=>{if(!ready||!current.locked||dialog.contains(e.target)||lock.contains(e.target)||monitor.contains(e.target)||e.target.closest("summary")||e.target.closest("#reader-search,#reader-state,#reader-columns,#reader-filter-reset,#source-search,#source-filter,#source-columns,#monitor-search,#monitor-filter,#monitor-columns,#monitor-return-dialog,#monitor-alert-dialog,#monitor-alert-toggle,#monitor-fullscreen,#monitor-exit-fullscreen,#source-full,#source-exit,#monitor-sources,.monitor-group-label,.monitor-card .card-heading")||e.target.closest("#logout,#session-logout,#monitor-back")||e.target.closest('dialog[data-action-kind="logout"]')||e.target.closest('dialog button[name="cancel"],#sl-cancel'))return;if(e.target.closest("button,a,input,select,textarea,[draggable=true]")){e.preventDefault();e.stopImmediatePropagation();show()}},true);
document.addEventListener("submit",e=>{if(current.locked&&!dialog.contains(e.target)&&!e.target.closest('dialog[data-action-kind="logout"]')){e.preventDefault();e.stopImmediatePropagation();show()}},true);
const refresh=()=>request("/api/console").then(update).catch(()=>{});refresh();setInterval(refresh,3000);
})();</script>"""
MONITOR_PAGE = r"""<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Monitoring · SoundLive NDI</title><style>__SHARED_STYLE__
#monitor-exit-fullscreen{position:fixed;bottom:8px;right:8px;z-index:9;padding:6px;border-radius:8px;background:var(--panel);opacity:.85;display:flex;align-items:center;gap:6px}#monitor-exit-fullscreen[hidden],#monitor-fullscreen[hidden]{display:none!important}#monitor-exit-fullscreen:hover{opacity:1}#monitor-exit-fullscreen svg,#monitor-fullscreen svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.7;vertical-align:middle}html:fullscreen{background:var(--bg);overflow:auto}html:fullscreen body.monitor-page main{width:96vw}.monitor-card{background:var(--panel)}#monitor-groups{display:grid;grid-template-columns:repeat(var(--monitor-columns,3),minmax(0,1fr));gap:12px;align-items:start}#monitor-groups .monitor-group:not([hidden]){display:block;grid-column:span var(--group-span,1);min-width:0;margin:0;padding:10px;border:1px solid var(--monitor-group-color,var(--edge));border-radius:10px;background:#ffffff03}#monitor-groups .monitor-grid{display:grid;grid-template-columns:repeat(var(--group-span,1),minmax(0,1fr));gap:10px;align-items:start}#monitor-groups .monitor-group-header{cursor:grab;user-select:none}#monitor-groups .monitor-group-header .screen-group-title{margin:0;font-size:.9rem}#monitor-groups .monitor-card .screen-group-title{margin:0;font-size:.78rem;color:var(--sub)}#monitor-groups .monitor-group-header{width:100%;box-sizing:border-box;margin:0 0 10px}#monitor-groups .monitor-group-label{min-height:0;margin:0 0 10px;padding:6px 8px}body.monitor-page main{width:96vw;max-width:none}.monitor-card{min-width:0}#monitor-groups .monitor-card{padding:14px;border-top:3px solid var(--monitor-group-color,var(--edge))}.monitor-group-label,.monitor-group-header{min-height:38px;padding:5px 7px;margin:0 0 12px;border-radius:6px;background:#ffffff08;border-left:3px solid var(--monitor-group-color,var(--edge));color:var(--sub);font-size:.78rem;overflow-wrap:anywhere}.monitor-group-header h2{font-size:.82rem;line-height:1.25;font-weight:600}.monitor-group-label{display:flex;align-items:center}.monitor-group-label[hidden]{display:none!important}#monitor-groups .monitor-card .metric{padding:7px 5px}#monitor-groups .monitor-card .metric strong{font-size:.86rem}#monitor-groups .monitor-card .metric span{font-size:.72rem}.monitor-group>.screen-group-title{margin:0 0 14px}.monitor-metrics .metric{grid-template-columns:16px minmax(0,1fr)}.monitor-metrics .metric.disk{grid-column:1/-1;display:flex;flex-wrap:wrap}.monitor-metrics .metric.disk strong{margin-inline-start:auto}.monitor-group-header{display:flex;align-items:center;gap:10px;margin-bottom:14px}.monitor-group-header h2{flex:1}.monitor-group-header .drag-handle{font-size:1.3rem}.monitor-metrics .traffic-readings{grid-column:1/-1}.monitor-metrics .metric span{min-width:0}#monitor-alert-toggle[aria-pressed="true"]{color:#ffc078}#monitor-alert-list{padding-left:20px}#monitor-alert-list li{margin:8px 0;overflow-wrap:anywhere}.monitor-metrics .metric span{white-space:normal;overflow:visible;text-overflow:clip}.monitor-metrics .metric strong{white-space:normal}.monitor-toolbar select{width:auto}.monitor-toolbar input{width:auto}.monitor-output .identify[aria-pressed="true"]{color:var(--green);border-color:var(--green)}@media(max-width:570px){#monitor-groups{grid-template-columns:1fr}}.monitor-card[data-alert="red"]{background:color-mix(in srgb,var(--panel) 88%,#e25768 12%);border-color:#e2576866}.monitor-card[data-alert="orange"]{background:color-mix(in srgb,var(--panel) 88%,#e9a34b 12%);border-color:#e9a34b66}.monitor-card[data-alert="green"]{background:color-mix(in srgb,var(--panel) 90%,#8de0ad 10%);border-color:#8de0ad66}.monitor-card[data-maintenance="true"]{background:var(--panel);border-color:var(--edge)!important}.monitor-group-label,.monitor-group-header{font-weight:600;justify-content:space-between}.monitor-group-label .group-caption{min-width:0;flex:1}.monitor-maintenance{color:var(--sub);font-size:.8rem;margin:0 0 8px}.monitor-maintenance[hidden]{display:none!important}.monitor-output{min-width:0}.monitor-output legend{box-sizing:border-box;max-width:100%;white-space:normal;overflow-wrap:anywhere;line-height:1.25;font-size:1rem}.monitor-output legend .monitor-legend-text{display:inline;white-space:normal}.monitor-output .row{flex-wrap:wrap}.monitor-output p:empty{display:none}.monitor-output img{width:100%;display:block;margin-top:8px;border-radius:6px}.monitor-output img[hidden],.monitor-card[hidden],.monitor-group[hidden]{display:none!important}.monitor-group{margin:24px 0}.monitor-group summary{font-weight:700;cursor:pointer}.monitor-toolbar{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:16px 0}.monitor-toolbar input{flex:1;min-width:180px}.monitor-metrics{margin:8px 0 18px}.monitor-metrics .metric strong{grid-column:1/-1}#monitor-regie .monitor-metrics{grid-column:1/-1;margin:0}#monitor-regie .regie-system{grid-column:1/-1}#monitor-regie .regie-system .metrics{grid-template-columns:repeat(4,minmax(0,1fr))}#monitor-regie .regie-system .metric.disk{grid-column:auto;display:grid}#monitor-regie .regie-system .metric.disk strong{margin-inline-start:0}#monitor-regie .regie-system .disk-free{grid-column:1/-1}#monitor-regie-interface:disabled{opacity:1;color:var(--text);cursor:default}#monitor-regie .traffic-help{grid-column:1/-1;margin:0} .monitor-metrics .traffic-interface-label{grid-column:1/-1;margin:0}@media(max-width:650px){#monitor-regie .regie-system .metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}#monitor-regie-status{grid-column:1/-1;margin:0;color:var(--sub)}.monitor-status{font-weight:700}.monitor-handle,.monitor-group-label[draggable=true],.monitor-card .card-heading[draggable=true]{cursor:grab;user-select:none}.monitor-handle{color:#c9bdcc}.monitor-card.dragging{opacity:.55}.monitor-card.drop-target{outline:2px solid #a9d6ff;outline-offset:2px}.monitor-card[data-alert="red"] .monitor-status{color:#ffbac2}.monitor-card[data-alert="orange"] .monitor-status{color:#ffd094}
.popup-item-toggle{font-size:.72rem;padding:4px 7px;margin:5px 0;white-space:normal;width:fit-content;min-width:0;max-width:100%;justify-self:start;align-self:start;flex:0 0 auto;display:inline-flex;align-items:center}.popup-item-toggle[aria-pressed="true"]{color:#ffc078;border-color:#ffc07866}#monitor-alert-dialog[data-recovery="true"]{border-color:#8de0ad;background:color-mix(in srgb,var(--panel) 88%,#8de0ad 12%)}#monitor-alert-dialog[data-recovery="true"] h2,#monitor-alert-list li[data-recovery="true"]{color:#8de0ad}#monitor-alert-list li[data-recovery="true"]{border-left:3px solid #8de0ad;padding-left:8px}#monitor-alert-list li[data-recovery="false"]{color:#ffbac2;border-left:3px solid #e25768;padding-left:8px}#monitor-alert-list{max-height:50vh;overflow:auto}.monitor-info-button{display:inline-flex;align-items:center;gap:5px;max-width:100%;width:fit-content;min-width:0;min-height:0;font-size:.72rem;padding:4px 7px;margin:5px 0;white-space:normal;line-height:1.35;align-self:start;justify-self:start;flex:0 0 auto}.popup-item-toggle{min-height:0;line-height:1.35}.monitor-action-row{display:flex;align-items:stretch;gap:6px;flex-wrap:wrap}.monitor-action-row>.monitor-info-button,.monitor-action-row>.popup-item-toggle{margin:0;align-self:stretch}.monitor-info-button svg{flex:none}.monitor-info-button svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round}.monitor-facts-dialog{width:min(580px,calc(100vw - 24px));max-height:90dvh;overflow:auto}.monitor-facts-dialog .facts{margin:12px 0}.monitor-facts-dialog .dialog-heading svg{background:#20364a;color:#a9d6ff}.monitor-facts-dialog .facts dd{white-space:normal}.monitor-metrics .metric.battery,.monitor-metrics .metric.thermal{grid-column:auto;min-width:0}.monitor-metrics .metric.battery strong,.monitor-metrics .metric.thermal strong{white-space:normal}.monitor-info-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.monitor-info-row .monitor-info-button{margin-left:auto}</style><header><span class="mark"></span><strong>SoundLive-NDI · Monitoring des Lecteurs et Régie</strong><span class="connected-user">Connecté : <strong>__CONNECTED_USER__</strong></span><button type="button" id="monitor-fullscreen"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3H3v6m12-6h6v6M3 15v6h6m12-6v6h-6"/></svg> Plein écran</button><button type="button" id="monitor-sources">Monitoring des sources NDI</button><button type="button" id="monitor-back">Retour au pilotage</button></header><button type="button" id="monitor-exit-fullscreen" title="Quitter le plein écran (Échap)" aria-label="Quitter le plein écran (Échap)" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 9h6V3m12 6h-6V3M9 21v-6H3m12 6v-6h6"/></svg> Quitter le plein écran</button><main><div class="heading"><h1>Monitoring des lecteurs et régies</h1></div><article class="monitor-card traffic-panel" id="monitor-regie"><h2>État de la régie</h2><p id="monitor-regie-status">Connexion…</p><div class="regie-system"><div class="monitor-metrics metrics" id="monitor-regie-metrics"></div></div><label>Interface à mesurer<select id="monitor-regie-interface" disabled><option>Mesure indisponible</option></select></label><div class="traffic-readings" id="monitor-regie-traffic"></div><p class="small traffic-help">Trafic total de l’interface sélectionnée, NDI compris lorsque ce PC diffuse.</p></article><div class="monitor-toolbar"><label for="monitor-search">Rechercher</label><input type="search" id="monitor-search" placeholder="Lecteur, écran, groupe…"><label for="monitor-filter">État</label><select id="monitor-filter"><option value="all">Tous les lecteurs</option><option value="online">En ligne</option><option value="offline">Hors ligne</option><option value="red">En erreur</option><option value="orange">Avertissement</option></select><label for="monitor-columns">Colonnes</label><select id="monitor-columns"><option value="auto" selected>Auto</option><option value="2">2</option><option value="3">3</option><option value="4">4</option><option value="6">6</option></select><button type="button" id="monitor-alert-toggle" aria-pressed="false">Ignorer toutes les popups</button><button type="button" id="monitor-alert-enable-all">Tout réactiver</button><span id="monitor-count" role="status"></span></div><p id="monitor-error" role="alert"></p><div id="monitor-empty" class="empty" role="status" hidden></div><div id="monitor-groups"></div></main><dialog id="monitor-return-dialog"><div class="dialog-body"><h2>Retour au pilotage</h2><p>Fermer le monitoring et revenir à la régie ?</p><div class="actions"><button type="button" id="monitor-return-cancel" autofocus>Annuler</button><button type="button" class="primary" id="monitor-return-confirm">Confirmer</button></div></div></dialog><dialog id="monitor-alert-dialog"><div class="dialog-body"><h2>Alerte monitoring</h2><p>La régie ou un ou plusieurs lecteurs ne répondent plus.</p><ul id="monitor-alert-list" aria-live="polite"></ul><div class="actions"><button type="button" id="monitor-alert-ignore">Ignorer toutes les alertes popup</button><button type="button" class="primary" id="monitor-alert-close" autofocus>Fermer</button></div></div></dialog><dialog class="monitor-facts-dialog" id="monitor-facts-dialog" aria-labelledby="monitor-facts-dialog-title"><div class="dialog-body"><div class="dialog-heading"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10h.01"/></svg><div><h2 id="monitor-facts-dialog-title">Informations</h2><p class="small" id="monitor-facts-dialog-subtitle"></p></div></div><dl class="facts" id="monitor-facts-dialog-facts"></dl><div class="actions"><button type="button" class="primary" id="monitor-facts-dialog-close">Fermer</button></div></div></dialog><script>
(()=>{const q=id=>document.getElementById(id),groups=new Map(),cards=new Map();let user="",busy=false,previewBusy=false,drag=null;document.body.classList.add("monitor-page");const full=q("monitor-fullscreen"),exitFull=q("monitor-exit-fullscreen");const syncFullscreen=()=>{full.hidden=!!document.fullscreenElement;exitFull.hidden=!document.fullscreenElement};full.disabled=!document.fullscreenEnabled||!document.documentElement.requestFullscreen;if(full.disabled)full.title="Plein écran indisponible dans ce navigateur";full.onclick=async()=>{try{await document.documentElement.requestFullscreen()}catch(e){monitorError("Plein écran indisponible : "+e.message)}};exitFull.onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen()}catch(e){monitorError(e.message)}};document.addEventListener("fullscreenchange",syncFullscreen);syncFullscreen();let sourcesWindow=null;q("monitor-sources").onclick=()=>{try{if(sourcesWindow&&!sourcesWindow.closed){sourcesWindow.focus();return}sourcesWindow=window.open("/monitoring-sources","soundlive-monitoring-sources","popup=yes,width="+Math.min(1500,screen.availWidth)+",height="+Math.min(1000,screen.availHeight)+",resizable=yes,scrollbars=yes");if(sourcesWindow){sourcesWindow.focus();return}}catch{}monitorError("Autorise les fenêtres popup pour ouvrir le monitoring des sources NDI.")};const backDialog=q("monitor-return-dialog");q("monitor-back").onclick=()=>backDialog.showModal();q("monitor-return-cancel").onclick=()=>backDialog.close();q("monitor-return-confirm").onclick=()=>{backDialog.close();try{if(window.opener&&!window.opener.closed&&window.opener.location.origin===location.origin&&window.opener.location.pathname==="/"){window.opener.focus();window.close();if(!window.closed)location.href="/";return}}catch{}location.href="/"};q("monitor-columns").onchange=()=>{document.body.style.setProperty("--monitor-columns",q("monitor-columns").value==="auto"?String(Math.max(1,Math.min(6,Math.floor((q("monitor-groups").clientWidth+12)/322)))):q("monitor-columns").value);requestAnimationFrame(()=>filter());try{localStorage.setItem("soundlive-monitor-columns",q("monitor-columns").value)}catch{}};try{const saved=localStorage.getItem("soundlive-monitor-columns");if(["auto","2","3","4","6"].includes(saved))q("monitor-columns").value=saved}catch{}q("monitor-columns").onchange();window.addEventListener("resize",()=>{if(q("monitor-columns").value==="auto")q("monitor-columns").onchange()});
function monitorError(message){q("monitor-error").textContent=message;window.showToast?.("Erreur monitoring","error",message)}
const norm=s=>String(s??"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n}
async function api(path,data){const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),path==="/api/monitoring"?5000:15000);try{const options=data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)};const r=await fetch(path,{...options,signal:controller.signal,cache:"no-store"});if(r.status===401){location.href="/connexion?etat=expiree";throw Error("Session expirée")}const v=await r.json();if(!r.ok)throw Error(v.error||"Requête refusée");return v}catch(e){if(e.name==="AbortError")throw Error("Délai de réponse dépassé");throw e}finally{clearTimeout(timer)}}
const ratio=(a,b)=>typeof a==="number"&&b>0?100*a/b:null;
function metrics(m){return [["CPU",m.cpu_pct],["RAM",ratio(m.ram_used,m.ram_total)],["Disque",ratio(m.disk_used,m.disk_total)]]}
function high(m){return metrics(m).some(([k,v])=>typeof v==="number"&&v>=85)}
const metricIcons={"Réseau":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M3 9a15 15 0 0 1 18 0M6 13a10 10 0 0 1 12 0m-9 4a5 5 0 0 1 6 0m-3 3h.01\"/></svg>","CPU":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><rect x=\"6\" y=\"6\" width=\"12\" height=\"12\" rx=\"2\"/><rect x=\"9\" y=\"9\" width=\"6\" height=\"6\" rx=\"1\"/><path d=\"M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3\"/></svg>","RAM":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><rect x=\"2\" y=\"7\" width=\"20\" height=\"10\" rx=\"2\"/><path d=\"M6 10v4m4-4v4m4-4v4m4-4v4M5 17v3m5-3v3m5-3v3m4-3v3\"/></svg>","Disque":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><rect x=\"3\" y=\"4\" width=\"18\" height=\"16\" rx=\"2\"/><path d=\"M3 13h18m-14 3.5h.01m4 0h.01\"/></svg>","Réception":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M12 3v13m-5-5 5 5 5-5M4 16v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4\"/></svg>","Émission":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M12 16V3m-5 5 5-5 5 5M4 16v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4\"/></svg>"};
function tile(k,v,level="",cls=""){const n=el("div","metric "+cls);n.dataset.level=level;n.innerHTML=metricIcons[k];n.append(el("span","",k),el("strong","",v));return n}
const level=(v,low=65,high=85)=>!Number.isFinite(v)?"":v>=high?"bad":v>=low?"warn":"good";
const rate=v=>Number.isFinite(v)?v.toLocaleString("fr-FR",{maximumFractionDigits:2})+" Mbit/s":"—";
function drawMetrics(node,m,latency,online=true){const network=tile("Réseau",!online?"Hors ligne":Number.isFinite(latency)?Math.round(latency)+" ms":"—",online?level(latency,30,100):"bad","connection");const resources=metrics(m).map(([k,v])=>tile(k,online&&Number.isFinite(v)?Math.round(v)+" %":"—",online?level(v):"",k==="Disque"?"disk":k.toLowerCase()));if(Number.isFinite(m.disk_free))resources[2].append(el("span","disk-free",(m.disk_free/2**30).toLocaleString("fr-FR",{maximumFractionDigits:1})+" Gio libres"));const regie=node.id==="monitor-regie-metrics";const links=m.interfaces||[];let chosen="";try{chosen=localStorage.getItem("soundlive-traffic-interface")||""}catch{}const link=regie?(links.find(x=>x.id===chosen)||(links.length===1?links[0]:null)):m;const traffic=regie?q("monitor-regie-traffic"):el("div","traffic-readings");const rx=tile("Réception",rate(online?link?.rx_mbps:null),"rx","rate-rx"),tx=tile("Émission",rate(online?link?.tx_mbps:null),"tx","rate-tx");traffic.replaceChildren(tx,rx);if(regie){const select=q("monitor-regie-interface");const label=link?[link.name,...(link.addresses||[])].filter(Boolean).join(" · "):links.length?"Aucune interface sélectionnée":"Mesure indisponible";select.replaceChildren(new Option(label,link?.id||""));node.replaceChildren(...resources,network)}else{const caption=el("p","small traffic-interface-label",!online?"Hors ligne":[m.interface_name,m.interface_kind==="wifi"?"Wi-Fi":m.interface_kind==="ethernet"?"Ethernet":"",m.interface_ssid,Number.isFinite(m.rx_mbps)||Number.isFinite(m.tx_mbps)?"Trafic total":"Mesure indisponible"].filter(Boolean).join(" · "));interfaceCaption(caption,m.interface_kind);node.replaceChildren(network,...resources,traffic,caption)}}
const factsDialog=q("monitor-facts-dialog");let factsKey=null;
function infoButton(label,action){const b=el("button","monitor-info-button");b.type="button";b.setAttribute("aria-haspopup","dialog");b.innerHTML="<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M12 11v6m0-10h.01\"/></svg>";b.append(el("span","",label));b.onclick=action;return b}
function gibInfo(n){return Number.isFinite(n)?(n/2**30).toLocaleString("fr-FR",{maximumFractionDigits:2})+" Gio":"—"}
function systemRows(d,m){return [["Nom d’hôte",d.hostname],["Système",d.os],["Architecture",d.architecture],["Modèle",d.model],["Processeur",[d.cpu,d.cores?d.cores+" cœurs logiques":""].filter(Boolean).join(" · ")],["RAM",Number.isFinite(m.ram_used)?gibInfo(m.ram_used)+" utilisée sur "+gibInfo(m.ram_total):gibInfo(m.ram_total)],["Disque",Number.isFinite(m.disk_free)?gibInfo(m.disk_free)+" libres sur "+gibInfo(m.disk_total):gibInfo(m.disk_total)]]}
function showFacts(key,title,subtitle,rows){factsKey=key;updateFacts(title,subtitle,rows);if(!factsDialog.open)factsDialog.showModal()}
function updateFacts(title,subtitle,rows){q("monitor-facts-dialog-title").textContent=title;q("monitor-facts-dialog-subtitle").textContent=subtitle||"";q("monitor-facts-dialog-facts").replaceChildren(...rows.flatMap(([k,v])=>[el("dt","",k),el("dd","",v===null||v===undefined||v===""?"—":String(v))]))}
q("monitor-facts-dialog-close").onclick=()=>factsDialog.close();factsDialog.addEventListener("close",()=>{factsKey=null;renderAlerts()});
function interfaceCaption(caption,kind){const text=caption.textContent;caption.replaceChildren();caption.dataset.kind=kind||"";caption.innerHTML="<svg class=\"wifi-icon\" viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M3 9a15 15 0 0 1 18 0M6 13a10 10 0 0 1 12 0m-9 4a5 5 0 0 1 6 0m-3 3h.01\"/></svg><svg class=\"ethernet-icon\" viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M4 5h16v11h-4v3H8v-3H4zM9 5v4m3-4v4m3-4v4\"/></svg>";caption.append(el("span","",text));}
const seenOnline=new Set(),previousProblems=new Map(),pendingAlerts=new Map(),recoveries=new Map();let eventSequence=0;const connectionStates=new Map();const ignored=new Set(),popupButtons=new Map();let muted=false;
const alertDialog=q("monitor-alert-dialog"),alertToggle=q("monitor-alert-toggle");let latestRegie={};q("monitor-regie").append(infoButton("Informations système de la régie",()=>showFacts("regie","Informations système de la régie",q("monitor-regie-status").textContent,systemRows(latestRegie,latestRegie))),popupButton(null));
function popupAllowed(id,key){return key==="offline"&&!muted&&!ignored.has(id)}
function recordOffline(id,key,message){} // Connectivity events are tracked separately.
function recovered(id,key,message){if(key!=="offline")window.showToast?.("Retour à la normale","success",message)}
function trackConnection(id,name,online){online=online===true;const previous=connectionStates.get(id);connectionStates.set(id,online);if(previous===undefined||previous===online)return;const message=name+" — "+(online?"De nouveau accessible":"Hors ligne");if(popupAllowed(id,"offline")){const event=JSON.stringify([id,"offline",++eventSequence]);(online?recoveries:pendingAlerts).set(event,message+" · "+new Date().toLocaleTimeString("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"}).replace(/^(\d{2}):(\d{2}):(\d{2})$/,"$1h$2s$3"))}try{window.showToast?.(online?"Retour à la normale":"Alerte monitoring",online?"success":"error",message)}catch(e){console.warn("Toast monitoring",e)}}

function clearRecovery(id,key){} // Unacknowledged events remain visible until manual dismissal.
function renderAlerts(){const list=q("monitor-alert-list"),events=[...pendingAlerts,...recoveries].sort((a,b)=>JSON.parse(a[0])[2]-JSON.parse(b[0])[2]),latest=new Map();for(const [key] of events)latest.set(JSON.parse(key)[0],recoveries.has(key));const green=events.length>0&&[...latest.values()].every(Boolean);alertDialog.dataset.recovery=String(green);alertDialog.querySelector("h2").textContent=green?"Retour à la normale":"Alerte monitoring";alertDialog.querySelector("p").textContent="Historique des incidents depuis la dernière validation. Ferme cette fenêtre pour les acquitter.";list.replaceChildren(...events.map(([key,message])=>{const ok=recoveries.has(key),li=el("li","",(ok?"Rétabli — ":"Hors ligne — ")+message+" ");li.dataset.recovery=String(ok);const button=el("button","","Ignorer les popups");button.type="button";button.onclick=()=>setIgnored(JSON.parse(key)[0],true);li.append(button);return li}));if(!muted&&events.length&&!alertDialog.open&&!backDialog.open&&!factsDialog.open&&!document.querySelector("#console-lock-dialog[open]")){try{alertDialog.showModal()}catch(e){console.warn("Popup monitoring",e);alertDialog.show()}}}

function syncPopupButtons(){for(const [id,buttons] of popupButtons){for(const b of buttons){if(!b.isConnected){buttons.delete(b);continue}const off=muted||ignored.has(id);b.textContent=off?"Réactiver les popups":"Ignorer les popups";b.setAttribute("aria-pressed",String(off))}if(!buttons.size)popupButtons.delete(id)}}
function setIgnored(id,value){if(value){ignored.add(id);for(const key of pendingAlerts.keys())if(JSON.parse(key)[0]===id)pendingAlerts.delete(key);for(const key of recoveries.keys())if(JSON.parse(key)[0]===id)recoveries.delete(key)}else{if(muted){muted=false;for(const other of popupButtons.keys())if(other!==id)ignored.add(other);alertToggle.setAttribute("aria-pressed","false");alertToggle.textContent="Ignorer toutes les popups"}ignored.delete(id)}syncPopupButtons();renderAlerts()}
function popupButton(id){const b=el("button","popup-item-toggle");b.type="button";const off=muted||ignored.has(id);b.textContent=off?"Réactiver les popups":"Ignorer les popups";b.setAttribute("aria-pressed",String(off));b.onclick=()=>setIgnored(id,!(muted||ignored.has(id)));if(!popupButtons.has(id))popupButtons.set(id,new Set());popupButtons.get(id).add(b);return b}

let regieProblems=new Map();
function checkRegieAlerts(online,stats={},latency=null){const problems=new Map();if(!online)problems.set("offline","Régie inaccessible — connexion perdue ou délai de réponse dépassé");else{for(const [k,v] of metrics(stats))if(Number.isFinite(v)&&v>=85)problems.set(k,k+" : "+Math.round(v)+" %");if(Number.isFinite(latency)&&latency>=100)problems.set("latency","Latence réseau élevée : "+Math.round(latency)+" ms")}for(const [key,message] of problems)if(!regieProblems.has(key)){clearRecovery(null,key);recordOffline(null,key,"Régie — "+message);if(key!=="offline")window.showToast?.("Alerte régie","error",message)}for(const key of regieProblems.keys())if(!problems.has(key)){const v=key==="latency"?latency:metrics(stats).find(([k])=>k===key)?.[1];if(online&&(key==="offline"||Number.isFinite(v)))recovered(null,key,"Régie — "+(key==="offline"?"De nouveau accessible":key+" revenu sous le seuil : "+Math.round(v)+(key==="latency"?" ms":" %")));else if(key!=="offline")problems.set(key,regieProblems.get(key))}regieProblems=problems;renderAlerts()}
function clearAlerts(){recoveries.clear();pendingAlerts.clear();if(alertDialog.open)alertDialog.close()}
function toggleAlerts(value){muted=value;if(!value)ignored.clear();alertToggle.setAttribute("aria-pressed",String(muted));alertToggle.textContent=muted?"Réactiver toutes les popups":"Ignorer toutes les popups";if(muted)clearAlerts();syncPopupButtons()}
q("monitor-alert-enable-all").onclick=()=>toggleAlerts(false);
alertToggle.onclick=()=>toggleAlerts(!muted);q("monitor-alert-ignore").onclick=()=>toggleAlerts(true);q("monitor-alert-close").onclick=clearAlerts;alertDialog.addEventListener("cancel",e=>{e.preventDefault()});
function checkAlerts(rows){const byReader=new Map();for(const s of rows){if(!byReader.has(s.id))byReader.set(s.id,[]);byReader.get(s.id).push(s)}for(const [id,items] of byReader){const s=items[0],online=items.some(x=>x.online);if(online)seenOnline.add(id);if(!seenOnline.has(id))continue;const problems=new Map();if(items.some(x=>x.maintenance)){continue}else if(!online)problems.set("offline","Lecteur hors ligne");else{for(const x of items){const label=x.headless?"Audio":"Écran "+(Number(x.output)+1)+(x.output_name?" ("+x.output_name+")":"");if(x.status==="Hors ligne")problems.set("output:"+x.output,label+" indisponible");else if(x.error&&x.status!=="Arrêté")problems.set("output:"+x.output,label+" : "+x.error)}for(const [k,v] of metrics(s.metrics))if(Number.isFinite(v)&&v>=85)problems.set(k,k+" : "+Math.round(v)+" %")};const old=previousProblems.get(id)||new Map();for(const [key,message] of problems)if(!old.has(key)){clearRecovery(id,key);recordOffline(id,key,s.name+" — "+message);if(key!=="offline")window.showToast?.("Alerte lecteur","error",s.name+" — "+message)}for(const key of old.keys())if(!problems.has(key)){const v=metrics(s.metrics).find(([k])=>k===key)?.[1];const output=key.startsWith("output:")&&items.find(x=>String(x.output)===key.slice(7));if(online&&(key==="offline"||Number.isFinite(v)||output&&output.status!=="Hors ligne"&&!output.error))recovered(id,key,s.name+" — "+(key==="offline"?"Lecteur de nouveau accessible":Number.isFinite(v)?key+" revenu sous le seuil : "+Math.round(v)+" %":"Écran "+(Number(output.output)+1)+" de nouveau opérationnel"));else if(!key.startsWith("output:")||output)problems.set(key,old.get(key));else pendingAlerts.delete(JSON.stringify([id,key]))}previousProblems.set(id,problems)}for(const id of previousProblems.keys())if(!byReader.has(id)){previousProblems.delete(id);seenOnline.delete(id)}renderAlerts()}
function groupOrderKey(){return "soundlive-monitor-groups:"+user}
let groupDrag=null,dropCard=null;
function clearDrop(){if(dropCard)dropCard.classList.remove("drop-target");dropCard=null}
function finishDrag(){drag=null;groupDrag=null;clearDrop();document.querySelectorAll(".monitor-card.dragging").forEach(a=>a.classList.remove("dragging"))}
function startGroupDrag(e,name){e.stopPropagation();finishDrag();groupDrag=name;e.dataTransfer.setData("text/plain","group:"+name);e.dataTransfer.effectAllowed="move";for(const a of groups.get(name).grid.children)a.classList.add("dragging")}
function startReaderDrag(e,key,name){e.stopPropagation();finishDrag();drag={key,group:name};e.dataTransfer.setData("text/plain","reader:"+key);e.dataTransfer.effectAllowed="move";cards.get(key)?.a.classList.add("dragging")}
const groupRoot=q("monitor-groups");
groupRoot.addEventListener("dragover",e=>{const target=e.target.closest(".monitor-card"),c=target&&cards.get(target.dataset.key);if(!c||!(groupDrag!==null?c.g.name!==groupDrag:drag&&drag.group===c.g.name&&drag.key!==target.dataset.key)){clearDrop();return}e.preventDefault();e.dataTransfer.dropEffect="move";if(dropCard!==target){clearDrop();dropCard=target;target.classList.add("drop-target")}});
groupRoot.addEventListener("dragleave",e=>{if(dropCard&&(!e.relatedTarget||!dropCard.contains(e.relatedTarget)))clearDrop()});
groupRoot.addEventListener("drop",e=>{const target=e.target.closest(".monitor-card"),c=target&&cards.get(target.dataset.key);if(!c)return;if(groupDrag!==null){const from=groups.get(groupDrag)?.d,to=c.g.d;if(from&&from!==to){e.preventDefault();const nodes=[...groupRoot.children];groupRoot.insertBefore(from,nodes.indexOf(from)<nodes.indexOf(to)?to.nextSibling:to);saveGroups()}}else if(drag&&drag.group===c.g.name){const from=cards.get(drag.key)?.a;if(from&&from!==target){e.preventDefault();const grid=c.g.grid,nodes=[...grid.children];grid.insertBefore(from,nodes.indexOf(from)<nodes.indexOf(target)?target.nextSibling:target);try{localStorage.setItem(orderKey(c.g.name),JSON.stringify([...grid.children].map(x=>x.dataset.key)))}catch{}}}finishDrag();filter()});
document.addEventListener("dragend",finishDrag);
function orderGroups(){if(groupDrag!==null||drag)return;let saved=[];try{saved=JSON.parse(localStorage.getItem(groupOrderKey())||"[]")}catch{}const rank=name=>{const n=saved.indexOf(name);return n<0?1e9:n};const parent=q("monitor-groups");const sorted=[...parent.children].sort((a,b)=>rank(a.dataset.group)-rank(b.dataset.group));sorted.forEach((node,index)=>{if(parent.children[index]!==node)parent.insertBefore(node,parent.children[index]||null)})}
function saveGroups(){try{localStorage.setItem(groupOrderKey(),JSON.stringify([...q("monitor-groups").children].map(n=>n.dataset.group)))}catch{}}
function orderKey(group){return "soundlive-monitor-order:"+user+":"+group}
function order(g){let saved=[];try{saved=JSON.parse(localStorage.getItem(orderKey(g.name))||"[]")}catch{}const rank=k=>{const i=saved.indexOf(k);return i<0?1e9:i};const sorted=[...g.grid.children].sort((a,b)=>rank(a.dataset.key)-rank(b.dataset.key));sorted.forEach((node,index)=>{if(g.grid.children[index]!==node)g.grid.insertBefore(node,g.grid.children[index]||null)})}
function group(name){if(groups.has(name))return groups.get(name);const d=el("section","monitor-group screen-group"),title=el("h2","screen-group-title",name||"Sans groupe"),grid=el("div","grid monitor-grid");const header=el("div","monitor-group-header"),handle=el("span","drag-handle","⠿");handle.title="Déplacer le groupe";handle.draggable=true;d.dataset.group=name;header.append(title,handle);header.draggable=true;header.ondragstart=e=>startGroupDrag(e,name);header.ondragend=finishDrag;d.append(header,grid);handle.ondragstart=e=>startGroupDrag(e,name);handle.ondragend=finishDrag;q("monitor-groups").append(d);const g={name,d,title,grid,header,handle};const hash=[...name].reduce((n,ch)=>(n*31+ch.codePointAt(0))>>>0,0);d.style.setProperty("--monitor-group-color","hsl("+(hash%360)+" 45% 58%)");groups.set(name,g);return g}
function card(key,g){if(cards.has(key))return cards.get(key);const a=el("article","monitor-card"),h=el("div","card-heading"),handle=el("span","monitor-handle drag-handle","⠿"),name=el("h2"),meta=el("p","device-meta address"),m=el("div","monitor-metrics metrics"),outputs=el("div");h.append(name,handle);const groupLabel=el("div","monitor-group-label"),groupCaption=el("span","screen-group-title group-caption",g.name||"Sans groupe"),maintenance=el("p","monitor-maintenance");maintenance.hidden=true;groupLabel.append(groupCaption);const information=infoButton("Informations",()=>{const row=cards.get(key)?.lastRow;if(row)showFacts(key,"Informations du lecteur",row.name,readerFacts(row))});const actions=el("div","monitor-action-row");actions.append(information,popupButton(JSON.parse(key)[1]));a.append(groupLabel,h,meta,actions,maintenance,m,outputs);a.dataset.key=key;handle.draggable=true;h.draggable=true;handle.title="Déplacer le lecteur";h.ondragstart=e=>startReaderDrag(e,key,g.name);handle.ondragstart=e=>startReaderDrag(e,key,g.name);h.ondragend=handle.ondragend=finishDrag;g.grid.append(a);const c={a,name,meta,m,outputs,groupLabel,groupCaption,maintenance,views:new Map(),g};cards.set(key,c);return c}
function readerFacts(row){return [...systemRows(row.system||{},row.metrics||{}),["Adresse IP",row.ip],["Version",row.version],["État",row.online?"En ligne":"Hors ligne"],["Réseau",row.metrics?.interface_name],["Type de connexion",row.metrics?.interface_kind==="wifi"?"Wi-Fi":row.metrics?.interface_kind==="ethernet"?"Ethernet":row.metrics?.interface_kind]]}
const legendCanvas=document.createElement("canvas"),legendContext=legendCanvas.getContext("2d");
function fitMonitorLegend(v){
 const legend=v.legend,box=v.box;
 if(!box.isConnected||box.clientWidth<=0||!legendContext)return;
 const bs=getComputedStyle(box),ls=getComputedStyle(legend);
 const available=box.clientWidth-(parseFloat(bs.paddingLeft)||0)-(parseFloat(bs.paddingRight)||0)-(parseFloat(ls.paddingLeft)||0)-(parseFloat(ls.paddingRight)||0)-4;
 if(available<=0)return;
 const max=16,min=11;
 legendContext.font=ls.fontWeight+" "+max+"px "+ls.fontFamily;
 const width=legendContext.measureText(legend.textContent).width;
 const size=Math.max(min,Math.min(max,Math.floor(max*available/Math.max(1,width)*10)/10));
 legend.style.fontSize=size+"px";
 legend.style.whiteSpace=size<=min&&width*min/max>available?"normal":"nowrap";
}
const legendObserver=typeof ResizeObserver==="function"?new ResizeObserver(entries=>{for(const entry of entries){const v=entry.target._monitorLegend;if(v)fitMonitorLegend(v)}}):null;
function output(c,s){let v=c.views.get(s.output);if(!v){const box=el("fieldset","monitor-output video-output"),legend=el("legend"),label=el("span","badge"),row=el("div","row"),button=el("button","identify"),error=el("p","small error"),d=el("details","screen-controls"),title=el("summary","","Aperçu de l’écran"),img=el("img"),note=el("p","small","Aperçu à la demande");img.hidden=true;button.type="button";button.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.3"/></svg>';d.append(title,img,note);row.append(label,button);box.append(legend,row,error,d);c.outputs.append(box);v={box,legend,label,button,error,d,img,note,s};c.views.set(s.output,v);box._monitorLegend=v;legendObserver?.observe(box);d.ontoggle=()=>{if(d.open)capture(v)};button.onclick=async()=>{button.disabled=true;try{await api("/api/monitoring/identify",{id:v.s.id,output:v.s.output,enabled:!v.s.identified});await refresh()}catch(e){monitorError(e.message)}finally{button.disabled=false}}}v.s=s;const titleText=s.headless?"Lecteur audio autonome":"Écran "+(Number(s.output)+1)+(s.output_name?" ("+s.output_name+")":"")+(s.width&&s.height?" · "+s.width+" × "+s.height:"");if(v.legend.textContent!==titleText){v.legend.textContent=titleText;v.legend.title=titleText}fitMonitorLegend(v);v.label.textContent=s.maintenance?"Mise à jour":s.status;v.label.className="badge"+(s.maintenance?" waiting":!s.online||s.status==="Hors ligne"?"":s.status==="Arrêté"?" stopped":s.status==="En attente"?" waiting":" online");v.error.textContent=s.error||"";v.button.hidden=!s.identify;v.button.title=s.identified?"Masquer l’identification":"Identifier l’écran";v.button.setAttribute("aria-label",v.button.title);v.button.setAttribute("aria-pressed",String(!!s.identified));v.button.disabled=!s.online;v.d.hidden=!s.preview;if(!s.preview){v.img.removeAttribute("src");v.img.hidden=true;v.d.open=false}return v}
async function capture(v){if(previewBusy||!v.s.preview||!v.s.online||!v.d.open||v.box.closest("[hidden]"))return;previewBusy=true;try{let p=await api("/api/monitoring/preview",{id:v.s.id,output:v.s.output});const end=Date.now()+18000;while(p.state==="pending"&&Date.now()<end&&v.d.open&&!v.box.closest("[hidden]")){await new Promise(r=>setTimeout(r,1000));if(!v.d.open||v.box.closest("[hidden]")||!v.s.online||!v.s.preview)return;p=await api("/api/preview?"+new URLSearchParams({screen:v.s.id,output:v.s.output}))}if(p.state==="ready"&&p.image&&v.d.open&&v.s.preview){v.img.src="data:image/png;base64,"+p.image;v.img.hidden=false;v.note.textContent="Capture : "+new Date(p.captured*1000).toLocaleTimeString("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"}).replace(/^(\d{2}):(\d{2}):(\d{2})$/,"$1h$2s$3")}else if(v.d.open)v.note.textContent=p.error||"Aperçu indisponible"}catch(e){v.note.textContent=e.message;window.showToast?.("Aperçu indisponible","error",v.s.name+" · "+e.message)}finally{previewBusy=false}}
window.addEventListener("resize",()=>filter());function filter(){const term=norm(q("monitor-search").value),status=q("monitor-filter").value;let n=0;for(const g of groups.values()){let count=0;for(const a of g.grid.children){a.hidden=(!!term&&!norm(a.dataset.search).includes(term))||(status!=="all"&&(status==="online"||status==="offline"?a.dataset.online!==status:a.dataset.alert!==status));if(!a.hidden)count++}g.d.hidden=!count;const all=[...g.grid.children];for(const [index,a] of all.entries()){const c=cards.get(a.dataset.key);if(c){c.groupLabel.hidden=false;c.groupCaption.textContent=(g.name||"Sans groupe")+" · "+(index+1)+"/"+all.length}}if(g.handle.parentNode!==g.header)g.header.append(g.handle);const columns=getComputedStyle(q("monitor-groups")).gridTemplateColumns.split(/\s+/).filter(Boolean).length||3;g.d.style.setProperty("--group-span",String(Math.min(Math.max(1,count),columns)));n+=count}q("monitor-count").textContent=n+" lecteur(s) affiché(s)";const empty=q("monitor-empty");empty.hidden=n!==0||!!q("monitor-error").textContent;empty.textContent=cards.size?"Aucun lecteur ne correspond aux critères de recherche.":"Aucun lecteur associé ou accessible. Ajoute un lecteur depuis la régie pour commencer le monitoring."}
q("monitor-search").oninput=filter;q("monitor-filter").onchange=filter;
async function refresh(){if(busy||drag||groupDrag!==null)return;busy=true;let received=false;try{const start=performance.now(),data=await api("/api/monitoring"),regieLatency=performance.now()-start;received=true;if(drag||groupDrag!==null)return;trackConnection(null,"Régie",true);const connections=new Map();for(const row of data.rows){const state=connections.get(row.id)||{name:row.name,online:false};state.online=state.online||row.online===true&&(row.status!=="Hors ligne"||!!row.maintenance);connections.set(row.id,state)}for(const [id,state] of connections)trackConnection(id,state.name,state.online);for(const id of connectionStates.keys())if(id!==null&&!connections.has(id))connectionStates.delete(id);renderAlerts();checkRegieAlerts(true,data.regie,regieLatency);user=data.username;q("monitor-error").textContent="";q("monitor-regie-status").textContent="En ligne · v"+data.version;q("monitor-regie").dataset.alert=high(data.regie)||regieLatency>=100?"orange":"green";latestRegie=data.regie;drawMetrics(q("monitor-regie-metrics"),data.regie,regieLatency);if(factsDialog.open&&factsKey==="regie")updateFacts("Informations système de la régie",q("monitor-regie-status").textContent,systemRows(latestRegie,latestRegie));const active=new Map();for(const s of data.rows){const key=JSON.stringify([s.group,s.id]);if(!active.has(key))active.set(key,[]);active.get(key).push(s)}for(const [key,c] of cards)if(!active.has(key)){for(const v of c.views.values())legendObserver?.unobserve(v.box);c.a.remove();cards.delete(key)}for(const [key,rows] of active){const s=rows[0],g=group(s.group),c=card(key,g);c.lastRow=s;if(factsDialog.open&&factsKey===key)updateFacts("Informations du lecteur",s.name,readerFacts(s));c.name.textContent=s.name;c.meta.textContent=[s.ip,s.version?"v"+s.version:""].filter(Boolean).join(" · ");drawMetrics(c.m,s.metrics,s.latency,s.online);c.a.dataset.maintenance=String(!!s.maintenance);c.maintenance.hidden=!s.maintenance;c.maintenance.textContent=s.maintenance||"";const readerRows=data.rows.filter(x=>x.id===s.id),missing=rows.filter(x=>!x.online||x.status==="Hors ligne").length;c.a.dataset.alert=s.maintenance?"":readerRows.every(x=>!x.online||x.status==="Hors ligne")||rows.some(x=>x.error&&x.status!=="Arrêté"&&x.status!=="Hors ligne")?"red":missing||high(s.metrics)?"orange":"green";c.a.dataset.online=rows.some(x=>x.online)?"online":"offline";c.a.dataset.search=[s.group,s.name,...rows.map(x=>x.output_name+" Écran "+(Number(x.output)+1))].join(" ");const ids=new Set(rows.map(x=>x.output));for(const [id,v] of c.views)if(!ids.has(id)){legendObserver?.unobserve(v.box);v.box.remove();c.views.delete(id)}for(const x of rows)output(c,x)}for(const [name,g] of groups){if(!g.grid.children.length){g.d.remove();groups.delete(name);continue}const rows=data.rows.filter(x=>x.group===name);g.title.textContent=(name||"Sans groupe")+" · "+new Set(rows.filter(x=>x.online).map(x=>x.id)).size+" / "+new Set(rows.map(x=>x.id)).size+" lecteurs actifs · "+rows.length+" écrans";if(!drag&&groupDrag===null)order(g)}orderGroups();filter();checkAlerts(data.rows)}catch(e){if(!received){q("monitor-regie").dataset.alert="red";q("monitor-regie-status").textContent="Régie inaccessible";trackConnection(null,"Régie",false);renderAlerts();checkRegieAlerts(false);drawMetrics(q("monitor-regie-metrics"),{},null,false)}q("monitor-empty").hidden=true;monitorError(e.message)}finally{busy=false}}
refresh();setInterval(refresh,3000);setInterval(()=>{if(!alertDialog.open&&(pendingAlerts.size||recoveries.size))renderAlerts()},1000);let cursor=0;setInterval(()=>{const views=[...cards.values()].flatMap(c=>[...c.views.values()]).filter(v=>v.d.open&&v.s.preview&&v.s.online&&!v.box.closest("[hidden]"));if(views.length&&!previewBusy)capture(views[cursor++%views.length])},5000);
})();</script></html>""".replace("__SHARED_STYLE__",_dashboard_markup.split("<style>",1)[1].split("</style>",1)[0]).replace("</html>",OPERATOR_TOASTS+"</html>")
NDI_MONITOR_PAGE = r"""<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Monitoring des sources NDI · SoundLive NDI</title><style>__SHARED_STYLE__
body main{width:96vw;max-width:none}.source-toolbar{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:16px 0}.source-toolbar input{flex:1;min-width:160px}.source-toolbar select{width:auto}#source-monitor-grid{display:grid;grid-template-columns:repeat(var(--source-columns,3),minmax(0,1fr));gap:12px;align-items:start}.source-group{grid-column:span 1;min-width:0;padding:10px;border:1px solid var(--group-color,var(--edge));border-radius:10px;background:#ffffff03}.source-group[hidden]{display:none!important}.source-group .monitor-group-header{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px;cursor:grab;user-select:none}.source-group .screen-group-title{margin:0;font-size:.9rem}.source-group-grid{display:grid;grid-template-columns:minmax(0,1fr);gap:10px;align-items:start}.source-group .group-caption{margin:0 0 10px;padding:6px 8px;border-left:3px solid var(--group-color,var(--edge));background:#ffffff08;font-size:.78rem;color:var(--sub)}.emitter-info{margin:0 0 10px;padding:8px;border:1px solid var(--edge);border-radius:6px}.emitter-info .metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin:8px 0 0;align-items:stretch}.emitter-info .metrics>.metric.connection,.emitter-info .metrics>.metric.cpu,.emitter-info .metrics>.metric.ram{grid-column:auto;min-width:0}.emitter-info .metric{padding:7px 5px;grid-template-columns:16px minmax(0,1fr)}.emitter-info .metric strong{grid-column:1/-1;font-size:.86rem;white-space:normal}.emitter-info .metric span{min-width:0;font-size:.72rem;white-space:normal;overflow:visible;text-overflow:clip}.emitter-info .metric.disk{grid-column:1/-1;display:flex;flex-wrap:wrap}.emitter-info .metric.disk strong{margin-inline-start:auto}.emitter-info .traffic-readings,.emitter-info .traffic-interface-label{grid-column:1/-1}.emitter-info[data-state="online"]{background:color-mix(in srgb,var(--panel) 90%,#8de0ad 10%);border-color:#8de0ad66}.emitter-info p{margin:4px 0;font-size:.78rem}.emitter-info .agent-status-row{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap}.emitter-info .agent-status-row .agent-add{margin:0;font-size:.72rem;padding:4px 7px;min-height:0;line-height:1.35;width:fit-content;max-width:100%;white-space:normal}.emitter-info .agent-actions{margin:6px 0}.emitter-info .mobile-resource-row{grid-column:1/-1;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}.emitter-info .mobile-resource-row>.metric{min-width:0}.emitter-info .mobile-resource-row>.metric:only-child{grid-column:1/-1}.emitter-info .charge-icon{fill:currentColor;stroke-width:1.2}.emitter-info .metric.usb-agent-summary{display:block;grid-column:1/-1;min-width:0;padding:7px 8px}.usb-agent-summary>summary{cursor:pointer;list-style:none;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 8px;align-items:center}.usb-agent-summary>summary::-webkit-details-marker{display:none}.usb-agent-summary>summary::after{content:"▾";grid-column:2;grid-row:1;color:var(--sub);font-size:.9rem}.usb-agent-summary[open]>summary::after{content:"▴"}.usb-agent-summary>summary .usb-title{grid-column:1;grid-row:1}.usb-agent-summary>summary .usb-total{grid-column:1/-1;display:block;font-size:.86rem;color:var(--tone);overflow-wrap:anywhere}.usb-agent-summary>summary .usb-status{grid-column:1/-1}.usb-agent-summary .usb-details{margin-top:7px;border-top:1px solid var(--edge);padding-top:2px}.emitter-info .agent-bottom-actions{display:flex;justify-content:flex-end;align-items:center;gap:6px;flex-wrap:wrap;margin:12px 0 0}.emitter-info .agent-bottom-actions button{width:fit-content;max-width:100%;margin:0;padding:4px 8px;font-size:.72rem;min-height:0;white-space:normal}.emitter-info[data-state="offline"]{background:#e2576818}.emitter-info[data-state="orange"]{background:#e9a34b18}.emitter-info[data-state="red"]{background:#e2576828;border-color:#e25768}.source-group.drop-target{outline:2px solid #a9d6ff}.source-group.dragging{opacity:.55}.source-monitor-card{min-width:0;padding:14px;background:var(--panel);overflow-wrap:anywhere}.source-monitor-card[data-online="true"]{background:color-mix(in srgb,var(--panel) 90%,#8de0ad 10%);border-color:#8de0ad66}.source-monitor-card[data-online="false"]{background:color-mix(in srgb,var(--panel) 88%,#e25768 12%);border-color:#e2576866}.source-monitor-card[hidden],.source-monitor-card img[hidden],#source-exit[hidden],#source-full[hidden]{display:none!important}.source-monitor-card img{width:100%;border-radius:6px;margin-top:8px;display:block}.source-monitor-card .card-heading{cursor:grab;user-select:none}.source-monitor-card.drop-target{outline:2px solid #a9d6ff}.source-monitor-card.dragging{opacity:.55}#source-exit{position:fixed;bottom:8px;right:8px;z-index:9;padding:6px;border-radius:8px;background:var(--panel)}#source-exit svg,#source-full svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.7;vertical-align:middle}@media(max-width:550px){#source-monitor-grid{grid-template-columns:1fr}}
#source-alert-toggle[aria-pressed="true"]{color:#ffc078}#source-alert-list{padding-left:20px}#source-alert-list li{margin:8px 0;overflow-wrap:anywhere}.popup-item-toggle{font-size:.72rem;padding:4px 7px;margin:5px 0;white-space:normal;width:fit-content;min-width:0;max-width:100%;justify-self:start;align-self:start;flex:0 0 auto;display:inline-flex;align-items:center}.popup-item-toggle[aria-pressed="true"]{color:#ffc078;border-color:#ffc07866}#source-alert-dialog[data-recovery="true"]{border-color:#8de0ad;background:color-mix(in srgb,var(--panel) 88%,#8de0ad 12%)}#source-alert-dialog[data-recovery="true"] h2,#source-alert-list li[data-recovery="true"]{color:#8de0ad}#source-alert-list li[data-recovery="true"]{border-left:3px solid #8de0ad;padding-left:8px}#source-alert-list li[data-recovery="false"]{color:#ffbac2;border-left:3px solid #e25768;padding-left:8px}#source-alert-list{max-height:50vh;overflow:auto}
#source-agent-dialog{width:min(580px,calc(100vw - 24px));max-height:90dvh;overflow:auto}
#source-agent-dialog .dialog-heading svg{background:#3b202b;color:#ff91a5}
#source-agent-dialog label:not(.check){display:grid;gap:6px;margin:12px 0}
#source-agent-dialog input:not([type="checkbox"]),#source-agent-dialog select{width:100%;min-width:0;box-sizing:border-box}
#source-agent-dialog .agent-result{border:1px solid #8de0ad66;border-radius:10px;padding:14px;margin-top:12px;background:#8de0ad0b}
#source-agent-dialog .agent-result h3{margin:0 0 8px;color:#8de0ad;font-size:1rem}
#source-agent-dialog .agent-copy-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
#source-agent-dialog .agent-copy-row input{flex:1;min-width:160px;font-family:monospace}
#source-agent-dialog .agent-copy-row button{flex:none}
#source-agent-dialog .agent-warning{padding:10px;border:1px solid #ffc07866;border-radius:8px;color:#ffc078;background:#ffc0780c}
#source-agent-dialog .agent-warning label{display:flex;gap:8px;align-items:flex-start}
#source-agent-dialog .agent-warning input{flex:none;margin-top:4px}
#source-agent-dialog [hidden]{display:none!important}
#source-agent-dialog .actions{margin-top:16px;flex-wrap:wrap}
#source-agent-dialog #source-agent-message{overflow-wrap:anywhere;min-height:1em}
.monitor-info-button{display:inline-flex;align-items:center;gap:5px;max-width:100%;width:fit-content;min-width:0;min-height:0;font-size:.72rem;padding:4px 7px;margin:5px 0;white-space:normal;line-height:1.35;align-self:start;justify-self:start;flex:0 0 auto}.popup-item-toggle{min-height:0;line-height:1.35}.monitor-action-row{display:flex;align-items:stretch;gap:6px;flex-wrap:wrap}.monitor-action-row>.monitor-info-button,.monitor-action-row>.popup-item-toggle{margin:0;align-self:stretch}.monitor-info-button svg{flex:none}.monitor-info-button svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round}.monitor-facts-dialog{width:min(580px,calc(100vw - 24px));max-height:90dvh;overflow:auto}.monitor-facts-dialog .facts{margin:12px 0}.monitor-facts-dialog .dialog-heading svg{background:#20364a;color:#a9d6ff}.monitor-facts-dialog .facts dd{white-space:normal}.monitor-metrics .metric.battery,.monitor-metrics .metric.thermal{grid-column:auto;min-width:0}.monitor-metrics .metric.battery strong,.monitor-metrics .metric.thermal strong{white-space:normal}.monitor-info-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.monitor-info-row .monitor-info-button{margin-left:auto}</style><header><span class="mark"></span><strong>SoundLive-NDI · Monitoring des Sources NDI</strong><span class="connected-user">Connecté : <strong>__CONNECTED_USER__</strong></span><button type="button" id="source-full"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3H3v6m12-6h6v6M3 15v6h6m12-6v6h-6"/></svg> Plein écran</button><button type="button" id="source-back">Retour au monitoring des lecteurs</button></header><button type="button" id="source-exit" title="Quitter le plein écran (Échap)" aria-label="Quitter le plein écran (Échap)" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 9h6V3m12 6h-6V3M9 21v-6H3m12 6v-6h6"/></svg> Quitter le plein écran</button><main><div class="heading"><h1>Monitoring des sources NDI</h1></div><div class="source-toolbar"><label for="source-search">Rechercher</label><input type="search" id="source-search" placeholder="Nom de la source…"><label for="source-filter">État</label><select id="source-filter"><option value="all">Toutes les sources</option><option value="true">Détectées</option><option value="false">Non détectées</option></select><label for="source-columns">Colonnes</label><select id="source-columns"><option value="auto" selected>Auto</option><option value="2">2</option><option value="3">3</option><option>4</option><option>6</option></select><button id="source-agent" class="button-red" type="button" aria-haspopup="dialog" hidden>Ajouter un agent</button><button type="button" id="source-alert-toggle" aria-pressed="false">Ignorer toutes les popups</button><button type="button" id="source-alert-enable-all">Tout réactiver</button><span id="source-count" role="status"></span></div><p id="source-error" role="alert"></p><div id="source-monitor-empty" class="empty" role="status" hidden></div><div id="source-monitor-grid"></div></main><dialog id="source-return"><div class="dialog-body"><h2>Retour au monitoring des lecteurs</h2><p>Fermer cette fenêtre ?</p><div class="actions"><button id="source-cancel" type="button">Annuler</button><button id="source-confirm" type="button" class="primary">Confirmer</button></div></div></dialog><dialog id="source-alert-dialog"><div class="dialog-body"><h2>Alerte monitoring NDI</h2><p>Une ou plusieurs sources NDI, agents émetteurs ou la régie ne répondent plus.</p><ul id="source-alert-list" aria-live="polite"></ul><div class="actions"><button type="button" id="source-alert-ignore">Ignorer toutes les alertes popup</button><button type="button" class="primary" id="source-alert-close" autofocus>Fermer</button></div></div></dialog>
<dialog id="source-agent-dialog" aria-labelledby="source-agent-title">
<div class="dialog-body">
<div class="dialog-heading"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4M12 7v7m-3.5-3.5h7"/></svg><div><h2 id="source-agent-title">Ajouter un agent</h2><p class="small">Associer un ordinateur, un smartphone ou une tablette au monitoring des sources NDI.</p></div></div>
<form id="source-agent-form">
<div id="source-agent-fields">
<label>Émetteur détecté<select id="source-agent-select"><option value="">Saisir un nom manuellement</option></select></label>
<label>Nom de l’appareil NDI<input id="source-agent-host" required maxlength="128" autocomplete="off" spellcheck="false" placeholder="CAM-01"></label>
<p class="small">Utilise le nom exact situé avant les parenthèses dans la source NDI. Exemple : CAM-01 (Scène principale) → CAM-01.</p>
<div id="source-agent-replace" class="agent-warning" hidden><label class="check"><input id="source-agent-rotate" type="checkbox"> Cet agent existe déjà. Je souhaite remplacer son jeton et invalider l’ancienne association.</label></div>
</div>
<div class="agent-result" id="source-agent-result" hidden>
<h3>Agent associé</h3><p class="small" id="source-agent-result-host"></p>
<label>Jeton d’association<div class="agent-copy-row"><input id="source-agent-token" readonly autocomplete="off" spellcheck="false" aria-label="Jeton d’association"><button type="button" id="source-agent-copy">Copier</button></div></label>
<p class="small">Dans SoundLive Camera, ouvre le menu Agent, indique l’adresse de la régie, colle ce jeton, puis active l’agent. Sur un PC, utilise l’installateur de l’agent émetteur.</p>
<p class="small">Le jeton est confidentiel. Copie-le avant de fermer cette fenêtre : il ne sera plus affiché.</p>
</div>
<p id="source-agent-message" role="status" aria-live="polite"></p>
<div class="actions"><button type="button" id="source-agent-close">Annuler</button><button type="submit" class="primary" id="source-agent-submit">Générer le jeton</button></div>
</form>
</div></dialog><dialog class="monitor-facts-dialog" id="source-facts-dialog" aria-labelledby="source-facts-dialog-title"><div class="dialog-body"><div class="dialog-heading"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10h.01"/></svg><div><h2 id="source-facts-dialog-title">Informations</h2><p class="small" id="source-facts-dialog-subtitle"></p></div></div><dl class="facts" id="source-facts-dialog-facts"></dl><div class="actions"><button type="button" class="primary" id="source-facts-dialog-close">Fermer</button></div></div></dialog>__TOASTS__<script>
(()=>{const q=id=>document.getElementById(id),grid=q("source-monitor-grid"),cards=new Map(),groups=new Map();let busy=false,capturing=false,drag=null,cursor=0,accessible=true,user="",order=[],groupOrder=[];const el=(tag,cls,txt)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(txt!==undefined)n.textContent=txt;return n};const toast=(title,detail)=>window.showToast?.(title,"error",detail);const error=msg=>{q("source-error").textContent=msg;toast("Monitoring NDI",msg)};
async function api(path,data){const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),path==="/api/monitoring-sources"?5000:15000);try{const r=await fetch(path,{...(data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)}),signal:controller.signal,cache:"no-store"});if(r.status===401){location.href="/connexion?etat=expiree";throw Error("Session expirée")}const v=await r.json();if(!r.ok)throw Object.assign(Error(v.error||"Requête refusée"),{status:r.status});return v}catch(e){if(e.name==="AbortError")throw Error("Délai de réponse dépassé");throw e}finally{clearTimeout(timer)}}
const full=q("source-full"),exit=q("source-exit");function sync(){full.hidden=!!document.fullscreenElement;exit.hidden=!document.fullscreenElement}full.disabled=!document.fullscreenEnabled;full.onclick=()=>document.documentElement.requestFullscreen().catch(e=>error(e.message));exit.onclick=()=>document.exitFullscreen().catch(e=>error(e.message));document.addEventListener("fullscreenchange",sync);sync();
const seenAgents=new Set(),previousProblems=new Map(),pendingAlerts=new Map(),recoveries=new Map(),powerStates=new Map();let eventSequence=0;const connectionStates=new Map();const ignored=new Set(),popupButtons=new Map();let muted=false,seenRegie=false;
const alertDialog=q("source-alert-dialog"),alertToggle=q("source-alert-toggle");
const powerPopupKeys=new Set(["thermal","thermal-critical","cpu-thermal","cpu-thermal-critical","zone-thermal","zone-thermal-critical","power-loss","charge-paused","battery-low"]);
function popupAllowed(id,key){return (key==="offline"||powerPopupKeys.has(key))&&!muted&&!ignored.has(id)}
function queuePowerEvent(id,key,message,ok){
 if(!powerPopupKeys.has(key)||!popupAllowed(id,key))return;
 const event=JSON.stringify([id,key,++eventSequence]);
 const stamp=new Date().toLocaleTimeString("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"}).replace(/^(\d{2}):(\d{2}):(\d{2})$/,"$1h$2s$3");
 (ok?recoveries:pendingAlerts).set(event,message+" · "+stamp);
}
function recordOffline(id,key,message){queuePowerEvent(id,key,message,false)} // Connectivity events are tracked separately.
function recovered(id,key,message){if(key!=="offline"){window.showToast?.("Retour à la normale","success",message);queuePowerEvent(id,key,message,true)}}
function trackConnection(id,name,online){online=online===true;const previous=connectionStates.get(id);connectionStates.set(id,online);if(previous===undefined||previous===online)return;const message=name+" — "+(online?"De nouveau accessible":"Hors ligne");if(popupAllowed(id,"offline")){const event=JSON.stringify([id,"offline",++eventSequence]);(online?recoveries:pendingAlerts).set(event,message+" · "+new Date().toLocaleTimeString("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"}).replace(/^(\d{2}):(\d{2}):(\d{2})$/,"$1h$2s$3"))}try{window.showToast?.(online?"Retour à la normale":"Alerte monitoring",online?"success":"error",message)}catch(e){console.warn("Toast monitoring",e)}}

function clearRecovery(id,key){} // Unacknowledged events remain visible until manual dismissal.
function renderAlerts(){const list=q("source-alert-list"),events=[...pendingAlerts,...recoveries].sort((a,b)=>JSON.parse(a[0])[2]-JSON.parse(b[0])[2]),latest=new Map();for(const [key] of events)latest.set(JSON.stringify(JSON.parse(key).slice(0,2)),recoveries.has(key));const green=events.length>0&&[...latest.values()].every(Boolean);alertDialog.dataset.recovery=String(green);alertDialog.querySelector("h2").textContent=green?"Retour à la normale":"Alerte monitoring NDI";alertDialog.querySelector("p").textContent="Historique des incidents depuis la dernière validation. Ferme cette fenêtre pour les acquitter.";list.replaceChildren(...events.map(([key,message])=>{const ok=recoveries.has(key),li=el("li","",(ok?"Rétabli — ":JSON.parse(key)[1]==="offline"?"Hors ligne — ":"Alerte — ")+message+" ");li.dataset.recovery=String(ok);const button=el("button","","Ignorer les popups");button.type="button";button.onclick=()=>setIgnored(JSON.parse(key)[0],true);li.append(button);return li}));if(!muted&&events.length&&!alertDialog.open&&!back.open&&!q("source-agent-dialog").open&&!q("source-facts-dialog").open&&!document.querySelector("#console-lock-dialog[open]")){try{alertDialog.showModal()}catch(e){console.warn("Popup monitoring",e);alertDialog.show()}}}

function syncPopupButtons(){for(const [id,buttons] of popupButtons){for(const b of buttons){if(!b.isConnected){buttons.delete(b);continue}const off=muted||ignored.has(id);b.textContent=off?"Réactiver les popups":"Ignorer les popups";b.setAttribute("aria-pressed",String(off))}if(!buttons.size)popupButtons.delete(id)}}
function setIgnored(id,value){if(value){ignored.add(id);for(const key of pendingAlerts.keys())if(JSON.parse(key)[0]===id)pendingAlerts.delete(key);for(const key of recoveries.keys())if(JSON.parse(key)[0]===id)recoveries.delete(key)}else{if(muted){muted=false;for(const other of popupButtons.keys())if(other!==id)ignored.add(other);alertToggle.setAttribute("aria-pressed","false");alertToggle.textContent="Ignorer toutes les popups"}ignored.delete(id)}syncPopupButtons();renderAlerts()}
function popupButton(id){const b=el("button","popup-item-toggle");b.type="button";const off=muted||ignored.has(id);b.textContent=off?"Réactiver les popups":"Ignorer les popups";b.setAttribute("aria-pressed",String(off));b.onclick=()=>setIgnored(id,!(muted||ignored.has(id)));if(!popupButtons.has(id))popupButtons.set(id,new Set());popupButtons.get(id).add(b);return b}

function clearAlerts(){recoveries.clear();pendingAlerts.clear();if(alertDialog.open)alertDialog.close()}
function toggleAlerts(value){muted=value;if(!value)ignored.clear();alertToggle.setAttribute("aria-pressed",String(muted));alertToggle.textContent=muted?"Réactiver toutes les popups":"Ignorer toutes les popups";if(muted)clearAlerts();syncPopupButtons()}
q("source-alert-enable-all").onclick=()=>toggleAlerts(false);
alertToggle.onclick=()=>toggleAlerts(!muted);q("source-alert-ignore").onclick=()=>toggleAlerts(true);q("source-alert-close").onclick=clearAlerts;alertDialog.addEventListener("cancel",e=>{e.preventDefault()});
function updateProblems(id,title,problems,confirmed=null){const old=previousProblems.get(id)||new Map();for(const [key,message] of problems)if(!old.has(key)){clearRecovery(id,key);if(key!=="offline")toast(title,message);recordOffline(id,key,message)}for(const key of old.keys())if(!problems.has(key)){if(confirmed?.has(key))recovered(id,key,confirmed.get(key));else if(confirmed!==null)problems.set(key,old.get(key));else{pendingAlerts.delete(JSON.stringify([id,key]));clearRecovery(id,key)}}if(problems.size)previousProblems.set(id,problems);else previousProblems.delete(id)}
function resetAlerts(){connectionStates.clear();ignored.clear();popupButtons.clear();muted=false;alertToggle.setAttribute("aria-pressed","false");alertToggle.textContent="Ignorer toutes les popups";seenAgents.clear();previousProblems.clear();powerStates.clear();seenRegie=false;clearAlerts()}
// Evaluate power/thermal incidents using real measurements only. Keep an
// interrupted supply latched until a positive power reading confirms recovery.
function evaluatePowerAlerts(host,a,state,old,problems,confirmed){
 const m=a.metrics||{},pct=m.battery_pct,temp=m.battery_temp_c,t=thermalInfo(a);
 const knownTemp=Number.isFinite(temp),knownThermal=t.severity!=="";
 const warning=(knownTemp&&temp>=40)||t.severity==="warn"||t.severity==="bad";
 const critical=(knownTemp&&temp>=45)||t.severity==="bad";
 const thermalText=[knownTemp?"batterie "+temp.toFixed(1)+" °C":"",knownThermal?"état thermique "+t.label.toLowerCase():""].filter(Boolean).join(" · ");
 if(warning){
  // When already critical on the first observation, emit only the critical
  // alert; an existing warning stays open until genuinely normal again.
  if(!critical||old.has("thermal"))problems.set("thermal",host+" — Température élevée : "+thermalText);
  if(critical)problems.set("thermal-critical",host+" — Température critique : "+thermalText);
 }
 if(!critical&&(knownTemp||knownThermal)&&(!old.has("thermal-critical")||(!knownTemp||temp<43)&&t.severity!=="bad")){
  if(!warning)confirmed.set("thermal-critical",host+" — Température revenue à la normale : "+thermalText);
  else if(old.has("thermal-critical"))problems.set("thermal-critical",old.get("thermal-critical"));
 }
 if(!warning&&(knownTemp||knownThermal)&&(!knownTemp||temp<38)&&(!knownThermal||t.severity==="good")){
  confirmed.set("thermal",host+" — Température revenue à la normale : "+thermalText);
  confirmed.set("thermal-critical",host+" — Température revenue à la normale : "+thermalText);
 }
 // CPU temperatures use separate thresholds from mobile battery temperatures.
 const cpu=m.cpu_temp_c;
 if(Number.isFinite(cpu)&&["cpu","control","soc"].includes(m.cpu_temp_kind)){
  const label=m.cpu_temp_kind==="soc"?"SoC":m.cpu_temp_kind==="control"?"CPU (Tctl)":"CPU";
  const detail=label+" "+cpu.toFixed(1)+" °C";
  if(cpu>=85&&(cpu<95||old.has("cpu-thermal")))problems.set("cpu-thermal",host+" — Température élevée : "+detail);
  if(cpu>=95)problems.set("cpu-thermal-critical",host+" — Température critique : "+detail);
  else if(old.has("cpu-thermal-critical")&&cpu>=80)problems.set("cpu-thermal-critical",old.get("cpu-thermal-critical"));
  if(cpu<80){confirmed.set("cpu-thermal",host+" — Température revenue à la normale : "+detail);confirmed.set("cpu-thermal-critical",host+" — Température revenue à la normale : "+detail)}
 }
 // Firmware zones are not CPU-die measurements. Use a valid firmware trip
 // point if available; otherwise display the value without CPU thresholds.
 if(m.cpu_temp_kind==="zone"&&Number.isFinite(cpu)&&Number.isFinite(m.zone_critical_c)){
  const trip=m.zone_critical_c,detail="zone thermique "+cpu.toFixed(1)+" °C (seuil firmware "+trip.toFixed(1)+" °C)";
  if(cpu>=trip-5&&(cpu<trip||old.has("zone-thermal")))problems.set("zone-thermal",host+" — Température système élevée : "+detail);
  if(cpu>=trip)problems.set("zone-thermal-critical",host+" — Température système critique : "+detail);
  if(cpu<trip-8){confirmed.set("zone-thermal",host+" — Température système revenue à la normale : "+detail);confirmed.set("zone-thermal-critical",host+" — Température système revenue à la normale : "+detail)}
 }
 const plugged=typeof m.plugged==="boolean"?m.plugged:typeof m.charging==="boolean"?m.charging:null;
 const powered=plugged===true||m.charging===true;
 const level=Number.isFinite(pct)?" · Batterie "+Math.round(pct)+" %":"";
 if(powered){state.wasPowered=true;state.powerLost=false;confirmed.set("power-loss",host+" — Alimentation rétablie"+level)}
 else if(plugged===false&&state.wasPowered){state.powerLost=true}
 if(state.powerLost)problems.set("power-loss",host+(typeof m.plugged==="boolean"?" — Alimentation débranchée":" — Charge interrompue (alimentation non confirmée)")+level);
 if(m.charging===true){state.wasCharging=true;state.chargePaused=false;confirmed.set("charge-paused",host+" — Charge de la batterie reprise"+level)}
 else if(Number.isFinite(pct)&&pct>=99){state.wasCharging=false;state.chargePaused=false;confirmed.set("charge-paused",host+" — Batterie complètement chargée"+level)}
 else if(m.plugged===true&&m.charging===false&&state.wasCharging){state.chargePaused=true}
 // A disconnected supply and a paused charge are distinct. Do not generate
 // a second pause incident when the only new observation is an unplug.
 if(state.chargePaused)problems.set("charge-paused",host+" — Charge suspendue malgré le branchement"+level);
 if(Number.isFinite(pct)&&plugged!==null){
  if(pct<=20&&!powered)problems.set("battery-low",host+" — Batterie faible : "+Math.round(pct)+" %");
  else if(powered||pct>22)confirmed.set("battery-low",host+" — Batterie faible : retour à la normale"+level);
 }
}
function checkSourceAlerts(agents){const activeIds=new Set(["regie"]);for(const c of cards.values()){const id="source:"+c.name;activeIds.add(id);const problems=new Map();if(c.seen&&!c.online)problems.set("offline",c.name+" — Source NDI non détectée");updateProblems(id,"Alerte source NDI",problems,c.online?new Map([["offline",c.name+" — Source NDI de nouveau détectée"]]):new Map())}for(const g of groups.values()){const host=g.host.toLocaleLowerCase("fr-FR"),a=agents[host],id="agent:"+host;if(!a)continue;activeIds.add(id);if(a.online)seenAgents.add(host);const problems=new Map();if(seenAgents.has(host)){if(!a.online)problems.set("offline",g.host+" — Agent hors ligne");else{for(const [k,v] of metrics(a.metrics||{}))if(Number.isFinite(v)&&v>=85)problems.set(k,g.host+" — "+(k==="CPU"&&a.metrics?.cpu_scope==="process"?"CPU application":k)+" : "+Math.round(v)+" %");if(Number.isFinite(a.latency)&&a.latency>=100)problems.set("latency",g.host+" — Latence réseau élevée : "+Math.round(a.latency)+" ms")}}const confirmed=new Map();if(a.online){confirmed.set("offline",g.host+" — Agent de nouveau accessible");for(const [k,v] of metrics(a.metrics||{}))if(Number.isFinite(v)&&v<85)confirmed.set(k,g.host+" — "+(k==="CPU"&&a.metrics?.cpu_scope==="process"?"CPU application":k)+" revenu sous le seuil : "+Math.round(v)+" %");if(Number.isFinite(a.latency)&&a.latency<100)confirmed.set("latency",g.host+" — Latence réseau revenue sous le seuil : "+Math.round(a.latency)+" ms");let state=powerStates.get(host);if(!state){state={wasPowered:false,powerLost:false,wasCharging:false,chargePaused:false};powerStates.set(host,state)}evaluatePowerAlerts(g.host,a,state,previousProblems.get(id)||new Map(),problems,confirmed)}updateProblems(id,"Alerte agent NDI",problems,confirmed)}for(const id of previousProblems.keys())if(!activeIds.has(id))updateProblems(id,"",new Map());for(const host of seenAgents)if(!Object.hasOwn(agents,host))seenAgents.delete(host);for(const host of powerStates.keys())if(!Object.hasOwn(agents,host))powerStates.delete(host);renderAlerts()}
const back=q("source-return");back.addEventListener("close",renderAlerts);q("source-back").onclick=()=>back.showModal();q("source-cancel").onclick=()=>back.close();q("source-confirm").onclick=()=>{back.close();try{if(window.opener&&!window.opener.closed){window.opener.focus();window.close();if(window.closed)return}}catch{}location.href="/monitoring"};
const columns=q("source-columns");try{const n=localStorage.getItem("soundlive-source-columns");if(["auto","2","3","4","6"].includes(n))columns.value=n}catch{}columns.onchange=()=>{grid.style.setProperty("--source-columns",columns.value==="auto"?String(Math.max(1,Math.min(6,Math.floor((grid.clientWidth+12)/322)))):columns.value);requestAnimationFrame(filter);try{localStorage.setItem("soundlive-source-columns",columns.value)}catch{}};columns.onchange();window.addEventListener("resize",()=>{if(columns.value==="auto")columns.onchange()});
function hostOf(name){const match=/^(.+?) \((.*)\)$/.exec(name);return match&&match[1].trim()?match[1].trim():"Émetteur non identifié"}
function hostKey(host){return host.trim().toLocaleLowerCase("fr-FR")}
function group(host,fromSource=false){const key=hostKey(host);if(groups.has(key)){const g=groups.get(key);if(fromSource)g.host=host;return g}const a=el("section","source-group"),head=el("div","monitor-group-header"),title=el("h2","screen-group-title",host),handle=el("span","drag-handle","⠿"),body=el("div","source-group-grid");a.dataset.host=key;let hash=0;for(const ch of key)hash=(hash*31+ch.codePointAt(0))>>>0;a.style.setProperty("--group-color","hsl("+(hash%360)+" 45% 58%)");head.append(title,handle);a.append(head,body);head.draggable=true;head.title="Déplacer le groupe de sources";head.ondragstart=e=>{e.stopPropagation();drag={type:"group",host:key};e.dataTransfer.setData("text/plain",key);e.dataTransfer.effectAllowed="move";a.classList.add("dragging")};head.ondragend=finish;grid.append(a);const agent=el("div","emitter-info");a.insertBefore(agent,body);const g={host,key,a,head,title,body,agent};groups.set(key,g);return g}
const ratio=(a,b)=>typeof a==="number"&&b>0?100*a/b:null;
function metrics(m){return [["CPU",m.cpu_pct],["RAM",ratio(m.ram_used,m.ram_total)],["Disque",ratio(m.disk_used,m.disk_total)]]}
const metricIcons={"Réseau":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M3 9a15 15 0 0 1 18 0M6 13a10 10 0 0 1 12 0m-9 4a5 5 0 0 1 6 0m-3 3h.01\"/></svg>","CPU":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><rect x=\"6\" y=\"6\" width=\"12\" height=\"12\" rx=\"2\"/><rect x=\"9\" y=\"9\" width=\"6\" height=\"6\" rx=\"1\"/><path d=\"M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3\"/></svg>","RAM":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><rect x=\"2\" y=\"7\" width=\"20\" height=\"10\" rx=\"2\"/><path d=\"M6 10v4m4-4v4m4-4v4m4-4v4M5 17v3m5-3v3m5-3v3m4-3v3\"/></svg>","Disque":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><rect x=\"3\" y=\"4\" width=\"18\" height=\"16\" rx=\"2\"/><path d=\"M3 13h18m-14 3.5h.01m4 0h.01\"/></svg>","Réception":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M12 3v13m-5-5 5 5 5-5M4 16v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4\"/></svg>","Émission":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M12 16V3m-5 5 5-5 5 5M4 16v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4\"/></svg>"};
function tile(k,v,level="",cls=""){const n=el("div","metric "+cls);n.dataset.level=level;n.innerHTML=metricIcons[k];n.append(el("span","",k),el("strong","",v));return n}
const level=(v,low=65,high=85)=>!Number.isFinite(v)?"":v>=high?"bad":v>=low?"warn":"good";
const rate=v=>Number.isFinite(v)?v.toLocaleString("fr-FR",{maximumFractionDigits:2})+" Mbit/s":"—";
function drawMetrics(node,m,latency,online=true){const network=tile("Réseau",!online?"Hors ligne":Number.isFinite(latency)?Math.round(latency)+" ms":"—",online?level(latency,30,100):"bad","connection");const resources=metrics(m).map(([k,v])=>tile(k,online&&Number.isFinite(v)?Math.round(v)+" %":"—",online?level(v):"",k==="Disque"?"disk":k.toLowerCase()));if(Number.isFinite(m.disk_free))resources[2].append(el("span","disk-free",(m.disk_free/2**30).toLocaleString("fr-FR",{maximumFractionDigits:1})+" Gio libres"));const regie=node.id==="monitor-regie-metrics";const links=m.interfaces||[];let chosen="";try{chosen=localStorage.getItem("soundlive-traffic-interface")||""}catch{}const link=regie?(links.find(x=>x.id===chosen)||(links.length===1?links[0]:null)):m;const traffic=regie?q("monitor-regie-traffic"):el("div","traffic-readings");const rx=tile("Réception",rate(online?link?.rx_mbps:null),"rx","rate-rx"),tx=tile("Émission",rate(online?link?.tx_mbps:null),"tx","rate-tx");traffic.replaceChildren(tx,rx);if(regie){const select=q("monitor-regie-interface");const label=link?[link.name,...(link.addresses||[])].filter(Boolean).join(" · "):links.length?"Aucune interface sélectionnée":"Mesure indisponible";select.replaceChildren(new Option(label,link?.id||""));node.replaceChildren(...resources,network)}else{const caption=el("p","small traffic-interface-label",!online?"Hors ligne":[m.interface_name,m.interface_kind==="wifi"?"Wi-Fi":m.interface_kind==="ethernet"?"Ethernet":"",m.interface_ssid,Number.isFinite(m.rx_mbps)||Number.isFinite(m.tx_mbps)?(m.traffic_scope==="process"?"Trafic application":m.traffic_scope==="interface"?"Trafic interface":"Trafic total"):"Mesure indisponible"].filter(Boolean).join(" · "));interfaceCaption(caption,m.interface_kind);node.replaceChildren(network,...resources,traffic,caption)}}
const factsDialog=q("source-facts-dialog");let factsKey=null;
function infoButton(label,action){const b=el("button","monitor-info-button");b.type="button";b.setAttribute("aria-haspopup","dialog");b.innerHTML="<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M12 11v6m0-10h.01\"/></svg>";b.append(el("span","",label));b.onclick=action;return b}
function gibInfo(n){return Number.isFinite(n)?(n/2**30).toLocaleString("fr-FR",{maximumFractionDigits:2})+" Gio":"—"}
function systemRows(d,m){return [["Nom d’hôte",d.hostname],["Système",d.os],["Architecture",d.architecture],["Modèle",d.model],["Processeur",[d.cpu,d.cores?d.cores+" cœurs logiques":""].filter(Boolean).join(" · ")],["RAM",Number.isFinite(m.ram_used)?gibInfo(m.ram_used)+" utilisée sur "+gibInfo(m.ram_total):gibInfo(m.ram_total)],["Disque",Number.isFinite(m.disk_free)?gibInfo(m.disk_free)+" libres sur "+gibInfo(m.disk_total):gibInfo(m.disk_total)]]}
function showFacts(key,title,subtitle,rows){factsKey=key;updateFacts(title,subtitle,rows);if(!factsDialog.open)factsDialog.showModal()}
function updateFacts(title,subtitle,rows){q("source-facts-dialog-title").textContent=title;q("source-facts-dialog-subtitle").textContent=subtitle||"";q("source-facts-dialog-facts").replaceChildren(...rows.flatMap(([k,v])=>[el("dt","",k),el("dd","",v===null||v===undefined||v===""?"—":String(v))]))}
q("source-facts-dialog-close").onclick=()=>factsDialog.close();factsDialog.addEventListener("close",()=>{factsKey=null;renderAlerts()});
function interfaceCaption(caption,kind){const text=caption.textContent;caption.replaceChildren();caption.dataset.kind=kind||"";caption.innerHTML="<svg class=\"wifi-icon\" viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M3 9a15 15 0 0 1 18 0M6 13a10 10 0 0 1 12 0m-9 4a5 5 0 0 1 6 0m-3 3h.01\"/></svg><svg class=\"ethernet-icon\" viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M4 5h16v11h-4v3H8v-3H4zM9 5v4m3-4v4m3-4v4\"/></svg>";caption.append(el("span","",text));}

metricIcons["Batterie"]='<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="6" width="17" height="12" rx="2"/><path d="M22 10v4M7 10v4m4-4v4m4-4v4"/></svg>';
metricIcons["Temp"]='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 14V5a3 3 0 0 1 6 0v9a5 5 0 1 1-6 0zm3-6v8"/><circle cx="12" cy="18" r="1.5"/></svg>';
function thermalInfo(a){const m=a.metrics||{},platform=m.thermal_platform||(/android/i.test(a.os||"")?"android":"ios"),v=m.thermal;const labels=platform==="android"?["Normal","Légèrement élevé","Modéré","Élevé","Critique","Urgence","Arrêt imminent"]:["Normal","Légèrement élevé","Élevé","Critique"];return {label:Number.isInteger(v)?labels[v]||"Inconnu":"—",severity:!Number.isInteger(v)?"":v>=(platform==="android"?4:3)?"bad":v>=(platform==="android"?2:2)?"warn":"good"}}
function cameraAgent(a){return /^mobile-/.test(a.version||"")||typeof a.metrics?.camera_source==="string"||/android|ipados|iphone|ipad|ios\b/i.test(a.os||"")}
function hasBattery(a){const m=a.metrics||{};return m.battery_present===true||Number.isFinite(m.battery_pct)||cameraAgent(a)}
function batteryState(m){return m.charging===true?"En charge":m.plugged===true?"Branché · charge suspendue ou complète":m.plugged===false?"Sur batterie":m.charging===false?"Pas en charge":"État inconnu"}
function usbRate(v){return !Number.isFinite(v)?"—":v>=1000?(v/1000).toFixed(2)+" Gbit/s":v.toFixed(v<1?3:1)+" Mbit/s"}
function usbState(u){return ({ready:"Mesure active",pending:"Initialisation",disabled:"Mesure non activée",driver_missing:u.method==="USBPcap"?"USBPcap non installé / indisponible":"usbmon indisponible",permission:"Droits administrateur requis",unavailable:"Mesure indisponible"})[u.state]||"—"}
function usbControllerBuses(u,c){return u.buses.filter(b=>u.method==="USBPcap"?(c.capture_sources||[]).includes(b.source):c.buses.some(x=>x.bus===b.bus))}
function usbBusName(b){return b.source+(b.bus==null?"":" · bus "+b.bus)}
function usbDevice(u,b,d){const device=u.method==="usbmon"?u.controllers.flatMap(c=>c.devices).find(x=>x.bus===b.bus&&x.address===d.address):null;return {name:d.name||device?.name||"Périphérique "+d.address,speed:device?.speed}}
function usbReference(u,b){return u.method==="usbmon"?u.controllers.flatMap(c=>c.buses).find(x=>x.bus===b.bus)?.speed:null}
function usbCharge(rx,tx,speed){
 if(!Number.isFinite(speed)||speed<=0||!Number.isFinite(rx)||!Number.isFinite(tx))return null;
 // SuperSpeed uses separate transmit/receive lanes; USB 2 shares the link.
 return (speed>=5000?Math.max(rx,tx):rx+tx)/speed*100;
}
function usbFacts(u){
 const rows=[["USB · Mesure",usbState(u)+" · "+u.method],["USB · Contrôleurs détectés",u.inventory==="ready"?u.controllers.length:"Inventaire indisponible"]];
 if(u.state==="ready"){rows.push(["USB · Intervalle",u.interval+" s"],["USB · Débit entrant",usbRate(u.buses.reduce((n,b)=>n+(b.rx||0),0))],["USB · Débit sortant",usbRate(u.buses.reduce((n,b)=>n+(b.tx||0),0))],["USB · Transferts en erreur",u.buses.reduce((n,b)=>n+(b.errors||0),0)]);if(u.method==="usbmon")rows.push(["USB · Événements perdus",u.dropped]);}
 for(const c of u.controllers){
  const rates=usbControllerBuses(u,c);
  rows.push(["Contrôleur USB",c.name+(rates.length?" · ↓ "+usbRate(rates.reduce((n,b)=>n+(b.rx||0),0))+" · ↑ "+usbRate(rates.reduce((n,b)=>n+(b.tx||0),0)):" · débit non associé")]);
  for(const bus of c.buses)rows.push(["Bus "+bus.bus,"Vitesse nominale "+usbRate(bus.speed)]);
  for(const d of c.devices)rows.push(["Périphérique USB",d.name+(d.id?" · "+d.id:"")+(d.port?" · port "+d.port:"")+(d.bus!=null?" · bus "+d.bus+" / adresse "+d.address:"")+(d.speed?" · liaison "+usbRate(d.speed):"")+(d.problem?" · erreur PnP "+d.problem:"")]);
 }
 for(const [name,state] of Object.entries(u.sources||{}))rows.push([name,state==="ready"?"Capture active":state==="pending"?"Initialisation":"Capture indisponible"]);
 for(const b of u.buses){
  const capacity=usbReference(u,b),pct=usbCharge(b.rx,b.tx,capacity);
  rows.push([usbBusName(b),"↓ "+usbRate(b.rx)+" · ↑ "+usbRate(b.tx)+" · erreurs "+b.errors+(pct===null?"":" · "+pct.toFixed(1)+" % du nominal ("+usbRate(capacity)+")")]);
  for(const d of b.devices){
   const device=usbDevice(u,b,d);
   rows.push([usbBusName(b)+" / "+d.address+" · "+device.name,"↓ "+usbRate(d.rx)+" · ↑ "+usbRate(d.tx)+" · erreurs "+d.errors+(device.speed?" · liaison "+usbRate(device.speed):"")]);
  }
 }
 if(u.method==="USBPcap")rows.push(["Correspondance Windows","Association hub/contrôleur si identifiée par le système. Vitesse nominale non disponible via USBPcap."]);
 rows.push(["Méthode","Débit utile observé (bulk/iso), hors surcoût protocolaire ; jauge indicative par bus, pas une mesure de saturation du contrôleur."]);
 return rows;
}
function drawUSB(node,a,expanded=false){
 const u=a.metrics?.usb;if(!u)return "";
 const section=el("details","metric usb-agent-summary");section.open=expanded;
 const summary=el("summary","");summary.append(el("span","usb-title","USB · "+(u.inventory==="ready"?u.controllers.length+" contrôleur(s)":"Inventaire")));
 const measured=a.online&&u.state==="ready";
 const rx=measured?u.buses.reduce((n,b)=>n+(b.rx||0),0):null,tx=measured?u.buses.reduce((n,b)=>n+(b.tx||0),0):null;
 summary.append(el("strong","usb-total","Réception "+usbRate(rx)+" · Émission "+usbRate(tx)),el("span","usb-status",a.online?usbState(u):"Hors ligne · dernières mesures"));
 const details=el("div","usb-details");section.append(summary,details);
 let severity="";
 if(measured){
  const errors=u.buses.reduce((n,b)=>n+(b.errors||0),0);
  if(errors||u.dropped){severity="orange";const warning=el("p","small",errors+" transfert(s) en erreur"+(u.dropped?" · "+u.dropped+" événements perdus":""));warning.style.color="#ffc078";summary.append(warning);warning.style.gridColumn="1/-1";}
  const shown=new Set();
  function drawBus(parent,b){
   shown.add(b);
   const detail=el("div","usb-bus-detail");detail.style.cssText="margin-top:5px;padding:5px 0;border-top:1px solid var(--edge)";
   detail.append(el("p","small",usbBusName(b)+" : ↓ "+usbRate(b.rx)+" / ↑ "+usbRate(b.tx)+(b.errors?" · "+b.errors+" erreur(s)":"")));
   const speed=usbReference(u,b),pct=usbCharge(b.rx,b.tx,speed);
   if(pct!==null){
    const strong=pct>=85,warn=pct>=70;
    if(strong)severity="red";else if(warn&&severity!=="red")severity="orange";
    const bar=el("progress","usb-gauge");bar.max=100;bar.value=Math.min(100,pct);bar.style.cssText="width:100%;height:8px;accent-color:"+(strong?"#e25768":warn?"#ffc078":"#8de0ad");
    bar.title="Débit utile / vitesse nominale, pas une mesure de saturation";
    detail.append(bar,el("p","small",pct.toFixed(1)+" % du nominal "+usbRate(speed)));
   }
   for(const d of b.devices){
    const device=usbDevice(u,b,d);
    const line=el("p","small",device.name+" ["+d.address+"] · ↓ "+usbRate(d.rx)+" / ↑ "+usbRate(d.tx)+(d.errors?" · "+d.errors+" erreur(s)":""));
    line.style.paddingLeft="8px";if(d.errors)line.style.color="#ffc078";detail.append(line);
   }
   parent.append(detail);
  }
  for(const c of u.controllers){
   const group=el("div","usb-controller");group.style.cssText="margin-top:8px;padding:6px;border:1px solid var(--edge);border-radius:5px";
   const buses=usbControllerBuses(u,c);
   group.append(el("strong","small",c.name||"Contrôleur USB"));
   if(buses.length){group.append(el("p","small","↓ "+usbRate(buses.reduce((n,b)=>n+(b.rx||0),0))+" / ↑ "+usbRate(buses.reduce((n,b)=>n+(b.tx||0),0))));for(const b of buses)if(!shown.has(b))drawBus(group,b);}
   else group.append(el("p","small","Aucun bus mesuré associé"));
   details.append(group);
  }
  for(const b of u.buses)if(!shown.has(b))drawBus(details,b);
  for(const [name,state] of Object.entries(u.sources||{}))if(state!=="ready")details.append(el("p","small",name+" · "+(state==="pending"?"Initialisation":"Capture indisponible")));
  if(u.method==="USBPcap")details.append(el("p","small","Vitesse nominale non disponible · jauge non calculée"));
 }else{
  for(const c of u.controllers)details.append(el("p","small",c.name||"Contrôleur USB"));
  if(!u.controllers.length)details.append(el("p","small","Aucun détail disponible"));
 }
 if(severity){section.dataset.level=severity==="red"?"bad":"warn";section.style.borderColor=severity==="red"?"#e25768":"#ffc078";}
 node.append(section);return severity;
}
function agentFacts(a){const m=a.metrics||{},t=thermalInfo(a),mobile=cameraAgent(a),rows=[];
if(m.usb)rows.push(...usbFacts(m.usb));
if(typeof m.capture_active==="boolean")rows.push(["SoundLive Capture",m.capture_active?"En diffusion":"Arrêté"],["Source écran NDI",m.capture_name],["Résolution capture",m.capture_width&&m.capture_height?m.capture_width+" × "+m.capture_height+" px":null],["Cadence capture",Number.isFinite(m.capture_fps)?m.capture_fps.toFixed(1)+" FPS":null],["Récepteurs capture",m.capture_receivers],["Son système",m.capture_audio?"Actif":"Coupé"],["Durée capture",Number.isFinite(m.capture_duration)?Math.floor(m.capture_duration/3600)+" h "+Math.floor(m.capture_duration%3600/60)+" min "+Math.floor(m.capture_duration%60)+" s":null]);
if(mobile)rows.push(["Source NDI",m.camera_source],["Résolution",m.camera_width&&m.camera_height?m.camera_width+" × "+m.camera_height+" px":null],["Cadence",Number.isFinite(m.camera_fps)?m.camera_fps.toFixed(1)+" FPS":null],["Format vidéo",m.camera_format],["Tally",["Arrêt","Disponible","Preview","À l’antenne"][m.camera_tally]],["Récepteurs NDI",m.camera_receivers],["Microphone",typeof m.camera_audio==="boolean"?(m.camera_audio?"Actif":"Coupé"):null]);
if(hasBattery(a))rows.push(["Batterie",Number.isFinite(m.battery_pct)?Math.round(m.battery_pct)+" %":null],["Alimentation",batteryState(m)]);
if(mobile){if(Number.isFinite(m.battery_temp_c))rows.push(["Température batterie",m.battery_temp_c.toFixed(1)+" °C"]);rows.push(["État thermique",t.label])}
else if(Number.isFinite(m.cpu_temp_c)){rows.push([m.cpu_temp_kind==="zone"?"Température système (zone firmware)":m.cpu_temp_kind==="soc"?"Température SoC":m.cpu_temp_kind==="control"?"Température CPU (Tctl)":"Température CPU",m.cpu_temp_c.toFixed(1)+" °C"],["Capteur thermique",m.cpu_temp_source]);if(m.cpu_temp_kind==="zone")rows.push(["Seuil thermique firmware",Number.isFinite(m.zone_critical_c)?m.zone_critical_c.toFixed(1)+" °C":"Non fourni — seuil CPU non applicable"])}
else if(m.temperature_status==="unavailable")rows.push(["Capteur thermique","Aucun capteur accessible avec les droits de l’agent"])
return [...rows,["État de l’agent",a.online?"En ligne":"Hors ligne · dernières mesures"],["Adresse IP",a.ip],["Version agent",a.version],["Transport",a.transport?.protocol],...systemRows(a,m).filter(([k,v])=>k!=="Nom d’hôte"&&k!=="Modèle"&&k!=="Processeur")]}
function drawPowerTiles(node,a){const m=a.metrics||{},online=a.online,mobile=cameraAgent(a),t=thermalInfo(a),pct=m.battery_pct,temp=m.battery_temp_c,external=m.charging===true||m.plugged===true;
const row=el("div","mobile-resource-row");let warn=false;
if(hasBattery(a)){
 const battery=tile("Batterie",online&&Number.isFinite(pct)?Math.round(pct)+" %":"—",online&&Number.isFinite(pct)?pct<=10&&!external?"bad":pct<=20&&!external?"warn":"good":"","battery");
 battery.title=online?batteryState(m):"Hors ligne";
 if(online&&external){const icon=battery.querySelector("svg");if(icon){icon.innerHTML='<path d="M13 2 4 14h7l-1 8 10-13h-8z"/>';icon.setAttribute("class","charge-icon");icon.setAttribute("aria-label",batteryState(m));icon.removeAttribute("aria-hidden");icon.setAttribute("role","img")}}
 row.append(battery);warn=battery.dataset.level==="bad"||battery.dataset.level==="warn";
}
if(mobile){
 const heat=tile("Temp",!online?"—":Number.isFinite(temp)?temp.toFixed(1)+" °C":t.label,online?Number.isFinite(temp)?(temp>=45||t.severity==="bad"?"bad":temp>=40||t.severity==="warn"?"warn":"good"):t.severity:"","thermal");
 heat.title=Number.isFinite(temp)?"Température de la batterie Android ; état thermique : "+t.label:"État thermique du système (pas une mesure en degrés)";
 row.append(heat);warn=warn||heat.dataset.level==="bad"||heat.dataset.level==="warn";
}
if(!mobile&&(Number.isFinite(m.cpu_temp_c)||m.temperature_status==="unavailable")){
 const cpu=m.cpu_temp_c,zone=m.cpu_temp_kind==="zone",valid=Number.isFinite(cpu),trip=m.zone_critical_c;
 const label=zone?"Temp système":m.cpu_temp_kind==="soc"?"Temp SoC":m.cpu_temp_kind==="control"?"Temp Tctl":valid?"Temp CPU":"Temp";
 const level=!online||!valid?"":zone?(Number.isFinite(trip)?cpu>=trip?"bad":cpu>=trip-5?"warn":"good":""):cpu>=95?"bad":cpu>=85?"warn":"good";
 const heat=tile("Temp",online&&valid?cpu.toFixed(1)+" °C":"—",level,"thermal");
 heat.querySelector("span").textContent=label;heat.title=valid?(m.cpu_temp_source||label)+(zone?(Number.isFinite(trip)?" — seuil firmware "+trip+" °C":" — zone thermique, seuil non fourni"):" — avertissement 85 °C, critique 95 °C"):"Capteur thermique indisponible";
 row.append(heat);warn=warn||level==="bad"||level==="warn";
}
if(row.children.length)node.append(row);return warn;
}
function drawAgent(g,a){const box=g.agent;const oldUSB=box.querySelector("details.usb-agent-summary");if(oldUSB)g.usbExpanded=oldUSB.open;box.replaceChildren();const online=!!a?.online,m=a?.metrics||{};box.dataset.state=!a?"":!online?"offline":metrics(m).some(([k,v])=>Number.isFinite(v)&&v>=85)||a.latency>=100?"orange":"online";const status=el("span","badge "+(!a?"":online?"online":"offline"),!a?"Agent non installé":online?"Agent en ligne":"Agent hors ligne");const statusRow=el("div","agent-status-row");statusRow.append(status);box.append(statusRow);if(!a){if(!q("source-agent").hidden&&accessible){const add=el("button","button-red agent-add","Ajouter un agent");add.type="button";add.onclick=()=>openAgent(g.host);statusRow.append(add)}return}const actions=el("div","monitor-action-row agent-actions");const mobile=cameraAgent(a);g.lastAgent=a;const info=infoButton("Informations",()=>showFacts(g.key,mobile?"Informations caméra":"Informations agent",g.host,agentFacts(g.lastAgent)));actions.append(info,g.popupToggle||(g.popupToggle=popupButton("agent:"+g.key)));box.append(actions);const bottomActions=el("div","agent-bottom-actions");if(!mobile&&a.update_available&&accessible&&!q("source-agent").hidden){const busyUpdate=a.update&&!["success","failed"].includes(a.update.state);const button=el("button","monitor-info-button",a.update_capable?"Mettre à jour · v"+a.update_target:"Migration locale requise · v"+a.update_target);button.type="button";button.disabled=!a.online||!a.update_capable||!!busyUpdate;button.onclick=async()=>{if(!confirm("Mettre à jour l’agent "+g.host+" vers "+a.update_target+" ?"))return;button.disabled=true;try{await api("/api/emetteur/update",{host:g.key});await refresh()}catch(e){error(e.message);button.disabled=false}};bottomActions.append(button)}if(!mobile&&a.update){const states={queued:"Mise à jour demandée",downloading:"Téléchargement de la publication signée",awaiting_approval:"Validation administrateur requise sur le PC",installing:"Installation en cours",success:"Agent mis à jour",failed:"Échec de mise à jour"};const update=el("p","small",states[a.update.state]||a.update.state);if(a.update.detail)update.textContent+=" · "+a.update.detail;box.append(update)}if(!q("source-agent").hidden&&accessible){const remove=el("button","button-red agent-remove","Supprimer l’agent");remove.type="button";remove.onclick=async()=>{if(!confirm("Supprimer l’agent "+g.host+" et révoquer son jeton ? "+(online?"L’agent est actuellement en ligne et ne pourra plus transmettre ses diagnostics. ":"")+"Une nouvelle association sera nécessaire."))return;remove.disabled=true;try{await api("/api/emetteur/config",{host:g.key,revoke:true});await refresh()}catch(e){error(e.message)}finally{remove.disabled=false}};g.removeButton=remove}else{g.removeButton=null}box.append(el("p","device-meta address",[a.os,a.architecture,a.ip,a.version?"Agent v"+a.version:"",a.transport?.protocol].filter(Boolean).join(" · ")));const links=(m.interfaces||[]).filter(x=>x.connected),link=links.find(x=>x.to_regie)||links[0];const node=el("div","monitor-metrics metrics");box.append(node);drawMetrics(node,{...m,interface_name:link?.name,interface_kind:link?.kind,rx_mbps:link?.rx_mbps,tx_mbps:link?.tx_mbps},a.latency,online);if(m.ram_scope==="system_estimate"){const ram=node.querySelector(".metric.ram");if(ram){ram.title="Estimation RAM système : pages actives, câblées et compressées (hors cache inactif).";const label=ram.querySelector("span");if(label)label.textContent="RAM (estim.)"}}if(m.cpu_scope==="process"){const cpu=node.querySelector(".metric.cpu");if(cpu){const label=cpu.querySelector("span");if(label)label.textContent="CPU app";cpu.title="Charge CPU de SoundLive Camera, rapportée à la capacité des processeurs logiques accessibles"+(m.cpu_cores?" ("+m.cpu_cores+")":"")}}if(drawPowerTiles(node,a)&&online)box.dataset.state="orange";const usbSeverity=drawUSB(node,a,!!g.usbExpanded);if(usbSeverity&&online)box.dataset.state=usbSeverity;const power=powerStates.get(g.key);if(online&&(power?.powerLost||power?.chargePaused)){box.dataset.state="orange";const warning=el("p","small","⚡ "+(power.powerLost?"Alimentation interrompue":"Charge suspendue"));warning.style.color="#ffc078";box.append(warning)}if(factsDialog.open&&factsKey===g.key)updateFacts(mobile?"Informations caméra":"Informations agent",g.host,agentFacts(a));if(g.removeButton)bottomActions.append(g.removeButton);if(bottomActions.childElementCount)box.append(bottomActions)}
const agentDialog=q("source-agent-dialog"),agentForm=q("source-agent-form"),agentHost=q("source-agent-host"),agentSelect=q("source-agent-select"),agentRotate=q("source-agent-rotate"),agentSubmit=q("source-agent-submit"),agentClose=q("source-agent-close"),agentToken=q("source-agent-token"),agentMessage=q("source-agent-message");
let agentCreating=false,agentCompleted=false;
function agentExisting(){return groups.get(hostKey(agentHost.value.trim()))?.registered===true}
function agentValidate(){
 const exists=agentExisting();q("source-agent-replace").hidden=!exists;
 if(!exists)agentRotate.checked=false;
 agentSubmit.textContent=exists?"Remplacer le jeton":"Générer le jeton";
 agentSubmit.disabled=agentCreating||agentCompleted||!agentHost.value.trim()||(exists&&!agentRotate.checked);
}
function openAgent(preselected=""){
 if(q("source-agent").hidden||!accessible||agentDialog.open)return;
 agentForm.reset();agentCreating=false;agentCompleted=false;agentMessage.textContent="";agentToken.value="";
 q("source-agent-fields").hidden=false;q("source-agent-result").hidden=true;
 agentSubmit.hidden=false;agentClose.textContent="Annuler";agentClose.disabled=false;agentSelect.disabled=false;agentHost.disabled=false;agentRotate.disabled=false;
 agentSelect.replaceChildren(new Option("Saisir un nom manuellement",""));
 const available=[...groups.values()].filter(g=>g.host!=="Émetteur non identifié").sort((a,b)=>a.host.localeCompare(b.host,"fr"));
 for(const g of available)agentSelect.add(new Option(g.host+(g.registered?" — déjà associé":""),g.host));
 agentHost.value=preselected;agentSelect.value=available.some(g=>g.host===preselected)?preselected:"";
 agentValidate();agentDialog.showModal();agentHost.focus();
}
q("source-agent").onclick=()=>openAgent();
agentSelect.onchange=()=>{agentHost.value=agentSelect.value;agentRotate.checked=false;agentValidate()};
agentHost.oninput=()=>{agentRotate.checked=false;if(agentSelect.value!==agentHost.value)agentSelect.value="";agentValidate()};
agentRotate.onchange=agentValidate;
agentClose.onclick=()=>{if(!agentCreating)agentDialog.close()};
agentDialog.addEventListener("cancel",e=>{if(agentCreating)e.preventDefault()});
agentDialog.addEventListener("close",()=>{agentToken.value="";agentMessage.textContent="";renderAlerts()});
agentForm.onsubmit=async e=>{
 e.preventDefault();if(agentCreating||agentCompleted||agentSubmit.disabled||q("source-agent").hidden||!accessible)return;
 const host=agentHost.value.trim();if(!host||host.length>128)return;
 const replace=agentExisting()&&agentRotate.checked;
 agentCreating=true;agentSubmit.disabled=true;agentClose.disabled=true;agentHost.disabled=true;agentSelect.disabled=true;agentRotate.disabled=true;
 agentMessage.textContent="Création du jeton…";
 try{
  const result=await api("/api/emetteur/config",{host,allow_replace:replace});
  if(typeof result.token!=="string"||result.token.length!==64)throw Error("Jeton absent de la réponse.");
  agentCompleted=true;agentToken.value=result.token;q("source-agent-result-host").textContent=host;
  q("source-agent-fields").hidden=true;q("source-agent-result").hidden=false;agentSubmit.hidden=true;agentClose.textContent="Fermer";agentMessage.textContent="Jeton généré. L’agent sera en ligne dès réception de son premier diagnostic.";
  agentToken.focus();agentToken.select();await refresh();
 }catch(e){agentMessage.textContent=e.message;if(e.status===409){await refresh();agentRotate.checked=false;}}
 finally{agentCreating=false;agentClose.disabled=false;agentHost.disabled=false;agentSelect.disabled=false;agentRotate.disabled=false;agentValidate()}
};
q("source-agent-copy").onclick=async()=>{
 if(!agentToken.value)return;
 try{if(navigator.clipboard&&window.isSecureContext){await navigator.clipboard.writeText(agentToken.value);agentMessage.textContent="Jeton copié."}else{agentToken.focus();agentToken.select();agentMessage.textContent=document.execCommand("copy")?"Jeton copié.":"Jeton sélectionné : copie-le manuellement."}}
 catch(e){agentToken.focus();agentToken.select();agentMessage.textContent="Jeton sélectionné : copie-le manuellement."}
};
function filter(){let count=0;const term=q("source-search").value.toLocaleLowerCase("fr-FR"),state=q("source-filter").value;for(const c of cards.values()){c.a.hidden=!c.name.toLocaleLowerCase("fr-FR").includes(term)||(state!=="all"&&String(c.online)!==state);if(!c.a.hidden)count++}for(const g of groups.values()){const nodes=[...g.body.children],visible=nodes.filter(n=>!n.hidden);g.a.hidden=!visible.length&&!(g.registered&&!term&&state==="all");g.title.textContent=g.host+" · "+nodes.filter(n=>cards.get(n.dataset.source)?.online).length+"/"+nodes.length+" sources détectées";nodes.forEach((n,i)=>{const c=cards.get(n.dataset.source);if(c)c.caption.textContent=g.host+" · "+(i+1)+"/"+nodes.length})}q("source-count").textContent=count+" source(s) affichée(s)";const empty=q("source-monitor-empty");const visibleGroups=[...groups.values()].some(g=>!g.a.hidden);empty.hidden=visibleGroups||!accessible;empty.textContent=groups.size||cards.size?"Aucun agent ou flux NDI ne correspond aux critères de recherche.":"Aucun agent émetteur associé et aucune source NDI détectée. Associe un agent ou démarre une diffusion NDI détectable par les lecteurs."}q("source-search").oninput=filter;q("source-filter").onchange=filter;window.addEventListener("resize",filter);
function reorder(parent,items,attr){const rank=n=>{const i=items.indexOf(n);return i<0?1e9:i};const sorted=[...parent.children].sort((a,b)=>rank(a.dataset[attr])-rank(b.dataset[attr])||a.dataset[attr].localeCompare(b.dataset[attr],"fr"));sorted.forEach((n,i)=>{if(parent.children[i]!==n)parent.insertBefore(n,parent.children[i]||null)})}
function sort(){reorder(grid,groupOrder,"host");for(const g of groups.values())reorder(g.body,order,"source")}
function finish(){drag=null;grid.querySelectorAll(".dragging,.drop-target").forEach(n=>n.classList.remove("dragging","drop-target"))}
function card(name){const g=group(hostOf(name),true),a=el("article","source-monitor-card"),caption=el("p","group-caption"),head=el("div","card-heading"),title=el("h2","",name),handle=el("span","drag-handle","⠿"),status=el("span","badge"),info=el("p","small"),d=el("details","screen-controls"),summary=el("summary","","Aperçu de la source"),img=el("img"),note=el("p","small","Aperçu à la demande");img.hidden=true;img.alt="Aperçu de "+name;head.append(title,handle);d.append(summary,img,note);a.append(caption,head,status,info,popupButton("source:"+name),d);a.dataset.source=name;head.draggable=true;head.ondragstart=e=>{e.stopPropagation();drag={type:"source",host:g.key,name};e.dataTransfer.setData("text/plain",name);e.dataTransfer.effectAllowed="move";a.classList.add("dragging")};head.ondragend=finish;const c={name,g,a,caption,status,info,d,img,note,online:false,preview:false,seen:false,epoch:0};d.ontoggle=()=>{c.epoch++;if(d.open)capture(c)};g.body.append(a);cards.set(name,c);return c}
function targetFor(e){if(!drag)return null;if(drag.type==="group"){const a=e.target.closest(".source-group");return a&&a.dataset.host!==drag.host?a:null}const a=e.target.closest(".source-monitor-card"),c=a&&cards.get(a.dataset.source);return c&&c.g.key===drag.host&&c.name!==drag.name?a:null}
grid.addEventListener("dragover",e=>{const target=targetFor(e);grid.querySelectorAll(".drop-target").forEach(n=>{if(n!==target)n.classList.remove("drop-target")});if(target){e.preventDefault();e.dataTransfer.dropEffect="move";target.classList.add("drop-target")}});
grid.addEventListener("drop",e=>{const target=targetFor(e);if(!target){finish();return}e.preventDefault();const from=drag.type==="group"?groups.get(drag.host)?.a:cards.get(drag.name)?.a;if(from&&from!==target){const parent=target.parentNode,nodes=[...parent.children];parent.insertBefore(from,nodes.indexOf(from)<nodes.indexOf(target)?target.nextSibling:target);groupOrder=[...grid.children].map(n=>n.dataset.host);order=[...grid.querySelectorAll(".source-monitor-card")].map(n=>n.dataset.source);try{localStorage.setItem("soundlive-source-order:"+user,JSON.stringify(order));localStorage.setItem("soundlive-source-group-order:"+user,JSON.stringify(groupOrder))}catch{}}finish();filter()});document.addEventListener("dragend",finish);
async function capture(c){if(capturing||!accessible||!c.online||!c.preview||!c.d.open||c.a.hidden)return;capturing=true;const epoch=c.epoch,valid=()=>c.epoch===epoch&&c.d.open&&c.online&&c.preview&&!c.a.hidden&&accessible;try{let p=await api("/api/preview",{source:c.name,automatic:true});const end=Date.now()+18000;while(p.state==="pending"&&Date.now()<end&&valid()){await new Promise(r=>setTimeout(r,1000));if(!valid())return;p=await api("/api/preview?"+new URLSearchParams({source:c.name}))}if(!valid())return;if(p.state==="ready"&&p.image){c.img.src="data:image/png;base64,"+p.image;c.img.hidden=false;c.note.textContent="Capture : "+new Date(p.captured*1000).toLocaleTimeString("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"}).replace(/^(\d{2}):(\d{2}):(\d{2})$/,"$1h$2s$3")}else if(c.d.open&&c.online)c.note.textContent=p.error||"Aperçu indisponible"}catch(e){if(!valid())return;c.note.textContent=e.message;if(e.status!==429)toast("Aperçu NDI indisponible",c.name+" · "+e.message)}finally{capturing=false}}
async function refresh(){if(busy||drag!==null)return;busy=true;try{const data=await api("/api/monitoring-sources");if(drag!==null)return;accessible=true;q("source-error").textContent="";if(user!==data.username){resetAlerts();user=data.username;try{order=JSON.parse(localStorage.getItem("soundlive-source-order:"+user)||"[]");if(!Array.isArray(order))order=[]}catch{order=[]}for(const g of groups.values())g.a.remove();groups.clear();cards.clear();try{groupOrder=JSON.parse(localStorage.getItem("soundlive-source-group-order:"+user)||"[]");if(!Array.isArray(groupOrder))groupOrder=[];else groupOrder=[...new Set(groupOrder.filter(x=>typeof x==="string").map(hostKey))]}catch{groupOrder=[]}}seenRegie=true;trackConnection("regie","Régie",true);updateProblems("regie","Alerte régie",new Map(),new Map([["offline","Régie — De nouveau accessible"]]));if(!data.authorized){resetAlerts();for(const g of groups.values())g.a.remove();groups.clear();cards.clear();filter();q("source-monitor-empty").textContent="Aucun agent ou flux NDI accessible avec les droits de ce compte.";return}q("source-agent").hidden=!data.admin;const active=new Map(data.sources.map(x=>[x.name,x]));for(const x of data.sources){const c=cards.get(x.name)||card(x.name);c.online=true;c.seen=true;c.preview=x.preview;c.a.dataset.online="true";c.status.textContent="Détectée";c.status.className="badge online";c.info.textContent=[x.resolution?"Résolution annoncée : "+x.resolution:"",x.detectors+" lecteur(s) détecteur(s)"].filter(Boolean).join(" · ");c.d.hidden=!c.preview;if(!c.preview){c.img.hidden=true;c.img.removeAttribute("src")}}for(const c of cards.values())if(!active.has(c.name)){c.online=false;c.a.dataset.online="false";c.status.textContent="Non détectée";c.status.className="badge offline";c.info.textContent="Aucun lecteur ne détecte actuellement cette source.";c.img.hidden=true;c.img.removeAttribute("src");c.note.textContent="Source indisponible"}for(const c of cards.values())trackConnection("source:"+c.name,c.name,c.online);const agents=data.agents||{};for(const [host,agent] of Object.entries(agents))trackConnection("agent:"+host,groups.get(host)?.host||host,agent.online);for(const id of connectionStates.keys())if(String(id).startsWith("agent:")&&!Object.hasOwn(agents,id.slice(6)))connectionStates.delete(id);renderAlerts();if(data.admin)for(const host of Object.keys(agents))if(!groups.has(hostKey(host)))group(host);for(const [key,g] of groups){const a=agents[key];g.registered=!!a;if(!a&&!g.body.children.length){g.a.remove();groups.delete(key);continue}drawAgent(g,a)}checkSourceAlerts(agents);sort();filter()}catch(e){accessible=false;q("source-monitor-empty").hidden=true;if(seenRegie){trackConnection("regie","Régie",false);renderAlerts();updateProblems("regie","Alerte régie",new Map([["offline","Régie inaccessible — connexion perdue ou délai de réponse dépassé"]]));renderAlerts()}for(const g of groups.values())drawAgent(g,null);q("source-error").textContent=e.message;for(const c of cards.values()){c.status.textContent="État inconnu";c.status.className="badge";delete c.a.dataset.online;c.img.hidden=true;c.img.removeAttribute("src");c.note.textContent="Connexion indisponible"}}finally{busy=false}}
refresh();setInterval(refresh,3000);setInterval(()=>{if(!alertDialog.open&&(pendingAlerts.size||recoveries.size))renderAlerts()},1000);setInterval(()=>{const open=[...cards.values()].filter(c=>c.online&&c.preview&&c.d.open&&!c.a.hidden);if(open.length&&!capturing)capture(open[cursor++%open.length])},5000);
})();</script></html>""".replace("__SHARED_STYLE__",_dashboard_markup.split("<style>",1)[1].split("</style>",1)[0]).replace("__TOASTS__",OPERATOR_TOASTS)

TERMINAL_PAGE = management_toasts((ROOT / "terminal.html").read_bytes())
BLOCKED_MESSAGE = "Cette adresse IP est bloquée sur la régie. Contacte la régie pour demander le déblocage."
LOGIN_NOTICES = {
    "fermee": "Tu as été déconnecté de la régie.",
    "expiree": "La session a expiré ou a été fermée. Reconnecte-toi pour reprendre.",
}
LOCK = threading.Lock()
INSTALLATION_KEYS_LOCK = threading.Lock()
DEPLOYMENTS = Deployments()
POWER_REQUEST_AGE = 25
ONLINE_AGE = 12
RESOLUTIONS = ("360p", "720p", "1080p", "4K")
RESOLUTION_SUFFIX = re.compile(
    r"(?:^|\s)(?:\[(360p|720p|1080p|4K)\]|(360p|720p|1080p|4K))$", re.IGNORECASE)
LATENCY_TEST_AGE = 15
DEVICE_KINDS = ("pi", "ubuntu", "windows", "android-tv")
SCREENS = {}
CALIBRATION_MIRE = calibration_obs.ReaderMires()
EMITTER_REPORTS = {}
# Last authenticated, valid value per field; independent of the agent heartbeat.
EMITTER_SCOREBOARDS = {}
EMITTER_UPDATES = {}
EMITTER_PACKAGE_LOCK = threading.Lock()
EMITTER_PACKAGE = None
EMITTER_AGENT_VERSION = agent_version((ROOT / "agent-emetteur.py").read_bytes())
EMITTER_UPDATE_AGE = 1800
EMITTER_KEYS = ROOT / ".soundlive-acces" / "emetteurs.json"
SCOREBOARD_CACHE_FILE = REMOTE_ACCESS / "scoreboard-last.json"

def emitter_keys():
    if not EMITTER_KEYS.is_file():
        return {}
    return json.loads(EMITTER_KEYS.read_text(encoding="utf-8"))

# Recover the private last-confirmed match values even when the camera is offline.
try:
    EMITTER_SCOREBOARDS.update(sports_live.load_scoreboard_cache(SCOREBOARD_CACHE_FILE,emitter_keys()))
except (OSError,ValueError) as error:
    LOGGER.warning("Lecture des dernières valeurs OCR impossible : %s",error)

def persist_scoreboard_cache():
    # The caller holds LOCK; keep the in-memory values available even on I/O error.
    try:
        sports_live.save_scoreboard_cache(SCOREBOARD_CACHE_FILE,EMITTER_SCOREBOARDS)
    except OSError as error:
        LOGGER.warning("Sauvegarde des valeurs OCR impossible : %s",error)

def reset_scoreboard_host(host):
    host=sports_live.clean(host,128,True).casefold()
    with LOCK:
        if host not in emitter_keys():
            raise ValueError("Caméra OCR inconnue.")
        previous=EMITTER_SCOREBOARDS.pop(host,None)
        try:
            sports_live.save_scoreboard_cache(SCOREBOARD_CACHE_FILE,EMITTER_SCOREBOARDS)
        except OSError:
            if previous is not None: EMITTER_SCOREBOARDS[host]=previous
            raise
        EMITTER_REPORTS.get(host,{}).get("metrics",{}).pop("scoreboard",None)

def emitter_key_change(host, revoke=False, allow_replace=True):
    if not isinstance(host,str) or not 1 <= len(host) <= 128 or not host.isprintable() or not host.strip():
        raise ValueError("Nom du PC invalide.")
    host = host.strip().casefold()
    with LOCK:
        keys = emitter_keys()
        if not revoke and host in keys and not allow_replace:
            raise FileExistsError("Cet agent existe déjà. Confirme le remplacement de son jeton.")
        token = None if revoke else secrets.token_hex(32)
        if revoke:
            keys.pop(host,None)
        else:
            keys[host] = token
        EMITTER_KEYS.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with NamedTemporaryFile(mode="w",encoding="utf-8",dir=EMITTER_KEYS.parent,delete=False) as f:
            tmp=Path(f.name)
            json.dump(keys,f)
        try:
            replace_preserving_permissions(tmp, EMITTER_KEYS)
        finally:
            tmp.unlink(missing_ok=True)
        EMITTER_REPORTS.pop(host,None)
        EMITTER_SCOREBOARDS.pop(host,None)
        persist_scoreboard_cache()
        EMITTER_UPDATES.pop(host,None)
    return token

def emitter_update_view(host, report, now):
    job = EMITTER_UPDATES.get(host)
    if job and job["state"] not in ("success","failed"):
        if release_number(report.get("version")) >= release_number(job["target"]):
            job.update(state="success",detail="Mise à jour installée.")
        elif now-job["created"] > EMITTER_UPDATE_AGE:
            job.update(state="failed",detail="Délai de mise à jour dépassé.")
    return dict(job) if job else None

def emitter_update_request(host):
    if not isinstance(host,str):
        return 400,{"error":"Nom d’agent invalide."}
    host=host.strip().casefold()
    with LOCK:
        report=EMITTER_REPORTS.get(host,{})
        now=time.time()
        if host not in emitter_keys() or now-report.get("seen",0)>=ONLINE_AGE:
            return 409,{"error":"Agent hors ligne."}
        if not report.get("update_capable") or not release_number(report.get("version")):
            return 409,{"error":"Cet agent nécessite une première mise à jour locale."}
        if release_number(report.get("version"))>=release_number(EMITTER_AGENT_VERSION):
            return 409,{"error":"Agent déjà à jour."}
        current=emitter_update_view(host,report,now)
        if current and current["state"] not in ("success","failed"):
            return 409,{"error":"Mise à jour déjà demandée."}
        job=dict(id=secrets.token_hex(16),target=EMITTER_AGENT_VERSION,release=SOFTWARE_VERSION,state="queued",created=now,detail="")
        EMITTER_UPDATES[host]=job
        return 200,{"update":dict(job)}

def emitter_package(value,payload,signature):
    global EMITTER_PACKAGE
    host=value.get("host")
    if not isinstance(host,str) or not isinstance(value.get("id"),str) or type(value.get("timestamp")) is not int:
        return 400,{"error":"Requête invalide."}
    host=host.strip().casefold()
    with LOCK:
        token=emitter_keys().get(host)
        if not token or not hmac.compare_digest(hmac.new(bytes.fromhex(token),payload,sha256).hexdigest(),signature):
            return 403,{"error":"Agent non autorisé."}
        if abs(time.time()-value["timestamp"])>90:
            return 400,{"error":"Horodatage invalide."}
        job=emitter_update_view(host,EMITTER_REPORTS.get(host,{}),time.time())
        if not job or job["id"]!=value["id"] or job["state"] not in ("queued","downloading"):
            return 409,{"error":"Mise à jour non demandée."}
        release=job["release"]
    # Relay the exact official signed ZIP to the local network.
    # No agent-provided URL or arbitrary file is accepted.
    try:
        with EMITTER_PACKAGE_LOCK:
            if EMITTER_PACKAGE is None or EMITTER_PACKAGE[0]!=release:
                url=f"https://github.com/{DEFAULT_REPOSITORY}/releases/download/v{release}/{ARCHIVE}"
                archive=download(url,MAX_ARCHIVE)
                sig=download(url+".sig",16384)
                verify_release(DEFAULT_PUBLICATION_KEY,archive,sig,ARCHIVE)
                EMITTER_PACKAGE=(release,archive,sig)
            _,archive,sig=EMITTER_PACKAGE
        return 200,{"archive":b64encode(archive).decode("ascii"),"signature":b64encode(sig).decode("ascii")}
    except (OSError,ValueError,RuntimeError) as error:
        LOGGER.warning("Publication agent indisponible : %s",error)
        return 503,{"error":"Publication signée indisponible sur la régie."}

def usb_agent_report(raw):
    def text(v):
        return v[:128] if isinstance(v,str) else ""
    def num(v,maximum=1_000_000):
        return v if type(v) in (int,float) and 0<=v<=maximum else None
    def rows(v,limit):
        return [r for r in v[:limit] if isinstance(r,dict)] if isinstance(v,list) else []
    states=("ready","pending","disabled","driver_missing","permission","unavailable")
    controllers=[]
    for c in rows(raw.get("controllers"),8):
        controllers.append({"name":text(c.get("name")),"id":text(c.get("id")),
            "buses":[{"bus":num(b.get("bus"),65535),"speed":num(b.get("speed"))} for b in rows(c.get("buses"),8)],
            "capture_sources":[text(x) for x in c.get("capture_sources",[])[:8] if isinstance(x,str)] if isinstance(c.get("capture_sources"),list) else [],
            "devices":[{"name":text(d.get("name")),"id":text(d.get("id")),"port":text(d.get("port")),
                "bus":num(d.get("bus"),65535),"address":num(d.get("address"),127),
                "speed":num(d.get("speed")),"problem":num(d.get("problem"),65535)}
                for d in rows(c.get("devices"),24)]})
    buses=[]
    for b in rows(raw.get("buses"),16):
        buses.append({"source":text(b.get("source")),"bus":num(b.get("bus"),65535),
            "rx":num(b.get("rx")),"tx":num(b.get("tx")),"errors":num(b.get("errors"),10**9),
            "devices":[{"address":num(d.get("address"),127),"name":text(d.get("name")),"rx":num(d.get("rx")),"tx":num(d.get("tx")),
                "errors":num(d.get("errors"),10**9)} for d in rows(b.get("devices"),24)]})
    sources=raw.get("sources")
    sources={text(k):v for k,v in list(sources.items())[:8] if isinstance(k,str) and v in states} if isinstance(sources,dict) else {}
    return {"inventory":raw.get("inventory") if raw.get("inventory") in states else "unavailable",
        "state":raw.get("state") if raw.get("state") in states else "unavailable",
        "method":raw.get("method") if raw.get("method") in ("USBPcap","usbmon") else "",
        "controllers":controllers,"buses":buses,"sources":sources,
        "dropped":num(raw.get("dropped"),10**9),"interval":num(raw.get("interval"),3600)}

def scoreboard_report(raw):
    """Validate device-local recognition; no inferred or extrapolated numbers."""
    if not isinstance(raw,dict) or raw.get("enabled") is not True:
        return None
    values={}
    for field in ("home","away","clock","period"):
        number=raw.get(field)
        valid=type(number) is int and 0<=number<=9999
        if field=="clock" and valid:
            valid=number%100<60
        values[field]=number if valid else None
    # Six independent exclusion clocks; jersey numbers come from match statistics.
    # None means temporarily unavailable; zero is a confirmed expired clock.
    for team in ("home","away"):
        for slot in range(1,4):
            field=f"penalty_{team}_{slot}"
            if field in raw:
                number=raw[field]
                values[field]=number if type(number) is int and 0<=number<=200 and number%100<60 else None
    return values

def scoreboard_live(now=None, with_status=False):
    """Last confirmed values, plus optional per-field freshness for the editor.

    A report with unavailable values, or a disconnected camera, must never
    erase a valid score. The diagnostic report remains independent and honest.
    Match fields survive restarts; intentional reset or agent revocation clears them.
    """
    now=time.time() if now is None else now
    with LOCK:
        values={}
        fresh={}
        penalty_log=None
        penalty_log_loaded=False
        for host,stored in EMITTER_SCOREBOARDS.items():
            report=EMITTER_REPORTS.get(host,{})
            data=report.get("metrics",{}).get("scoreboard")
            recent=isinstance(data,dict) and 0<=now-report.get("seen",0)<=2.5
            recent=recent and not sports_live.scoreboard_conflict(stored,data)
            values[host]={}
            fresh[host]={}
            for field in ("home","away","clock","period"):
                value=stored.get(field)
                values[host][field]="—" if value is None else f"{value//100:02d}:{value%100:02d}" if field=="clock" else str(value)
                fresh[host][field]=bool(recent and value is not None and data.get(field)==value)
            # Preserve the last confirmed reading for each slot, exactly like
            # the match clock. An unseen/invalid frame cannot erase the timer.
            # A confirmed zero or verified elapsed playing time ends it.
            penalty_numbers={}
            if any(type(stored.get(f"penalty_{team}_{slot}")) is int and stored[f"penalty_{team}_{slot}"]>0
                   for team in ("home","away") for slot in range(1,4)):
                if not penalty_log_loaded:
                    penalty_log=sports_live.suspension_log(SPORT_LIVE_FILE)
                    penalty_log_loaded=True
                penalty_numbers=sports_live.suspension_numbers(penalty_log,stored,now)
            for team in ("home","away"):
                field="penalty_"+team
                keys=[f"{field}_{i}" for i in range(1,4)]
                if not any(k in stored or (isinstance(data,dict) and k in data) for k in keys):
                    continue
                times=[]
                active=[]
                for key in keys:
                    value=stored.get(key)
                    if type(value) is not int or not 0<value<=200 or value%100>=60:
                        continue
                    active.append(key)
                    player=penalty_numbers.get(key)
                    text=f"{value//100}:{value%100:02d}"
                    if type(player) is int and 0<=player<=99:
                        text=f"N° {player} · {text}"
                    elif player=="STAFF":
                        text=f"STAFF · {text}"
                    times.append(text)
                values[host][field]="\n".join(times)
                fresh[host][field]=bool(recent and active and all(data.get(k)==stored.get(k) for k in active))
    return (values,fresh) if with_status else values

def overlay_score_values(layers,live):
    return {layer["id"]:live.get(layer.get("score_host",""),{}).get(layer.get("score_field","home"),"—")
            for layer in layers if layer.get("kind")=="scoreboard"}

def emitter_poll(value,payload,signature,ip):
    host=value.get("host")
    if not isinstance(host,str) or len(host)>128 or not host.isprintable():
        return 400,{"error":"Nom invalide."}
    host=host.strip().casefold()
    token=emitter_keys().get(host)
    if not token or not hmac.compare_digest(hmac.new(bytes.fromhex(token),payload,sha256).hexdigest(),signature):
        return 403,{"error":"Agent non autorisé."}
    stamp=value.get("timestamp")
    if type(stamp) is not int or abs(time.time()-stamp)>90 or stamp < EMITTER_REPORTS.get(host,{}).get("timestamp",0):
        return 400,{"error":"Horodatage invalide."}
    raw=value.get("diagnostic")
    if not isinstance(raw,dict):
        return 400,{"error":"Diagnostic invalide."}
    def number(v,maximum=10**16):
        return v if type(v) in (int,float) and 0<=v<=maximum else None
    def label(v):
        return v[:128] if isinstance(v,str) else ""
    d={k:number(raw.get(k),100 if k=="cpu_pct" else 10**16) for k in ("cpu_pct","ram_total","ram_used","disk_total","disk_used","disk_free")}
    if type(raw.get("capture_active")) is bool:
        d["capture_active"]=raw["capture_active"]
        d["capture_name"]=label(raw.get("capture_name"))
        for field, maximum in (("capture_fps",240),("capture_receivers",10000),("capture_width",16384),("capture_height",16384),("capture_duration",10**10)):
            d[field]=number(raw.get(field),maximum)
        if type(raw.get("capture_audio")) is bool:
            d["capture_audio"]=raw["capture_audio"]
    # Mobile emitters use the same authenticated agent endpoint.
    for field, maximum in (("battery_pct",100),("thermal",10),("camera_width",8192),("camera_height",8192),("camera_fps",240),("camera_tally",3),("camera_receivers",10000)):
        if field in raw:
            d[field]=number(raw.get(field),maximum)
    for field in ("charging","plugged","battery_present","camera_audio"):
        if type(raw.get(field)) is bool:
            d[field]=raw[field]
    temp=raw.get("battery_temp_c")
    if type(temp) in (int,float) and -40<=temp<=100:
        d["battery_temp_c"]=temp
    cpu_temp=raw.get("cpu_temp_c")
    if type(cpu_temp) in (int,float) and 0<cpu_temp<=130 and raw.get("cpu_temp_kind") in ("cpu","control","soc","zone"):
        d["cpu_temp_c"]=cpu_temp
        d["cpu_temp_kind"]=raw["cpu_temp_kind"]
        d["cpu_temp_source"]=label(raw.get("cpu_temp_source"))
        trip=raw.get("zone_critical_c")
        if d["cpu_temp_kind"]=="zone" and type(trip) in (int,float) and 60<=trip<=125:
            d["zone_critical_c"]=trip
    if raw.get("temperature_status")=="unavailable":
        d["temperature_status"]="unavailable"
    if raw.get("thermal_platform") in ("android","ios"):
        d["thermal_platform"]=raw["thermal_platform"]
    if raw.get("traffic_scope") in ("process","interface"):
        d["traffic_scope"] = raw["traffic_scope"]
    if raw.get("ram_scope") == "system_estimate":
        d["ram_scope"] = "system_estimate"
    if raw.get("cpu_scope") == "process":
        d["cpu_scope"] = "process"
        d["cpu_cores"] = number(raw.get("cpu_cores"),4096)
    for field in ("camera_source","camera_format"):
        if isinstance(raw.get(field),str):
            d[field]=label(raw[field])
    links=raw.get("interfaces")
    links=links if isinstance(links,list) else []
    d["interfaces"]=[dict(name=label(x.get("name")),kind=label(x.get("kind")),connected=x.get("connected") is True,to_regie=x.get("to_regie") is True,rx_mbps=number(x.get("rx_mbps")),tx_mbps=number(x.get("tx_mbps"))) for x in links[:12] if isinstance(x,dict)]
    if isinstance(raw.get("usb"),dict):
        d["usb"]=usb_agent_report(raw["usb"])
    score=scoreboard_report(raw.get("scoreboard"))
    if score is not None:
        d["scoreboard"]=score
        # Called under LOCK after signature and timestamp validation. Only
        # replace fields that contain a valid reading, including zero.
        stored=EMITTER_SCOREBOARDS.setdefault(host,{})
        # Keep independent penalty clocks; reject obsolete period packets.
        # Save only changed, validated match fields (not the transient timers).
        if sports_live.update_scoreboard(stored,score,time.time()):
            persist_scoreboard_cache()
        # Bind as soon as the agent reports a live clock, even when no overlay
        # is currently visible. Subsequent reads also allow a late stat entry.
        if any(stored.get(f"penalty_{team}_{slot}") for team in ("home","away") for slot in range(1,4)):
            sports_live.suspension_numbers(sports_live.suspension_log(SPORT_LIVE_FILE),stored,time.time())
    EMITTER_REPORTS[host]=dict(host=host,seen=time.time(),timestamp=stamp,ip=ip,version=label(value.get("version")),os=label(raw.get("os")),architecture=label(raw.get("architecture")),latency=number(value.get("latency_ms")),metrics=d)
    report=EMITTER_REPORTS[host]
    report["update_capable"]=value.get("update_capable") is True
    job=emitter_update_view(host,report,time.time())
    incoming=value.get("update")
    if job and job["state"] not in ("success","failed") and isinstance(incoming,dict) and incoming.get("id")==job["id"]:
        state=incoming.get("state")
        if state in ("downloading","awaiting_approval","installing","failed"):
            EMITTER_UPDATES[host].update(state=state,detail=label(incoming.get("detail")))
            job=dict(EMITTER_UPDATES[host])
    return 200,{"ok":True,**({"update":job} if report["update_capable"] and job and job["state"] not in ("success","failed") else {})}

SCREEN_ORDER = {"groups": [], "screens": {}}
MEDIA_EXPORTS = {}
LATENCY_TESTS = {}
CLIENT_UPDATES = {}
TV_APKS = {}
TV_UPDATE_AGE = 1800
UPDATE_AGE = 120
OS_STATES = ("queued", "waiting", "starting", "running", "rebooting", "updated", "failed")
UPDATE_KEY = ROOT / ".soundlive-update" / "regie"
UPDATE_FILES = contents(ROOT)
UPDATE_DIGEST = digest(UPDATE_FILES)
def build_full_updates(ssh_public=""):
    updates = {}
    for target in ENGINE_ASSETS:
        try:
            files = full_contents(ROOT, target, release=True, ssh_public=ssh_public)
        except (OSError, ValueError) as error:
            print(f"Paquet client {target} : {error}", file=sys.stderr)
            continue
        updates[target] = (files, digest(files))
    return updates


try:
    FULL_UPDATES = build_full_updates(ssh_access_public(ROOT))
except (OSError, ValueError) as error:
    print(f"Clé publique SSH de la régie : {error}", file=sys.stderr)
    FULL_UPDATES = build_full_updates()

RECEIVER_PATHS = {"/api/transport", "/api/emetteur/poll", "/api/emetteur/update-package", "/api/enroll", "/api/poll", "/api/client-package", "/api/preview-result"}
PREVIEWS = {}
PREVIEW_WAIT = 16
PREVIEW_CONSENT_WAIT = 90
PREVIEW_FRESH = 40
PREVIEW_CLIENT = (1, 4, 7)
DISPLAY_PREVIEW_CLIENT = (1, 4, 8)


def source_resolution(source):
    host, opening, name = source.partition(" (")
    if host and opening and name.endswith(")"):
        source = name[:-1]
    match = RESOLUTION_SUFFIX.search(source.rstrip())
    if not match:
        return None
    return (match[1] or match[2]).lower().replace("4k", "4K")


def resolution_sources(row, now):
    limit = row.get("resolution_limit")
    report = row.get("report", {})
    available = {resolution: [] for resolution in RESOLUTIONS}
    if limit in RESOLUTIONS and now - report.get("seen", 0) < ONLINE_AGE:
        for source in dict.fromkeys(report.get("sources", [])):
            resolution = source_resolution(source)
            if resolution and RESOLUTIONS.index(resolution) <= RESOLUTIONS.index(limit):
                available[resolution].append(source)
    return available


def resolution_rejection(row, settings, now, requested):
    if not RESOLUTION_CONTROLS_ENABLED:
        return "Les réglages de résolution sont temporairement désactivés." if requested is not None else None
    resolution = source_resolution(settings["source"])
    if requested is not None and (requested not in RESOLUTIONS or requested != resolution):
        raise ValueError("La source ne correspond pas à la résolution choisie.")
    if requested is not None and settings["bandwidth"] != "0":
        raise ValueError("Choisis High pour recevoir la résolution annoncée par la source.")
    changed = (settings["source"] != row["options"]["source"]
               or settings["bandwidth"] != row["options"]["bandwidth"])
    if resolution and (changed or requested is not None):
        if settings["source"] not in resolution_sources(row, now)[resolution]:
            return f"« {row['name']} » ne détecte plus cette source ou sa limite validée est insuffisante."
    return None


def preview_prune(now):
    for source in [source for source, job in PREVIEWS.items() if job["until"] <= now]:
        del PREVIEWS[source]


def preview_status(job):
    public = {"id": job["id"], "state": job["state"]}
    for field in ("image", "error", "captured", "consent", "width", "height", "high"):
        if field in job:
            public[field] = job[field]
    return public


def preview_target(data):
    if "screen" in data:
        output = data.get("output", "0")
        if output not in tuple(map(str, range(8))):
            raise ValueError("Sortie vidéo invalide.")
        return ("screen", safe_text(data["screen"])) + ((output,) if output != "0" else ()), None
    source = safe_text(data["source"], 256)
    return ("source-hd" if data.get("quality") == "hd" else "source", source), source


def request_preview(data, now):
    preview_prune(now)
    target, source = preview_target(data)
    screen = target[0] == "screen"
    online = [
        (key, row["report"]) for key, row in SCREENS.items()
        if row.get("token") and now - row.get("report", {}).get("seen", 0) < ONLINE_AGE
        and (key == target[1] if screen else
             source in row["report"].get("sources", []) or source == row["report"].get("active_source"))
    ]
    existing = PREVIEWS.get(target)
    if not online:
        return 409, {"error": "Ce lecteur est hors ligne." if screen else "Ce flux n’est plus détecté par les lecteurs."}
    output = target[2] if len(target) == 3 else "0"
    if screen and output != "0" and not any(o["id"] == output for o in online[0][1].get("outputs", [])):
        return 409, {"error": "Écran supplémentaire indisponible."}
    if screen and output == "0" and online[0][1].get("display_capture") is not True:
        return 409, {"error": "La capture de l’affichage est indisponible sur ce lecteur."}
    automatic = data.get("automatic") is True
    consent = screen and online[0][1].get("capture_needs_consent") is True
    if automatic and consent:
        return 409, {"error": "Autorise le partage sur le lecteur Ubuntu avant de lancer la capture automatique."}
    if existing:
        if existing["state"] != "ready":
            return 200, preview_status(existing)
        if automatic and now - existing["captured"] < PREVIEW_AUTO_INTERVAL:
            return 200, preview_status(existing)
        if not automatic and not consent and existing["id"] != data.get("previous"):
            return 200, preview_status(existing)
    minimum = release_number("1.4.118") if screen and output != "0" else DISPLAY_PREVIEW_CLIENT if screen else PREVIEW_CLIENT
    # Android TV has its own release series and can capture its application,
    # not arbitrary NDI sources or additional physical outputs.
    supported = [(key, report) for key, report in online
                 if (screen and output == "0" and report.get("display_capture") is True
                     and release_number(report.get("client_release")) >= (0, 2, 3))
                 if SCREENS[key].get("kind") == "android-tv"] + [
                     (key, report) for key, report in online
                     if SCREENS[key].get("kind") != "android-tv"
                     and release_number(report.get("client_release")) >= minimum]
    if not supported:
        return 409, {"error": "Mets à jour un lecteur qui détecte ce flux pour afficher son aperçu."}
    busy = {job["reader"] for job in PREVIEWS.values() if job["state"] == "pending"}
    available = [(key, report) for key, report in supported if key not in busy]
    auto_busy = automatic and any(job["state"] == "pending" and job.get("automatic") for job in PREVIEWS.values())
    if not available or len(busy) >= 4 or auto_busy:
        return 429, {"error": "Captures en cours. Réessaie dans quelques secondes."}
    high_requested = target[0] == "source-hd"
    hd_readers = [(key, report) for key, report in available
                  if SCREENS[key].get("kind") != "android-tv"
                  and release_number(report.get("client_release")) >= (1, 4, 160)] if high_requested else []
    device, _ = min(hd_readers or available, key=lambda item: item[1].get("active_source") != source)
    if existing is None and len(PREVIEWS) >= 24:
        expired_first = min((name for name in PREVIEWS if PREVIEWS[name]["state"] != "pending"),
                            key=lambda name: PREVIEWS[name]["until"])
        del PREVIEWS[expired_first]
    job = dict(id=secrets.token_hex(12), reader=device, source=source, screen=screen, output=output, state="pending",
               automatic=automatic, consent=consent, high=bool(hd_readers), until=now + (PREVIEW_CONSENT_WAIT if consent else PREVIEW_WAIT))
    PREVIEWS[target] = job
    return 200, preview_status(job)


def finish_preview(reader, data, now):
    preview_prune(now)
    job = next((item for item in PREVIEWS.values() if item["id"] == data.get("job")
                and item["reader"] == reader and item["state"] == "pending"), None)
    if job is None:
        return 409, {"error": "Cette capture n’est plus demandée."}
    image = data.get("image")
    high = job.get("high") is True
    limit = PREVIEW_HD_LIMIT if high else PREVIEW_LIMIT
    max_width, max_height = (PREVIEW_HD_WIDTH, PREVIEW_HD_HEIGHT) if high else (240, 135)
    if isinstance(image, str) and 0 < len(image) <= 4 * ((limit + 2) // 3):
        try:
            raw = b64decode(image, validate=True)
        except ValueError:
            raw = b""
        if (33 <= len(raw) <= limit and raw.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
                and 1 <= int.from_bytes(raw[16:20], "big") <= max_width
                and 1 <= int.from_bytes(raw[20:24], "big") <= max_height
                and raw[24:29] == b"\x08\x02\x00\x00\x00"):
            job.update(state="ready", image=image, captured=now, until=now + PREVIEW_FRESH,
                       width=int.from_bytes(raw[16:20], "big"), height=int.from_bytes(raw[20:24], "big"))
            return 200, {"ok": True}
    error = data.get("error")
    if not isinstance(error, str) or not error or not job["screen"]:
        error = ("Ce lecteur n’a pas pu capturer son affichage." if job["screen"] else
                 "Ce lecteur n’a pas pu capturer une image NDI.")
    job.update(state="error", error=error[:240], until=now + 4)
    return 200, {"ok": True}


def waiting_access(address, port):
    url = f"https://{address}:{port}"
    code = QRCode(None, QRErrorCorrectLevel.M)
    code.addData(url)
    code.make()
    return ["".join("1" if dark else "0" for dark in row) for row in code.modules]


def update_payload(report):
    if report.get("update_target") is None:
        return UPDATE_FILES, UPDATE_DIGEST
    return FULL_UPDATES.get(report["update_target"])


def update_availability(report, now, key_exists):
    if now - report.get("seen", 0) >= ONLINE_AGE:
        return "offline"
    if report.get("tv_abi") is not None:
        release = release_number(report.get("client_release"))
        target = release_number(TV_RELEASE)
        if not release or not report.get("tv_update_supported"):
            return "unsupported"
        if release > target:
            return "newer"
        if release == target:
            return "current"
        return "available" if report["tv_abi"] in TV_APKS else "package_missing"
    if release_number(report.get("client_release")) > release_number(CLIENT_VERSION):
        return "newer"
    payload = update_payload(report)
    if payload and report.get("client_version") == payload[1]:
        return "current"
    if not report.get("can_update"):
        issue = report.get("update_issue")
        return issue if issue in CLIENT_UPDATE_ISSUES else "unsupported"
    if payload is None or (report.get("update_has_engine") and engine_name(report.get("update_target")) not in payload[0]):
        return "package_missing"
    return "available" if key_exists else "key_required"


def update_view(key, report, now):
    job = CLIENT_UPDATES.get(key)
    if not job:
        return None
    result = report.get("update_result")
    if result and result["id"] == job["id"]:
        if result["state"] == "failed":
            return result
        if result["state"] == "updated":
            if ((job.get("tv") and release_number(report.get("client_release")) >= release_number(job["version"]))
                    or (not job.get("tv") and report.get("client_version") == job["version"])):
                return result
            return dict(id=job["id"], state="failed",
                        message="Le lecteur a répondu, mais son empreinte diffère du paquet envoyé.")
    if now >= job["until"]:
        return dict(id=job["id"], state="expired", message="Pas de confirmation du récepteur.")
    if result and result["id"] == job["id"] and result["state"] == "installing":
        return result
    return dict(id=job["id"], state="queued")


def remove_screens(targets):
    for key in targets:
        del SCREENS[key]
    try:
        save()
    except OSError:
        SCREENS.update(targets)
        raise
    for key in targets:
        LATENCY_TESTS.pop(key, None)
        CLIENT_UPDATES.pop(key, None)
        if targets[key].get("media"):
            shutil.rmtree(MEDIA_ROOT / key, ignore_errors=True)
    for source in [source for source, job in PREVIEWS.items() if job["reader"] in targets]:
        del PREVIEWS[source]


def os_status(row, now):
    job = row.get("os_update")
    if job and job["state"] == "queued" and now >= job["until"]:
        return {**job, "state": "failed", "message": "Le lecteur n’a pas reçu la demande."}
    return job


def os_busy(row, now):
    return (os_status(row, now) or {}).get("state") in OS_STATES[:5]


def os_updates(targets, now):
    before = {}
    results = []
    for key, row in targets.items():
        report = row.get("report", {})
        state = report.get("os_capability", "unsupported")
        current = row.get("power", {})
        client_update = update_view(key, report, now) or {}
        if not report.get("boot") or now - report.get("seen", 0) >= ONLINE_AGE:
            state = "offline"
        elif os_busy(row, now) or client_update.get("state") in ("queued", "installing") or (
                current.get("boot") == report["boot"] and now - current.get("time", 0) < POWER_REQUEST_AGE):
            state = "maintenance"
        elif state == "ready":
            if UPDATE_KEY.is_file():
                before[key] = row.get("os_update")
                row["os_update"] = dict(id=secrets.token_hex(16), boot=report["boot"],
                                        until=now + UPDATE_AGE, state="queued", message="")
                state = "queued"
            else:
                state = "key_required"
        results.append(dict(id=key, name=row["name"], state=state))
    if before:
        try:
            save()
        except OSError:
            for key, job in before.items():
                if job is None:
                    targets[key].pop("os_update", None)
                else:
                    targets[key]["os_update"] = job
            raise
    return results


def os_poll(row, data, boot, now):
    job = row.get("os_update")
    if not job or job["state"] in ("updated", "failed"):
        return None
    result = data.get("os_result")
    if isinstance(result, dict) and result.get("id") == job["id"] and result.get("state") in OS_STATES[1:]:
        state = result["state"]
        if state == "updated" and boot == job["boot"]:
            return None
        if state in OS_STATES[1:5] and boot != job["boot"]:
            state = "failed"
            result = {"message": "Le lecteur a redémarré avant la fin de la mise à jour."}
        update = {**job, "state": state, "message": str(result.get("message") or "")[:240]}
        if update != job:
            row["os_update"] = update
            try:
                save()
            except OSError:
                row["os_update"] = job
                raise
        return None
    if (job["state"] == "queued" and now < job["until"] and job["boot"] == boot
            and data.get("os_capability") == "ready"):
        nonce = data.get("os_nonce")
        if isinstance(nonce, str) and SAFE_ID.fullmatch(nonce):
            return {"id": job["id"]}
    return None


def queue_power(row, operation, now):
    report = row.get("report", {})
    if not report.get("boot") or now - report.get("seen", 0) >= ONLINE_AGE:
        return "offline"
    if os_busy(row, now):
        return "maintenance"
    if operation == "poweroff" and not report.get("can_poweroff"):
        return "unsupported"
    if operation == "reboot" and report.get("can_reboot") is False:
        return "unsupported"
    current = row.get("power", {})
    if (current.get("operation") != operation or current.get("boot") != report["boot"]
            or now - current.get("time", 0) >= POWER_REQUEST_AGE):
        row["power"] = dict(boot=report["boot"], time=now, id=secrets.token_hex(8),
                            operation=operation)
    return "requested"


def group_device_action(targets, operation, now):
    results = []
    if operation == "remove":
        remove_screens(targets)
        return [dict(id=key, name=row["name"], state="removed") for key, row in targets.items()]
    previous = {key: row.get("power") for key, row in targets.items()}
    for key, row in targets.items():
        state = queue_power(row, operation, now)
        results.append(dict(id=key, name=row["name"], state=state))
    try:
        if any(row.get("power") != previous[key] for key, row in targets.items()):
            save()
    except OSError:
        for key, row in targets.items():
            if previous[key] is None:
                row.pop("power", None)
            else:
                row["power"] = previous[key]
        raise
    return results


def physical_outputs(row):
    if row.get("report",{}).get("audio_headless") is True:
        return ["0"]  # virtual permission slot, not a physical display
    return ["0", *sorted({o["id"] for o in row.get("report", {}).get("outputs", [])
                          if o.get("id") in tuple(map(str, range(1, 8)))}
                         | set(row.get("output_groups", {})) | {i for i in row.get("known_outputs", []) if i in tuple(map(str, range(1, 8)))}, key=int)]


def physical_group(row, index):
    return row.get("group") if index == "0" else row.get("output_groups", {}).get(index, row.get("group"))


def physical_selection(devices):
    selected = {}
    for key in devices:
        reader, sep, index = key.partition(":")
        index = index if sep else "0"
        row = SCREENS.get(reader)
        if row is None or index not in physical_outputs(row):
            raise ValueError("Écran physique inconnu.")
        selected[(reader, index)] = row
    return selected


def physical_batch(devices, data, now):
    selected = physical_selection(devices)
    patch = data.get("changes")
    fields = {"source", "muted", "enabled", "bandwidth", "volume", "orientation"}
    if not isinstance(patch, dict) or not patch or not set(patch) <= fields:
        raise ValueError("Aucun réglage de groupe valide.")
    staged = {}
    results = []
    for (key, index), row in selected.items():
        if "options" not in row:
            raise ValueError("Lecteur non associé.")
        if key not in staged:
            staged[key] = dict(options=dict(row["options"]), extra_outputs=dict(row.get("extra_outputs", {})),
                               media=dict(row.get("media", {})), extra_media=dict(row.get("extra_media", {})))
        state = staged[key]
        if index == "0":
            changes = options({**state["options"], **patch})
            error = resolution_rejection(row, changes, now, data.get("resolution"))
            if error:
                return 409, {"error": error}
            # A source change on the primary must not change the secondary outputs following it.
            if "source" in patch and changes["source"] != state["options"]["source"]:
                for other in physical_outputs(row):
                    if other == "0" or (key, other) in selected:
                        continue
                    existing = dict(state["extra_outputs"].get(other, {}))
                    if existing.get("mode") == "same":
                        existing.update(mode="independent", source=state["options"]["source"])
                        state["extra_outputs"][other] = existing
            state["options"] = changes
            if "source" in patch:
                state["media"]["enabled"] = False
        else:
            current = dict(state["extra_outputs"].get(index, {}))
            defaults = dict(source=state["options"]["source"] if current.get("mode") == "same" else current.get("source") or state["options"]["source"],
                            enabled=current.get("enabled", False), bandwidth=current.get("bandwidth", state["options"]["bandwidth"]),
                            volume=current.get("volume", 0), muted=current.get("muted", True),
                            orientation=current.get("orientation", "landscape"))
            changes = options({**defaults, **patch})
            if "source" in patch:
                current["mode"] = "independent"
                state["extra_media"].pop(index, None)
            current.update(changes)
            current.setdefault("mode", "independent")
            state["extra_outputs"][index] = current
        results.append(dict(id=key + ":" + index, name=row["name"] + " · Écran " + str(int(index)+1),
                            state="saved", online=now-row.get("report", {}).get("seen", 0)<ONLINE_AGE))
    previous = {key: {field: SCREENS[key].get(field) for field in (*state, "version")} for key,state in staged.items()}
    try:
        for key,state in staged.items():
            SCREENS[key].update(state, version=SCREENS[key].get("version",0)+1)
        save()
    except OSError:
        for key,old in previous.items():
            for field,value in old.items():
                if value is None:
                    SCREENS[key].pop(field,None)
                else:
                    SCREENS[key][field]=value
        raise
    return 200, {"results": results}


def batch(path, data, now):
    devices = data.get("ids")
    if not isinstance(devices, list) or not devices or len(devices) > 250 or any(not isinstance(key, str) for key in devices):
        raise ValueError("Sélectionne au moins un écran.")
    if path == "/api/group" and "changes" in data and any(":" in key for key in devices):
        return physical_batch(devices, data, now)
    if path != "/api/screen-groups" and any(":" in key for key in devices):
        devices = list(dict.fromkeys(key for key, _ in physical_selection(devices)))
    targets = {key: SCREENS.get(key) for key in devices}
    if path == "/api/screen-groups":
        if any(":" in key for key in devices):
            selected = []
            for key in devices:
                reader, separator, index = key.partition(":")
                row = SCREENS.get(reader)
                index = index if separator else "0"
                if not row or index not in tuple(map(str, range(8))) or index not in physical_outputs(row):
                    raise ValueError("Écran physique inconnu.")
                selected.append((reader, row, index))
            name = data.get("group")
            if not isinstance(name, str) or any(not char.isprintable() for char in name):
                raise ValueError("Nom de groupe invalide.")
            name = safe_text(name) if name.strip() else None
            previous = {key: (row.get("group"), dict(row.get("output_groups", {}))) for key, row, _ in selected}
            for _, row, index in selected:
                if index == "0":
                    # Preserve the previous inherited assignment of other connected outputs.
                    groups = row.setdefault("output_groups", {})
                    for other in physical_outputs(row):
                        if other != "0":
                            groups.setdefault(other, row.get("group"))
                    if name:
                        row["group"] = name
                    else:
                        row.pop("group", None)
                else:
                    row.setdefault("output_groups", {})[index] = name
            try:
                save()
            except OSError:
                for key, (group, groups) in previous.items():
                    if group is None:
                        SCREENS[key].pop("group", None)
                    else:
                        SCREENS[key]["group"] = group
                    SCREENS[key]["output_groups"] = groups
                raise
            return 200, {"group": name, "count": len(selected)}
        if any(row is None for row in targets.values()):
            return 409, {"error": "Un écran sélectionné a été retiré du tableau."}
        name = data.get("group")
        if not isinstance(name, str) or any(not char.isprintable() for char in name):
            raise ValueError("Nom de groupe invalide.")
        name = safe_text(name) if name.strip() else None
        if name:
            name = next((row["group"] for row in SCREENS.values()
                         if row.get("group") and row["group"].casefold() == name.casefold()), name)
        previous = {key: row.get("group") for key, row in targets.items()}
        for row in targets.values():
            if name:
                row["group"] = name
            else:
                row.pop("group", None)
        try:
            save()
        except OSError:
            for key, group in previous.items():
                if group is None:
                    SCREENS[key].pop("group", None)
                else:
                    SCREENS[key]["group"] = group
            raise
        return 200, {"group": name, "count": len(targets)}
    if any(not row or "options" not in row for row in targets.values()):
        return 409, {"error": "La sélection contient un écran qui n’est plus associé."}
    results = []
    if path == "/api/os-updates":
        return 200, {"results": os_updates(targets, now)}
    if path == "/api/group":
        operation = data.get("operation")
        if operation is not None:
            if operation not in ("reboot", "poweroff", "remove") or "changes" in data:
                raise ValueError("Action de groupe invalide.")
            return 200, {"results": group_device_action(targets, operation, now)}
        patch = data.get("changes")
        fields = {"source", "muted", "enabled", "bandwidth", "volume", "orientation"}
        if not isinstance(patch, dict) or not patch or not set(patch) <= fields:
            raise ValueError("Aucun réglage de groupe valide.")
        changes = {key: options({**row["options"], **patch}) for key, row in targets.items()}
        for key, row in targets.items():
            error = resolution_rejection(row, changes[key], now, data.get("resolution"))
            if error:
                return 409, {"error": error}
        previous = {}
        for key, row in targets.items():
            if changes[key] != row["options"]:
                previous[key] = row["options"], row["version"]
                row.update(options=changes[key], version=row["version"] + 1)
            results.append(dict(id=key, name=row["name"], state="saved",
                                online=now - row.get("report", {}).get("seen", 0) < ONLINE_AGE))
        try:
            if previous:
                save()
        except OSError:
            for key, (settings, version) in previous.items():
                SCREENS[key].update(options=settings, version=version)
            raise
    else:
        for key, row in targets.items():
            report = row.get("report", {})
            state = "maintenance" if os_busy(row, now) else update_availability(report, now, key_exists=UPDATE_KEY.is_file())
            if state == "available":
                state = "queued"
                existing = update_view(key, report, now)
                if not existing or existing["state"] not in ("queued", "installing"):
                    if row.get("kind") == "android-tv":
                        meta = TV_APKS[report["tv_abi"]]
                        CLIENT_UPDATES[key] = dict(id=secrets.token_hex(16), until=now + TV_UPDATE_AGE,
                                                   version=TV_RELEASE, tv=True, apk=dict(meta))
                    else:
                        files, version = update_payload(report)
                        CLIENT_UPDATES[key] = dict(id=secrets.token_hex(16), until=now + UPDATE_AGE,
                                                   version=version, files=files)
            job = CLIENT_UPDATES.get(key)
            results.append(dict(id=key, name=row["name"], state=state,
                                job=job["id"] if state == "queued" else None))
    return 200, {"results": results}

def apply_tv_local(row, data, now):
    """Compare-and-set: a local edit never overwrites a newer control-room command."""
    if row.get("kind") != "android-tv" or row.get("tv_mode", "hybrid") != "hybrid":
        return False
    if type(data.get("local_version")) is not int or data["local_version"] != row["version"]:
        return False
    incoming = data.get("local_options")
    keys = ("source", "bandwidth", "volume", "enabled", "muted")
    if not isinstance(incoming, dict) or set(incoming) != set(keys):
        return False
    try:
        settings = options({**row["options"], **incoming})
        if settings["source"]=="SoundLive-Retour" and settings["enabled"] and data.get("return_supported") is not True:
            return False
        if resolution_rejection(row, settings, now, None):
            return False
    except (ValueError, KeyError, TypeError):
        return False
    if settings == row["options"]:
        return True
    previous = row["options"], row["version"]
    row.update(options=settings, version=row["version"] + 1)
    try:
        save()
    except OSError:
        row["options"], row["version"] = previous
        raise
    return True


def enroll_reader(data, now):
    code = data.get("code")
    proof = data.get("proof")
    nonce = data.get("nonce")
    request = {name: value for name, value in data.items() if name != "proof"}
    protected_request = (code is None and isinstance(proof, str) and SAFE_ID.fullmatch(proof)
                         and isinstance(nonce, str) and SAFE_ID.fullmatch(nonce))
    for key, row in SCREENS.items():
        if now >= row.get("pairing_until", 0):
            continue
        secret = row["pairing"]
        protected_code = row.get("exchange_ssh") is True
        if protected_code:
            if token_matches(code, secret):
                # An older kit sent the protected code itself. Invalidate it immediately.
                updated = row.copy()
                updated["pairing_until"] = 0
                SCREENS[key] = updated
                try:
                    save()
                except OSError:
                    SCREENS[key] = row
                    raise
                return 409, {"error": "Utilise le kit 1.4.77 puis génère un nouveau code d’association."}
            if not protected_request or not hmac.compare_digest(proof, ssh_pairing_proof(secret, "request", request)):
                continue
            fingerprints = ssh_fingerprints(data.get("ssh_host_fingerprints"))
            ssh_user = data.get("ssh_user")
            if not isinstance(ssh_user, str) or not SSH_USER.fullmatch(ssh_user):
                raise ValueError("Nom du compte SSH du lecteur invalide.")
        else:
            if not token_matches(code, secret):
                continue
            fingerprints = None
        settings = options(data["options"])
        serial = safe_text(data["serial"])
        kind = data.get("kind")
        if kind is None:
            kind = "ubuntu" if serial.startswith("pc-") else "pi"
        if kind not in DEVICE_KINDS or row.get("kind") not in (None, kind):
            return 409, {"error": "Le type de récepteur ne correspond pas au code créé."}
        if row.get("reader_mode") == "audio" and data.get("reader_mode") != "audio":
            return 409, {"error": "Utilise installer-audio.sh pour ce lecteur sans affichage."}
        if data.get("reader_mode") == "audio" and kind != "pi":
            return 409, {"error": "Le mode audio autonome est réservé au Raspberry Pi."}
        if row.get("reader_mode") == "av" and data.get("reader_mode") == "audio":
            return 409, {"error": "Crée un code d’association Audio uniquement."}
        if any(existing.get("serial") == serial for existing in SCREENS.values()):
            return 409, {"error": "Ce récepteur est déjà associé. Retire d’abord son ancienne fiche."}
        token = secrets.token_urlsafe(32)
        updated = {**row, "options": settings, "token": token, "serial": serial, "version": 1, "kind": kind}
        if data.get("reader_mode") == "audio":
            updated["reader_mode"] = "audio"
        for field in ("pairing", "pairing_until", "installation_fingerprint", "exchange_ssh"):
            updated.pop(field, None)
        if fingerprints:
            updated.update(ssh_host_fingerprints=fingerprints, ssh_user=ssh_user)
        result = dict(id=key, token=token, name=row["name"])
        if protected_code:
            result["proof"] = ssh_pairing_proof(secret, "response", {**result, "nonce": nonce})
        SCREENS[key] = updated
        try:
            save()
        except OSError:
            SCREENS[key] = row
            raise
        return 200, result
    return 403, {"error": "Code expiré ou inconnu."}


def save():
    temporary = DATA.with_suffix(".tmp")
    temporary.write_text(json.dumps(SCREENS, ensure_ascii=False, indent=2), encoding="utf-8")
    replace_preserving_permissions(temporary, DATA)


def order_screens(data):
    scope, order = data.get("scope"), data.get("order")
    if not isinstance(order, list) or any(not isinstance(value, str) for value in order):
        raise ValueError("Ordre d’affichage invalide.")
    if scope == "groups":
        expected = {physical_group(row,index) or "" for row in SCREENS.values() for index in physical_outputs(row)}
        layout = {**SCREEN_ORDER, "groups": order}
    elif scope == "screens" and isinstance(data.get("group"), str):
        group = data["group"]
        expected = {key if index == "0" else key + ":" + index for key,row in SCREENS.items() for index in physical_outputs(row) if (physical_group(row,index) or "") == group and (index == "0" or (physical_group(row,index) or "") != (row.get("group") or ""))}
        layout = {**SCREEN_ORDER, "screens": {**SCREEN_ORDER["screens"], group: order}}
    else:
        raise ValueError("Disposition invalide.")
    if not order or len(order) != len(expected) or set(order) != expected:
        return 409, {"error": "La liste des écrans a changé. Réessaie avec la liste à jour."}
    temporary = SCREEN_ORDER_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(layout, ensure_ascii=False, indent=2), encoding="utf-8")
    replace_preserving_permissions(temporary, SCREEN_ORDER_FILE)
    SCREEN_ORDER.update(layout)
    return 200, {"ok": True}


def load_screen_order():
    try:
        layout = json.loads(SCREEN_ORDER_FILE.read_text(encoding="utf-8"))
        groups = layout["groups"]
        screens = layout["screens"]
        if not isinstance(screens, dict):
            raise ValueError("Disposition invalide.")
        if not all(isinstance(order, list) and all(isinstance(key, str) for key in order)
                   for order in (groups, *screens.values())):
            raise ValueError("Disposition invalide.")
        return {"groups": groups, "screens": screens}
    except FileNotFoundError:
        return {"groups": [], "screens": {}}
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Disposition des écrans : {error}", file=sys.stderr)
        return {"groups": [], "screens": {}}


def screen_media(row):
    state = row.get("media", {"enabled": False, "items": []})
    folder = media_folders(row)[row.get("media_folder", MEDIA_DEFAULT_FOLDER)]
    return dict(enabled=state["enabled"], items=folder["items"], **folder.get("timing", {}))


def media_folders(row):
    return row.get("media_folders") or {MEDIA_DEFAULT_FOLDER: dict(
        name="Général", items=row.get("media", {}).get("items", []))}


def extra_media_folders(row, folders=None):
    folders = media_folders(row) if folders is None else folders
    selected = row.get("extra_media") or {}
    return {index: folder for index, folder in selected.items()
            if index in tuple(map(str, range(1, 8))) and isinstance(folder, str)
            and folder in folders and folders[folder]["items"]}


def extra_media_configs(row):
    folders = media_folders(row)
    return {index: media_config(dict(enabled=True, items=folders[folder]["items"], **folders[folder].get("timing", {})))
            for index, folder in extra_media_folders(row, folders).items()}


def catalog_items(row):
    return [item for folder in media_folders(row).values() for item in folder["items"]]


def save_media(row, folders, active, enabled, *, resume=False, empty=False, extra_media=None, extra_outputs=None):
    fields = ("media", "media_folders", "media_folder", "media_generation", "extra_media", "extra_outputs")
    previous = {field: row[field] for field in fields if field in row}
    settings, version = row["options"], row["version"]
    row.update(media_folders=folders, media_folder=active,
               media=media_config(dict(enabled=enabled, items=folders[active]["items"], **folders[active].get("timing", {}))))
    if extra_media is not None:
        row["extra_media"] = extra_media
    row["extra_media"] = extra_media_folders(row, folders)
    if extra_outputs is not None:
        row["extra_outputs"] = extra_outputs
    if empty:
        row["media_generation"] = row.get("media_generation", 0) + 1
    if resume and not settings["enabled"]:
        row.update(options={**settings, "enabled": True}, version=version + 1)
    try:
        save()
    except OSError:
        row.update(options=settings, version=version)
        for field in fields:
            row.pop(field, None)
        row.update(previous)
        raise


def media_capacity(row):
    report = row.get("report", {}).get("media_status") or {}
    disk = report.get("disk")
    if not disk:
        return None
    cached = set(report.get("cached", []))
    pending = sum(item["size"] for item in catalog_items(row) if item["id"] not in cached)
    return {**disk, "available": max(0, media_available(disk) - pending), "pending": pending}


def media_quota(row, folder, length):
    items = folder["items"]
    if len(items) >= MEDIA_COUNT_LIMIT or sum(item["size"] for item in items) + length > MEDIA_TOTAL_LIMIT:
        raise ValueError("Un dossier peut contenir jusqu’à 20 fichiers et 1 Gio.")
    if len(catalog_items(row)) >= MEDIA_LIBRARY_LIMIT:
        raise ValueError("Ce lecteur a atteint la limite de 128 fichiers.")
    disk = media_capacity(row)
    if disk is None:
        raise ValueError("Espace disque du lecteur inconnu. Connecte un lecteur à jour avant d’ajouter des fichiers.")
    if length > disk["available"]:
        raise ValueError(f"Ce fichier ferait dépasser le seuil de {MEDIA_DISK_PERCENT} % sur le lecteur.")


def media_location(folders, identifier):
    for folder, data in folders.items():
        for index, item in enumerate(data["items"]):
            if item["id"] == identifier:
                return folder, index, item
    raise ValueError("Ce média ne figure plus dans la médiathèque.")


@contextmanager
def media_stream(stream, key, identifier):
    try:
        with stream:
            yield
    finally:
        # Windows peut refuser l’effacement tant qu’un aperçu tient le fichier ouvert.
        with LOCK:
            row = SCREENS.get(key)
            if row is None or not any(item["id"] == identifier for item in catalog_items(row)):
                try:
                    (MEDIA_ROOT / key / identifier).unlink(missing_ok=True)
                except OSError:
                    pass


def media_bytes_range(value, size):
    if value is None:
        return 0, size - 1
    match = re.fullmatch(r"bytes=(\d{0,15})-(\d{0,15})", value)
    if not match or not any(match.groups()):
        raise ValueError("Plage invalide.")
    lo, hi = match.groups()
    if not lo and int(hi) > 0:
        return max(0, size - int(hi)), size - 1
    if lo and int(lo) < size and (not hi or int(hi) >= int(lo)):
        return int(lo), min(int(hi), size - 1) if hi else size - 1
    raise ValueError("Plage invalide.")

def token_matches(candidate, expected):
    return isinstance(candidate, str) and hmac.compare_digest(candidate.encode(), expected.encode())

def safe_text(value, limit=80):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("Texte invalide.")
    return value.strip()

def bounded_number(value, maximum):
    if type(value) in (float, int) and 0 <= value <= maximum:
        return value
    return None


def diagnostic_report(payload):
    if not isinstance(payload, dict):
        return None
    report = {}
    if payload.get("desktop_protocol") in ("vnc", "rdp"):
        report["desktop_protocol"] = payload["desktop_protocol"]
    services = payload.get("desktop_services")
    if isinstance(services, dict):
        report["desktop_services"] = {
            protocol: port for protocol, port in services.items()
            if (protocol == "rdp" and type(port) is int and port in (3389, 3390))
            or (protocol == "vnc" and type(port) is int and port == 5900)
        }
    for field in ("hostname", "os", "architecture", "model", "cpu"):
        value = payload.get(field)
        if isinstance(value, str):
            report[field] = value[:160]
    for field, maximum in (("cpu_pct", 100), ("cores", 4096), ("ram_total", 2**60),
                           ("ram_used", 2**60), ("disk_total", 2**60), ("disk_free", 2**60),
                           ("disk_used", 2**60)):
        report[field] = bounded_number(payload.get(field), maximum)
    interfaces = payload.get("interfaces")
    if isinstance(interfaces, list):
        report["interfaces"] = [
            dict(id=str(item.get("id", item.get("name", "")))[:80],
                 name=str(item.get("name", ""))[:64],
                 kind=item.get("kind") if item.get("kind") in ("wifi", "ethernet") else "other",
                 connected=item.get("connected") is True, to_regie=item.get("to_regie") is True,
                 ssid="".join(char if char.isprintable() else "�" for char in item["ssid"][:64])
                 if item.get("kind") == "wifi" and item.get("connected") is True
                 and isinstance(item.get("ssid"), str) and item["ssid"] else None,
                 addresses=[ip[:45] for ip in item["addresses"][:4] if isinstance(ip, str)]
                 if isinstance(item.get("addresses"), list) else [],
                 rx_mbps=bounded_number(item.get("rx_mbps"), 1_000_000),
                 tx_mbps=bounded_number(item.get("tx_mbps"), 1_000_000))
            for item in interfaces[:12] if isinstance(item, dict)
        ]
    return report


def display_report(payload):
    if not isinstance(payload, dict):
        return None
    width, height = payload.get("width"), payload.get("height")
    if not all(type(value) is int and 1 <= value <= 32768 for value in (width, height)):
        return None
    report = dict(width=width, height=height, estimated=payload.get("estimated") is True)
    for field in ("model", "connector"):
        value = payload.get(field)
        if isinstance(value, str):
            report[field] = value.strip()[:160]
    return report


def interface_addresses():
    if sys.platform == "win32":
        # Enumerate IPv4 addresses on each active adapter, including isolated LANs.
        script = (
            "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
            "$rows = foreach ($adapter in "
            "[System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) { "
            "if ($adapter.OperationalStatus -ne 'Up' -or "
            "$adapter.NetworkInterfaceType -eq 'Loopback') { continue }; "
            "$properties = $adapter.GetIPProperties(); "
            "try { $index = $properties.GetIPv4Properties().Index } catch { continue }; "
            "foreach ($entry in $properties.UnicastAddresses) { "
            "if ($entry.Address.AddressFamily -eq 'InterNetwork' -and "
            "$entry.DuplicateAddressDetectionState -in @('Preferred', 'Deprecated')) { "
            "[PSCustomObject]@{ip=$entry.Address.IPAddressToString; label=$adapter.Name; id=$adapter.Id; "
            "index=$index; prefix=$entry.IPv4Mask.ToString(); static=$entry.PrefixOrigin -eq 'Manual'} "
            "} } }; ConvertTo-Json -InputObject @($rows | Where-Object { $_ }) -Compress"
        )
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, check=True, encoding="utf-8-sig", timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        rows = json.loads(result.stdout or "[]")
        return rows if isinstance(rows, list) else [rows]

    result = subprocess.run(["ip", "-j", "-4", "address", "show", "up"],
                            capture_output=True, check=True, text=True, timeout=2)
    return [
        dict(ip=entry["local"], label=interface["ifname"], id=interface["ifname"],
             index=interface["ifindex"], prefix=entry["prefixlen"], static=not entry.get("dynamic", False))
        for interface in json.loads(result.stdout)
        for entry in interface.get("addr_info", [])
        if entry.get("scope") in {"global", "link"}
    ]


def dhcp_interfaces():
    try:
        return interface_addresses()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise RuntimeError("Impossible d’identifier les interfaces du réseau écrans.") from error


class InterfaceTraffic:
    def __init__(self):
        self.lock = threading.Lock()
        self.rates = NetworkRates()
        self.system = Diagnostic()
        self.refresh_at = 0
        self.result = {"interfaces": [], "available": False}

    def read(self):
        with self.lock:
            if time.monotonic() >= self.refresh_at:
                try:
                    counters = network_info()
                except (OSError, KeyError, ValueError, subprocess.SubprocessError):
                    counters = None
                rows = self.rates.sample(counters)
                stats = self.system.sample_system(MEDIA_ROOT if MEDIA_ROOT.is_dir() else ROOT)
                self.result = {"interfaces": [row for row in rows or [] if row["connected"]],
                               "available": rows is not None, "diagnostic": diagnostic_report(stats)}
                self.refresh_at = time.monotonic() + 2
            return self.result


def local_addresses():
    try:
        rows = interface_addresses()
    except (OSError, ValueError, subprocess.SubprocessError):
        rows = []
    # Connecting an unbound UDP socket selects the local route without sending data.
    preferred = None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            route.connect(("192.0.2.1", 9))
            preferred = route.getsockname()[0]
    except OSError:
        pass
    if not rows:
        try:
            rows = [dict(ip=ip, label=socket.gethostname())
                    for ip in socket.gethostbyname_ex(socket.gethostname())[2]]
        except OSError:
            pass
    if preferred:
        rows.append(dict(ip=preferred, label="Route par défaut"))

    found = {}
    for row in rows:
        try:
            address = IPv4Address(row["ip"])
        except (KeyError, ValueError):
            continue
        if address.is_loopback or address.is_unspecified or address.is_multicast or address.packed[0] in (0, 255):
            continue
        ip = str(address)
        found.setdefault(ip, dict(ip=ip, label=row["label"]))
    ordered = sorted(found.values(), key=lambda item: (
        IPv4Address(item["ip"]).is_link_local, item["ip"] != preferred, item["label"], item["ip"]
    ))
    return ordered


def desktop_command(address, protocol, port=None):
    if protocol not in ("rdp", "vnc"):
        return None
    if port is None:
        port = 3389 if protocol == "rdp" else 5900
    if type(port) is not int or not 1 <= port <= 65535:
        return None
    if sys.platform != "win32":
        # Remmina prend en charge RDP et VNC directement depuis une URI.
        if remmina := shutil.which("remmina"):
            return [remmina, "-c", f"{protocol}://{address}:{port}"]
        if protocol == "rdp":
            return None
        if program := shutil.which("xtigervncviewer") or shutil.which("tigervncviewer"):
            return [program, f"{address}::{port}"]
        return None
    if protocol == "rdp":
        return ["mstsc.exe", f"/v:{address}:{port}"]
    for folder in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        if programs := os.environ.get(folder):
            viewer = Path(programs) / "TigerVNC" / "vncviewer.exe"
            if viewer.is_file():
                return [str(viewer), f"{address}::{port}"]
    if viewer := shutil.which("vncviewer.exe"):
        if "tigervnc" in {part.casefold() for part in Path(viewer).parts}:
            return [viewer, f"{address}::{port}"]
    return None


def support_methods(kind, desktop=None, services=None):
    if kind == "windows":
        return ("rdp", "vnc")
    if kind == "ubuntu":
        # Les clients récents indiquent les ports réellement ouverts.
        # Un dictionnaire vide signifie qu'aucun serveur ne fonctionne.
        if isinstance(services, dict):
            return ("ssh", *(name for name in ("rdp", "vnc") if name in services))
        # Compatibilité avec les lecteurs qui n'ont pas encore été mis à jour.
        return ("ssh", "rdp") if desktop == "rdp" else ("ssh", "vnc")
    if kind == "pi":
        return ("ssh", "vnc")
    return ()


def regie_support_methods():
    return support_methods("windows" if sys.platform == "win32" else "ubuntu",
                           desktop_protocol(), desktop_services())


def support_target(key):
    if key == "regie":
        ports = desktop_services() if sys.platform != "win32" else {}
        return dict(address="127.0.0.1", name="Régie", user=getuser(),
                    support=support_methods("windows" if sys.platform == "win32" else "ubuntu",
                                            desktop_protocol(), ports),
                    desktop_ports=ports)
    with LOCK:
        row = SCREENS.get(key) if isinstance(key, str) else None
        report = row.get("report", {}) if row and row.get("token") else {}
        if time.time() - report.get("seen", 0) >= ONLINE_AGE:
            raise ValueError("Le lecteur doit être associé et en ligne.")
        address = IPv4Address(report["ip"])
        if address.is_loopback or address.is_unspecified or address.is_multicast:
            raise ValueError("Adresse du lecteur invalide.")
        diagnostics = report.get("diagnostic") or {}
        ports = diagnostics.get("desktop_services")
        return dict(address=str(address), name=row["name"], user=row.get("ssh_user", "soundlive"),
                    support=support_methods(row.get("kind"), diagnostics.get("desktop_protocol"), ports),
                    desktop_ports=ports if isinstance(ports, dict) else {},
                    ssh_host_fingerprints=row.get("ssh_host_fingerprints", []))


# SoundLive Audio : bibliothèque commune, lecteurs autonomes et droits audio existants.
AUDIO_ROOT = MEDIA_ROOT / "_audio"
AUDIO_CATALOG = REMOTE_ACCESS / "audio-catalog.json"
AUDIO_UPLOAD_LOCK = threading.Lock()

def audio_catalog():
    if not AUDIO_CATALOG.exists():
        return {}
    return json.loads(AUDIO_CATALOG.read_text(encoding="utf-8"))

def audio_save_catalog(catalog):
    AUDIO_CATALOG.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    tmp = AUDIO_CATALOG.with_suffix(".tmp")
    tmp.write_text(json.dumps(catalog,ensure_ascii=False,indent=2),encoding="utf-8")
    replace_preserving_permissions(tmp,AUDIO_CATALOG)

def audio_for_reader(row, catalog=None):
    value = audio_settings(row.get("audio",{}))
    if catalog is None:
        catalog = audio_catalog()
    items = catalog.get(value["playlist"],{}).get("items",[])
    if not items:
        value["state"] = "stop"
    return audio_configuration({**value,"items":items})

def audio_capable(row):
    return row.get("kind") in ("pi","ubuntu") and any(row.get("report",{}).get(flag) is True for flag in ("audio_supported","audio_headless","audio_engine"))

def music_devices(row):
    report=row.get("report",{})
    return report.get("music_audio_devices",report.get("audio_devices",[]))

def audio_device_list(raw):
    return [dict(id=d["id"],label=str(d.get("label",d["id"]))[:200]) for d in raw[:32]
            if isinstance(d,dict) and isinstance(d.get("id"),str) and 0<len(d["id"])<=256
            and not any(ord(ch)<32 for ch in d["id"])] if isinstance(raw,list) else []

def audio_report(value):
    if not isinstance(value,dict):
        return {}
    def integer(name,limit):
        v=value.get(name)
        return min(limit,max(0,v)) if type(v) is int else 0
    return dict(state=value.get("state") if value.get("state") in ("play","pause","stop","loading","error") else "stop",
                track=str(value.get("track",""))[:32],title=str(value.get("title",""))[:180],
                position=integer("position",86400),duration=integer("duration",86400),
                cached=integer("cached",AUDIO_TRACK_LIMIT),count=integer("count",AUDIO_TRACK_LIMIT),
                muted=value.get("muted") is True,volume=integer("volume",100),sink=str(value.get("sink",""))[:256],
                device_error=str(value.get("device_error",""))[:240],error=str(value.get("error",""))[:240])

def audio_library_action(catalog,data):
    action = data.get("action")
    playlist = data.get("playlist")
    if action=="create":
        if len(catalog)>=MEDIA_FOLDER_LIMIT:
            raise ValueError("Maximum 32 playlists.")
        key=secrets.token_hex(16)
        catalog[key]={"name":audio_name(data.get("name")),"items":[]}
        return []
    if not isinstance(playlist,str) or playlist not in catalog:
        raise ValueError("Playlist introuvable.")
    folder=catalog[playlist]
    items=folder["items"]
    if action=="rename":
        folder["name"]=audio_name(data.get("name"))
    elif action=="delete":
        del catalog[playlist]
        return [item["id"] for item in items]
    elif action=="empty":
        folder["items"]=[]
        return [item["id"] for item in items]
    elif action=="reorder":
        ids=data.get("items")
        if not isinstance(ids,list) or len(ids)!=len(items) or any(not isinstance(i,str) for i in ids) or set(ids)!={item["id"] for item in items}:
            raise ValueError("Ordre des titres invalide.")
        by_id={item["id"]:item for item in items}
        folder["items"]=[by_id[i] for i in ids]
    elif action in ("remove","rename-track","move"):
        item=next((x for x in items if x["id"]==data.get("track")),None)
        if item is None:
            raise ValueError("Titre introuvable.")
        if action=="remove":
            items.remove(item)
            return [item["id"]]
        if action=="rename-track":
            name=audio_name(data.get("name"),True)
            if Path(name).suffix.lower()!=Path(item["name"]).suffix.lower():
                raise ValueError("Conserve l’extension du fichier.")
            item["name"]=name
        else:
            destination=data.get("destination")
            if not isinstance(destination,str) or destination not in catalog or destination==playlist:
                raise ValueError("Destination invalide.")
            other=catalog[destination]["items"]
            if len(other)>=AUDIO_TRACK_LIMIT:
                raise ValueError("Playlist de destination pleine.")
            items.remove(item)
            other.append(item)
    else:
        raise ValueError("Action bibliothèque inconnue.")
    return []

def audio_control(row,catalog,data):
    current=audio_settings(row.get("audio",{}))
    action=data.get("action")
    if action=="load":
        playlist=data.get("playlist")
        if not isinstance(playlist,str) or not catalog.get(playlist,{}).get("items"):
            raise ValueError("Choisis une playlist non vide.")
        current.update(playlist=playlist,state="play",operation="restart",command=secrets.token_hex(16))
    elif action in ("play","pause","stop","next","previous","seek","track"):
        items=catalog.get(current["playlist"],{}).get("items",[])
        if action!="stop" and not items:
            raise ValueError("Charge une playlist.")
        current["operation"]=""
        if action in ("play","pause","stop"):
            current["state"]=action
        else:
            current["operation"]=action
            if action=="seek":
                current["position"]=data.get("position")
            if action=="track":
                track=data.get("track")
                if track not in {i["id"] for i in items}:
                    raise ValueError("Titre absent de la playlist.")
                current.update(track=track,state="play")
        current["command"]=secrets.token_hex(16)
    elif action=="settings":
        for key in ("volume","muted","shuffle","repeat","sink"):
            if key in data:
                current[key]=data[key]
        if "sink" in data and data["sink"] and data["sink"] not in {d["id"] for d in music_devices(row)}:
            raise ValueError("Sortie audio indisponible sur ce lecteur.")
    else:
        raise ValueError("Commande audio inconnue.")
    return audio_settings(current)

AUDIO_PAGE = r"""<!doctype html><html lang="fr" translate="no"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="google" content="notranslate"><title>SoundLive · Gestion audio</title><style>
*{box-sizing:border-box}body{margin:0;background:#171319;color:#f5f0f3;font:16px system-ui}header{display:flex;align-items:center;gap:12px;flex-wrap:wrap;background:#231a23;border-bottom:1px solid #55404b;padding:15px 20px}header strong{flex:1}main{max-width:1320px;margin:auto;padding:16px;display:grid;grid-template-columns:minmax(290px,1fr) minmax(290px,1fr);gap:16px}article{min-width:0;background:#231c25;border:1px solid #55404b;border-radius:12px;padding:18px}h1,h2{margin:0 0 14px}h1{font-size:1.35rem}h2{font-size:1.12rem}label{display:block;margin:10px 0 5px}input,select,button{font:inherit;color:inherit;background:#302631;border:1px solid #775766;border-radius:7px;padding:10px}input:not([type=checkbox]),select{width:100%;min-width:0}button{cursor:pointer;min-height:44px}button.action{background:#c91b3a;border-color:#e04360;font-weight:700}button:disabled{opacity:.45;cursor:default}.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:10px 0}.row>*{flex:1;min-width:0}.small{color:#c6aeba;font-size:.86rem}ol{padding:0;list-style:none}li{display:flex;align-items:center;gap:7px;flex-wrap:wrap;border:1px solid #55404b;border-radius:8px;padding:8px;margin:6px 0}li strong{flex:1;min-width:130px;overflow-wrap:anywhere}li.active{border-color:#70e1a1;background:#154c32}li.drag{outline:2px solid #ffbdde}.grip{cursor:grab;color:#c6aeba}body.audio-embedded{background:#171319}body.audio-embedded>header{display:none}body.audio-embedded>main{padding:12px;max-width:none;align-items:start}#progress{width:100%}#status{min-height:1.5em;color:#ffcb77}#title{overflow-wrap:anywhere;font-size:1.3rem;font-weight:700}#state{color:#98e6b2}.player-card{background:#17131a;border:1px solid #55404b;border-radius:8px;padding:12px;margin:12px 0}dialog{background:#231c25;color:#fff;border:1px solid #775766;border-radius:12px;max-width:94vw;width:450px}dialog::backdrop{background:#0009}[hidden]{display:none!important}@media(max-width:700px){main{grid-template-columns:1fr;padding:10px}article{padding:14px}header{padding:12px}.row button{min-width:90px}}
</style><header><strong>SoundLive · Gestion audio</strong><button id="back">Retour à la régie</button><button id="logout" class="action" __LOGOUT_HIDDEN__>Me déconnecter</button></header><main><article><h1>Lecteurs audio</h1><div id="audioDisks" class="player-card"></div><label>Lecteur<select id="reader"></select></label><div class="player-card"><div id="state">—</div><div id="title">Aucun titre</div><div class="small" id="cache"></div><input id="progress" type="range" min="0" max="0" value="0" aria-label="Position de lecture"><div id="time" class="small">00:00 / 00:00</div><div class="row"><button class="action" data-command="previous">⏮ Précédent</button><button class="action" data-command="play">▶ Lecture</button><button class="action" data-command="pause">⏸ Pause</button><button class="action" data-command="stop">■ Arrêt</button><button class="action" data-command="next">⏭ Suivant</button></div><label>Volume <output id="volumeValue">50 %</output><input id="volume" type="range" min="0" max="100"></label><label><input id="muted" type="checkbox"> Couper le son</label><label>Sortie audio<select id="sink"></select><span class="small" id="sinkStatus" role="status"></span></label><label>Répétition<select id="repeat"><option value="all">Playlist en boucle</option><option value="one">Titre en boucle</option><option value="off">Aucune</option></select></label><label><input id="shuffle" type="checkbox"> Lecture aléatoire</label><button class="action" id="apply">Appliquer les réglages</button></div><div id="status" role="status"></div><p class="small">La musique est lue sur le lecteur, pas sur le téléphone. Elle continue si la régie ou le réseau devient indisponible.</p></article><article><h1>Bibliothèque · Playlists</h1><label>Dossier musical<select id="playlist"></select></label><div id="libraryEdit" hidden><div class="row"><button class="action" id="create">Créer un dossier</button><button class="action" id="rename">Renommer</button><button class="action" id="empty">Vider</button><button class="action" id="delete">Supprimer</button></div><label>Fichiers audio<input id="files" type="file" multiple accept=".mp3,.wav,.flac,.m4a,.aac,.ogg,.opus"></label><button class="action" id="upload">Importer les fichiers</button><p class="small" id="uploadStatus"></p></div><fieldset><legend>Lecteurs de destination</legend><div class="row"><button id="groupAll">Tout sélectionner</button><button id="groupNone">Tout désélectionner</button></div><div id="groupReaders"></div></fieldset><button class="action" id="load">Lancer cette playlist sur les lecteurs sélectionnés</button><button id="groupStop">Arrêter les lecteurs sélectionnés</button><p class="small">Pour réordonner les titres, glisse la poignée ou utilise les flèches.</p><ol id="tracks"></ol></article></main><dialog id="confirm"><h2 id="confirmTitle">Confirmer</h2><p id="confirmText"></p><input id="confirmInput" maxlength="180" hidden><form method="dialog" class="row"><button value="cancel" autofocus>Annuler</button><button class="action" value="ok">Confirmer</button></form></dialog><script>
const q=id=>document.getElementById(id);let state=null,busy=false,polling=false,dirty=false,drag=null,trackSignature='',readerSignature='',playlistSignature='',selectedReader=new URLSearchParams(location.search).get('reader')||'';
const embedded=window.parent!==window&&new URLSearchParams(location.search).get('modal')==='1';
function notifyParent(type){if(embedded)window.parent.postMessage({type},location.origin);}
if(embedded){document.body.classList.add('audio-embedded');notifyParent('soundlive-audio-ready');}
async function requestClose(){if(!embedded){location.href='/';return;}if(busy){message('Une action est en cours. Ferme la fenêtre après sa fin.');return;}if(q('confirm').open)return;if(dirty&&!await decision('Fermer sans appliquer les réglages audio ?'))return;notifyParent('soundlive-audio-close');}
window.addEventListener('message',e=>{if(embedded&&e.origin===location.origin&&e.source===window.parent&&e.data?.type==='soundlive-audio-request-close')requestClose();});
document.addEventListener('keydown',e=>{if(embedded&&e.key==='Escape'&&!q('confirm').open){e.preventDefault();requestClose();}});
function message(s){q('status').textContent=s;}
function decision(text,initial=null){const d=q('confirm');if(d.open)return Promise.resolve(null);q('confirmText').textContent=text;q('confirmInput').hidden=initial===null;q('confirmInput').value=initial??'';d.returnValue='cancel';return new Promise(resolve=>{d.addEventListener('close',()=>resolve(d.returnValue==='ok'?(initial===null?true:q('confirmInput').value.trim()):null),{once:true});d.showModal();(initial===null?d.querySelector('[value=cancel]'):q('confirmInput')).focus();});}
async function request(path,data,raw=false){const r=await fetch(path,{cache:'no-store',...(data===undefined?{}:{method:'POST',headers:{'Content-Type':raw?'application/octet-stream':'application/json'},body:raw?data:JSON.stringify(data)})});if(r.status===401){if(embedded)notifyParent('soundlive-audio-expired');else location.replace('/connexion');throw Error('Session expirée');}if(r.status===423&&embedded)notifyParent('soundlive-audio-locked');const v=await r.json();if(!r.ok)throw Error(v.error||'Requête refusée');return v;}
function options(el,entries,wanted){el.replaceChildren(...entries.map(([value,label])=>new Option(label,value)));if(entries.some(x=>x[0]===wanted))el.value=wanted;}
function fmt(n){n=Math.max(0,Math.floor(n||0));return String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0');}
function reader(){return state?.readers?.[q('reader').value];}function folder(){return state?.playlists?.[q('playlist').value];}
const groupSelected=new Set();let groupSignature='';
function drawAudioGroup(){const entries=Object.entries(state.readers),sig=JSON.stringify(entries.map(([id,r])=>[id,r.name,r.online]));if(sig!==groupSignature){groupSignature=sig;const box=q('groupReaders');box.replaceChildren();for(const [id,r] of entries){const label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.checked=groupSelected.has(id);check.onchange=()=>{if(check.checked)groupSelected.add(id);else groupSelected.delete(id);render();};label.append(check,document.createTextNode(' '+r.name+(r.online?'':' · hors ligne')));box.append(label);}for(const id of groupSelected)if(!state.readers[id])groupSelected.delete(id);}const box=q('audioDisks');box.replaceChildren();for(const [name,d] of [['Régie',state.disk],...entries.map(([id,r])=>[r.name,r.disk])]){const card=document.createElement('div');const gib=n=>(n/2**30).toLocaleString('fr-FR',{maximumFractionDigits:1})+' Gio';card.textContent=name+' · '+(d&&Number.isFinite(d.total)&&d.total>0&&Number.isFinite(d.used)&&Number.isFinite(d.free)?gib(d.used)+' / '+gib(d.total)+' · '+gib(d.free)+' libres':'Mesure indisponible');box.append(card);if(d&&d.total>0&&Number.isFinite(d.used)){const p=document.createElement('progress');p.max=d.total;p.value=d.used;p.style.width='100%';box.append(p);}}}
function render(force=false){if(!state)return;drawAudioGroup();const rs=JSON.stringify(Object.entries(state.readers).map(([id,r])=>[id,r.name+(r.online?'':' · hors ligne')]));
 if(rs!==readerSignature){options(q('reader'),Object.entries(state.readers).map(([id,r])=>[id,r.name+(r.headless?' · audio seul':'')+(r.online?'':' · hors ligne')]),q('reader').value||selectedReader);readerSignature=rs;dirty=false;}
 const p=q('playlist').value,ps=JSON.stringify(Object.entries(state.playlists).map(([id,f])=>[id,f.name]));if(ps!==playlistSignature){options(q('playlist'),Object.entries(state.playlists).map(([id,f])=>[id,f.name]),p||reader()?.settings.playlist);playlistSignature=ps;}
 q('libraryEdit').hidden=!state.admin;
 const r=reader(),f=folder(),status=r?.report||{},cfg=r?.settings||{};
 q('state').textContent=!r?'Aucun lecteur audio compatible':!r.online?'Lecteur hors ligne':((({play:'En lecture',pause:'En pause',stop:'Arrêté',loading:'Chargement',error:'Erreur'})[status.state]||'En attente')+(status.state==='play'&&status.muted?' · son coupé':''));
 q('sinkStatus').textContent=!r?'Sélectionne un lecteur.':status.device_error||(!r.devices?.length?'Aucune sortie détectée sur ce lecteur. Vérifie les dépendances audio et le périphérique.':r.devices.length+' sortie(s) détectée(s)');q('title').textContent=status.title||'Aucun titre';q('cache').textContent=r?(status.cached||0)+' / '+(status.count||0)+' titres synchronisés'+(status.error?' · '+status.error:''):'Installe ou mets à jour un lecteur Linux compatible.';
 if(document.activeElement!==q('progress')){q('progress').max=status.duration||0;q('progress').value=status.position||0;}q('progress').disabled=!r?.online||!status.duration||busy;q('time').textContent=fmt(status.position)+' / '+fmt(status.duration);
 if(!dirty||force){q('volume').value=cfg.volume??50;q('volumeValue').textContent=q('volume').value+' %';q('muted').checked=!!cfg.muted;q('shuffle').checked=!!cfg.shuffle;q('repeat').value=cfg.repeat||'all';}
 const wanted=dirty&&!force?q('sink').value:cfg.sink||'',devices=[['','Sortie système par défaut'],...(r?.devices||[]).map(d=>[d.id,d.label])];if(wanted&&!devices.some(d=>d[0]===wanted))devices.push([wanted,'Sortie non disponible : '+wanted]);const signatureDevices=JSON.stringify(devices);if(q('sink').dataset.signature!==signatureDevices){options(q('sink'),devices,wanted);q('sink').dataset.signature=signatureDevices;}else if(!dirty||force)q('sink').value=wanted;
 for(const b of document.querySelectorAll('[data-command],#apply'))b.disabled=busy||!r||(!r.online&&b.id!=='load')||(b.id==='load'&&!f?.items.length);
 q('load').disabled=busy||!f?.items.length||(!groupSelected.size&&!r);q('groupStop').disabled=busy||(!groupSelected.size&&!r);
 const signature=JSON.stringify([q('playlist').value,f?.items,status.track,state.admin,cfg.playlist]);if(signature!==trackSignature){trackSignature=signature;drawTracks();}
 for(const id of ['rename','empty','delete','upload'])q(id).disabled=busy||!f;
}
function drawTracks(){const list=q('tracks'),f=folder(),r=reader();list.replaceChildren();if(!f)return;f.items.forEach((item,index)=>{const li=document.createElement('li');li.classList.toggle('active',r?.settings.playlist===q('playlist').value&&r?.report.track===item.id);const grip=document.createElement('span');grip.className='grip';grip.textContent='⠿';grip.draggable=state.admin;grip.ondragstart=e=>{drag=item.id;e.dataTransfer.setData('text/plain',item.id);};grip.ondragend=()=>{drag=null;};li.ondragover=e=>{if(drag&&drag!==item.id){e.preventDefault();li.classList.add('drag');}};li.ondragleave=()=>li.classList.remove('drag');li.ondrop=e=>{e.preventDefault();li.classList.remove('drag');if(!drag||drag===item.id)return;const ids=f.items.map(x=>x.id),from=ids.indexOf(drag);if(from<0)return;ids.splice(from,1);ids.splice(index,0,drag);drag=null;library('reorder',{items:ids},'Déplacer le titre ?');};const title=document.createElement('strong');title.textContent=(index+1)+'. '+item.name;li.append(grip,title);
 function button(label,fn,disabled=false){const b=document.createElement('button');b.className='action';b.textContent=label;b.disabled=disabled;b.onclick=fn;li.append(b);}
 button('▶',()=>control('track',{track:item.id},'Lire « '+item.name+' » ?'),!r?.online||r?.settings.playlist!==q('playlist').value);
 if(state.admin){for(const [label,offset] of [['↑',-1],['↓',1]])button(label,()=>{const ids=f.items.map(x=>x.id);[ids[index],ids[index+offset]]=[ids[index+offset],ids[index]];library('reorder',{items:ids},'Déplacer le titre ?');},index+offset<0||index+offset>=f.items.length);
 button('Renommer',async()=>{const name=await decision('Nouveau nom du titre',item.name);if(name)await library('rename-track',{track:item.id,name},null);});button('Déplacer',async()=>{const names=Object.entries(state.playlists).filter(([id])=>id!==q('playlist').value);if(!names.length){message('Crée un autre dossier.');return;}const name=await decision('Nom exact de la playlist de destination : '+names.map(x=>x[1].name).join(', '),'');if(name){const matches=names.filter(x=>x[1].name===name);if(matches.length!==1){message('Destination ambiguë ou inconnue.');return;}await library('move',{track:item.id,destination:matches[0][0]},null);}});button('Supprimer',()=>library('remove',{track:item.id},'Supprimer « '+item.name+' » ?'));}
 list.append(li);});}
async function refresh(){if(polling||busy)return;polling=true;try{state=await request('/api/audio');render();}catch(e){message(e.message);}finally{polling=false;}}
async function perform(path,data){if(busy)return;busy=true;render();try{await request(path,data);dirty=false;message('Action enregistrée.');}catch(e){message(e.message);}finally{busy=false;await refresh();render(true);}}
async function control(action,extra={},text='Confirmer cette action ?'){const id=q('reader').value;if(!id||busy)return;if(text&&!await decision(text))return;await perform('/api/audio',{action,id,...extra});}
async function library(action,extra={},text='Confirmer cette action ?'){const playlist=q('playlist').value;if(busy)return;if(text&&!await decision(text))return;await perform('/api/audio-library',{action,playlist,...extra});}
q('reader').onchange=()=>{dirty=false;selectedReader=q('reader').value;const p=reader()?.settings.playlist;if(state?.playlists[p])q('playlist').value=p;render(true);};q('playlist').onchange=()=>{trackSignature='';render();};
for(const b of document.querySelectorAll('[data-command]'))b.onclick=()=>control(b.dataset.command,{},'Confirmer : '+b.textContent+' ?');
for(const id of ['volume','muted','shuffle','repeat','sink'])q(id).oninput=()=>{dirty=true;q('volumeValue').textContent=q('volume').value+' %';};
q('apply').onclick=()=>control('settings',{volume:Number(q('volume').value),muted:q('muted').checked,shuffle:q('shuffle').checked,repeat:q('repeat').value,sink:q('sink').value},'Appliquer les réglages audio ?');
q('progress').onchange=()=>control('seek',{position:Number(q('progress').value)},'Changer la position de lecture ?');
q('groupAll').onclick=()=>{Object.keys(state.readers).forEach(id=>groupSelected.add(id));groupSignature='';render();};q('groupNone').onclick=()=>{groupSelected.clear();groupSignature='';render();};
async function groupAction(action){const ids=groupSelected.size?[...groupSelected]:[q('reader').value].filter(Boolean),playlist=q('playlist').value;if(busy||!ids.length||!await decision((action==='load'?'Lancer la playlist « '+folder()?.name+' »':'Arrêter la lecture')+' sur '+ids.length+' lecteur(s) ?'))return;busy=true;render();const results=[];try{for(const id of ids){try{await request('/api/audio',{action,id,playlist});results.push(state.readers[id].name+' : OK');}catch(e){results.push((state.readers[id]?.name||id)+' : '+e.message);}}message(results.join(' · '));}finally{busy=false;await refresh();render();}}
q('load').onclick=()=>groupAction('load');q('groupStop').onclick=()=>groupAction('stop');
q('create').onclick=async()=>{const name=await decision('Nom du nouveau dossier','');if(name)await library('create',{name},null);};q('rename').onclick=async()=>{const name=await decision('Nouveau nom du dossier',folder()?.name||'');if(name)await library('rename',{name},null);};q('empty').onclick=()=>library('empty',{},'Vider cette playlist ?');q('delete').onclick=()=>library('delete',{},'Supprimer cette playlist et ses fichiers ?');
q('upload').onclick=async()=>{const files=[...q('files').files],playlist=q('playlist').value;if(!files.length||!playlist||busy)return;if(!await decision('Importer '+files.length+' fichier(s) ?'))return;busy=true;render();try{for(const [i,file] of files.entries()){q('uploadStatus').textContent=(i+1)+' / '+files.length+' · '+file.name;await request('/api/audio-upload?'+new URLSearchParams({playlist,name:file.name}),file,true);}q('files').value='';q('uploadStatus').textContent='Import terminé.';}catch(e){q('uploadStatus').textContent=e.message;}finally{busy=false;refresh();}};
q('back').onclick=requestClose;q('logout').onclick=async()=>{if(await decision('Se déconnecter ?')){await request('/api/session/deconnexion',{});location.href='/connexion';}};
refresh();setInterval(refresh,2000);
</script></html>"""

AUDIO_MODAL = r"""<style>
#audio-manager-dialog{width:min(1320px,96vw);max-width:96vw;height:min(880px,94dvh);max-height:94dvh;padding:0;overflow:hidden}
#audio-manager-dialog .audio-dialog-body{display:flex;flex-direction:column;height:100%;min-height:0}
#audio-manager-dialog .audio-dialog-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 18px;border-bottom:1px solid var(--edge);flex:0 0 auto}
#audio-manager-dialog .audio-dialog-heading h2{margin:0;font-size:1.15rem}
#audio-manager-dialog iframe{flex:1;display:block;width:100%;min-height:0;border:0;background:var(--panel)}
@media(max-width:600px){#audio-manager-dialog{width:98vw;max-width:98vw;height:96dvh;max-height:96dvh}#audio-manager-dialog .audio-dialog-heading{padding:9px 12px}}
</style><dialog id="audio-manager-dialog" aria-labelledby="audio-manager-title"><div class="audio-dialog-body"><div class="audio-dialog-heading"><h2 id="audio-manager-title">Gestion audio</h2><button type="button" id="audio-manager-close" class="button-red">Fermer</button></div><iframe id="audio-manager-frame" title="Gestion audio" src="about:blank"></iframe></div></dialog><script>
(()=>{const dialog=document.getElementById("audio-manager-dialog"),frame=document.getElementById("audio-manager-frame"),close=document.getElementById("audio-manager-close");let ready=false;
window.openAudioManager=(reader="")=>{if(dialog.open)return;const url=new URL("/audio",location.origin);url.searchParams.set("modal","1");if(reader)url.searchParams.set("reader",reader);ready=false;frame.src=url.href;dialog.showModal();close.focus();};
function requestClose(){if(!dialog.open)return;if(ready)frame.contentWindow?.postMessage({type:"soundlive-audio-request-close"},location.origin);else dialog.close();}
close.onclick=requestClose;dialog.addEventListener("cancel",e=>{e.preventDefault();requestClose()});
dialog.addEventListener("close",()=>{ready=false;frame.src="about:blank";});
window.addEventListener("message",e=>{if(e.origin!==location.origin||e.source!==frame.contentWindow||!dialog.open)return;switch(e.data?.type){case "soundlive-audio-ready":ready=true;break;case "soundlive-audio-close":dialog.close();break;case "soundlive-audio-expired":dialog.close();location.replace("/connexion");break;case "soundlive-audio-locked":dialog.close();fetch("/api/audio",{cache:"no-store"}).catch(()=>{});break;}});
document.addEventListener("click",e=>{const b=e.target.closest("[data-audio-manager]");if(b){e.preventDefault();window.openAudioManager(b.dataset.audioManager||"");}});
})();</script>"""

class Request(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(8)
        super().setup()

    def log_message(self, *_):
        pass

    def reply(self, status, value, *, location=None, session=None, content_type=None, audio_frame=False):
        if isinstance(value, bytes):
            body = value
            content_type = content_type or "text/html; charset=utf-8"
            if content_type.startswith("text/html"):
                # Apply after all page-specific styles, including modal styles.
                button_style = b"<style id='sl-action-font'>html body button,html body button *,html body input[type=button],html body input[type=submit],html body input[type=reset],html body [role=button],html body [role=button] *,html body a.media-download,html body a.ssh-prepare-button,html body a[class*=button]{font-weight:700!important}</style>"
                if b"</body>" in body:
                    pos = body.rfind(b"</body>")
                elif b"</html>" in body:
                    pos = body.rfind(b"</html>")
                else:
                    pos = len(body)
                body = body[:pos] + button_style + body[pos:]
        else:
            body = json.dumps(value, ensure_ascii=False).encode()
            content_type = "application/json; charset=utf-8"
        # Log only known mutation routes and HTTP errors, never query strings,
        # request bodies, credentials or periodic receiver heartbeats.
        path = urlsplit(self.path).path
        if path.startswith("/api/") and path not in RECEIVER_PATHS:
            if (self.command == "POST" and not getattr(self,"calibration_preview",False)) or status >= 400:
                LOGGER.log(logging.WARNING if status >= 400 else logging.INFO,
                           "Requête %s API — HTTP %s", self.command, status)
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN" if audio_frame else "DENY")
        if audio_frame:
            self.send_header("Content-Security-Policy", "frame-ancestors 'self'")
        if getattr(self.server, "remote_dashboard", False):
            self.send_header("Referrer-Policy", "same-origin")
        if session is not None:
            max_age = "" if session else "; Max-Age=0"
            self.send_header("Set-Cookie",
                             f"{SESSION_COOKIE}={session}; Path=/; Secure; HttpOnly; SameSite=Strict{max_age}")
        if location:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(body)

    def refuse_blocked(self, page):
        if page:
            self.login_page(403, blocked=True)
        else:
            self.reply(403, {"code": "remote_blocked", "error": BLOCKED_MESSAGE})

    def dashboard(self, path, write=False):
        port = self.server.server_port
        remote = getattr(self.server, "remote_dashboard", False)
        if remote:
            if not getattr(self.server, "web_enabled", True):
                self.reply(403, {"error": "Accès web distant désactivé."})
                return False
            hosts = {f"{self.server.server_address[0]}:{port}"}
            # N'autoriser que le nom du certificat effectivement chargé.
            certificates = getattr(self.server, "certificates", None)
            identifier = getattr(certificates, "identifier", None)
            if identifier:
                authority = f"[{identifier}]" if ":" in identifier else identifier
                hosts.add(f"{authority}:{port}")
            scheme = "https"
        else:
            hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
            if self.client_address[0] != "127.0.0.1":
                self.reply(403, {"error": "Utilise l’adresse HTTPS affichée sur le PC de régie."})
                return False
            scheme = "http"
        host = self.headers.get("Host")
        if host not in hosts or (write and self.headers.get("Origin") != f"{scheme}://{host}"):
            self.reply(403, {"error": "Adresse d’accès au tableau non autorisée."})
            return False
        if not remote:
            return self.console_guard(path, write)
        address = self.client_address[0]
        connections = self.server.remote_connections
        page = path in ("/", "/connexion", "/terminal", "/addsshkey", "/setup", "/monitoring", "/monitoring-sources", "/overlays", "/templates-obs", "/production-obs", "/production-obs/replay", "/production-obs/replay-web", "/production-obs/multiview", "/production-obs/direct", "/production-obs/calibration", "/sport-control", "/sport-statistics", "/retour", "/audio")
        if connections.is_blocked(address):
            self.refuse_blocked(page)
            return False
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            cookies.clear()
        cookie = cookies.get(SESSION_COOKIE)
        self.remote_session = cookie.value if cookie else None
        if path == "/connexion":
            return True
        # Les vues de production se renouvellent tant que leur polling fonctionne.
        # La révocation, le verrouillage et les contrôles d’adresse restent inchangés.
        keepalive = not write and path in ("/api/screens", "/api/operator/screens",
                                           "/api/monitoring", "/api/monitoring-sources", "/api/retour", "/api/audio", "/api/sport-control", "/api/production-obs/calibration", "/api/production-obs/calibration/mire", "/api/production-obs/direct", "/api/production-obs/replay-control")
        reason, self.session_remaining = connections.observe(address, self.remote_session, renew=keepalive)
        if not reason:
            self.principal = connections.principal(self.remote_session)
            self.grants = None if self.principal == USERNAME else self.server.grants(self.principal)
            if self.principal == USERNAME or self.grants is not None:
                return self.console_guard(path, write)
            reason = "remote_disconnected"
        if reason == "remote_blocked":
            self.refuse_blocked(page)
        elif page:
            destination = "/connexion?etat=expiree" if cookie else "/connexion"
            self.reply(303, b"", location=destination)
        else:
            self.reply(401, {"code": reason, "error": LOGIN_NOTICES["expiree"]})
        return False

    def console_state(self):
        if getattr(self.server, "remote_dashboard", False):
            return self.server.remote_connections.console_status(self.remote_session)
        with CONSOLE_LOCK:
            return {"locked": bool(LOCAL_CONSOLE.get("console_pin")), "connected_at": LOCAL_CONSOLE["connected_at"]}

    def console_guard(self, path, write):
        if not self.console_state()["locked"]:
            return True
        permitted = {"/api/console", "/api/console/unlock", "/api/session/deconnexion",
                     "/api/session/prolonger", "/api/preview", "/api/monitoring/preview"}
        if (write and path not in permitted) or (not write and path in ("/terminal", "/setup", "/addsshkey", "/api/users", "/api/media-download", "/api/personal-media/file", "/overlays", "/api/overlays", "/api/overlays/session", "/templates-obs", "/api/templates-obs", "/production-obs", "/production-obs/replay", "/production-obs/replay-web", "/production-obs/multiview", "/api/production-obs", "/api/production-obs/replay-control", "/api/production-obs/webm", "/production-obs/calibration", "/production-obs/calibration.js", "/api/production-obs/calibration", "/api/production-obs/calibration/mire", "/api/production-obs/direct", "/sport-control", "/sport-statistics", "/api/sport-control", "/retour", "/api/retour", "/audio", "/api/audio")):
            self.reply(423, {"code":"console_locked", "error":"Console verrouillée."})
            return False
        return True

    def console_command(self, path, data):
        code = data.get("code")
        if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6,12}", code):
            self.reply(400, {"error":"Saisis un code de 6 à 12 chiffres."})
            return
        unlock = path.endswith("/unlock")
        if getattr(self.server,"remote_dashboard",False):
            ok = self.server.remote_connections.console_change(self.remote_session, code, unlock)
        else:
            with CONSOLE_LOCK:
                ok = change_console_lock(LOCAL_CONSOLE, code, unlock)
        self.reply(200 if ok else 403, self.console_state() if ok else {"error":"Code incorrect ou nouvelle tentative trop rapide."})

    def login_page(self, status=200, notice="", error="", blocked=False):
        description = BLOCKED_MESSAGE if blocked else "Accède au tableau de régie pour piloter tes écrans."
        self.reply(status, LOGIN_PAGE.replace("__VERSION__", SOFTWARE_VERSION)
                   .replace("__USERNAME__", escape(USERNAME))
                   .replace("__TITLE__", "Accès bloqué" if blocked else "Connexion")
                   .replace("__DESCRIPTION__", escape(description))
                   .replace("__FORM_HIDDEN__", "hidden" if blocked else "")
                   .replace("__NOTICE__", escape(notice))
                   .replace("__NOTICE_HIDDEN__", "" if notice else "hidden")
                   .replace("__ERROR__", escape(error))
                   .replace("__ERROR_HIDDEN__", "" if error else "hidden").encode("utf-8"))

    def login(self, payload):
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self.login_page(400, error="Utilise le formulaire de connexion.")
            return
        try:
            values = parse_qs(payload.decode("utf-8"), max_num_fields=2, strict_parsing=True,
                              errors="strict")
            username, = values["identifiant"]
            password, = values["mot_de_passe"]
        except (KeyError, ValueError):
            self.login_page(400, error="Renseigne ton identifiant et ton mot de passe.")
            return
        if not self.server.authenticate(username, password):
            self.login_page(401, error="Identifiant ou mot de passe incorrect.")
            return
        connections = self.server.remote_connections
        session = connections.issue(self.client_address[0], self.headers.get("User-Agent", ""), username)
        if session is None:
            self.refuse_blocked(True)
            return
        if self.remote_session:
            connections.disconnect_if_owned(self.client_address[0], self.remote_session)
        grants=self.server.grants(username) if username!=USERNAME else None
        audio_only=bool(grants) and any("audio" in rights for rights in grants.values()) and all(set(rights)<={"view","audio"} for rights in grants.values())
        self.reply(303, b"", location="/audio" if audio_only else "/", session=session)

    def connected_user_label(self):
        username = getattr(self,"principal",USERNAME)
        if getattr(self,"grants",None) is None:
            return username
        account = self.server.public_accounts()["users"].get(username,{})
        groups = account.get("groups",[])
        return username + (" (" + ", ".join(groups) + ")" if groups else "")

    def session_status(self):
        self.reply(200, {"remaining_ms": self.session_remaining, "warning_ms": SESSION_WARNING * 1000, "username": getattr(self,"principal",USERNAME)})

    def return_link_allowed(self,remote,write=False,conductor=False):
        if remote and ((conductor and not getattr(self.server,"web_enabled",True)) or self.server.remote_connections.is_blocked(self.client_address[0])):
            self.reply(403,{"error":"Accès distant indisponible."})
            return False
        if not remote and self.client_address[0]!="127.0.0.1":
            self.reply(426,{"error":"HTTPS obligatoire."})
            return False
        if write and self.headers.get("Origin")!=("https://" if remote else "http://")+str(self.headers.get("Host","")):
            self.reply(403,{"error":"Origine non autorisée."})
            return False
        return True

    def return_view(self,state,admin=False,conductor=False):
        data=return_public(state,admin=admin,conductor=conductor)
        if admin or conductor:
            remote=getattr(self.server,"remote_dashboard",False)
            tls=getattr(self.server,"tls_listener",None)
            if remote:
                origin="https://"+self.headers.get("Host","")
            elif tls is not None:
                host=tls.certificate_name or tls.server_address[0]
                origin="https://"+(f"[{host}]" if ":" in host else host)+":"+str(tls.server_port)
            else:
                origin=f"http://127.0.0.1:{self.server.server_port}"
            data["access_origin"]=origin
            data["control_available"]=remote or tls is None or getattr(tls,"web_enabled",False)
        return data

    def return_command(self,data,token=None):
        with RETURN_LOCK:
            state=return_read()
            if token is not None and not hmac.compare_digest(state["control"],token):
                self.reply(404,{"error":"Lien de conduite révoqué."})
                return
            try:
                return_apply(state,data,admin=token is None)
                return_save(state)
                self.reply(200,self.return_view(state,admin=token is None,conductor=token is not None))
            except (ValueError,TypeError) as error:
                self.reply(400,{"error":str(error)})
            except OSError:
                self.reply(500,{"error":"Enregistrement impossible."})

    def sport_view(self,state,mode,since=None):
        scores=scoreboard_live() if mode in ("admin","operator") else None
        context=sports_live.resolve_match_context(state,overlay_read(),scores) if scores is not None else None
        view=sports_live.view(state,mode,scoreboards=scores,match_context=context)
        if since==view["poll_revision"]:
            return {"revision":view["revision"],"poll_revision":view["poll_revision"],"unchanged":True}
        if mode=="admin":
            view["access_origin"]=self.sport_origin()
            view["match_context"]=context
            view["match_info"]=context["info"]
        return view

    def sport_origin(self):
        remote=getattr(self.server,"remote_dashboard",False)
        tls=getattr(self.server,"tls_listener",None)
        if remote: return "https://"+self.headers.get("Host","")
        if tls is not None:
            host=tls.certificate_name or tls.server_address[0]
            return "https://"+(f"[{host}]" if ":" in host else host)+":"+str(tls.server_port)
        return f"http://127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        remote = getattr(self.server, "remote_dashboard", False)
        sport_match=re.fullmatch(r"/sport-(live|stats|seven)/([0-9a-f]{48})(/state)?",path)
        if sport_match:
            operator=sport_match[1]=="stats"
            if not self.return_link_allowed(remote,conductor=operator): return
            try:
                with SPORT_LIVE_LOCK:
                    state=sports_live.read(SPORT_LIVE_FILE)
                    if not hmac.compare_digest(state["operator" if operator else "display"],sport_match[2]):
                        self.reply(404,{"error":"Lien Sport invalide ou révoqué."})
                    elif sport_match[3]:
                        self.reply(200,self.sport_view(state,"operator" if operator else "seven" if sport_match[1]=="seven" else "display",parse_qs(url.query).get("since",[None])[0]))
                    else: self.reply(200,(ROOT/"sports-live.html").read_bytes())
            except (OSError,ValueError):
                self.reply(500,{"error":"Données Sport indisponibles."})
            return
        retour_match = re.fullmatch(r"/retour-(ecran|conduite)/([0-9a-f]{48})(/state)?", path)
        if retour_match:
            if not self.return_link_allowed(remote,conductor=retour_match[1]=="conduite"):
                return
            if retour_match[1] == "ecran":
                with LOCK:
                    mire = CALIBRATION_MIRE.view(SCREENS, retour_match[2], time.time(), bool(retour_match[3]))
                if mire is not None:
                    self.reply(200, mire if retour_match[3] else calibration_obs.reader_mire_page(ROOT))
                    return
            with RETURN_LOCK:
                state = return_read()
                conductor = retour_match[1]=="conduite"
                token = state["control" if conductor else "display"]
                if not hmac.compare_digest(token,retour_match[2]):
                    self.reply(404,{"error":"Lien retour invalide ou révoqué."})
                elif retour_match[3]:
                    self.reply(200,self.return_view(state,conductor=conductor))
                else:
                    self.reply(200,RETURN_MANAGER if conductor else RETURN_SCREEN)
            return
        match = re.fullmatch(r"/overlay/([0-9a-f]{48})(/state|/logo|/asset/(e[0-9a-f]{16}))?", path)
        if match:
            if remote and self.server.remote_connections.is_blocked(self.client_address[0]):
                self.reply(403, {"error":"Adresse bloquée."})
                return
            if not remote and self.client_address[0] != "127.0.0.1" and (REMOTE_ACCESS / "https-required").exists():
                self.reply(426, {"error":"HTTPS obligatoire."})
                return
            with OVERLAY_LOCK:
                row = overlay_read().get(match[1])
            if row is not None and (match[3] or match[2]=="/state"):
                ffhb_url=row.pop("ffhb_url","")
                ffhb_page=row.pop("ffhb_page",0)
                if ffhb_url:
                    try:
                        fresh=FFHB_STANDINGS.display_rows(ffhb_url)
                        if fresh is not None: row["layout"]=templates_obs.apply_ffhb_standings(row,fresh,ffhb_page)
                    except (ValueError,TypeError): pass
                fixtures_url=row.pop("ffhb_fixtures_url","")
                fixtures_page=row.pop("ffhb_fixtures_page",0)
                if fixtures_url:
                    try:
                        fresh=FFHB_FIXTURES.display_rows(fixtures_url)
                        if fresh is not None: row["layout"]=templates_obs.apply_ffhb_fixtures(row,fresh,fixtures_page)
                    except (ValueError,TypeError): pass
            if row is None:
                self.reply(404, {"error":"Overlay introuvable."})
            elif match[2] == "/logo":
                if not row.get("logo") or not row.get("logo_visible"):
                    self.reply(404, {"error":"Logo indisponible."})
                else:
                    self.reply(200,b64decode(row["logo"].partition(",")[2]),content_type="image/webp")
            elif match[3]:
                asset = next((layer.get("image","") for layer in row.get("layout",[]) if layer["id"]==match[3] and layer.get("visible")), "")
                if asset:
                    self.reply(200,b64decode(asset.partition(",")[2]),content_type="image/webp")
                else:
                    self.reply(404,{"error":"Image indisponible."})
            elif match[2] == "/state":
                logo = row.pop("logo","")
                row["logo"] = ("/overlay/"+match[1]+"/logo?v="+sha256(logo.encode()).hexdigest()[:20]
                               if logo and row.get("logo_visible") else "")
                row["layout"] = [{**layer,"image":("/overlay/"+match[1]+"/asset/"+layer["id"]+"?v="+sha256(layer["image"].encode()).hexdigest()[:20] if layer.get("visible") and layer.get("image") else "")} if layer["kind"]=="image" else layer for layer in row["layout"]]
                row["score_values"]=overlay_score_values(row["layout"],scoreboard_live())
                self.reply(200,row)
            else:
                self.reply(200, OVERLAY_OUTPUT)
            return
        if path == KEYS_PATH:
            try:
                with INSTALLATION_KEYS_LOCK:
                    keys = installation_keys(ROOT)
            except (OSError, ValueError):
                self.reply(404, {"error": "Prépare les clés d’installation depuis la régie."})
                return
            self.reply(200, keys, content_type="application/json; charset=utf-8")
            return
        if self.reject_legacy_http(path):
            return
        if path == "/api/client-audio":
            self.send_audio(url.query)
            return
        if path == "/api/client-media":
            self.send_media(url.query, preview=False)
            return
        if path == "/api/tv-apk":
            self.send_tv_apk(url.query)
            return
        if not self.dashboard(path):
            return
        if path in ("/audio","/api/audio"):
            status,result=self.audio_view()
            if status!=200 or path=="/api/audio":
                self.reply(status,result)
            else:
                embedded = parse_qs(url.query).get("modal") == ["1"]
                page = AUDIO_PAGE.replace("__LOGOUT_HIDDEN__","" if getattr(self.server,"remote_dashboard",False) and not embedded else "hidden")
                self.reply(200,page.encode("utf-8"),audio_frame=embedded)
            return
        if path in ("/retour", "/api/retour"):
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"error":"Administration uniquement. Demande le lien de conduite dédié."})
            elif path=="/retour":
                self.reply(200,RETURN_MANAGER)
            else:
                with RETURN_LOCK:
                    self.reply(200,self.return_view(return_read(),admin=True))
            return
        if path == "/api/production-obs/webm":
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"error":"Administration uniquement."})
                return
            try:
                query=parse_qs(url.query,max_num_fields=2)
                if "id" not in query:
                    self.reply(200,production_obs.webm_library(PRODUCTION_WEBM_ROOT))
                else:
                    file,row=production_obs.open_webm(PRODUCTION_WEBM_ROOT,query["id"][0])
                    with file:
                        self.send_response(200)
                        self.send_header("Content-Type","video/webm")
                        self.send_header("Content-Length",str(os.fstat(file.fileno()).st_size))
                        self.send_header("Content-Disposition","attachment; filename=transition.webm; filename*=UTF-8''"+quote(row["name"],safe=""))
                        self.send_header("Cache-Control","no-store")
                        self.send_header("X-Content-Type-Options","nosniff")
                        self.send_header("X-Frame-Options","DENY")
                        self.end_headers()
                        try: shutil.copyfileobj(file,self.wfile,1024*1024)
                        except OSError: self.close_connection=True
            except FileNotFoundError:
                self.reply(404,{"error":"Transition introuvable."})
            except ValueError as error:
                self.reply(400,{"error":str(error)})
            except OSError:
                self.reply(500,{"error":"Bibliothèque WebM indisponible."})
            return
        if path == "/api/production-obs/calibration/mire":
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"error":"Administration uniquement."})
                return
            with LOCK:
                result = CALIBRATION_MIRE.public(SCREENS, time.time())
            self.reply(200, result)
            return
        if path in ("/production-obs/replay-web","/api/production-obs/replay-control"):
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"error":"Administration uniquement."})
                return
            try:
                if path=="/production-obs/replay-web":
                    self.reply(200,(ROOT/"replay-web.html").read_bytes())
                else:
                    with PRODUCTION_OBS_LOCK:
                        production=production_obs.read(PRODUCTION_OBS_FILE)
                    self.reply(200,production_obs.replay_control(production))
            except (ValueError,OSError) as error:
                self.reply(503,{"error":str(error)})
            return
        if path in ("/production-obs/direct","/api/production-obs/direct"):
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"error":"Administration uniquement."})
                return
            try:
                if path == "/production-obs/direct":
                    self.reply(200,(ROOT/"direct-obs.html").read_bytes())
                else:
                    self.reply(200,direct_obs.execute(CALIBRATION_OBS_FILE,PRODUCTION_OBS_FILE,DIRECT_OBS_FILE,{"action":"status"}))
            except (ValueError,TypeError,KeyError) as error:
                self.reply(400,{"error":str(error)})
            except OSError:
                self.reply(503,{"error":"OBS injoignable. Vérifie le réseau et WebSocket."})
            return
        if path in ("/production-obs/calibration", "/production-obs/calibration.js", "/api/production-obs/calibration"):
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"error":"Administration uniquement."})
                return
            try:
                if path == "/production-obs/calibration":
                    self.reply(200,(ROOT/"calibration-obs.html").read_bytes())
                elif path == "/production-obs/calibration.js":
                    self.reply(200,(ROOT/"calibration-obs.js").read_bytes(),content_type="application/javascript; charset=utf-8")
                else:
                    with PRODUCTION_OBS_LOCK:
                        replay=production_obs.read(PRODUCTION_OBS_FILE).get("replay") or {}
                    with calibration_obs.LOCK:
                        self.reply(200,calibration_obs.public(calibration_obs.read(CALIBRATION_OBS_FILE),replay.get("host","")))
            except (ValueError,OSError):
                self.reply(400,{"error":"Configuration calibration indisponible."})
            return
        if path in ("/production-obs", "/production-obs/replay", "/production-obs/multiview", "/api/production-obs"):
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"error":"Administration uniquement."})
                return
            try:
                if path=="/production-obs":
                    self.reply(200,(ROOT/"production-obs.html").read_bytes())
                elif path=="/api/production-obs" and parse_qs(url.query).get("associations")==["1"]:
                    with LOCK:
                        associations=production_obs.association_view(SCREENS,emitter_keys(),time.time())
                    self.reply(200,{**associations,"addresses":local_addresses(),"port":getattr(self.server,"receiver_port",self.server.server_port)})
                else:
                    with PRODUCTION_OBS_LOCK:
                        state=production_obs.read(PRODUCTION_OBS_FILE)
                        if path in ("/production-obs/replay","/production-obs/multiview"):
                            self.reply(303,b"",location=production_obs.target(state,path.endswith("/multiview")))
                        else:
                            key=parse_qs(url.query).get("collection",[""])[0]
                            if key:
                                collection=state["collections"].get(key)
                                self.reply(200,collection["collection"]) if collection else self.reply(404,{"error":"Collection introuvable."})
                            else:
                                self.reply(200,production_obs.public(state))
            except (ValueError,OSError):
                self.reply(400,{"error":"Configuration de production indisponible ou lien non renseigné."})
            return
        if path in ("/sport-control","/sport-statistics","/api/sport-control"):
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"error":"Administration uniquement. Demande le lien dédié de saisie."})
                return
            try:
                with SPORT_LIVE_LOCK:
                    state=sports_live.read(SPORT_LIVE_FILE)
                    if path=="/sport-control": self.reply(200,(ROOT/"sports-live.html").read_bytes())
                    elif path=="/sport-statistics": self.reply(303,b"",location=self.sport_origin()+"/sport-stats/"+state["operator"])
                    else: self.reply(200,self.sport_view(state,"admin",parse_qs(url.query).get("since",[None])[0]))
            except (OSError,ValueError):
                self.reply(500,{"error":"Données Sport indisponibles."})
            return
        if path in ("/templates-obs", "/api/templates-obs"):
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"error":"Administration uniquement."})
            elif path=="/templates-obs":
                self.reply(200,(ROOT/"templates-obs.html").read_bytes())
            else:
                try:
                    with TEMPLATE_CONFIG_LOCK:
                        profiles=templates_obs.profile_view(templates_obs.read_profiles(TEMPLATE_CONFIG_FILE))
                    self.reply(200,{"sources":self.available_ndi_sources(),"score_hosts":sorted(scoreboard_live()),**profiles})
                except (OSError,ValueError):
                    self.reply(500,{"error":"Configurations de templates indisponibles."})
            return
        if path in ("/overlays", "/api/overlays", "/api/overlays/session"):
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"code":"overlay_forbidden","error":"Administration uniquement."})
            elif path == "/overlays":
                self.reply(200, OVERLAY_MANAGER)
            elif path == "/api/overlays/session":
                values,fresh=scoreboard_live(with_status=True)
                self.reply(200,{"ok":True,"scoreboards":values,"scoreboard_fresh":fresh})
            else:
                with OVERLAY_LOCK:
                    self.reply(200,{"overlays":overlay_read(),"username":getattr(self,"principal",USERNAME)})
            return
        if path == "/api/console":
            self.reply(200, {**self.console_state(), "username":getattr(self,"principal",USERNAME), "remote":remote})
            return
        if path == "/monitoring":
            self.reply(200, MONITOR_PAGE.replace("__CONNECTED_USER__",escape(self.connected_user_label())).replace("</html>", CONSOLE_UI + "</html>").encode("utf-8"))
            return
        if path == "/monitoring-sources":
            self.reply(200, NDI_MONITOR_PAGE.replace("__CONNECTED_USER__",escape(self.connected_user_label())).encode("utf-8"))
            return
        if path == "/api/monitoring-sources":
            with LOCK:
                grants = getattr(self,"grants",None)
                authorized = grants is None or any(self.allowed(key,i,"view") for key,row in SCREENS.items() if row.get("token") for i in physical_outputs(row))
                names = self.available_ndi_sources() if authorized else []
                now = time.time()
                sources = [dict(name=name,resolution=source_resolution(name),preview=grants is None or self.operator_preview_allowed(("source",name)),detectors=sum(1 for key,row in SCREENS.items() if row.get("token") and now-row.get("report",{}).get("seen",0)<ONLINE_AGE and (grants is None or any(self.allowed(key,i,"view") for i in physical_outputs(row))) and (name in row.get("report",{}).get("sources",[]) or name==row.get("report",{}).get("active_source")))) for name in names]
                keys=emitter_keys()
                hosts={name.partition(" (")[0].strip().casefold() for name in names}
                agents={host:{**EMITTER_REPORTS.get(host,{}),"online":now-EMITTER_REPORTS.get(host,{}).get("seen",0)<ONLINE_AGE} for host in keys if grants is None or host in hosts}
                for host,agent in agents.items():
                    version=release_number(agent.get("version"))
                    if version:
                        agent["update_available"]=version<release_number(EMITTER_AGENT_VERSION)
                        agent["update_target"]=EMITTER_AGENT_VERSION
                        agent["update"]=emitter_update_view(host,agent,now)
            self.reply(200,{"sources":sources,"agents":agents,"admin":grants is None,"authorized":authorized,"username":getattr(self,"principal",USERNAME)})
            return
        if path == "/api/monitoring":
            with LOCK:
                rows = self.monitor_rows()
            traffic = self.server.interface_traffic.read()
            stats = traffic.get("diagnostic") or {}
            links = traffic.get("interfaces") or []
            interfaces = [{k:link.get(k) for k in ("id","name","addresses","rx_mbps","tx_mbps")} for link in links]
            self.reply(200, {"rows":rows,"regie":{**{k:stats.get(k) for k in ("cpu_pct","ram_used","ram_total","disk_used","disk_total","disk_free","hostname","os","architecture","model","cpu","cores")},"interfaces":interfaces},"version":SOFTWARE_VERSION,"username":getattr(self,"principal",USERNAME)})
            return
        if path == "/medias-personnels":
            style = _dashboard_markup.split("<style>",1)[1].split("</style>",1)[0]
            self.reply(200,PERSONAL_MEDIA_PAGE.replace("__SHARED_STYLE__",style).replace("__CONNECTED_USER__",escape(self.connected_user_label())).encode("utf-8"))
            return
        if path in ("/api/personal-media","/api/personal-media/file"):
            self.personal_get(path,url.query)
            return
        if remote and getattr(self,"grants",None) is not None:
            if path == "/":
                self.reply(200, OPERATOR_PAGE.replace("__CONNECTED_USER__", escape(self.connected_user_label())).replace("</html>", AUDIO_MODAL + CONSOLE_UI + "</html>").encode("utf-8"))
            elif path == "/api/operator/screens":
                with LOCK:
                    self.reply(200,self.operator_screens())
            elif path == "/api/operator/layout":
                with LOCK:
                    self.reply(200,self.operator_layout())
            elif path == "/api/session":
                self.session_status()
            elif path == "/api/preview":
                try:
                    query = {k:v[0] for k,v in parse_qs(url.query,max_num_fields=4).items()}
                    target,_ = preview_target(query)
                    with LOCK:
                        if not self.operator_preview_allowed(target):
                            raise PermissionError()
                        preview_prune(time.time())
                        job = PREVIEWS.get(target)
                        self.reply(200,preview_status(job) if job else {"state":"empty"})
                except PermissionError:
                    self.reply(403,{"error":"Accès refusé."})
                except (KeyError,ValueError):
                    self.reply(400,{"error":"Aperçu invalide."})
            else:
                self.reply(403,{"error":"Accès réservé à l’administration."})
            return
        if path == "/utilisateurs":
            self.reply(200, USERS_PAGE.encode("utf-8"))
        elif path == "/api/users":
            with LOCK:
                screens = {key+":"+i:row["name"]+" · Écran "+str(int(i)+1) for key,row in SCREENS.items() if row.get("token") for i in physical_outputs(row)}
            self.reply(200,{**self.server.public_accounts(),"screens":screens})
        elif path == "/api/media-preview":
            self.send_media(url.query, preview=True)
        elif path == "/api/media-download":
            self.send_media_archive(url.query)
        elif path == "/":
            self.reply(200, PAGE.replace(b"</body>", (SHARED_ACTION_DIALOG + PERSONAL_MEDIA_DIALOG + AUDIO_MODAL + CONSOLE_UI).encode("utf-8") + b"</body>").replace(b"onclick=\"location.href=\'/medias-personnels\'\"", b"data-personal-media").replace(b"__REMOTE_ONLY__", b"" if remote else b"hidden").replace(b"__CONNECTED_USER__", escape(getattr(self,"principal",USERNAME)).encode("utf-8")))
        elif path == "/terminal":
            self.reply(200, TERMINAL_PAGE)
        elif path == "/setup":
            self.reply(200, (ROOT / "setup.html").read_bytes(), content_type="text/html; charset=utf-8")
        elif path == "/addsshkey":
            try:
                with INSTALLATION_KEYS_LOCK:
                    prepare_installations(ROOT)
                    public = ssh_access_public(ROOT)
                self.reply(200, render_ssh_page(public), content_type="text/html; charset=utf-8")
            except (OSError, RuntimeError, ValueError) as error:
                self.reply(409, {"error": "Clé SSH de la régie indisponible. Vérifie les clés d'installation."})
        elif remote and path == "/connexion":
            notice = LOGIN_NOTICES.get(url.query.removeprefix("etat="), "")
            self.login_page(notice=notice)
        elif remote and path == "/api/session":
            self.session_status()
        elif path == "/api/waiting-qr":
            if getattr(self, "grants", None) is not None:
                self.reply(403, {"error": "Administration uniquement."})
                return
            self.reply(200, self.waiting_qr_settings())
        elif path == "/api/transport-policy":
            if getattr(self, "grants", None) is not None:
                self.reply(403, {"error": "Administration uniquement."})
                return
            self.reply(200, {"required": (REMOTE_ACCESS / "https-required").exists()})
        elif path == "/api/network":
            self.reply(200, {"addresses": local_addresses(),
                             "port": getattr(self.server, "receiver_port", self.server.server_port),
                             "desktop_protocol": desktop_protocol(), "support": regie_support_methods(),
                             "desktop_ports": desktop_services() if sys.platform != "win32" else {}})
        elif path == "/api/interface-traffic":
            self.reply(200, self.server.interface_traffic.read())
        elif path == "/api/regie-network":
            network = self.server.network_control
            self.reply(200, network.status() if network else {"available": False})
        elif path == "/api/regie-latency":
            self.reply(200, {"ok": True})
        elif path == "/api/os-health":
            manager = "windows" if sys.platform == "win32" else "linux"
            can_open = not remote and (manager == "windows" or bool(shutil.which("update-manager")))
            self.reply(200, {**self.server.os_update_check.report(), "manager": manager, "can_open": can_open})
        elif path == "/api/regie-version":
            self.reply(200, self.server.publication_status.read())
        elif path == "/api/preview":
            try:
                query = {name: values[0] for name, values in parse_qs(url.query, max_num_fields=4).items()}
                target, _ = preview_target(query)
            except (KeyError, ValueError):
                self.reply(400, {"error": "Aperçu demandé invalide."})
                return
            with LOCK:
                now = time.time()
                preview_prune(now)
                job = PREVIEWS.get(target)
                if target[0] == "screen" and now - SCREENS.get(target[1], {}).get("report", {}).get("seen", 0) >= ONLINE_AGE:
                    job = None
                value = preview_status(job) if job else {"state": "empty"}
            self.reply(200, value)
        elif path == "/api/remote-connections":
            connections = getattr(self.server, "remote_connections", None)
            self.reply(200, dict(enabled=connections is not None,
                                 connections=connections.snapshot() if connections else [],
                                 users={name: {"enabled": account.get("enabled",False)} for name,account in self.server.accounts()["users"].items()}))
        elif path == "/api/screens":
            now = time.time()
            key_exists = UPDATE_KEY.is_file()
            with LOCK:
                rows = []
                group_order = {name: index for index, name in enumerate(SCREEN_ORDER["groups"])}
                screen_order = {name: {key: index for index, key in enumerate(order)}
                                for name, order in SCREEN_ORDER["screens"].items()}
                for key, row in SCREENS.items():
                    report = row.get("report", {})
                    group = row.get("group") or ""
                    rows.append(dict(
                        id=key, name=row["name"], options=row.get("options"),
                        report=report, extra_outputs=row.get("extra_outputs", {}), online=now - report.get("seen", 0) < ONLINE_AGE,
                        pairing=row.get("pairing") if now < row.get("pairing_until", 0) else None,
                        installation_fingerprint=row.get("installation_fingerprint"),
                        audio_routes=row.get("audio_routes", {}),
                        installation_network=row.get("installation_network", {}),
                        paired="token" in row, version=row.get("version", 0), kind=row.get("kind"),
                        reader_mode="audio" if report.get("audio_headless") is True else row.get("reader_mode","av"),
                        tv_mode=row.get("tv_mode", "hybrid") if row.get("kind") == "android-tv" else None,
                        support=support_methods(row.get("kind"),
                                                (report.get("diagnostic") or {}).get("desktop_protocol"),
                                                (report.get("diagnostic") or {}).get("desktop_services")),
                        desktop_ports=(report.get("diagnostic") or {}).get("desktop_services", {}),
                        group=row.get("group"), output_groups=row.get("output_groups", {}), output_names=row.get("output_names", {}), physical_outputs=physical_outputs(row), waiting_qr_reader=row.get("waiting_qr_reader"), waiting_qr_outputs=row.get("waiting_qr_outputs", {}),
                        physical_order={index: dict(group=group_order.get(physical_group(row,index) or ""), screen=screen_order.get(physical_group(row,index) or "", {}).get(key if index=="0" else key+":"+index)) for index in physical_outputs(row)}, identify=row.get("identify") is True,
                        resolution_limit=row.get("resolution_limit"),
                        group_order=group_order.get(group), screen_order=screen_order.get(group, {}).get(key),
                        resolution_sources=resolution_sources(row, now),
                        source_resolutions={source: resolution for source in report.get("sources", [])
                                            if (resolution := source_resolution(source))},
                        client_update=update_view(key, report, now),
                        update_version=TV_RELEASE if row.get("kind") == "android-tv" else CLIENT_VERSION,
                        update_availability="maintenance" if os_busy(row, now) else update_availability(report, now, key_exists),
                        os_update=os_status(row, now), os_busy=os_busy(row, now),
                        media=screen_media(row), media_revision=media_revision(screen_media(row)),
                        media_folders=media_folders(row), media_folder=row.get("media_folder", MEDIA_DEFAULT_FOLDER),
                        extra_media=extra_media_folders(row),
                        media_disk=media_capacity(row),
                    ))
            self.reply(200, rows)
        elif path == "/api/media-storage":
            disk = media_disk(MEDIA_ROOT if MEDIA_ROOT.is_dir() else ROOT)
            self.reply(200, {**disk, "available": media_available(disk)})
        else:
            self.reply(404, {"error": "Page introuvable."})


    def audio_access(self,key):
        row=SCREENS.get(key)
        grants=getattr(self,"grants",None)
        return bool(row and row.get("token") and (grants is None or "audio" in grants.get(key+":0",set())))

    def audio_view(self):
        with LOCK:
            catalog=audio_catalog()
            now=time.time()
            readers={key:dict(name=row["name"],online=now-row.get("report",{}).get("seen",0)<ONLINE_AGE,
                              headless=row.get("report",{}).get("audio_headless") is True,
                              settings=audio_settings(row.get("audio",{})),report=row.get("report",{}).get("audio_status",{}),
                              devices=music_devices(row),disk={k:row.get("report",{}).get("diagnostic",{}).get("disk_"+k) for k in ("total","used","free")})
                     for key,row in SCREENS.items() if self.audio_access(key) and audio_capable(row)}
            admin=getattr(self,"grants",None) is None
            if not admin and not any("audio" in rights for rights in self.grants.values()):
                return 403,{"error":"Droit audio requis."}
            return 200,dict(admin=admin,readers=readers,playlists=catalog,disk=media_disk(AUDIO_ROOT if AUDIO_ROOT.is_dir() else ROOT))

    def audio_action(self,path,data):
        with LOCK:
            catalog=audio_catalog()
            if path=="/api/audio-library":
                if getattr(self,"grants",None) is not None:
                    return 403,{"error":"Gestion de la bibliothèque réservée à l’administration."}
                removed=audio_library_action(catalog,data)
                audio_save_catalog(catalog)
                for identifier in removed:
                    try:
                        (AUDIO_ROOT / identifier).unlink(missing_ok=True)
                    except OSError:
                        LOGGER.warning("Fichier audio à nettoyer : %s",identifier)
                return 200,{"ok":True}
            key=data.get("id")
            if not isinstance(key,str) or not self.audio_access(key):
                return 403,{"error":"Accès audio refusé."}
            row=SCREENS[key]
            if not audio_capable(row):
                return 409,{"error":"Lecteur audio non compatible ou non déclaré."}
            previous=row.get("audio")
            row["audio"]=audio_control(row,catalog,data)
            try:
                save()
            except OSError:
                if previous is None: row.pop("audio",None)
                else: row["audio"]=previous
                raise
            return 200,{"ok":True}

    def audio_upload(self,raw_query,length):
        if getattr(self,"grants",None) is not None:
            self.reply(403,{"error":"Import audio réservé à l’administration."})
            return
        query=parse_qs(raw_query,max_num_fields=2)
        playlist=query["playlist"][0]
        name=audio_name(query["name"][0],True)
        if not 0<length<=MEDIA_FILE_LIMIT:
            raise ValueError("Fichier audio trop volumineux (256 Mio maximum).")
        AUDIO_ROOT.mkdir(parents=True,mode=0o700,exist_ok=True)
        with AUDIO_UPLOAD_LOCK:
            with LOCK:
                catalog=audio_catalog()
                if playlist not in catalog or len(catalog[playlist]["items"])>=AUDIO_TRACK_LIMIT:
                    raise ValueError("Playlist absente ou pleine.")
                all_items=[i for f in catalog.values() for i in f["items"]]
                if len(all_items)>=AUDIO_LIBRARY_LIMIT or sum(i["size"] for i in all_items)+length>AUDIO_TOTAL_LIMIT:
                    raise ValueError("Limite de la bibliothèque audio atteinte.")
            if length>media_available(media_disk(AUDIO_ROOT)):
                raise ValueError("Espace disque insuffisant.")
            identifier=secrets.token_hex(16)
            checksum=sha256()
            with NamedTemporaryFile(dir=AUDIO_ROOT,delete=False) as handle:
                temporary=Path(handle.name)
                try:
                    remaining=length
                    while remaining:
                        chunk=self.rfile.read(min(MEDIA_CHUNK,remaining))
                        if not chunk:
                            raise ValueError("Transfert audio incomplet.")
                        handle.write(chunk)
                        checksum.update(chunk)
                        remaining-=len(chunk)
                    handle.flush()
                    handle.close()
                    with LOCK:
                        catalog=audio_catalog()
                        if playlist not in catalog or len(catalog[playlist]["items"])>=AUDIO_TRACK_LIMIT:
                            raise ValueError("Playlist supprimée ou pleine.")
                        item=audio_item(dict(id=identifier,name=name,size=length,sha256=checksum.hexdigest()))
                        target=AUDIO_ROOT / identifier
                        temporary.replace(target)
                        catalog[playlist]["items"].append(item)
                        try:
                            audio_save_catalog(catalog)
                        except OSError:
                            target.unlink(missing_ok=True)
                            raise
                finally:
                    temporary.unlink(missing_ok=True)
        self.reply(200,{"ok":True,"id":identifier})

    def send_audio(self,raw_query):
        if getattr(self.server,"remote_dashboard",False) and self.server.remote_connections.is_blocked(self.client_address[0]):
            self.reply(403,{"error":"Adresse bloquée."})
            return
        try:
            query=parse_qs(raw_query,max_num_fields=2)
            key,identifier=query["id"][0],query["file"][0]
        except (KeyError,ValueError):
            self.reply(400,{"error":"Fichier audio invalide."})
            return
        with LOCK:
            row=SCREENS.get(key)
            token=row and row.get("token")
            if not token or not token_matches(self.headers.get("Authorization"),"Bearer "+token):
                self.reply(403,{"error":"Accès audio refusé."})
                return
            item=next((i for i in audio_for_reader(row)["items"] if i["id"]==identifier),None)
            try:
                stream=(AUDIO_ROOT / identifier).open("rb") if item else None
            except OSError:
                stream=None
        if stream is None:
            self.reply(404,{"error":"Fichier audio indisponible."})
            return
        with stream:
            self.send_response(200)
            self.send_header("Content-Type","application/octet-stream")
            self.send_header("Content-Length",str(item["size"]))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            try:
                remaining=item["size"]
                while remaining:
                    chunk=stream.read(min(MEDIA_CHUNK,remaining))
                    if not chunk: break
                    self.wfile.write(chunk)
                    remaining-=len(chunk)
            except OSError:
                pass

    def connection_transport(self):
        if not getattr(self.server, "remote_dashboard", False):
            return {"protocol": "HTTP", "certificate": "—", "address": ""}
        listener = self.server
        certificates = listener.certificates
        import ssl
        private = self.connection.context is certificates.fallback
        name = listener.server_address[0] if private else certificates.identifier
        return {"protocol": "HTTPS", "certificate": "Privé SoundLive" if private else "ACME/public",
                "address": f"https://{name}:{listener.server_port}"}

    def reject_legacy_http(self, path):
        if (not getattr(self.server, "remote_dashboard", False)
                and path != "/api/transport"
                and (path in RECEIVER_PATHS or path in ("/api/client-media","/api/client-audio"))
                and (REMOTE_ACCESS / "https-required").exists()):
            self.reply(426, {"error": "HTTPS obligatoire pour les lecteurs et agents."})
            return True
        return False

    def waiting_qr_payload(self, row):
        matrix = getattr(self.server, "waiting_qr", None) if self.waiting_qr_settings()["enabled"] else None
        reader = row.get("waiting_qr_reader") is not False
        overrides = row.get("waiting_qr_outputs", {})
        outputs = {index: bool(matrix) and overrides.get(index, reader) for index in physical_outputs(row)}
        return dict(qr=matrix if outputs.get("0") else None, qr_matrix=matrix if any(outputs.values()) else None, qr_outputs=outputs)

    def waiting_qr_settings(self):
        return {"enabled": not (REMOTE_ACCESS / "waiting-qr-disabled").exists(),
                "available": bool(getattr(self.server, "waiting_qr", None))}

    def transport_profile(self, value):
        challenge = {key: value.get(key) for key in ("kind", "identity", "nonce")}
        kind, identity, nonce = (challenge[key] for key in ("kind", "identity", "nonce"))
        if not isinstance(identity, str) or not isinstance(nonce, str) or not SAFE_ID.fullmatch(nonce):
            return 400, {"error": "Demande TLS invalide."}
        with LOCK:
            if kind == "reader":
                token = SCREENS.get(identity, {}).get("token")
            elif kind == "agent":
                token = emitter_keys().get(identity.strip().casefold())
            elif kind == "pair" and identity == "":
                request_proof = value.get("proof")
                token = next((row["pairing"] for row in SCREENS.values()
                              if row.get("pairing_until", 0) > time.time()
                              and isinstance(row.get("pairing"), str)
                              and isinstance(request_proof, str)
                              and hmac.compare_digest(request_proof, transport_proof(
                                  row["pairing"], "transport-request", challenge))), None)
            else:
                token = None
        proof = value.get("proof")
        if not token or not isinstance(proof, str) or not hmac.compare_digest(
                proof, transport_proof(token, "transport-request", challenge)):
            return 403, {"error": "Demande TLS non autorisée."}
        listener = getattr(self.server, "tls_listener", None)
        if listener is None:
            profile = {"nonce": nonce}
        else:
            import ssl
            ca = ssl.DER_cert_to_PEM_cert((REMOTE_ACCESS / "autorite-soundlive.cer").read_bytes())
            profile = {"nonce": nonce, "private": f"https://{listener.server_address[0]}:{listener.server_port}", "ca": ca}
            listener.certificates.current()
            name = listener.certificates.identifier
            if name and listener.certificates.expires:
                from datetime import datetime, timezone
                if datetime.now(timezone.utc) < listener.certificates.expires:
                    profile["public"] = f"https://{name}:{listener.server_port}"
        profile["proof"] = transport_proof(token, "transport-response", profile)
        return 200, profile

    def do_POST(self):
        url = urlsplit(self.path)
        path = url.path
        remote = getattr(self.server, "remote_dashboard", False)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if path == "/api/production-obs/calibration/clap-upload":
            self.close_connection=True
            if not self.dashboard(path,write=True):
                return
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"error":"Administration uniquement."})
                return
            try:
                if self.headers.get_content_type()!="application/octet-stream":
                    raise ValueError("Envoie l’enregistrement OBS en binaire.")
                query=parse_qs(url.query,max_num_fields=1)
                self.connection.settimeout(35)
                self.reply(200,calibration_obs.prepare_clap(self.rfile,length,int(query.get("track",["1"])[0])))
            except (ValueError,TypeError) as error:
                self.reply(400,{"error":str(error)})
            except OSError:
                self.reply(500,{"error":"Transfert du test audio impossible."})
            return
        if path in ("/api/production-obs/webm","/api/production-obs/webm/delete"):
            # Raw transfer rather than JSON/base64; close after the request so
            # unread bytes from a refused upload cannot become another request.
            self.close_connection=True
            if not self.dashboard(path,write=True):
                return
            if getattr(self,"grants",None) is not None:
                self.reply(403,{"error":"Administration uniquement."})
                return
            try:
                query=parse_qs(url.query,max_num_fields=2)
                if path.endswith("/delete"):
                    production_obs.delete_webm(PRODUCTION_WEBM_ROOT,query["id"][0])
                else:
                    if self.headers.get_content_type()!="application/octet-stream":
                        raise ValueError("Envoie le fichier WebM en binaire.")
                    self.connection.settimeout(30)
                    production_obs.store_webm(PRODUCTION_WEBM_ROOT,query["name"][0],self.rfile,length)
                self.reply(200,production_obs.webm_library(PRODUCTION_WEBM_ROOT))
            except FileNotFoundError:
                self.reply(404,{"error":"Transition introuvable."})
            except (ValueError,KeyError) as error:
                self.reply(400,{"error":str(error) if isinstance(error,ValueError) else "Paramètre manquant."})
            except OSError:
                self.reply(500,{"error":"Transfert ou enregistrement WebM impossible."})
            return
        if path == "/api/audio-upload":
            if self.dashboard(path,write=True):
                try:
                    self.audio_upload(url.query,length)
                except (ValueError,KeyError) as error:
                    self.reply(400,{"error":str(error)})
                except OSError:
                    self.reply(500,{"error":"Import audio impossible."})
            return
        if path == "/api/personal-media/upload":
            if self.dashboard(path,write=True):
                try:
                    self.personal_upload(url.query,length)
                except PermissionError as error:
                    self.reply(403,{"error":str(error)})
                except (ValueError,KeyError) as error:
                    self.reply(400,{"error":str(error)})
                except OSError:
                    self.reply(500,{"error":"Enregistrement impossible."})
            return
        if path == "/api/media-upload":
            if self.dashboard(path, write=True):
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Import réservé à l’administration."})
                    return
                try:
                    self.upload_media(url.query, length)
                except (ValueError, KeyError) as error:
                    self.reply(400, {"error": str(error)})
                except OSError as error:
                    print(error, flush=True)
                    self.reply(500, {"error": "Le fichier n’a pas pu être reçu ou enregistré par la régie."})
            return
        sport_command=re.fullmatch(r"/sport-stats/([0-9a-f]{48})/state",path)
        retour_command = re.fullmatch(r"/retour-conduite/([0-9a-f]{48})/state",path)
        limit = 16384
        if path=="/api/sport-control":
            limit = 2 * 1024 * 1024  # 40 joueurs + 16 staff + 4 arbitres + 12 officiels, miniatures bornées et métadonnées.
        elif path=="/api/retour" or retour_command or sport_command:
            limit = 256 * 1024
        elif path in ("/api/emetteur/poll", "/api/poll"):
            limit = 128 * 1024
        elif path in ("/api/overlays","/api/templates-obs","/api/production-obs"):
            limit = 1200 * 1024
        elif path == "/api/preview-result":
            limit = 4 * ((PREVIEW_HD_LIMIT + 2) // 3) + 1024
        elif path == "/api/media-export":
            limit = 512 * 1024
        if not 0 < length <= limit:
            if path == "/api/poll":
                LOGGER.warning("Rapport lecteur refusé (%s octets, limite %s) depuis %s",length,limit,self.client_address[0])
            self.reply(400, {"error": "Rapport lecteur trop volumineux." if path=="/api/poll" and length>limit else "Requête invalide."})
            return
        if self.reject_legacy_http(path):
            return
        payload = self.rfile.read(length)
        if sport_command:
            if not self.return_link_allowed(remote,write=True,conductor=True): return
            try:
                value=json.loads(payload)
                with SPORT_LIVE_LOCK:
                    state=sports_live.read(SPORT_LIVE_FILE)
                    if not hmac.compare_digest(state["operator"],sport_command[1]):
                        self.reply(404,{"error":"Lien de saisie révoqué."})
                        return
                    timeout_command=isinstance(value,dict) and (value.get("action")=="timeout_half" or (value.get("action")=="team_stat" and value.get("key")=="timeouts"))
                    scores=scoreboard_live() if timeout_command else None
                    context=sports_live.resolve_match_context(state,overlay_read(),scores) if scores is not None else None
                    sports_live.mutate(state,value,operator=True,scoreboards=scores,match_context=context)
                    sports_live.save(SPORT_LIVE_FILE,state)
                    self.reply(200,self.sport_view(state,"operator"))
            except PermissionError as error: self.reply(403,{"error":str(error)})
            except (ValueError,TypeError) as error: self.reply(400,{"error":str(error)})
            except OSError: self.reply(500,{"error":"Enregistrement impossible."})
            return
        if retour_command:
            if not self.return_link_allowed(remote,write=True,conductor=True):
                return
            try:
                data=json.loads(payload)
                if not isinstance(data,dict):
                    raise ValueError("Requête invalide.")
                self.return_command(data,retour_command[1])
            except (ValueError,TypeError) as error:
                self.reply(400,{"error":str(error)})
            return
        if path in RECEIVER_PATHS:
            if remote and self.server.remote_connections.is_blocked(self.client_address[0]):
                self.reply(403, {"error": "Adresse bloquée."})
                return
        elif not self.dashboard(path, write=True):
            return
        if remote and path == "/connexion":
            self.login(payload)
            return
        try:
            value = json.loads(payload)
            if not isinstance(value, dict):
                raise ValueError("Requête invalide.")
            if path in ("/api/audio","/api/audio-library"):
                self.reply(*self.audio_action(path,value))
                return
            if path == "/api/retour":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Administration uniquement."})
                else:
                    self.return_command(value)
                return
            if path=="/api/sport-control":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Administration uniquement."})
                    return
                try:
                    action=value.get("action")
                    if action in ("seven_status","seven_start","seven_direct","seven_angle"):
                        with SEVEN_CONTROL_LOCK:
                            with PRODUCTION_OBS_LOCK:
                                production=production_obs.read(PRODUCTION_OBS_FILE)
                            if action=="seven_start":
                                status=production_obs.seven_remote(production)
                                if status["sevenAir"] or status["sevenBusy"] or status["sevenBlocked"]:
                                    raise ValueError("OBS occupé · termine le jet ou le replay en cours.")
                                camera=value.get("camera")
                                if type(camera) is not int or not any(c["id"]==camera for c in status["sevenCameras"]):
                                    raise ValueError("Caméra 7 m indisponible.")
                                with SPORT_LIVE_LOCK:
                                    state=sports_live.read(SPORT_LIVE_FILE)
                                    seven=state["seven"]
                                    if not seven["preview"] or value.get("id")!=seven["preview"]["id"]:
                                        raise ValueError("Prévisualise le duel avant la diffusion.")
                                    # Persist the private browser layer before calling OBS.
                                    # Do not hold the sports lock during LAN calls.
                                    seven["graphic"]=json.loads(json.dumps(sports_live.refresh_statistics(state,seven["preview"]["graphic"])))
                                    seven["revision"]+=1
                                    state["revision"]+=1
                                    sports_live.save(SPORT_LIVE_FILE,state)
                            status=production_obs.seven_remote(production,None if action=="seven_status" else action,value.get("camera"))
                            if not status["sevenAir"] and not status["sevenBusy"]:
                                with SPORT_LIVE_LOCK:
                                    state=sports_live.read(SPORT_LIVE_FILE)
                                    if state["seven"]["graphic"] is not None:
                                        state["seven"]["graphic"]=None
                                        state["seven"]["revision"]+=1
                                        state["revision"]+=1
                                        sports_live.save(SPORT_LIVE_FILE,state)
                            self.reply(200,status)
                    else:
                        with SPORT_LIVE_LOCK:
                            state=sports_live.read(SPORT_LIVE_FILE)
                            if action=="reset_scoreboard":
                                reset_scoreboard_host(value.get("score_host"))
                                state["revision"]+=1
                            else:
                                # Never take score values from the browser; freeze the
                                # current server-side cache in the preview snapshot.
                                needs_scores=(action=="prepare" and value.get("kind")=="score_summary") or action=="timeout_half" or (action=="team_stat" and value.get("key")=="timeouts")
                                scores=scoreboard_live() if needs_scores else None
                                context=sports_live.resolve_match_context(state,overlay_read(),scores,value.get("match_group") if action=="prepare" else None) if scores is not None else None
                                sports_live.mutate(state,value,scoreboards=scores,match_context=context)
                            sports_live.save(SPORT_LIVE_FILE,state)
                            self.reply(200,self.sport_view(state,"admin"))
                except (ValueError,TypeError) as error: self.reply(400,{"error":str(error)})
                except OSError: self.reply(500,{"error":"Enregistrement impossible."})
                return
            if path == "/api/production-obs/replay-control":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Administration uniquement."})
                    return
                try:
                    with PRODUCTION_OBS_LOCK:
                        production=production_obs.read(PRODUCTION_OBS_FILE)
                    # Frequent seek updates should not flood the register.
                    self.calibration_preview=True
                    self.reply(200,production_obs.replay_control(production,value))
                except (ValueError,OSError) as error:
                    self.reply(400,{"error":str(error)})
                return
            if path == "/api/production-obs/direct":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Administration uniquement."})
                    return
                try:
                    if value.get("action")=="frames":
                        self.calibration_preview=True
                    if value.get("action") in ("take","prepare","approve_replay"):
                        with SEVEN_CONTROL_LOCK:
                            result=direct_obs.execute(CALIBRATION_OBS_FILE,PRODUCTION_OBS_FILE,DIRECT_OBS_FILE,value)
                    else:
                        result=direct_obs.execute(CALIBRATION_OBS_FILE,PRODUCTION_OBS_FILE,DIRECT_OBS_FILE,value)
                    self.reply(200,result)
                except (ValueError,TypeError,KeyError) as error:
                    self.reply(400,{"error":str(error)})
                except OSError:
                    self.reply(503,{"error":"OBS injoignable. Vérifie le réseau et WebSocket."})
                return
            if path == "/api/production-obs/calibration/mire":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Administration uniquement."})
                    return
                try:
                    with LOCK:
                        result = CALIBRATION_MIRE.command(SCREENS, value, time.time())
                    self.reply(200, result)
                except (ValueError,TypeError) as error:
                    self.reply(400,{"error":str(error)})
                return
            if path == "/api/production-obs/calibration":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Administration uniquement."})
                    return
                self.calibration_preview=value.get("action")=="preview"
                try:
                    self.reply(200,calibration_obs.execute(CALIBRATION_OBS_FILE,value))
                except (ValueError,TypeError,KeyError) as error:
                    self.reply(400,{"error":str(error)})
                except OSError:
                    self.reply(503,{"error":"OBS ou caméra injoignable. Vérifie le réseau, le port 4455 et les autorisations."})
                return
            if path == "/api/production-obs":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Administration uniquement."})
                else:
                    try:
                        if value.get("action")=="association_agent":
                            host=value.get("host")
                            if not isinstance(host,str) or not host.strip() or len(host)>128 or not host.isprintable():
                                raise ValueError("Nom du PC invalide.")
                            host=host.strip().casefold()
                            mode=value.get("mode")
                            if mode=="create":
                                try:
                                    token=emitter_key_change(host,allow_replace=False)
                                except FileExistsError:
                                    self.reply(409,{"error":"Cet agent possède déjà un jeton. Utilise Afficher le jeton."})
                                    return
                            elif mode=="read":
                                with LOCK:
                                    token=emitter_keys().get(host)
                                if not token: raise ValueError("Agent inconnu.")
                            else: raise ValueError("Action invalide.")
                            self.reply(200,{"host":host,"token":token})
                            return
                        with PRODUCTION_OBS_LOCK:
                            state=production_obs.read(PRODUCTION_OBS_FILE)
                            production_obs.mutation(state,value)
                            production_obs.save(PRODUCTION_OBS_FILE,state)
                            self.reply(200,production_obs.public(state))
                    except (ValueError,TypeError) as error:
                        self.reply(400,{"error":str(error)})
                    except OSError:
                        self.reply(500,{"error":"Enregistrement impossible."})
                return
            if path == "/api/templates-obs":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Administration uniquement."})
                else:
                    try:
                        if value.get("action") in ("ffhb_standings","ffhb_fixtures"):
                            force=value.get("force",False)
                            if type(force) is not bool: raise ValueError("Actualisation FFHB invalide.")
                            cache=FFHB_STANDINGS if value["action"]=="ffhb_standings" else FFHB_FIXTURES
                            self.reply(200,cache.refresh(value.get("url",""),force))
                            return
                        if value.get("action") in templates_obs.PROFILE_ACTIONS:
                            with TEMPLATE_CONFIG_LOCK:
                                profiles=templates_obs.read_profiles(TEMPLATE_CONFIG_FILE)
                                result=templates_obs.profile_mutation(profiles,value,OVERLAY_DEFAULT,overlay_default_layout,overlay_validate)
                                production_obs.save(TEMPLATE_CONFIG_FILE,profiles)
                            self.reply(200,result)
                            return
                        plan=templates_obs.prepare_overlays(templates_obs.build_pack(value,OVERLAY_DEFAULT,overlay_default_layout))
                        for scene in plan["scenes"]:
                            scene["overlay"]=overlay_validate(scene["overlay"])
                        action=value.get("action")
                        if action=="preview":
                            self.reply(200,{"plan":plan})
                        elif action in ("overlays","collection"):
                            audio_device_id=None
                            if action=="collection" and plan.get("audio_ui24"):
                                audio_cfg=calibration_obs.read(CALIBRATION_OBS_FILE)
                                if not audio_cfg.get("host"):
                                    raise ValueError("Configure la connexion OBS dans Calibration caméras pour détecter l’Ui24R.")
                                try:
                                    with calibration_obs.OBS(audio_cfg["host"],audio_cfg.get("password","")) as audio_obs:
                                        audio_device_id=templates_obs.resolve_ui24_device(audio_obs)
                                except OSError as exc:
                                    raise ValueError("PC OBS injoignable : impossible de détecter l’Ui24R. Vérifie la connexion Calibration ou décoche l’ajout audio.") from exc
                            with OVERLAY_LOCK:
                                rows=overlay_read()
                                overlay_count=sum(not scene.get("clean") for scene in plan["scenes"])
                                if len(rows)+overlay_count>50:
                                    raise ValueError("Limite de 50 overlays : supprime les anciens overlays inutilisés avant de créer ce pack.")
                                tokens=[]
                                group_id=secrets.token_hex(16)
                                group_name=plan["event"]
                                label=templates_obs.PACKS[plan["pack"]]
                                if group_name!=label:
                                    group_name+=" · "+label
                                for scene in plan["scenes"]:
                                    if scene.get("clean"):
                                        tokens.append(None)
                                        continue
                                    token=secrets.token_hex(24)
                                    tokens.append(token)
                                    rows[token]={**scene["overlay"],"group_id":group_id,"group_name":group_name}
                                    if plan["pack"]=="sport":
                                        rows[token].update(match_event_date=plan["event_date"],match_event_time=plan["event_time"])
                                    if scene.get("ffhb_url"):
                                        rows[token].update(ffhb_url=scene["ffhb_url"],ffhb_page=scene["ffhb_page"])
                                    if scene.get("ffhb_fixtures_url"):
                                        rows[token].update(ffhb_fixtures_url=scene["ffhb_fixtures_url"],ffhb_fixtures_page=scene["ffhb_fixtures_page"])
                                result={"count":overlay_count}
                                if action=="collection":
                                    sport_token=None
                                    if plan["pack"]=="sport":
                                        with SPORT_LIVE_LOCK:
                                            sport_token=sports_live.read(SPORT_LIVE_FILE)["display"]
                                    result["collection"]=templates_obs.collection(plan,tokens,value.get("origin",""),sport_token,audio_device_id)
                                overlay_save(rows)
                                if plan["pack"]=="sport":
                                    info=sports_live.template_match_info(plan["event"],plan["event_date"],value.get("score_host",""),plan["event_time"])
                                    with SPORT_LIVE_LOCK:
                                        state=sports_live.read(SPORT_LIVE_FILE)
                                        if state["match_info"]!=info or state.get("match_group")!=group_id or state.get("match_info_override"):
                                            state["match_info"]=info
                                            state["match_group"]=group_id
                                            state["match_info_override"]=False
                                            state["revision"]+=1
                                            sports_live.save(SPORT_LIVE_FILE,state)
                            self.reply(200,result)
                        else:
                            raise ValueError("Action invalide.")
                    except (ValueError,TypeError) as error:
                        self.reply(400,{"error":str(error)})
                    except OSError:
                        self.reply(500,{"error":"Enregistrement impossible."})
                return
            if path == "/api/overlays":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Administration uniquement."})
                else:
                    try:
                        self.reply(200,overlay_mutate(value))
                    except (ValueError,TypeError,AttributeError) as error:
                        self.reply(400,{"error":str(error)})
                    except OSError:
                        self.reply(500,{"error":"Enregistrement impossible."})
                return
            if path == "/api/transport":
                self.reply(*self.transport_profile(value))
                return
            if path == "/api/emetteur/update-package":
                self.reply(*emitter_package(value,payload,self.headers.get("X-SoundLive-Agent","")))
                return
            if path == "/api/emetteur/poll":
                with LOCK:
                    status,result=emitter_poll(value,payload,self.headers.get("X-SoundLive-Agent",""),self.client_address[0])
                if status == 200:
                    with LOCK:
                        EMITTER_REPORTS[value["host"].strip().casefold()]["transport"] = self.connection_transport()
                self.reply(status,result)
                return
            if path == "/api/waiting-qr":
                if getattr(self, "grants", None) is not None or type(value.get("enabled")) is not bool:
                    self.reply(403, {"error": "Administration uniquement."})
                    return
                REMOTE_ACCESS.mkdir(parents=True, exist_ok=True)
                marker = REMOTE_ACCESS / "waiting-qr-disabled"
                if value["enabled"]:
                    marker.unlink(missing_ok=True)
                else:
                    marker.touch()
                self.reply(200, self.waiting_qr_settings())
                return
            if path == "/api/transport-policy":
                if getattr(self, "grants", None) is not None or type(value.get("required")) is not bool:
                    self.reply(403, {"error": "Administration uniquement."})
                    return
                REMOTE_ACCESS.mkdir(parents=True, exist_ok=True)
                marker = REMOTE_ACCESS / "https-required"
                if value["required"]:
                    if getattr(self.server, "tls_listener", None) is None:
                        self.reply(409, {"error": "Serveur HTTPS indisponible."})
                        return
                    marker.touch()
                else:
                    marker.unlink(missing_ok=True)
                self.reply(200, {"required": marker.exists()})
                return
            if path == "/api/emetteur/update":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Administration uniquement."})
                    return
                self.reply(*emitter_update_request(value.get("host")))
                return
            if path == "/api/emetteur/config":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Administration uniquement."})
                    return
                if value.get("offline_only") is True and value.get("revoke") is True:
                    host = value.get("host")
                    if not isinstance(host, str):
                        raise ValueError("Nom du PC invalide.")
                    if time.time()-EMITTER_REPORTS.get(host.strip().casefold(),{}).get("seen",0)<ONLINE_AGE:
                        self.reply(409,{"error":"L’agent est encore en ligne. Arrête-le avant de le supprimer."})
                        return
                try:
                    token=emitter_key_change(value.get("host"),value.get("revoke") is True,
                                             allow_replace=value.get("allow_replace", True) is True)
                except FileExistsError as error:
                    self.reply(409,{"error":str(error)})
                    return
                self.reply(200,{"token":token})
                return
            if path in ("/api/console/lock", "/api/console/unlock"):
                self.console_command(path,value)
                return
            if path in ("/api/monitoring/identify", "/api/monitoring/preview"):
                with LOCK:
                    status,result=self.monitor_action(path,value)
                self.reply(status,result)
                return
            if path == "/api/personal-media":
                try:
                    with LOCK:
                        status,result=self.personal_change(value)
                except PermissionError as error:
                    status,result=403,{"error":str(error)}
                self.reply(status,result)
                return
            if path == "/api/remote-connections/disconnect":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Accès refusé."})
                    return
                identifier=value.get("id")
                if not isinstance(identifier,str) or len(identifier)!=64 or any(c not in "0123456789abcdef" for c in identifier):
                    raise ValueError("Session invalide.")
                connections=getattr(self.server,"remote_connections",None)
                if connections:
                    connections.revoke_session(identifier)
                self.reply(200,{"ok":True})
                return
            if path == "/api/users":
                if getattr(self,"grants",None) is not None:
                    self.reply(403,{"error":"Accès refusé."})
                else:
                    with LOCK:
                        valid = {key+":"+i for key,row in SCREENS.items() if row.get("token") for i in physical_outputs(row)}
                    self.server.edit_accounts(value,valid)
                    self.reply(200,{"ok":True})
                return
            if remote and getattr(self,"grants",None) is not None and path not in ("/api/session/prolonger","/api/session/deconnexion"):
                with LOCK:
                    status,result = self.operator_action(path,value)
                self.reply(status,result)
                return
            if path == "/api/regie-network":
                self.change_network(value)
                return
            if path == "/api/pair":
                value.pop("installation_fingerprint", None)
                if value.get("prepare_installation") is True:
                    try:
                        with INSTALLATION_KEYS_LOCK:
                            value["installation_fingerprint"] = prepare_installations(ROOT)
                    except (OSError, RuntimeError, ValueError) as error:
                        self.reply(409, {"error": f"Impossible de préparer les clés d’installation. {error}"})
                        return
            if path.startswith("/api/ssh/"):
                self.terminal_action(path.removeprefix("/api/ssh/"), value)
                return
            if path == "/api/deploy/start":
                try:
                    identifier = value.get("id")
                    with LOCK:
                        row = SCREENS.get(identifier) if isinstance(identifier, str) else None
                        if not row or "token" in row or time.time() >= row.get("pairing_until", 0):
                            raise ValueError("Ajoute un nouvel écran avec un code d'association encore valide.")
                        if row.get("reader_mode") == "audio":
                            raise ValueError("Utilise la commande installer-audio.sh : le déploiement SSH vidéo n’est pas adapté.")
                        kind, code = row.get("kind"), row.get("pairing")
                        install_fingerprint = row.get("installation_fingerprint")
                    if not isinstance(install_fingerprint, str) or not SAFE_ID.fullmatch(install_fingerprint):
                        raise ValueError("Empreinte de la régie absente. Recrée le code d'association.")
                    with INSTALLATION_KEYS_LOCK:
                        live_fingerprint = sha256(installation_keys(ROOT)).hexdigest()
                    if not hmac.compare_digest(install_fingerprint, live_fingerprint):
                        raise ValueError("Les clés d'installation ont changé. Recrée le code d'association.")
                    host = validate_ipv4(value.get("ip"))
                    regie = validate_ipv4(value.get("regie"))
                    if regie not in {a["ip"] for a in local_addresses()}:
                        raise ValueError("Sélectionne une adresse IPv4 de ce PC de régie.")
                    if host in {a["ip"] for a in local_addresses()}:
                        raise ValueError("L'adresse cible appartient au PC de régie.")
                    result = DEPLOYMENTS.start(
                        (self.client_address[0], getattr(self, "remote_session", None)),
                        identifier, host, value.get("user"), value.get("fingerprint"),
                        kind, regie, self.server.receiver_port, code,
                        install_fingerprint, value.get("sudo_password", ""))
                    # Un installateur Linux peut télécharger et compiler le SDK NDI.
                    # Le code reste valable pendant le déploiement, puis expirera.
                    with LOCK:
                        current = SCREENS.get(identifier)
                        if current and current.get("pairing") == code and "token" not in current:
                            current["pairing_until"] = time.time() + 36 * 60
                            save()
                    self.reply(200, result)
                except (OSError, ValueError, RuntimeError) as error:
                    self.reply(400, {"error": str(error)})
                return
            if path == "/api/deploy/status":
                try:
                    self.reply(200, DEPLOYMENTS.status(
                        (self.client_address[0], getattr(self, "remote_session", None)),
                        value.get("job")))
                except ValueError as error:
                    self.reply(400, {"error": str(error)})
                return
            if path == "/api/os-health/open":
                if remote:
                    self.reply(403, {"error": "Ouvre le gestionnaire de mises à jour depuis le PC de régie."})
                    return
                if sys.platform == "win32":
                    os.startfile("ms-settings:windowsupdate")
                elif manager := shutil.which("update-manager"):
                    subprocess.Popen([manager], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    self.reply(409, {"error": "Utilise le gestionnaire de paquets sur le PC de régie."})
                    return
                self.reply(200, {"ok": True})
                return
            if path == "/api/desktop/open":
                if remote:
                    self.reply(403, {"error": "Le lancement d’un client sur la régie est réservé à la console locale."})
                    return
                key = value.get("id")
                target = support_target(key)
                protocol = value.get("protocol")
                if protocol not in ("vnc", "rdp") or protocol not in target["support"]:
                    raise ValueError("Ce type de bureau distant est indisponible pour ce poste.")
                address = target["address"]
                if key == "regie":
                    address = str(IPv4Address(value.get("address", "")))
                    if address not in {item["ip"] for item in local_addresses()}:
                        raise ValueError("Choisis une adresse du PC de régie.")
                port = target.get("desktop_ports", {}).get(protocol)
                command = desktop_command(address, protocol, port)
                if command:
                    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.reply(200, {"opened": command is not None})
                return
            if remote and path == "/api/session/prolonger":
                reason, self.session_remaining = self.server.remote_connections.observe(
                    self.client_address[0], self.remote_session, renew=True)
                if reason == "remote_blocked":
                    self.refuse_blocked(False)
                elif reason:
                    self.reply(401, {"code": reason, "error": LOGIN_NOTICES["expiree"]})
                else:
                    self.session_status()
                return
            if remote and path == "/api/session/deconnexion":
                self.server.remote_connections.disconnect(self.remote_session)
                self.reply(200, {"ok": True}, session="")
                return
            with LOCK:
                status, result = self.apply(path, value)
            if path == "/api/poll" and status == 200 and result.get("os_job"):
                job = result["os_job"]
                try:
                    job["signature"] = sign_manifest(UPDATE_KEY, maintenance_manifest(
                        value["id"], job["id"], safe_text(value["boot"]), value["os_nonce"]), OS_NAMESPACE)
                except (OSError, RuntimeError) as error:
                    print(f"Signature de la maintenance système : {error}", flush=True)
                    result["os_job"] = None
                    with LOCK:
                        row = SCREENS.get(value["id"], {})
                        previous = row.get("os_update")
                        if previous and previous["id"] == job["id"] and previous["state"] == "queued":
                            row["os_update"] = {**previous, "state": "failed",
                                                "message": "La régie n’a pas pu signer la demande."}
                            try:
                                save()
                            except OSError:
                                row["os_update"] = previous
                                raise
            if path == "/api/client-package" and status == 200:
                try:
                    result = package(UPDATE_KEY, **result)
                except (OSError, RuntimeError) as error:
                    print(f"Signature des mises à jour : {error}", flush=True)
                    reason = error.reason if isinstance(error, OpenSSHError) else "failed"
                    message = {
                        "missing": "Le client OpenSSH (ssh-keygen) est introuvable sur la régie.",
                        "timeout": "OpenSSH ne répond pas pendant la signature sur la régie.",
                        "permissions": "La régie n’a pas pu sécuriser sa clé privée de mise à jour.",
                    }.get(reason, "La régie n’a pas pu signer le paquet.")
                    status, result = 503, {"code": "update_signing_failed",
                                           "error": message + " Sur la régie, lance tableau.py --tester-mises-a-jour."}
        except (KeyError, ValueError, TypeError) as error:
            status, result = 400, {"error": str(error)}
        except (OSError, RuntimeError) as error:
            print(error, flush=True)
            status, result = 500, {"error": "Le serveur n’a pas pu terminer la demande."}
        if path == "/api/poll" and status != 200:
            LOGGER.warning("Communication lecteur %s : HTTP %s, %s",self.client_address[0],status,str(result.get("error",""))[:200])
        self.reply(status, result)

    def allowed(self, key, index, right):
        return isinstance(key,str) and isinstance(index,str) and right in self.grants.get(key+":"+index,set())

    def available_ndi_sources(self):
        now = time.time()
        names = set()
        for row in SCREENS.values():
            report = row.get("report", {})
            if row.get("token") and now - report.get("seen", 0) < ONLINE_AGE:
                names.update(source for source in report.get("sources", []) if source)
                if report.get("active_source"):
                    names.add(report["active_source"])
        return sorted(names, key=str.casefold)

    def operator_layout(self):
        path=REMOTE_ACCESS / "operator-layouts" / (sha256(self.principal.encode("utf-8")).hexdigest()+".json")
        try:
            data=json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data,dict):
                return {"groups":data.get("groups",[]),"screens":data.get("screens",{}),"assignments":data.get("assignments",{})}
        except (OSError,ValueError):
            pass
        return {"groups":[],"screens":{},"assignments":{}}

    def change_operator_layout(self,data):
        state=self.operator_layout()
        valid={key+":"+index:physical_group(row,index) or "" for key,row in SCREENS.items() if row.get("token") for index in physical_outputs(row) if self.allowed(key,index,"view")}
        assignments=state["assignments"]
        action=data.get("action")
        if action=="assign":
            ids=data.get("ids")
            name=data.get("name")
            if not isinstance(ids,list) or not ids or len(ids)>250 or any(not isinstance(i,str) or i not in valid for i in ids):
                return 403,{"error":"Écran non autorisé."}
            if not isinstance(name,str) or len(name)>80 or (name and not name.isprintable()):
                raise ValueError("Nom de groupe invalide.")
            for i in ids:
                if data.get("reset") is True:
                    assignments.pop(i,None)
                else:
                    assignments[i]=name.strip()
        elif action=="rename":
            old,name=data.get("old"),data.get("name")
            if not isinstance(old,str) or not old or not isinstance(name,str) or len(name)>80 or (name and not name.isprintable()):
                raise ValueError("Nom de groupe invalide.")
            for i,original in valid.items():
                if assignments.get(i,original)==old:
                    assignments[i]=name.strip()
        elif "layout" in data:
            layout=data["layout"]
            if not isinstance(layout,dict):
                raise ValueError("Organisation invalide.")
            groups,screens=layout.get("groups"),layout.get("screens")
            if not isinstance(groups,list) or len(groups)>250 or any(not isinstance(g,str) or len(g)>80 for g in groups) or not isinstance(screens,dict) or len(screens)>250:
                raise ValueError("Organisation invalide.")
            if any(not isinstance(k,str) or len(k)>80 or not isinstance(v,list) or len(v)>250 or any(not isinstance(i,str) or len(i)>256 for i in v) for k,v in screens.items()):
                raise ValueError("Ordre invalide.")
            state.update(groups=groups,screens=screens)
        else:
            raise ValueError("Action inconnue.")
        path=REMOTE_ACCESS / "operator-layouts" / (sha256(self.principal.encode("utf-8")).hexdigest()+".json")
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        temp=path.with_suffix(".tmp")
        temp.write_text(json.dumps(state,ensure_ascii=False),encoding="utf-8")
        replace_preserving_permissions(temp, path)
        return 200,state

    def monitor_rows(self):
        rows=[]
        grants=getattr(self,"grants",None)
        assignments=self.operator_layout().get("assignments",{}) if grants is not None else {}
        for key,row in SCREENS.items():
            if not row.get("token"):
                continue
            report=row.get("report",{})
            now=time.time()
            online=now-report.get("seen",0)<ONLINE_AGE
            app_update=(update_view(key,report,now) or {}).get("state") in ("queued","installing")
            maintenance="Mise à jour du système en cours" if os_busy(row,now) else "Mise à jour de l’application en cours" if app_update else ""
            outputs=physical_outputs(row)
            headless=report.get("audio_headless") is True
            identify=not headless and (grants is None or all(self.allowed(key,i,"view") and self.allowed(key,i,"identify") for i in outputs))
            for index in outputs:
                if grants is not None and not self.allowed(key,index,"view"):
                    continue
                settings=row.get("options",{}) if index=="0" else row.get("extra_outputs",{}).get(index,{})
                out=next((o for o in report.get("outputs",[]) if o["id"]==index),{})
                playing=out.get("playing",report.get("state")=="Lecture" if index=="0" else False)
                status="Hors ligne" if not online or not out and (index!="0" or report.get("outputs_reported")) else "Lecture" if playing else "Démarrage" if index=="0" and settings.get("enabled") and report.get("state")=="Démarrage" else "En attente" if settings.get("enabled") else "Arrêté"
                if headless:
                    status=report.get("state","En attente") if online else "Hors ligne"
                error=(report.get("audio_status",{}).get("error") if headless else report.get("error") if index=="0" else out.get("media_error")) or ""
                diag=report.get("diagnostic") or {}
                links=[link for link in diag.get("interfaces",[]) if link.get("connected")]
                link=next((link for link in links if link.get("to_regie")),links[0] if links else {})
                rows.append(dict(id=key,output=index,name=row["name"],output_name=row.get("output_names",{}).get(index,""),group=assignments.get(key+":"+index,physical_group(row,index) or ""),status=status,error=error,online=online,headless=headless,maintenance=maintenance,preview=not headless and (grants is None or self.allowed(key,index,"preview")),identify=identify,identified=row.get("identify") is True,ip=report.get("ip"),version=report.get("client_release"),system={k:diag.get(k) for k in ("hostname","os","architecture","model","cpu","cores")},latency=report.get("latency_ms"),width=out.get("width"),height=out.get("height"),metrics={**{k:diag.get(k) for k in ("cpu_pct","ram_used","ram_total","disk_used","disk_total","disk_free")},"rx_mbps":link.get("rx_mbps"),"tx_mbps":link.get("tx_mbps"),"interface_name":link.get("name"),"interface_kind":link.get("kind"),"interface_ssid":link.get("ssid")}))
        return rows

    def monitor_action(self,path,data):
        key,index=data.get("id"),data.get("output","0")
        if not isinstance(key,str) or not isinstance(index,str):
            return 400,{"error":"Écran invalide."}
        row=SCREENS.get(key)
        if not row or not row.get("token") or index not in physical_outputs(row):
            return 404,{"error":"Écran indisponible."}
        if row.get("report",{}).get("audio_headless") is True:
            return 409,{"error":"Ce lecteur est audio uniquement."}
        grants=getattr(self,"grants",None)
        if path.endswith("/preview"):
            if grants is not None and not (self.allowed(key,index,"view") and self.allowed(key,index,"preview")):
                return 403,{"error":"Aperçu non autorisé."}
            return request_preview({"screen":key,"output":index,"automatic":True},time.time())
        if grants is not None and not all(self.allowed(key,i,"view") and self.allowed(key,i,"identify") for i in physical_outputs(row)):
            return 403,{"error":"Identification non autorisée."}
        return self.apply("/api/identify",{"id":key,"enabled":data.get("enabled")})

    def operator_screens(self):
        rows=[]
        assignments=self.operator_layout().get("assignments",{})
        available_sources = self.available_ndi_sources()
        for key,row in SCREENS.items():
            if not row.get("token"):
                continue
            report=row.get("report",{})
            online=time.time()-report.get("seen",0)<ONLINE_AGE
            for index in physical_outputs(row):
                if not self.allowed(key,index,"view"):
                    continue
                settings=dict(row.get("options",{}) if index=="0" else row.get("extra_outputs",{}).get(index,{}))
                if settings.get("mode")=="same":
                    settings["source"]=row.get("options",{}).get("source","")
                out=next((o for o in report.get("outputs",[]) if o["id"]==index),{})
                playing=out.get("playing",report.get("state")=="Lecture" if index=="0" else False)
                headless=report.get("audio_headless") is True
                perms=sorted(self.grants[key+":"+index])
                whole=lambda right: all(self.allowed(key,i,right) for i in physical_outputs(row))
                diagnostic=report.get("diagnostic") or {}
                health=dict(online=online,kind=row.get("kind"),ip=report.get("ip"),version=report.get("client_release"),latency=report.get("latency_ms"),disk_limit=MEDIA_DISK_PERCENT,
                            diagnostic={**{k:diagnostic.get(k) for k in ("cpu_pct","ram_used","ram_total","disk_used","disk_total","disk_free")},
                                        "interfaces":[{k:link.get(k) for k in ("name","kind","ssid","to_regie","rx_mbps","tx_mbps")} for link in diagnostic.get("interfaces",[]) if link.get("connected")]})
                rows.append(dict(health=health,id=key,output=index,headless=headless,audio_status=report.get("audio_status") if audio_capable(row) and self.allowed(key,"0","audio") else None,audio_supported=audio_capable(row),name=row["name"]+" · Audio" if headless else row.get("output_names",{}).get(index) or row["name"]+" · Écran "+str(int(index)+1),
                                 reader_name=row["name"], output_name=row.get("output_names",{}).get(index,""), group=assignments.get(key+":"+index,physical_group(row,index) or ""),
                                 status=(report.get("state","En attente") if online else "Hors ligne") if headless else "Hors ligne" if not online or not out and (index!="0" or report.get("outputs_reported")) else "Lecture" if playing else "Démarrage" if index=="0" and settings.get("enabled") and report.get("state")=="Démarrage" else "En attente" if settings.get("enabled") else "Arrêté",
                                 settings={k:v for k,v in settings.items() if k in {"enabled"} or k in {"source","bandwidth","mode"} and "source" in perms or k in {"volume","muted"} and "audio" in perms or k=="orientation" and "configuration" in perms},rights=perms,sources=available_sources if "source" in perms else [],
                                 preview_sources=available_sources,
                                 audio_devices=report.get("audio_devices",[]) if "audio" in perms else [],
                                 audio_route=row.get("audio_routes",{}).get(index,"") if "audio" in perms else "",
                                 folders={k:v["name"] for k,v in media_folders(row).items() if not k.startswith("personal-") or k.startswith(personal_copy_prefix(self.principal))} if "media" in perms else {},
                                 maintenance=whole("maintenance"),identify=whole("identify"),identified=row.get("identify") is True,
                                 connector=out.get("connector",""), width=out.get("width"),height=out.get("height"),
                                 display_capture=report.get("display_capture") is True if index=="0" else bool(out), capture_consent=report.get("capture_needs_consent") is True))
        return rows

    def operator_preview_allowed(self,target):
        if target[0]=="screen":
            return self.allowed(target[1],target[2] if len(target)==3 else "0","preview")
        return target[1] in self.available_ndi_sources() and any(
            self.allowed(key,i,"view") and self.allowed(key,i,"preview")
            for key,row in SCREENS.items() if row.get("token") for i in physical_outputs(row))

    def operator_action(self,path,data):
        denied=(403,{"error":"Action non autorisée."})
        if path == "/api/preview":
            target,_=preview_target(data)
            if not self.operator_preview_allowed(target):
                return denied
            return request_preview(data,time.time())
        if path == "/api/operator/layout":
            return self.change_operator_layout(data)
        if path == "/api/operator/identify":
            ids,enabled=data.get("ids"),data.get("enabled")
            if type(enabled) is not bool or not isinstance(ids,list) or not ids or len(ids)>250 or any(not isinstance(key,str) for key in ids):
                return denied
            ids=list(dict.fromkeys(ids))
            for key in ids:
                row=SCREENS.get(key)
                if not row or not row.get("token") or not all(self.allowed(key,i,"view") and self.allowed(key,i,"identify") for i in physical_outputs(row)):
                    return denied
            return self.apply("/api/identify",{"ids":ids,"enabled":enabled})
        if path == "/api/operator/group":
            ids,patch=data.get("ids"),data.get("changes")
            fields={"enabled":"play","source":"source","bandwidth":"source","volume":"audio","muted":"audio","orientation":"configuration"}
            if not isinstance(ids,list) or not 0<len(ids)<=250 or not isinstance(patch,dict) or not patch or any(k not in fields for k in patch):
                return denied
            for item in ids:
                if not isinstance(item,str) or ":" not in item:
                    return denied
                key,index=item.split(":",1)
                if not self.allowed(key,index,"view") or any(not self.allowed(key,index,fields[k]) for k in patch):
                    return denied
            return physical_batch(list(dict.fromkeys(ids)),{"changes":patch},time.time())
        if path != "/api/operator/action":
            return denied
        key,index,action=data.get("id"),data.get("output"),data.get("action")
        if not self.allowed(key,index,"view"):
            return denied
        row=SCREENS.get(key)
        if not row or index not in physical_outputs(row) or not row.get("token"):
            return 404,{"error":"Écran indisponible."}
        if action=="settings":
            patch=data.get("changes")
            fields={"enabled":"play","source":"source","bandwidth":"source","volume":"audio","muted":"audio","orientation":"configuration"}
            if not isinstance(patch,dict) or not patch or any(k not in fields or not self.allowed(key,index,fields[k]) for k in patch):
                return denied
            return physical_batch([key+":"+index],{"changes":patch},time.time())
        if action=="audio" and self.allowed(key,index,"audio"):
            return self.apply("/api/audio-route",{"id":key,"output":index,"target":data.get("target")})
        if action in ("reboot","poweroff","identify"):
            right="identify" if action=="identify" else "maintenance"
            if not all(self.allowed(key,i,right) for i in physical_outputs(row)):
                return denied
            return self.apply("/api/"+action,{"id":key,"enabled":data.get("enabled")})
        if action=="media" and self.allowed(key,index,"media"):
            # The reader library is shared; operators may only select existing folders.
            if type(data.get("enabled")) is not bool:
                return 400,{"error":"État média invalide."}
            folder=data.get("folder")
            if not data["enabled"]:
                folder=MEDIA_DEFAULT_FOLDER
            elif not isinstance(folder,str) or (folder.startswith("personal-") and not folder.startswith(personal_copy_prefix(self.principal))):
                return denied
            return self.change_media(key,row,{"action":"play","folder":folder,"enabled":data["enabled"],"outputs":[index]})
        return denied

    def change_network(self, value):
        network = self.server.network_control
        if network is None:
            self.reply(409, {"error": "Démarre la régie avec son lanceur graphique pour gérer le réseau."})
            return
        try:
            report = network.change(value.get("kind"), value.get("operation"), value.get("data"), web=True)
        except PermissionError as error:
            self.reply(403, {"error": str(error)})
        except (OSError, RuntimeError, ValueError, TypeError, subprocess.SubprocessError) as error:
            self.reply(409, {"error": str(error)})
        else:
            self.reply(200, {"report": report or ""})

    def prepare_ssh_readers(self, ids):
        with INSTALLATION_KEYS_LOCK:
            prepare_installations(ROOT)
            packages = build_full_updates(ssh_access_public(ROOT))
            with LOCK:
                FULL_UPDATES.clear()
                FULL_UPDATES.update(packages)
                now = time.time()
                for key in ids:
                    report = SCREENS.get(key, {}).get("report", {})
                    current = CLIENT_UPDATES.get(key)
                    pending = update_view(key, report, now) or {}
                    desired = update_payload(report)
                    if (current and desired and current["version"] != desired[1]
                            and pending.get("state") in ("queued", "installing")):
                        return 409, {"error": "Attends la fin de la mise à jour client en cours, puis prépare l’accès par clé."}
                return batch("/api/client-updates", {"ids": ids}, now)

    def terminal_action(self, operation, value):
        owner = (self.client_address[0], getattr(self, "remote_session", None))
        terminals = self.server.terminals
        try:
            if operation in ("target", "start"):
                key = value.get("id")
                target = support_target(key)
                if "ssh" not in target["support"]:
                    raise ValueError("Le terminal web SSH est disponible pour les postes Linux.")
                result = target if operation == "target" else terminals.start(
                    owner, key, target["address"], value, target.get("ssh_host_fingerprints", ()))
            elif operation in ("group-start", "group-prepare"):
                ids = value.get("ids")
                if (not isinstance(ids, list) or not ids or len(ids) > GROUP_LIMIT
                        or any(not isinstance(key, str) or key == "regie" for key in ids)):
                    raise ValueError(f"Sélectionne entre 1 et {GROUP_LIMIT} lecteurs Raspberry Pi ou Ubuntu.")
                with LOCK:
                    if any(key not in SCREENS or not SCREENS[key].get("token")
                           or SCREENS[key].get("kind") not in ("pi", "ubuntu") for key in ids):
                        raise ValueError("Sélectionne uniquement des lecteurs Linux associés.")
                    names = {key: SCREENS[key]["name"] for key in ids}
                if operation == "group-prepare":
                    self.reply(*self.prepare_ssh_readers(list(names)))
                    return
                targets = {}
                for key, name in names.items():
                    try:
                        targets[key] = support_target(key)
                    except ValueError as error:
                        targets[key] = dict(name=name, error=str(error))
                result = terminals.start_group(owner, targets, value)
            elif operation == "group-status":
                result = terminals.group_status(owner, value.get("job"))
            elif operation == "sync":
                result = terminals.sync(owner, value.get("session"), value.get("input"))
            elif operation == "end":
                terminals.end(owner, value.get("session"))
                result = {"ok": True}
            else:
                self.reply(404, {"error": "Action terminal inconnue."})
                return
        except HostKeyCheck as error:
            self.reply(409, {"error": str(error), "code": "ssh_host_key",
                             "presented": error.presented, "expected": error.expected})
            return
        except (ValueError, RuntimeError) as error:
            self.reply(400, {"error": str(error)})
            return
        self.reply(200, result)

    def personal_owners(self):
        if getattr(self,"grants",None) is not None:
            return [self.principal]
        owners = {USERNAME}
        for path in PERSONAL_ROOT.glob("*/catalog.json"):
            try:
                owner = json.loads(path.read_text(encoding="utf-8"))["owner"]
                if personal_directory(owner) == path.parent:
                    owners.add(owner)
            except (OSError, ValueError, KeyError):
                continue
        if hasattr(self.server,"public_accounts"):
            owners.update(self.server.public_accounts()["users"])
        return sorted(owners, key=str.casefold)

    def personal_owner(self, owner):
        owners = self.personal_owners()
        owner = owner or (self.principal if getattr(self,"grants",None) is not None else USERNAME)
        if owner not in owners:
            raise PermissionError("Accès à ce dossier refusé.")
        return owner

    def personal_screens(self):
        return {key+":"+i:row["name"]+" · Écran "+str(int(i)+1)
                for key,row in SCREENS.items() if row.get("token")
                for i in physical_outputs(row) if getattr(self,"grants",None) is None
                or (self.allowed(key,i,"view") and self.allowed(key,i,"media"))}

    def personal_get(self, path, raw_query):
        try:
            query = parse_qs(raw_query, max_num_fields=4)
            with LOCK:
                owner = self.personal_owner(query.get("owner",[""])[0])
                directory, data = personal_catalog(owner)
                if path == "/api/personal-media":
                    save_personal(directory,data)
                    screens=self.personal_screens()
                    outputs={}
                    for target in screens:
                        key,index=target.split(":",1)
                        row=SCREENS[key]
                        local=screen_media(row)["enabled"] if index=="0" else index in extra_media_folders(row)
                        folder_id=row.get("media_folder",MEDIA_DEFAULT_FOLDER) if index=="0" else extra_media_folders(row).get(index)
                        folder=media_folders(row).get(folder_id,{})
                        visible=getattr(self,"grants",None) is None or not str(folder_id).startswith("personal-") or str(folder_id).startswith(personal_copy_prefix(self.principal))
                        outputs[target]=dict(local=local,mode=("Médias · "+folder.get("name","") if visible else "Médias en cours") if local else "Diffusion NDI")
                    owners=self.personal_owners()
                    admin=getattr(self,"grants",None) is None
                    usage={}
                    if admin:
                        for account in owners:
                            _, catalog=personal_catalog(account) if account!=owner else (directory,data)
                            folders=catalog["folders"]
                            stats=dict(images=0,videos=0,image_bytes=0,video_bytes=0,total_bytes=0,folders=len(folders))
                            for folder in folders.values():
                                for item in folder["items"]:
                                    amount=item["size"]
                                    kind="image" if Path(item["name"]).suffix.lower() in (".jpg",".jpeg",".png") else "video"
                                    stats["images" if kind=="image" else "videos"]+=1
                                    stats[kind+"_bytes"]+=amount
                                    stats["total_bytes"]+=amount
                            usage[account]=stats
                    self.reply(200,dict(owners=owners,owner=owner,folders=data["folders"],screens=screens,outputs=outputs,disk=media_available(media_disk(directory)),admin=admin,owner_usage=usage))
                    return
                folder = data["folders"][query["folder"][0]]
                item = next(i for i in folder["items"] if i["id"] == query["file"][0])
                stream = (directory / item["id"]).open("rb")
            with stream:
                self.send_response(200)
                self.send_header("Content-Type", MEDIA_TYPES[Path(item["name"]).suffix.lower()])
                self.send_header("Content-Length",str(item["size"]))
                self.send_header("Cache-Control","no-store")
                self.send_header("X-Content-Type-Options","nosniff")
                self.send_header("Content-Security-Policy","default-src 'none'; sandbox")
                self.end_headers()
                shutil.copyfileobj(stream,self.wfile,MEDIA_CHUNK)
        except PermissionError as error:
            self.reply(403,{"error":str(error)})
        except (KeyError,ValueError,StopIteration,FileNotFoundError):
            self.reply(404,{"error":"Média ou dossier indisponible."})

    def personal_upload(self, raw_query, length):
        if self.headers.get_content_type() != "application/octet-stream" or not 0 < length <= MEDIA_FILE_LIMIT:
            raise ValueError("Fichier non vide de 256 Mio maximum.")
        query = parse_qs(raw_query,max_num_fields=3)
        owner = self.personal_owner(query["owner"][0])
        folder_id = query["folder"][0]
        name = media_name(query["name"][0])
        with LOCK:
            directory,data = personal_catalog(owner)
            if folder_id not in data["folders"]:
                raise ValueError("Dossier indisponible.")
            save_personal(directory,data)
        with NamedTemporaryFile(dir=directory,delete=False) as handle:
            staged=Path(handle.name)
            checksum=sha256()
            try:
                remaining=length
                while remaining:
                    chunk=self.rfile.read(min(remaining,MEDIA_CHUNK))
                    if not chunk:
                        raise ValueError("Transfert interrompu.")
                    with MEDIA_WRITE_LOCK:
                        if len(chunk)>media_available(media_disk(directory)):
                            raise ValueError("Espace disque insuffisant.")
                        handle.write(chunk)
                    checksum.update(chunk)
                    remaining-=len(chunk)
                handle.close()
                with LOCK:
                    directory,data=personal_catalog(owner)
                    folder=data["folders"][folder_id]
                    if len(folder["items"])>=MEDIA_COUNT_LIMIT or sum(i["size"] for i in folder["items"])+length>MEDIA_TOTAL_LIMIT:
                        raise ValueError("Limite du dossier : 20 fichiers et 1 Gio.")
                    identifier=secrets.token_hex(16)
                    destination=directory / identifier
                    staged.replace(destination)
                    item=dict(id=identifier,name=name,size=length,sha256=checksum.hexdigest())
                    folder["items"].append(item)
                    try:
                        save_personal(directory,data)
                    except OSError:
                        destination.unlink(missing_ok=True)
                        raise
            finally:
                handle.close()
                staged.unlink(missing_ok=True)
        self.reply(201,item)

    def personal_change(self, data):
        owner=self.personal_owner(data.get("owner"))
        directory,catalog=personal_catalog(owner)
        folders=catalog["folders"]
        action=data.get("action")
        folder_id=data.get("folder")
        removed=[]
        if action=="ndi":
            target=data.get("screen")
            if target not in self.personal_screens():
                raise PermissionError("Écran non autorisé.")
            key,index=target.split(":",1)
            return self.change_media(key,SCREENS[key],dict(action="play",folder=MEDIA_DEFAULT_FOLDER,enabled=False,outputs=[index]))
        if action=="create":
            if len(folders)>=MEDIA_FOLDER_LIMIT:
                raise ValueError("Limite de dossiers atteinte.")
            folders[secrets.token_hex(8)]=dict(name=safe_text(data["name"],64),items=[])
        else:
            folder=folders[folder_id]
            if action=="rename":
                folder["name"]=safe_text(data["name"],64)
            elif action=="remove-folder":
                if folder_id=="general":
                    raise ValueError("Le dossier général ne peut pas être supprimé.")
                removed=folder["items"]
                del folders[folder_id]
            elif action=="timing":
                folder["timing"]=media_timing(dict(image_seconds=data["image_seconds"],video_seconds=data["video_seconds"]))
            elif action=="empty-folder":
                removed=folder["items"]
                folder["items"]=[]
            elif action=="remove-files":
                ids=data.get("files")
                if not isinstance(ids,list) or not ids or any(not isinstance(i,str) for i in ids):
                    raise ValueError("Sélection invalide.")
                removed=[i for i in folder["items"] if i["id"] in ids]
                if len(removed)!=len(set(ids)):
                    raise ValueError("Fichier indisponible.")
                folder["items"]=[i for i in folder["items"] if i["id"] not in ids]
            elif action in ("move","reorder"):
                item=next((i for i in folder["items"] if i["id"]==data.get("file")),None)
                if item is None:
                    raise ValueError("Fichier indisponible.")
                if action=="move":
                    destination=folders[data["destination"]]
                    if destination is folder:
                        raise ValueError("Choisis un autre dossier.")
                    media_config(dict(enabled=False,items=[*destination["items"],item]))
                    folder["items"].remove(item)
                    destination["items"].append(item)
                else:
                    anchor=next((i for i in folder["items"] if i["id"]==data.get("anchor")),None)
                    if anchor is None or anchor is item:
                        raise ValueError("Déplacement invalide.")
                    folder["items"].remove(item)
                    folder["items"].insert(folder["items"].index(anchor),item)
            elif action in ("remove-file","rename-file"):
                item=next((i for i in folder["items"] if i["id"]==data.get("file")),None)
                if item is None:
                    raise ValueError("Fichier indisponible.")
                if action=="remove-file":
                    folder["items"].remove(item)
                    removed=[item]
                else:
                    name=media_name(data["name"])
                    if Path(name).suffix.lower()!=Path(item["name"]).suffix.lower():
                        raise ValueError("Conserve l’extension du fichier.")
                    item["name"]=name
            elif action=="play":
                target=data.get("screen")
                if target not in self.personal_screens():
                    raise PermissionError("Écran non autorisé.")
                key,index=target.split(":",1)
                row=SCREENS[key]
                if not folder["items"]:
                    raise ValueError("Dossier vide.")
                current=media_folders(row).copy()
                if len(current)>=MEDIA_FOLDER_LIMIT or len(catalog_items(row))+len(folder["items"])>MEDIA_LIBRARY_LIMIT:
                    raise ValueError("Bibliothèque du lecteur pleine.")
                capacity=media_capacity(row)
                total=sum(i["size"] for i in folder["items"])
                if capacity is None or total>capacity["available"]:
                    raise ValueError("Espace disponible du lecteur insuffisant ou inconnu.")
                if total>media_available(media_disk(directory)):
                    raise ValueError("Espace disque de la régie insuffisant.")
                copy_id=personal_copy_prefix(owner)+secrets.token_hex(8)
                target_dir=MEDIA_ROOT / key
                target_dir.mkdir(mode=0o700,parents=True,exist_ok=True)
                copied=[]
                previous=dict(row)
                try:
                    for item in folder["items"]:
                        new={**item,"id":secrets.token_hex(16)}
                        copied.append(new)
                        shutil.copyfile(directory / item["id"],target_dir / new["id"])
                    current[copy_id]=dict(name=("Personnel · "+owner+" · "+folder["name"])[:64],items=copied,timing=folder.get("timing",{}))
                    save_media(row,current,row.get("media_folder",MEDIA_DEFAULT_FOLDER),screen_media(row)["enabled"])
                    status,result=self.change_media(key,row,dict(action="play",folder=copy_id,enabled=True,outputs=[index]))
                    if status!=200:
                        raise ValueError(result.get("error","Diffusion impossible."))
                except (OSError,ValueError,KeyError):
                    row.clear()
                    row.update(previous)
                    save()
                    for item in copied:
                        (target_dir / item["id"]).unlink(missing_ok=True)
                    raise
                return 200,result
            else:
                raise ValueError("Action inconnue.")
        save_personal(directory,catalog)
        for item in removed:
            (directory / item["id"]).unlink(missing_ok=True)
        return 200,{"ok":True}

    def upload_media(self, raw_query, length):
        if self.headers.get_content_type() != "application/octet-stream" or not 0 < length <= MEDIA_FILE_LIMIT:
            raise ValueError("Envoie un fichier non vide de 256 Mio maximum.")
        query = parse_qs(raw_query, max_num_fields=3)
        key, name = query["id"][0], media_name(query["name"][0])
        folder_id = query.get("folder", [MEDIA_DEFAULT_FOLDER])[0]
        with LOCK:
            row = SCREENS.get(key)
            if not row or not row.get("token"):
                raise ValueError("Cet écran doit être associé.")
            folder = media_folders(row).get(folder_id)
            if folder is None:
                raise ValueError("Ce dossier n’existe plus.")
            media_quota(row, folder, length)
            generation = row.get("media_generation", 0)
            folder_generation = folder.get("generation", 0)
        MEDIA_ROOT.mkdir(mode=0o700, exist_ok=True)
        if length > media_available(media_disk(MEDIA_ROOT)):
            raise ValueError(f"Ce fichier ferait dépasser le seuil de {MEDIA_DISK_PERCENT} % sur la régie.")
        with NamedTemporaryFile(dir=MEDIA_ROOT, delete=False, buffering=0) as handle:
            staged = Path(handle.name)
            checksum = sha256()
            try:
                remaining = length
                while remaining:
                    data = self.rfile.read(min(remaining, MEDIA_CHUNK))
                    if not data:
                        raise ValueError("Le transfert du fichier a été interrompu.")
                    with MEDIA_WRITE_LOCK:
                        if len(data) > media_available(media_disk(MEDIA_ROOT)):
                            raise ValueError(f"Le disque de la régie a atteint le seuil de {MEDIA_DISK_PERCENT} %.")
                        handle.write(data)
                    checksum.update(data)
                    remaining -= len(data)
                handle.close()
                with LOCK:
                    if SCREENS.get(key) is not row:
                        raise ValueError("Cet écran a été retiré pendant le transfert.")
                    if row.get("media_generation", 0) != generation:
                        raise ValueError("L’envoi a été annulé parce que les dossiers ont été vidés.")
                    folders = media_folders(row)
                    folder = folders.get(folder_id)
                    if folder is None:
                        raise ValueError("Ce dossier a été supprimé pendant le transfert.")
                    if folder.get("generation", 0) != folder_generation:
                        raise ValueError("L’envoi a été annulé parce que le dossier a été vidé.")
                    media_quota(row, folder, length)
                    identifier = secrets.token_hex(16)
                    directory = MEDIA_ROOT / key
                    directory.mkdir(mode=0o700, exist_ok=True)
                    destination = directory / identifier
                    staged.replace(destination)
                    item = dict(id=identifier, name=name, size=length, sha256=checksum.hexdigest())
                    try:
                        folders = {**folders, folder_id: {**folder, "items": [*folder["items"], item]}}
                        save_media(row, folders, row.get("media_folder", MEDIA_DEFAULT_FOLDER), screen_media(row)["enabled"])
                    except (OSError, ValueError):
                        destination.unlink(missing_ok=True)
                        raise
            finally:
                handle.close()
                staged.unlink(missing_ok=True)
        self.reply(201, item)

    def send_tv_apk(self, raw_query):
        if not getattr(self.server, "remote_dashboard", False):
            self.reply(426, {"error": "HTTPS obligatoire."})
            return
        if self.server.remote_connections.is_blocked(self.client_address[0]):
            self.reply(403, {"error": "Adresse bloquée."})
            return
        try:
            query = parse_qs(raw_query, max_num_fields=2)
            key, identifier = query["id"][0], query["job"][0]
        except (KeyError, ValueError, IndexError):
            self.reply(400, {"error": "Demande APK invalide."})
            return
        with LOCK:
            row = SCREENS.get(key, {})
            token = row.get("token")
            job = CLIENT_UPDATES.get(key, {})
            if (row.get("kind") != "android-tv" or not token
                    or not token_matches(self.headers.get("Authorization"), "Bearer " + token)
                    or not job.get("tv") or job.get("id") != identifier
                    or time.time() >= job.get("until", 0)):
                self.reply(403, {"error": "Mise à jour non autorisée ou expirée."})
                return
            meta = job["apk"]
            try:
                stream = tv_cache_path(ROOT, meta["version"], meta["abi"]).open("rb")
                if os.fstat(stream.fileno()).st_size != meta["size"]:
                    stream.close()
                    raise OSError("APK modifié")
            except OSError:
                self.reply(404, {"error": "APK indisponible."})
                return
        with stream:
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.android.package-archive")
            self.send_header("Content-Length", str(meta["size"]))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            try:
                shutil.copyfileobj(stream, self.wfile, length=MEDIA_CHUNK)
            except OSError:
                pass

    def send_media(self, raw_query, *, preview):
        if not preview and getattr(self.server, "remote_dashboard", False) and self.server.remote_connections.is_blocked(self.client_address[0]):
            self.reply(403, {"error": "Adresse bloquée."})
            return
        try:
            query = parse_qs(raw_query, max_num_fields=3)
            key, identifier = query["id"][0], query["file"][0]
        except (KeyError, ValueError):
            self.reply(400, {"error": "Fichier média invalide."})
            return
        with LOCK:
            row = SCREENS.get(key)
            token = row and row.get("token")
            allowed = token and (preview or token_matches(self.headers.get("Authorization"), "Bearer " + token))
            item = next((item for item in catalog_items(row) if item["id"] == identifier), None) if allowed else None
            try:
                stream = (MEDIA_ROOT / key / identifier).open("rb") if item else None
            except OSError:
                stream = None
        if not stream:
            self.reply(404 if allowed else 403, {"error": "Fichier média indisponible."})
            return
        with media_stream(stream, key, identifier):
            byte_range = self.headers.get("Range") if preview else None
            try:
                start, end = media_bytes_range(byte_range, item["size"])
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{item['size']}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206 if byte_range else 200)
            self.send_header("Content-Type", MEDIA_TYPES[Path(item["name"]).suffix.lower()] if preview else "application/octet-stream")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if preview:
                self.send_header("Accept-Ranges", "bytes")
            if byte_range:
                self.send_header("Content-Range", f"bytes {start}-{end}/{item['size']}")
            self.end_headers()
            try:
                stream.seek(start)
                remaining = end - start + 1
                while remaining:
                    chunk = stream.read(min(MEDIA_CHUNK, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except OSError:
                pass

    def prepare_media_export(self, data, now):
        files = data.get("files")
        if not isinstance(files, list) or not files:
            raise ValueError("Sélectionne les fichiers à télécharger.")
        catalogs = {}
        selected = {}
        for entry in files:
            key, identifier = entry["id"], entry["file"]
            if not isinstance(key, str) or not isinstance(identifier, str):
                raise ValueError("Fichier média invalide.")
            if key not in catalogs:
                row = SCREENS.get(key)
                catalogs[key] = {item["id"]: item for item in catalog_items(row)} if row and row.get("token") else {}
            item = catalogs[key].get(identifier)
            if item is None or not (MEDIA_ROOT / key / identifier).is_file():
                return 404, {"error": "Un fichier sélectionné est indisponible."}
            selected[key, identifier] = item["name"]
        for token, (deadline, _) in tuple(MEDIA_EXPORTS.items()):
            if deadline <= now:
                del MEDIA_EXPORTS[token]
        token = secrets.token_urlsafe(24)
        MEDIA_EXPORTS[token] = now + 60, selected
        return 200, {"url": "/api/media-download?token=" + token}

    def send_media_archive(self, raw_query):
        token = raw_query.removeprefix("token=")
        with LOCK:
            deadline, files = MEDIA_EXPORTS.pop(token, (0, {}))
        if time.time() >= deadline:
            self.reply(404, {"error": "Ce téléchargement a expiré. Relance-le depuis la médiathèque."})
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", 'attachment; filename="SoundLive-medias.zip"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        names = set()
        missing = []
        try:
            with ZipFile(self.wfile, "w") as archive:
                for (key, identifier), original in files.items():
                    try:
                        stream = (MEDIA_ROOT / key / identifier).open("rb")
                    except OSError:
                        missing.append(original)
                        continue
                    name = re.sub(r'[<>:"|?*]', "_", original)
                    stem, suffix = Path(name).stem, Path(name).suffix
                    serial = 2
                    while name.casefold() in names:
                        name = f"{stem} ({serial}){suffix}"
                        serial += 1
                    names.add(name.casefold())
                    with media_stream(stream, key, identifier), archive.open(name, "w") as target:
                        shutil.copyfileobj(stream, target, MEDIA_CHUNK)
                if missing:
                    archive.writestr("Fichiers indisponibles.txt", "\n".join(missing) + "\n")
        except OSError:
            pass

    def change_media(self, key, row, data):
        folders = media_folders(row).copy()
        active = row.get("media_folder", MEDIA_DEFAULT_FOLDER)
        enabled = screen_media(row)["enabled"]
        action = data.get("action", "play" if "enabled" in data else "remove-file")
        folder_id = data.get("folder", active)
        if not isinstance(folder_id, str) or folder_id not in folders:
            raise ValueError("Ce dossier n’existe plus.")
        folder = folders[folder_id]
        removed = []
        extra_media, extra_outputs = extra_media_folders(row, folders), None
        resume_primary = False
        if action in ("create", "rename"):
            name = safe_text(data["name"], 64)
            if not name.isprintable():
                raise ValueError("Nom de dossier invalide.")
            if any(entry["name"].casefold() == name.casefold() for identifier, entry in folders.items()
                   if action == "create" or identifier != folder_id):
                raise ValueError("Un dossier porte déjà ce nom.")
            if action == "create":
                if len(folders) >= MEDIA_FOLDER_LIMIT:
                    raise ValueError("Ce lecteur a atteint la limite de 32 dossiers.")
                folder_id = secrets.token_hex(8)
                folder = dict(items=[])
            folders[folder_id] = {**folder, "name": name}
        elif action == "empty-all":
            removed = catalog_items(row)
            folders = {identifier: {**entry, "items": []} for identifier, entry in folders.items()}
            enabled = False
        elif action == "empty-folder":
            removed = folder["items"]
            folders[folder_id] = {**folder, "items": [], "generation": folder.get("generation", 0) + 1}
        elif action == "remove-folder":
            if folder_id == MEDIA_DEFAULT_FOLDER:
                raise ValueError("Le dossier par défaut peut être renommé.")
            removed = folder["items"]
            del folders[folder_id]
            if folder_id == active:
                active, enabled = MEDIA_DEFAULT_FOLDER, False
        elif action == "timing":
            timing = media_timing(dict(image_seconds=data["image_seconds"], video_seconds=data["video_seconds"]))
            folders[folder_id] = {**folder, "timing": timing}
        elif action == "play":
            playing = data["enabled"]
            if type(playing) is not bool:
                raise ValueError("Mode de lecture locale invalide.")
            targets = data.get("outputs", ["0"])
            if (not isinstance(targets, list) or not targets or len(targets) > 8
                    or any(index not in tuple(map(str, range(8))) for index in targets)):
                raise ValueError("Sélection de sorties vidéo invalide.")
            targets = set(targets)
            if playing and not folder["items"]:
                raise ValueError("Ajoute d’abord une image ou une vidéo à ce dossier.")
            secondary = targets - {"0"}
            if secondary:
                report = row.get("report", {})
                available = {o["id"] for o in report.get("outputs", [])}
                if playing and (not secondary <= available or release_number(report.get("client_release")) < (1, 4, 118)):
                    raise ValueError("Mets à jour le lecteur et vérifie que les écrans sélectionnés sont connectés.")
                extra_outputs = dict(row.get("extra_outputs") or {})
                for index in secondary:
                    settings = dict(extra_outputs.get(index) or {})
                    if playing:
                        extra_media[index] = folder_id
                        settings.setdefault("mode", "independent")
                        settings.setdefault("source", "")
                        settings["enabled"] = True
                    else:
                        extra_media.pop(index, None)
                        if settings.get("mode") != "same" and not settings.get("source"):
                            settings["enabled"] = False
                    extra_outputs[index] = settings
            if "0" in targets:
                enabled = playing
                if playing:
                    active = folder_id
                    resume_primary = True
        elif action == "remove-files":
            files = data.get("files")
            if not isinstance(files, list) or not files or any(not isinstance(value, str) for value in files):
                raise ValueError("Sélection de fichiers invalide.")
            identifiers = set(files)
            removed = [item for item in folder["items"] if item["id"] in identifiers]
            if len(removed) != len(identifiers):
                return 409, {"error": "Le contenu du dossier a changé. Réessaie avec la liste à jour."}
            folders[folder_id] = {**folder, "items": [item for item in folder["items"] if item["id"] not in identifiers]}
        elif action == "reorder":
            source, _, item = media_location(folders, data["file"])
            destination, _, anchor = media_location(folders, data["anchor"])
            after = data.get("after")
            if source != folder_id or destination != folder_id or item == anchor or type(after) is not bool:
                raise ValueError("Déplacement invalide dans ce dossier.")
            items = [current for current in folder["items"] if current["id"] != item["id"]]
            items.insert(items.index(anchor) + after, item)
            folders[folder_id] = {**folder, "items": items}
        elif action in ("remove-file", "move", "order"):
            source, index, item = media_location(folders, data["file"])
            if action == "move" and data.get("source_folder", source) != source:
                return 409, {"error": "Le fichier a changé de dossier. Réessaie avec la liste à jour."}
            original = folders[source]
            items = list(original["items"])
            if action == "order":
                delta = data["delta"]
                if type(delta) is not int or delta not in (-1, 1) or not 0 <= index + delta < len(items):
                    raise ValueError("Ce fichier est déjà au bord de la liste.")
                items[index], items[index + delta] = items[index + delta], items[index]
            elif action == "remove-file":
                removed = [items.pop(index)]
            elif source != folder_id:
                candidate = [*folder["items"], items.pop(index)]
                media_config(dict(enabled=False, items=candidate))
                folders[folder_id] = {**folder, "items": candidate}
            folders[source] = {**original, "items": items}
        else:
            raise ValueError("Action média inconnue.")
        save_media(row, folders, active, enabled, resume=resume_primary,
                   empty=action == "empty-all", extra_media=extra_media, extra_outputs=extra_outputs)
        for item in removed:
            try:
                (MEDIA_ROOT / key / item["id"]).unlink(missing_ok=True)
            except OSError as error:
                print(error, flush=True)
        return 200, {"media": screen_media(row), "folder": folder_id}

    def apply(self, path, data):
        now = time.time()
        if path == "/api/group-waiting-qr":
            if getattr(self, "grants", None) is not None:
                return 403, {"error": "Administration uniquement."}
            ids, enabled = data.get("ids"), data.get("enabled")
            if (not isinstance(ids, list) or not ids or len(ids) > 500
                    or any(not isinstance(key, str) for key in ids)
                    or "enabled" not in data or (enabled is not None and type(enabled) is not bool)):
                raise ValueError("Sélection ou réglage QR code invalide.")
            selected = physical_selection(ids)
            if any(not row.get("token") for row in selected.values()):
                raise ValueError("Lecteur non associé.")
            for (key, index), row in selected.items():
                overrides = row.setdefault("waiting_qr_outputs", {})
                if enabled is None:
                    overrides.pop(index, None)
                else:
                    overrides[index] = enabled
            save()
            return 200, {"count": len(selected)}
        if path == "/api/identify":
            enabled = data.get("enabled")
            if type(enabled) is not bool:
                raise ValueError("Indique si l’identification doit être affichée.")
            if "ids" in data:
                ids = data["ids"]
                if not isinstance(ids, list) or len(ids) > 500 or any(
                        not isinstance(key, str) or key not in SCREENS or
                        not SCREENS[key].get("token") for key in ids):
                    raise ValueError("La sélection doit contenir uniquement des écrans associés.")
                targets = [SCREENS[key] for key in dict.fromkeys(ids)]
            elif "id" in data:
                key = data["id"]
                row = SCREENS.get(key) if isinstance(key, str) else None
                if not row or not row.get("token"):
                    return 404, {"error": "Écran associé introuvable."}
                targets = [row]
            else:
                targets = [row for row in SCREENS.values() if row.get("token")]
            for row in targets:
                if enabled:
                    row["identify"] = True
                else:
                    row.pop("identify", None)
            if targets:
                save()
            return 200, {"count": len(targets)}
        if path == "/api/screen-order":
            return order_screens(data)
        if path == "/api/media-export":
            return self.prepare_media_export(data, now)
        if path == "/api/preview":
            return request_preview(data, now)
        if path in ("/api/group", "/api/client-updates", "/api/os-updates", "/api/screen-groups"):
            return batch(path, data, now)
        if path == "/api/pair":
            key = secrets.token_hex(8)
            code = secrets.token_urlsafe(9)
            # The installers can interpret positional values beginning with "-" as options.
            while code.startswith("-"):
                code = secrets.token_urlsafe(9)
            kind = data.get("kind")
            if kind is not None and kind not in DEVICE_KINDS:
                raise ValueError("Choisis Raspberry Pi, Ubuntu, Windows ou Android TV.")
            reader_mode = data.get("reader_mode")
            if reader_mode not in (None,"av","audio") or reader_mode == "audio" and kind != "pi":
                raise ValueError("Le mode audio sans écran nécessite un Raspberry Pi.")
            fingerprint = data.get("installation_fingerprint")
            exchange_ssh = bool(reader_mode!="audio" and fingerprint and kind in ("pi", "ubuntu") and data.get("exchange_ssh") is True)
            if exchange_ssh:
                code = SSH_PAIRING_PREFIX + code
            SCREENS[key] = dict(name=safe_text(data["name"]), kind=kind, pairing=code,
                                pairing_until=now + 900, exchange_ssh=exchange_ssh)
            if reader_mode is not None:
                SCREENS[key]["reader_mode"] = reader_mode
            network = data.get("installation_network")
            if isinstance(network, dict):
                fields = ("installation", "regie", "hostname", "address", "ssid", "ethernet", "wifi_interface", "gateway", "dns", "dns2", "wifi")
                settings = {field: network[field] for field in fields
                            if isinstance(network.get(field), str) and len(network[field]) <= 128
                            and not any(ord(char) < 32 for char in network[field])}
                if settings.get("wifi") == "inline":
                    settings["wifi"] = "prompt"
                if settings.get("installation") in ("static", "basic"):
                    SCREENS[key]["installation_network"] = settings
            if fingerprint:
                SCREENS[key]["installation_fingerprint"] = fingerprint
            save()
            return 200, {"code": code, "installation_fingerprint": fingerprint}
        if path == "/api/enroll":
            return enroll_reader(data, now)

        key = data.get("id")
        if not isinstance(key, str) or key not in SCREENS:
            return 404, {"error": "Écran inconnu.", "code": "screen_unknown"}
        row = SCREENS[key]
        if path in ("/api/poll", "/api/client-package", "/api/preview-result"):
            token = row.get("token")
            if not token or not token_matches(self.headers.get("Authorization"), "Bearer " + token):
                return 403, {"error": "Réassocie le récepteur depuis le tableau.", "code": "association_invalid"}
            if path == "/api/preview-result":
                return finish_preview(key, data, now)
            if path == "/api/client-package":
                job = CLIENT_UPDATES.get(key)
                nonce = data.get("nonce")
                if not isinstance(nonce, str) or not SAFE_ID.fullmatch(nonce):
                    raise ValueError("Identifiant de vérification invalide.")
                if not job or job.get("tv") or data.get("job") != job["id"] or now >= job["until"]:
                    return 409, {"error": "Cette mise à jour n’est plus disponible."}
                return 200, dict(device=key, job=job["id"], nonce=nonce,
                                 files=job["files"], version=job["version"])
            sources = data.get("sources", [])
            if not isinstance(sources, list):
                raise ValueError("Liste de sources invalide.")
            boot = safe_text(data["boot"])
            state = data.get("state")
            if state not in ("Lecture", "En attente", "Arrêté", "Démarrage"):
                raise ValueError("État invalide.")
            if data.get("check") is True:
                return 200, dict(options=row["options"])
            diagnostics = diagnostic_report(data.get("diagnostic"))
            kind = data.get("kind")
            if kind not in DEVICE_KINDS:
                serial = row.get("serial", "")
                kind = "ubuntu" if serial.startswith("pc-") else "pi"
            row["kind"] = row.get("kind") or kind
            test = LATENCY_TESTS.get(key)
            if test and now >= test["until"]:
                LATENCY_TESTS.pop(key)
                test = None
            answered = data.get("latency_test")
            test_result = None
            if test and isinstance(answered, dict) and answered.get("id") == test["id"]:
                test_result = dict(id=test["id"], ms=bounded_number(answered.get("ms"), 10000))
                LATENCY_TESTS.pop(key)
                test = None
            local_accepted = None
            if row.get("kind") == "android-tv" and data.get("local_options") is not None:
                local_accepted = apply_tv_local(row, data, now)
            previous = row.get("report", {})
            if test_result is None and not test and previous.get("boot") == boot:
                test_result = previous.get("latency_test")
            job = CLIENT_UPDATES.get(key)
            result = data.get("update_result")
            if (isinstance(result, dict) and job and result.get("id") == job["id"]
                    and result.get("state") in ("installing", "updated", "failed")):
                result = dict(id=job["id"], state=result["state"], message=str(result.get("message", ""))[:240])
            else:
                result = None
            version = data.get("client_version")
            version = version if isinstance(version, str) and SAFE_ID.fullmatch(version) else None
            release = data.get("client_release")
            release = release if release_number(release) else None
            tv_abi = data.get("tv_update_abi") if row.get("kind") == "android-tv" else None
            if tv_abi not in TV_ABIS:
                tv_abi = "unknown" if row.get("kind") == "android-tv" else None
            tv_supported = tv_abi in TV_ABIS and data.get("tv_update_supported") is True
            can_update = data.get("can_update") is True and version is not None and row.get("kind") != "android-tv"
            update_issue = data.get("update_issue")
            update_issue = update_issue if not can_update and update_issue in CLIENT_UPDATE_ISSUES else None
            update_target = data.get("update_target")
            update_target = update_target if isinstance(update_target, str) and update_target in ENGINE_ASSETS else None
            active_source = data.get("active_source")
            active_source = active_source[:256] if state == "Lecture" and isinstance(active_source, str) else None
            active_media = active_source if data.get("local_video") is True else None
            if active_media:
                active_source = None
            orientation_status = data.get("orientation_status")
            if isinstance(orientation_status, dict) and orientation_status.get("value") in ORIENTATIONS:
                orientation_status = dict(value=orientation_status["value"],
                                          error=str(orientation_status.get("error") or "")[:240])
            else:
                orientation_status = None
            cached_media = data.get("media_status")
            if isinstance(cached_media, dict):
                revision = cached_media.get("revision")
                disk = cached_media.get("disk")
                if (not isinstance(disk, dict) or any(type(disk.get(k)) is not int or disk[k] < 0
                        for k in ("total", "used", "free")) or disk["total"] <= 0 or disk["used"] + disk["free"] > disk["total"]):
                    disk = None
                cached = cached_media.get("cached")
                cached = [i for i in cached[:MEDIA_LIBRARY_LIMIT] if isinstance(i, str)
                          and re.fullmatch(r"[a-f0-9]{32}", i)] if isinstance(cached, list) else []
                transfer = cached_media.get("transfer")
                if (not isinstance(transfer, dict) or not isinstance(transfer.get("id"), str)
                        or not re.fullmatch(r"[a-f0-9]{32}", transfer["id"])
                        or type(transfer.get("received")) is not int or not 0 <= transfer["received"] <= MEDIA_FILE_LIMIT):
                    transfer = None
                else:
                    transfer = dict(id=transfer["id"], received=transfer["received"])
                cached_media = dict(
                    revision=revision if isinstance(revision, str) and SAFE_ID.fullmatch(revision) else None,
                    error=str(cached_media.get("error") or "")[:240],
                    local=cached_media.get("local") is True,
                    disk=disk, cached=cached, transfer=transfer,
                )
            else:
                cached_media = None
            identification = data.get("identification")
            if isinstance(identification, dict):
                identification = dict(visible=identification.get("visible") is True,
                                      error=str(identification.get("error") or "")[:240])
            else:
                identification = None
            os_capability = data.get("os_capability")
            if os_capability not in ("ready", "setup_required", "key_required") or row["kind"] in ("windows", "android-tv"):
                os_capability = "unsupported"
            outputs = []
            if row.get("kind") in DEVICE_KINDS and isinstance(data.get("outputs"), list):
                for output in data["outputs"][:1 if row.get("kind") == "android-tv" else 8]:
                    if (isinstance(output, dict) and output.get("id") in tuple(map(str, range(8)))
                            and all(type(output.get(k)) is int and 0 < output[k] <= 16384 for k in ("width", "height"))
                            and not any(o["id"] == output["id"] for o in outputs)):
                        outputs.append(dict(id=output["id"], width=output["width"], height=output["height"],
                                            playing=output.get("playing") is True, local=output.get("local") is True,
                                            media_error=str(output.get("media_error") or "")[:240],
                                            active_media=str(output.get("active_media") or "")[:256] if output.get("local") is True else "",
                                            model=output["model"][:160] if isinstance(output.get("model"), str) else "",
                                            connector=output["connector"][:128] if isinstance(output.get("connector"), str) else "",
                                            **{k: output[k] for k in ("resolution_width", "resolution_height")
                                               if type(output.get(k)) is int and 0 < output[k] <= 32768}))
            audio_devices = data.get("audio_devices")
            audio_devices = [dict(id=d["id"], label=str(d.get("label", d["id"]))[:200]) for d in audio_devices[:32]
                             if isinstance(d, dict) and isinstance(d.get("id"), str) and 0 < len(d["id"]) <= 256
                             and not any(ord(c) < 32 for c in d["id"])] if isinstance(audio_devices, list) else []
            outputs_reported = isinstance(data.get("outputs"), list)
            known = sorted(set(physical_outputs(row)) | {o["id"] for o in outputs}, key=int)
            changed_outputs = known != row.get("known_outputs")
            row["known_outputs"] = known
            audio_supported=row["kind"] in ("pi","ubuntu") and data.get("audio_supported") is True
            audio_headless=row["kind"] in ("pi","ubuntu") and data.get("audio_headless") is True
            if audio_headless and row.get("reader_mode") != "audio":
                row["reader_mode"] = "audio"
                changed_outputs = True
            audio_engine=row["kind"] in ("pi","ubuntu") and data.get("audio_engine") is True
            music=audio_device_list(data["music_audio_devices"]) if "music_audio_devices" in data else audio_devices
            row["report"] = dict(transport=self.connection_transport(), audio_devices=audio_devices, outputs=outputs, outputs_reported=outputs_reported, seen=now, ip=self.client_address[0], state=state, boot=boot,
                                 audio_supported=audio_supported,audio_headless=audio_headless,audio_engine=audio_engine,music_audio_devices=music,audio_status=audio_report(data.get("audio_status")) if audio_supported or audio_headless or audio_engine else {},
                                 os_capability=os_capability,
                                 os_health=os_update_report(data.get("os_health")),
                                 identification=identification,
                                 active_source=active_source,
                                 active_media=active_media,
                                 sources=[s[:256] for s in sources[:32] if isinstance(s, str)],
                                 error=str(data.get("error", ""))[:240],
                                 can_poweroff=data.get("can_poweroff") is True,
                                 can_reboot=data.get("can_reboot") is not False,
                                 diagnostic=diagnostics, latency_test=test_result,
                                 display=display_report(data.get("display")),
                                 orientation_status=orientation_status,
                                 media_status=cached_media,
                                 display_capture=data.get("display_capture") is True
                                 if "display_capture" in data else None,
                                 capture_needs_consent=data.get("capture_needs_consent") is True,
                                 display_preview_kind="player" if data.get("display_preview_kind") == "player" else "monitor",
                                 display_preview_error=str(data.get("display_preview_error") or "")[:240],
                                 can_update=can_update, client_version=version, client_release=release,
                                 return_supported=data.get("return_supported") is True,
                                 return_client="return_supported" in data,
                                 tv_abi=tv_abi, tv_update_supported=tv_supported,
                                 tv_silent_install=tv_supported and data.get("tv_silent_install") is True,
                                 tv_device_owner=tv_supported and data.get("tv_device_owner") is True,
                                 tv_restart_allowed=data.get("tv_restart_allowed") is True if tv_supported else None,
                                 tv_restart_status=str(data.get("tv_restart_status") or "")[:160] if tv_supported else "",
                                 tv_media_supported=row.get("kind") == "android-tv" and data.get("tv_media_supported") is True,
                                 update_issue=update_issue,
                                 update_target=update_target, update_has_engine=data.get("update_has_engine") is True,
                                 update_result=result,
                                 latency_ms=bounded_number(data.get("latency_ms"), 10000))
            if changed_outputs:
                save()
            os_job = os_poll(row, data, boot, now) if os_capability != "unsupported" else None
            maintaining = os_busy(row, now)
            power = row.get("power", {})
            pending = not maintaining and power.get("boot") == boot and now - power.get("time", 0) < POWER_REQUEST_AGE
            operation = power.get("operation") if pending else None
            availability = update_availability(row["report"], now, UPDATE_KEY.is_file())
            recommendation = dict(version=TV_RELEASE if row.get("kind") == "android-tv" else CLIENT_VERSION, state=availability)
            tv_update = None
            if tv_supported and job and job.get("tv") and not result and now < job["until"]:
                tv_update = dict(id=job["id"], **job["apk"])
            preview_prune(now)
            preview = next((dict(id=item["id"], source=item["source"], screen=item["screen"],
                                 automatic=item["automatic"], output=item.get("output", "0"), high=item.get("high", False)) for item in PREVIEWS.values()
                            if item["reader"] == key and item["state"] == "pending"), None)
            playback_options, playback_extra, playback_media, playback_extra_media, return_path = CALIBRATION_MIRE.playback(
                SCREENS, key, row, now, screen_media(row), extra_media_configs(row))
            if return_path is None and (playback_options.get("source")=="SoundLive-Retour" or any(v.get("source")=="SoundLive-Retour" for v in playback_extra.values())):
                with RETURN_LOCK:
                    return_path = "/retour-ecran/"+return_read()["display"]
            return 200, dict(options=playback_options, version=row["version"], return_path=return_path,
                             tv_mode=row.get("tv_mode", "hybrid") if row.get("kind") == "android-tv" else None,
                             local_accepted=local_accepted, audio_routes=row.get("audio_routes", {}), extra_outputs=playback_extra, identify=row.get("identify") is True,
                             audio=audio_for_reader(row) if audio_supported or audio_headless or audio_engine else None,
                             media=playback_media, extra_media=playback_extra_media,
                             media_catalog=catalog_items(row), media_revision=media_revision(playback_media),
                             preview_request=preview,
                             output_groups=row.get("output_groups", {}),
                             waiting=dict(name=row["name"], group=row.get("group"), output_names=row.get("output_names", {}),
                                          **self.waiting_qr_payload(row)),
                             reader_update=recommendation, os_job=os_job, tv_update=tv_update,
                             reboot=power["id"] if operation == "reboot" else None,
                             poweroff=power["id"] if operation == "poweroff" else None,
                             latency_test=test["id"] if test else None,
                             client_update=job["id"] if can_update and not maintaining and job and result is None
                             and now < job["until"] else None)
        if path == "/api/reader-waiting-qr":
            if getattr(self, "grants", None) is not None:
                return 403, {"error": "Administration uniquement."}
            index, enabled = data.get("output"), data.get("enabled")
            if enabled is not None and type(enabled) is not bool:
                raise ValueError("Réglage QR code invalide.")
            if index is not None and index not in physical_outputs(row):
                raise ValueError("Écran inconnu.")
            if index is None:
                if enabled is None:
                    row.pop("waiting_qr_reader", None)
                else:
                    row["waiting_qr_reader"] = enabled
            else:
                overrides = row.setdefault("waiting_qr_outputs", {})
                if enabled is None:
                    overrides.pop(index, None)
                else:
                    overrides[index] = enabled
            save()
            return 200, {"ok": True}
        if path == "/api/rename":
            name = safe_text(data.get("name"))
            names = data.get("output_names", {})
            if not isinstance(names, dict) or any(index not in physical_outputs(row) for index in names):
                raise ValueError("Écran inconnu.")
            updated = dict(row.get("output_names", {}))
            for index, value in names.items():
                if not isinstance(value, str) or len(value) > 80:
                    raise ValueError("Nom d’écran invalide.")
                if value.strip():
                    updated[index] = safe_text(value)
                else:
                    updated.pop(index, None)
            previous = row["name"], row.get("output_names")
            row["name"], row["output_names"] = name, updated
            try:
                save()
            except OSError:
                row["name"] = previous[0]
                if previous[1] is None:
                    row.pop("output_names", None)
                else:
                    row["output_names"] = previous[1]
                raise
            return 200, {"name": name, "output_names": updated}
        if path == "/api/remove":
            remove_screens({key: row})
            return 200, {"ok": True}
        elif path == "/api/audio-route" and row.get("token"):
            index, target = data.get("output"), data.get("target")
            report = row.get("report", {})
            if index not in ("0", *(o["id"] for o in report.get("outputs", []))):
                raise ValueError("Sortie écran inconnue.")
            if not isinstance(target, str) or (target and not any(d["id"] == target for d in report.get("audio_devices", []))):
                raise ValueError("Sortie audio indisponible.")
            previous = row.get("audio_routes", {})
            row["audio_routes"] = {**previous, index: target}
            try:
                save()
            except OSError:
                row["audio_routes"] = previous
                raise
            return 200, {"ok": True}
        elif path == "/api/extra-output" and row.get("token"):
            report = row.get("report", {})
            outputs = report.get("outputs", [])
            index = data.get("output")
            if (now - report.get("seen", 0) >= ONLINE_AGE or len(outputs) < 2
                    or index == "0" or not any(o["id"] == index for o in outputs)):
                return 409, {"error": "Sortie secondaire indisponible."}
            enabled, mode, source = data.get("enabled"), data.get("mode"), data.get("source", "")
            if type(enabled) is not bool or mode not in ("same", "independent"):
                raise ValueError("Mode de sortie invalide.")
            if not isinstance(source, str) or len(source) > 256 or any(ord(c) < 32 for c in source):
                raise ValueError("Source NDI invalide.")
            if enabled and mode == "independent" and not source.strip() and index not in extra_media_folders(row):
                raise ValueError("Sélectionne une source NDI.")
            if enabled and (source=="SoundLive-Retour" or (mode=="same" and row["options"].get("source")=="SoundLive-Retour")) and not report.get("return_supported"):
                raise ValueError("Mets à jour le lecteur et installe Chromium, Chrome ou Edge pour afficher le retour.")
            bandwidth = data.get("bandwidth", row["options"]["bandwidth"])
            volume, muted = data.get("volume", 0), data.get("muted", True)
            if bandwidth not in ("0", "1") or type(volume) is not int or not 0 <= volume <= 100 or type(muted) is not bool:
                raise ValueError("Réglages de qualité ou de son invalides.")
            orientation = data.get("orientation", "landscape")
            if orientation not in ORIENTATIONS:
                raise ValueError("Orientation invalide.")
            previous = row.get("extra_outputs", {})
            row["extra_outputs"] = {**previous, index: dict(enabled=enabled, mode=mode, source=source.strip(),
                                                            bandwidth=bandwidth, volume=volume, muted=muted, orientation=orientation)}
            try:
                save()
            except OSError:
                row["extra_outputs"] = previous
                raise
            return 200, {"ok": True}
        elif path == "/api/media-settings" and row.get("token"):
            return self.change_media(key, row, data)
        elif path == "/api/latency":
            report = row.get("report", {})
            if now - report.get("seen", 0) >= ONLINE_AGE:
                return 409, {"error": "Le récepteur est hors ligne."}
            if report.get("diagnostic") is None:
                return 409, {"error": "Mets à jour le récepteur pour tester sa connexion."}
            test = LATENCY_TESTS.get(key)
            if not test or now >= test["until"]:
                test = dict(id=secrets.token_hex(8), until=now + LATENCY_TEST_AGE)
                LATENCY_TESTS[key] = test
            return 200, {"id": test["id"]}
        elif path == "/api/resolution-limit" and "options" in row:
            if not RESOLUTION_CONTROLS_ENABLED:
                return 409, {"error": "Les réglages de résolution sont temporairement désactivés."}
            limit = data["limit"]
            if limit is not None and limit not in RESOLUTIONS:
                raise ValueError("Résolution maximale invalide.")
            previous = row.get("resolution_limit")
            row["resolution_limit"] = limit
            try:
                save()
            except OSError:
                row["resolution_limit"] = previous
                raise
            return 200, {"ok": True}
        elif path == "/api/tv-mode" and row.get("kind") == "android-tv" and "options" in row:
            if getattr(self,"grants",None) is not None:
                return 403, {"error":"Administration uniquement."}
            mode = data.get("mode")
            if mode not in ("hybrid","locked"):
                raise ValueError("Mode Android TV invalide.")
            previous = row.get("tv_mode","hybrid"), row["version"]
            row.update(tv_mode=mode, version=row["version"]+1)
            try:
                save()
            except OSError:
                row["tv_mode"],row["version"]=previous
                raise
            return 200, {"ok":True}
        elif path == "/api/update" and "options" in row:
            if data.get("version") != row["version"]:
                return 409, {"error": "Réglages modifiés entre-temps. Recharge la page."}
            incoming = data["options"]
            settings = options({"orientation": row["options"].get("orientation", "landscape"), **incoming})
            if settings["source"]=="SoundLive-Retour" and settings["enabled"] and not row.get("report",{}).get("return_supported"):
                raise ValueError("Mets à jour le lecteur et installe Chromium, Chrome ou Edge pour afficher le retour.")
            error = resolution_rejection(row, settings, now, data.get("resolution"))
            if error:
                return 409, {"error": error}
            previous = row["options"], row["version"]
            row.update(options=settings, version=row["version"] + 1)
            try:
                save()
            except OSError:
                row["options"], row["version"] = previous
                raise
            return 200, {"ok": True}
        elif path in ("/api/reboot", "/api/poweroff"):
            operation = "poweroff" if path == "/api/poweroff" else "reboot"
            state = queue_power(row, operation, now)
            if state == "offline":
                return 409, {"error": "Le récepteur est hors ligne."}
            if state == "unsupported":
                return 409, {"error": "Cette commande n’est pas prise en charge par le lecteur."}
            if state == "maintenance":
                return 409, {"error": "Une mise à jour système est en cours sur le lecteur."}
        else:
            return 400, {"error": "Action indisponible."}
        save()
        return 200, {"ok": True}

class Regie:
    def __init__(self, port=8765, publication_status=None, network_control=None):
        self.remote_url = None
        self.connections = None
        self.server = ThreadingHTTPServer(("0.0.0.0", port), Request)
        self.server.receiver_port = self.server.server_port
        self.server.accounts_path = REMOTE_ACCESS / "utilisateurs.json"
        self.server.auth_lock = threading.Lock()
        self.server.accounts = RemoteDashboard.accounts.__get__(self.server)
        self.server.public_accounts = RemoteDashboard.public_accounts.__get__(self.server)
        self.server.edit_accounts = RemoteDashboard.edit_accounts.__get__(self.server)
        self.server.terminals = Terminals()
        self.server.os_update_check = OsUpdateCheck()
        self.server.network_control = network_control
        self.server.interface_traffic = InterfaceTraffic()
        self.server.publication_status = publication_status or PublicationStatus(
            ROOT / "source-publications.json", SOFTWARE_VERSION)
        self.local_url = f"http://127.0.0.1:{self.server.server_port}"
        self.remote = None
        self.acme_renewal = None
        self.tv_cache_stop = threading.Event()

    def sync_tv_cache(self):
        # Never discard a verified cached APK when Internet is absent.
        while not self.tv_cache_stop.is_set():
            try:
                cached = tv_cached(ROOT)
                with LOCK:
                    TV_APKS.clear()
                    TV_APKS.update(cached)
                if len(cached) < len(TV_ABIS):
                    cached = cache_tv_release(ROOT)
                    with LOCK:
                        TV_APKS.update(cached)
                if len(cached) == len(TV_ABIS):
                    return
            except (OSError, ValueError, TypeError) as error:
                LOGGER.info("APK TV non récupéré : %s", error)
            if self.tv_cache_stop.wait(300):
                return

    def start(self, remote_enabled=False, transport_address=None):
        setup_regie_log()
        LOGGER.info("Démarrage de la régie")
        try:
            with LOCK:
                screens = json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {}
                for row in screens.values():
                    for field in ("report", "reboot", "power"):
                        row.pop(field, None)
                    if "options" in row:
                        row["options"].setdefault("orientation", "landscape")
                SCREENS.clear()
                SCREENS.update(screens)
                SCREEN_ORDER.update(load_screen_order())
                MEDIA_EXPORTS.clear()
                CLIENT_UPDATES.clear()
                LATENCY_TESTS.clear()
                PREVIEWS.clear()
            address = None
            if not remote_enabled:
                settings_path = REMOTE_ACCESS / "acces.json"
                settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.is_file() else {}
                addresses = [row["ip"] for row in local_addresses() if is_local_ip(row["ip"])]
                address = transport_address if transport_address in addresses else settings.get("ip")
                if address not in addresses:
                    address = next(iter(addresses), None)
                if address:
                    prepare_access(REMOTE_ACCESS, address)
            if remote_enabled or address:
                self.connections = RemoteConnections(REMOTE_ACCESS / "adresses-bloquees.json")
                self.remote = RemoteDashboard(REMOTE_ACCESS, Request, self.server.server_port)
                self.remote.web_enabled = remote_enabled
                self.server.tls_listener = self.remote
                self.remote.tls_listener = self.remote
                self.remote.interface_traffic = self.server.interface_traffic
                self.remote.terminals = self.server.terminals
                self.remote.os_update_check = self.server.os_update_check
                self.remote.network_control = self.server.network_control
                public_address = self.remote.certificate_name or self.remote.server_address[0]
                if remote_enabled:
                    self.server.waiting_qr = self.remote.waiting_qr = waiting_access(public_address, self.remote.server_port)
                    formatted = f"[{public_address}]" if ":" in public_address else public_address
                    self.remote_url = f"https://{formatted}:{self.remote.server_port}"
                self.server.remote_connections = self.remote.remote_connections = self.connections
                self.server.auth_lock = self.remote.auth_lock
                self.remote.publication_status = self.server.publication_status
        except BaseException:
            LOGGER.error("Échec du démarrage de la régie")
            self.server.terminals.close()
            if self.remote is not None:
                self.remote.server_close()
            self.server.server_close()
            raise
        if self.remote is not None:
            threading.Thread(target=self.remote.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()
            if get_config(REMOTE_ACCESS):
                self.acme_renewal = RenewalService(REMOTE_ACCESS)
                self.acme_renewal.start()
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()
        threading.Thread(target=self.sync_tv_cache, daemon=True, name="soundlive-tv-cache").start()
        LOGGER.info("Régie démarrée — accès distant %s", "activé" if self.remote_url else "désactivé")

    def close(self):
        self.tv_cache_stop.set()
        LOGGER.info("Arrêt de la régie en cours")
        if self.acme_renewal is not None:
            self.acme_renewal.stop()
        self.server.terminals.close()
        for server in (self.remote, self.server):
            if server is not None:
                server.shutdown()
                server.server_close()
        LOGGER.info("Régie arrêtée")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    setup = parser.add_mutually_exclusive_group()
    setup.add_argument("--creer-agent-emetteur", metavar="PC")
    setup.add_argument("--retirer-agent-emetteur", metavar="PC")
    setup.add_argument("--preparer-mises-a-jour", action="store_true",
                       help="créer ou réexporter la clé publique des mises à jour")
    setup.add_argument("--tester-mises-a-jour", action="store_true",
                       help="tester la signature de la régie avec sa clé privée existante")
    setup.add_argument("--preparer-installations", action="store_true",
                       help="préparer les clés publiques récupérées par les installateurs lecteurs")
    setup.add_argument("--activer-acces-distant", metavar="IP",
                       help="préparer l’accès HTTPS sur l’IPv4 du PC de régie")
    setup.add_argument("--desactiver-acces-distant", action="store_true",
                       help="désactiver l’accès HTTPS au prochain démarrage")
    setup.add_argument("--configurer-certificat-acme", nargs=3,
                       metavar=("DNS_OU_IP_PUBLIQUE", "FULLCHAIN_PEM", "CLE_PRIVEE_PEM"),
                       help="utiliser des fichiers PEM renouvelés par un client ACME externe")
    setup.add_argument("--retirer-certificat-acme", action="store_true",
                       help="revenir au certificat HTTPS local à la prochaine ouverture")
    args = parser.parse_args()
    if args.creer_agent_emetteur:
        print(emitter_key_change(args.creer_agent_emetteur))
        return
    if args.retirer_agent_emetteur:
        emitter_key_change(args.retirer_agent_emetteur,True)
        return
    if args.configurer_certificat_acme:
        try:
            identifier = configure_certificate(REMOTE_ACCESS, *args.configurer_certificat_acme)
            disable_automatic(REMOTE_ACCESS)
        except (OSError, ValueError) as error:
            sys.exit(f"Certificat ACME non configuré : {error}")
        print(f"Certificat externe configuré pour {identifier}. Le port HTTPS reste {REMOTE_PORT}.")
        print("Redémarre la régie une fois ; les renouvellements PEM seront ensuite chargés automatiquement.")
        return
    if args.retirer_certificat_acme:
        disable_certificate(REMOTE_ACCESS)
        disable_automatic(REMOTE_ACCESS)
        print("Retour au certificat local au prochain démarrage de la régie.")
        return
    if args.activer_acces_distant:
        try:
            password, certificate = prepare_access(REMOTE_ACCESS, args.activer_acces_distant, renew=True)
        except (OSError, ValueError) as error:
            sys.exit(str(error))
        (REMOTE_ACCESS / "web-disabled").unlink(missing_ok=True)
        print(f"Adresse du tableau : https://{args.activer_acces_distant}:{REMOTE_PORT}")
        print(f"Identifiant : regie\nMot de passe : {password}")
        print(f"Certificat à installer sur les appareils de commande : {certificate}")
        print("Garde le mot de passe et relance le tableau.")
        return
    if args.desactiver_acces_distant:
        (REMOTE_ACCESS / "web-disabled").touch()
        print("L’accès distant sera désactivé au prochain démarrage du tableau.")
        return
    if args.preparer_mises_a_jour:
        try:
            public = prepare_key(ROOT)
        except (OSError, RuntimeError) as error:
            sys.exit(str(error))
        print(f"Clé publique à copier sur les récepteurs : {public}")
        return
    if args.preparer_installations:
        try:
            fingerprint = prepare_installations(ROOT)
        except (OSError, RuntimeError, ValueError) as error:
            sys.exit(str(error))
        print(f"Clés publiques prêtes. Empreinte : {fingerprint}")
        return
    if args.tester_mises_a_jour:
        if not UPDATE_KEY.is_file():
            sys.exit("Clé de mise à jour absente. Prépare-la avec tableau.py --preparer-mises-a-jour.")
        try:
            package(UPDATE_KEY, {}, "a" * 16, "b" * 32, "c" * 64, "d" * 64)
        except (OSError, RuntimeError) as error:
            sys.exit(f"Signature impossible : {error}")
        print("Signature OK. La régie peut signer les mises à jour.")
        return
    regie = Regie(args.port)
    try:
        regie.start((REMOTE_ACCESS / "acces.json").exists() and not (REMOTE_ACCESS / "web-disabled").exists())
    except (OSError, ValueError, KeyError, TypeError) as error:
        if not (REMOTE_ACCESS / "acces.json").exists():
            raise
        print(f"Impossible d’ouvrir l’accès HTTPS : {error}", flush=True)
        regie = Regie(args.port)
        regie.start()
    print(f"{APP_NAME} — {regie.local_url}", flush=True)
    print(f"Fichier des écrans : {DATA}", flush=True)
    if not DATA.exists():
        print("Aucun ecrans.json dans ce dossier. Pour une mise à jour, reprends le fichier du dossier précédent.",
              flush=True)
    if regie.remote_url:
        print(f"Accès distant — {regie.remote_url}", flush=True)
    try:
        threading.Event().wait()
    finally:
        regie.close()

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
