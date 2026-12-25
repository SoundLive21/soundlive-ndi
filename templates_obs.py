"""Generate independent OBS scene collections and editable SoundLive graphics."""
import re
import base64
import json
import threading
from functools import lru_cache
import time
from html.parser import HTMLParser
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
import secrets
import uuid
import textwrap
from urllib.parse import urlsplit, urlencode
from datetime import datetime
from zoneinfo import ZoneInfo

PACKS = {"seminaire": "Séminaire", "interview": "Interview", "sport": "Sport"}
SPORT_TABLE_LIMIT = 36
SPORT_TABLE_PAGE = 12
SPORT_FIXTURE_PAGE = 6
FFHB_HOST = "www.ffhandball.fr"
FFHB_REFRESH_SECONDS = 1800
FFHB_RETRY_SECONDS = 120
STANDING_FIELDS = ("team","played","won","drawn","lost","goals_for","goals_against","difference","points")

FFHB_LOGO_HOST = "media-logos-clubs.ffhandball.fr"

def valid_club_logo(value):
    if not isinstance(value,str) or len(value)>45000 or not value.startswith("data:image/webp;base64,"):
        return ""
    try: raw=base64.b64decode(value.partition(",")[2],validate=True)
    except (ValueError,TypeError): return ""
    return value if 16<=len(raw)<=32768 and raw[:4]==b"RIFF" and raw[8:12]==b"WEBP" else ""

def club_initials(name):
    words=re.findall(r"[^\W\d_]+",name.upper(),re.UNICODE)
    if not words: return "?"
    if len(words)==1: return words[0][:3]
    return "".join(w[0] for w in words[:3])

def sport_table_rows(data, key):
    """Validate editable rows; never turn missing results into invented zeroes."""
    raw=data.get(key,[])
    if not isinstance(raw,list) or len(raw)>SPORT_TABLE_LIMIT:
        raise ValueError("Maximum 36 lignes par tableau Sport.")
    fields={"standings":STANDING_FIELDS,
            "upcoming_matches":("date","time","home","away")}[key]
    result=[]
    for n,row in enumerate(raw,1):
        if not isinstance(row,dict):
            raise ValueError("Ligne Sport invalide.")
        cleaned={}
        for field in fields:
            value=row.get(field,"")
            if key=="standings" and field!="team" and type(value) is int:
                value=str(value)
            limit=60 if field in ("team","home","away") else 10
            if not isinstance(value,str) or len(value)>limit or (value and not value.isprintable()):
                raise ValueError(f"Ligne {n} : champ {field} invalide.")
            cleaned[field]=value.strip()
        if not any(cleaned.values()): continue
        if key=="standings":
            if not cleaned["team"]: raise ValueError(f"Classement, ligne {n} : renseigne l’équipe.")
            for field in fields[1:]:
                v=cleaned[field]
                if not v: continue
                signed=field in ("difference","points")
                digits=4 if field in ("goals_for","goals_against","difference") else 3
                pattern=(r"[+-]?" if signed else "")+r"[0-9]{1,"+str(digits)+"}"
                if not re.fullmatch(pattern,v):
                    raise ValueError(f"Classement, ligne {n} : nombre invalide.")
                cleaned[field]=str(int(v))
        else:
            if not cleaned["home"] or not cleaned["away"]:
                raise ValueError(f"Prochains matchs, ligne {n} : renseigne les deux équipes.")
            for field,fmt,pattern in (("date","%Y-%m-%d",r"[0-9]{4}-[0-9]{2}-[0-9]{2}"),
                                      ("time","%H:%M",r"[0-9]{2}:[0-9]{2}")):
                v=cleaned[field]
                if v:
                    try:
                        if not re.fullmatch(pattern,v): raise ValueError()
                        datetime.strptime(v,fmt)
                    except ValueError: raise ValueError(f"Prochains matchs, ligne {n} : date ou heure invalide.")
        for field in (("logo",) if key=="standings" else ("home_logo","away_logo")):
            if row.get(field):
                asset=valid_club_logo(row[field])
                if asset: cleaned[field]=asset
        result.append(cleaned)
    return result


def ffhb_reference(value):
    """Only public FFHB competition URLs, never arbitrary server-side URLs."""
    if not isinstance(value,str) or len(value)>500:
        raise ValueError("Lien FFHB invalide.")
    p=urlsplit(value.strip())
    match=re.fullmatch(r"/competitions/saison-[0-9]{4}-[0-9]{4}-([0-9]+)/([a-z0-9-]+)/([a-z0-9-]+)/poule-([0-9]+)(?:/classements)?/?",p.path)
    if p.scheme!="https" or p.netloc not in ("www.ffhandball.fr","ffhandball.fr") or p.query or p.fragment or not match:
        raise ValueError("Colle le lien HTTPS FFHandball d’une poule (page Classement).")
    season,kind,competition,pool=match.groups()
    canonical="https://"+FFHB_HOST+p.path.rstrip("/")
    if not canonical.endswith("/classements"): canonical+="/classements"
    return canonical+"/",dict(ext_saison_id=season,url_competition_type=kind,url_competition=competition,ext_poule_id=pool)

def ffhb_calendar_reference(value):
    """Validate a public competition round URL; the round is part of the cache key."""
    if not isinstance(value,str) or len(value)>500:
        raise ValueError("Lien FFHB invalide.")
    m=re.fullmatch(r"(.+)/journee-([0-9]{1,3})/?",value.strip())
    if not m or not 1<=int(m[2])<=99 or not re.search(r"/poule-[0-9]+$",m[1]):
        raise ValueError("Colle le lien FFHB d’une journée (…/poule-…/journee-10/).")
    base,params=ffhb_reference(m[1])
    return base.removesuffix("classements/")+"journee-"+str(int(m[2]))+"/",params,int(m[2])

class _FFHBRedirects(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        target=urlsplit(newurl)
        if target.scheme!="https" or target.netloc not in ((FFHB_LOGO_HOST,) if urlsplit(req.full_url).netloc==FFHB_LOGO_HOST else (FFHB_HOST,"ffhandball.fr")):
            raise ValueError("Redirection FFHB non autorisée.")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

class _FFHBPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.key=None
    def handle_starttag(self,tag,attrs):
        if tag=="body": self.key=dict(attrs).get("data-cfk")

def _ffhb_get(url):
    request=Request(url,headers={"User-Agent":"SoundLive-NDI / FFHB (lecture publique)","Accept":"application/json,text/html"})
    try:
        with build_opener(_FFHBRedirects()).open(request,timeout=15) as response:
            raw=response.read(4*1024*1024+1)
    except HTTPError as exc:
        raise ValueError(f"FFHB a répondu HTTP {exc.code} ; les dernières données sont conservées.") from exc
    except (URLError,TimeoutError,OSError) as exc:
        raise ValueError("FFHB inaccessible : vérifie la connexion Internet de la régie.") from exc
    if len(raw)>4*1024*1024: raise ValueError("Réponse FFHB trop volumineuse.")
    return raw.decode("utf-8-sig",errors="strict")

@lru_cache(maxsize=256)
def _download_ffhb_logo(filename):
    match=re.fullmatch(r"([a-zA-Z0-9_-]{1,160})\.(?:png|jpe?g|webp)",filename or "",re.IGNORECASE)
    if not match: return ""
    url="https://"+FFHB_LOGO_HOST+"/64/"+match[1]+".webp"
    request=Request(url,headers={"User-Agent":"SoundLive-NDI / FFHB (lecture publique)","Accept":"image/webp"})
    with build_opener(_FFHBRedirects()).open(request,timeout=5) as response:
        raw=response.read(32769)
    value="data:image/webp;base64,"+base64.b64encode(raw).decode("ascii")
    return valid_club_logo(value)

def ffhb_logo(enabled,filename,loader=_download_ffhb_logo):
    if str(enabled)!="1" or not isinstance(filename,str): return ""
    try: return valid_club_logo(loader(filename))
    except (HTTPError,URLError,TimeoutError,OSError,ValueError): return ""

def ffhb_standings_from_block(block,logo_loader=_download_ffhb_logo):
    """Read the same public ranking fields as the federation’s website."""
    raw=block.get("classements") if isinstance(block,dict) else None
    if not isinstance(raw,list) or not 1<=len(raw)<=SPORT_TABLE_LIMIT:
        raise ValueError("Aucun classement FFHB complet trouvé (1 à 36 équipes).")
    fields={"team":"equipe_libelle","played":"joue","won":"gagne","drawn":"nul","lost":"perdu",
            "goals_for":"butPlus","goals_against":"butMoins","difference":"diff","points":"point"}
    ordered=[]
    for item in raw:
        if not isinstance(item,dict) or not all(k in item for k in ("place",*fields.values())):
            raise ValueError("Format du classement FFHB modifié ou données incomplètes.")
        place=item["place"]
        if type(place) not in (int,str) or not re.fullmatch(r"[0-9]{1,2}",str(place)):
            raise ValueError("Rang FFHB invalide.")
        row={key:("" if item[source] is None else item[source]) for key,source in fields.items()}
        logo=ffhb_logo(item.get("equipe_logoActif"),item.get("structure_logo"),logo_loader)
        if logo: row["logo"]=logo
        ordered.append((int(place),row))
    ordered.sort(key=lambda pair:pair[0])
    if [rank for rank,_ in ordered]!=list(range(1,len(ordered)+1)):
        raise ValueError("Rangs FFHB incomplets : le dernier classement valide est conservé.")
    rows=sport_table_rows({"standings":[row for _,row in ordered]},"standings")
    if len(rows)!=len(ordered) or len({row["team"].casefold() for row in rows})!=len(rows):
        raise ValueError("Équipes FFHB incomplètes ou en double.")
    return rows

def _ffhb_block_reader(canonical,params,get):
    """Read public website blocks; reuse the page key if the response is encoded."""
    # Public competition block format also documented by prohand/gladys-ffhandball.
    # This is the website's data source, not a guaranteed official API contract.
    key_bytes=None
    def block(name,extra=None,omit_pool=False):
        nonlocal key_bytes
        query={"block":name,**params,**(extra or {})}
        if omit_pool: query.pop("ext_poule_id",None)
        endpoint="https://"+FFHB_HOST+"/wp-json/competitions/v1/computeBlockAttributes?"+urlencode(query)
        try:
            payload=json.loads(get(endpoint))
            if isinstance(payload,str):
                if key_bytes is None:
                    page=_FFHBPage(); page.feed(get(canonical)); key=page.key
                    if not key: raise ValueError("Clé publique FFHB introuvable ; le site a peut-être changé.")
                    key_bytes=key.encode("latin-1")
                encoded=base64.b64decode(payload,validate=True)
                payload=json.loads(bytes(byte^key_bytes[i%len(key_bytes)] for i,byte in enumerate(encoded)).decode("utf-8"))
        except (UnicodeError,json.JSONDecodeError,base64.binascii.Error) as exc:
            raise ValueError("Format de réponse FFHB non reconnu.") from exc
        if not isinstance(payload,dict) or payload.get("code"):
            raise ValueError("Données FFHB indisponibles pour cette poule.")
        return payload
    return block

def fetch_ffhb_standings(value,get=_ffhb_get,logo_loader=_download_ffhb_logo):
    canonical,params=ffhb_reference(value)
    block=_ffhb_block_reader(canonical,params,get)
    rows=ffhb_standings_from_block(block("competitions---mini-classement-or-ads"),logo_loader)
    pool=block("competitions---poule-selector")
    selected=pool.get("selected_poule") or {}
    if isinstance(selected,dict) and selected.get("ext_pouleId") is not None and str(selected["ext_pouleId"])!=params["ext_poule_id"]:
        raise ValueError("La FFHB a renvoyé une autre poule ; classement précédent conservé.")
    options=pool.get("equipe_options")
    if isinstance(options,list) and options and len(options)!=len(rows):
        raise ValueError("Classement FFHB incomplet par rapport à la liste des équipes ; classement précédent conservé.")
    return rows

def fetch_ffhb_fixtures(value,get=_ffhb_get,logo_loader=_download_ffhb_logo):
    """Read the actual public round block (numero_journee), including logo metadata."""
    canonical,params,day=ffhb_calendar_reference(value)
    block=_ffhb_block_reader(canonical,params,get)
    payload=block("competitions---rencontre-list",{"numero_journee":str(day)})
    pool=payload.get("poule") or {}
    if not isinstance(pool,dict) or str(pool.get("ext_pouleId"))!=params["ext_poule_id"] or str(payload.get("selected_numero_journee"))!=str(day):
        raise ValueError("La FFHB a renvoyé une autre poule ou journée.")
    matches=payload.get("rencontres")
    if not isinstance(matches,list) or not 1<=len(matches)<=SPORT_TABLE_LIMIT:
        raise ValueError(f"Aucune rencontre FFHB disponible pour la journée {day}.")
    rows=[]; covered=set()
    for match in matches:
        if not isinstance(match,dict) or str(match.get("journeeNumero"))!=str(day) or str(match.get("extPouleId"))!=params["ext_poule_id"]:
            raise ValueError("Une rencontre appartient à une autre poule ou journée.")
        home,away=(match.get(k) for k in ("equipe1Libelle","equipe2Libelle"))
        if not isinstance(home,str) or not isinstance(away,str): raise ValueError("Équipe FFHB invalide.")
        home,away=(" ".join(n.split()) for n in (home,away))
        labels={home.casefold(),away.casefold()}
        if len(labels)!=2 or labels&covered: raise ValueError("Rencontre FFHB en double.")
        covered.update(labels)
        date=match.get("date"); date_text=hour=""
        if date:
            try:
                if not isinstance(date,str): raise ValueError()
                if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",date):
                    date_text=datetime.strptime(date,"%Y-%m-%d").strftime("%Y-%m-%d")
                else:
                    dt=datetime.fromisoformat(date.replace("Z","+00:00"))
                    if dt.tzinfo is not None: dt=dt.astimezone(ZoneInfo("Europe/Paris"))
                    date_text,hour=dt.strftime("%Y-%m-%d"),dt.strftime("%H:%M")
            except (ValueError,TypeError): raise ValueError("Date FFHB non reconnue.")
        row={"home":home,"away":away,"date":date_text,"time":hour}
        for n,field in ((1,"home_logo"),(2,"away_logo")):
            asset=ffhb_logo(match.get(f"equipe{n}ShowLogo"),match.get(f"structure{n}Logo"),logo_loader)
            if asset: row[field]=asset
        rows.append(row)
    return sport_table_rows({"upcoming_matches":sorted(rows,key=lambda row:(row["date"] or "9999",row["time"] or "99:99",row["home"]))},"upcoming_matches")

class FFHBStandingsCache:
    """A shared, persisted last-good snapshot; no remote request on the video thread."""
    row_key="standings"
    reference=staticmethod(ffhb_reference)
    def __init__(self,path,fetch=fetch_ffhb_standings,clock=time.time):
        self.path=path; self.fetch=fetch; self.clock=clock
        self.lock=threading.RLock(); self.entries={}; self.attempts={}; self.errors={}; self.pending=False
        try:
            saved=json.loads(path.read_text(encoding="utf-8"))
            for url,entry in saved.items():
                try:
                    if self.reference(url)[0]!=url or not isinstance(entry["updated"],(int,float)): continue
                    rows=sport_table_rows(entry,self.row_key)
                    if rows: self.entries[url]={self.row_key:rows,"updated":entry["updated"],"logo_schema":entry.get("logo_schema",0)}
                except (ValueError,TypeError,KeyError): continue
        except (OSError,ValueError,TypeError,AttributeError): pass
    def _reserve(self,url,force):
        now=self.clock(); entry=self.entries.get(url)
        if self.pending or (entry and entry.get("logo_schema")==1 and not force and now-entry["updated"]<FFHB_REFRESH_SECONDS): return False
        last=self.attempts.get(url)
        if last is not None and now-last<FFHB_RETRY_SECONDS: return False
        self.pending=True; self.attempts[url]=now
        if len(self.attempts)>80:
            oldest=min(self.attempts,key=self.attempts.get); self.attempts.pop(oldest,None); self.errors.pop(oldest,None)
        return True
    def _perform(self,url):
        try:
            rows=sport_table_rows({self.row_key:self.fetch(url)},self.row_key)
            if not rows: raise ValueError("Données FFHB vides : données précédentes conservées.")
            with self.lock:
                entry={self.row_key:rows,"updated":self.clock(),"logo_schema":1}
                new_entries={**self.entries,url:entry}
                if len(new_entries)>50: new_entries.pop(min(new_entries,key=lambda k:new_entries[k]["updated"]))
                from production_obs import save
                save(self.path,new_entries)
                self.entries=new_entries; self.errors.pop(url,None)
            return entry
        except (ValueError,OSError) as exc:
            with self.lock: self.errors[url]=str(exc)
            raise ValueError(str(exc)) from exc
        finally:
            with self.lock: self.pending=False
    def refresh(self,value,force=False):
        url=self.reference(value)[0]
        with self.lock:
            reserved=self._reserve(url,force)
            entry=self.entries.get(url)
            error=self.errors.get(url)
        if reserved:
            try: entry=self._perform(url); error=None
            except ValueError as exc: error=str(exc)
        if not entry: raise ValueError(error or "Actualisation FFHB en cours. Réessaie dans quelques instants.")
        return {**entry,"url":url,"error":error or "","stale":bool(error or self.clock()-entry["updated"]>=FFHB_REFRESH_SECONDS)}
    def display_rows(self,value):
        """Return immediately; refresh at most once per 30 minutes in the background."""
        url=self.reference(value)[0]
        with self.lock:
            entry=self.entries.get(url)
            reserved=self._reserve(url,False)
        if reserved:
            def run():
                try: self._perform(url)
                except ValueError: pass
            threading.Thread(target=run,name="ffhb-"+self.row_key,daemon=True).start()
        return entry[self.row_key] if entry else None


class FFHBFixturesCache(FFHBStandingsCache):
    row_key="upcoming_matches"
    reference=staticmethod(ffhb_calendar_reference)
    def __init__(self,path,fetch=fetch_ffhb_fixtures,clock=time.time):
        super().__init__(path,fetch,clock)

def standings_line(rank,team,played,won,drawn,lost,goals_for,goals_against,difference,points,logos=False):
    if len(team)>46: team=team[:45].rstrip()+"…"
    gap="      " if logos else "  "
    return f"{rank:>3}{gap}{team:<46}  {played:>3}  {won:>3}  {drawn:>3}  {lost:>3}  {goals_for:>5}  {goals_against:>5}  {difference:>5}  {points:>4}"

def standings_content(rank,row,logos=False):
    return standings_line(str(rank),row["team"],*(row[k] or "—" for k in STANDING_FIELDS[1:]),logos=logos)

def club_badge(layer,asset,name,shown=True):
    """Official WebP when available, otherwise a neutral initials tile."""
    asset=valid_club_logo(asset)
    palette=("#26374c","#164e59","#49375c","#145443","#74334c","#384b73")
    fallback_bg=palette[sum(map(ord,name.upper()))%len(palette)]
    return {**layer,"kind":"image" if asset else "text","image":asset,"text":"" if asset else club_initials(name),
            "background":"#f2f4f7" if asset else fallback_bg,"foreground":"#17212f" if asset else "#ffffff",
            "visible":shown,"size":min(30,max(13,layer["w"]//3)),"fill":True,"align":"center","transition":"none"}

def apply_ffhb_standings(overlay,rows,page):
    """Reuse fixed slot IDs so an existing OBS URL stays valid."""
    start=page*SPORT_TABLE_PAGE
    page_rows=rows[start:start+SPORT_TABLE_PAGE]
    logos=any(l["name"].startswith("Logo ligne ") for l in overlay["layout"])
    result=[]
    for layer in overlay["layout"]:
        match=re.fullmatch(r"(Ligne|Logo ligne) ([0-9]+)",layer["name"])
        index=int(match[2])-start-1 if match else -1
        if 0<=index<SPORT_TABLE_PAGE:
            shown=index<len(page_rows)
            if match[1]=="Logo ligne":
                row=page_rows[index] if shown else {}
                layer=club_badge(layer,row.get("logo",""),row.get("team",""),shown)
            else:
                layer={**layer,"visible":shown,"text":standings_content(start+index+1,page_rows[index],logos) if shown else ""}
                if not page_rows and index==0: layer.update(visible=True,text="Aucune équipe sur cette page")
        result.append(layer)
    return result

def fixture_team(content,w=595,h=126):
    lines=textwrap.wrap(content.upper(),width=19,break_long_words=True,break_on_hyphens=False) or [""]
    return "\n".join(lines),min(52,int((w-24)/(max(1,max(map(len,lines)))*.96)),int((h-14)/(len(lines)*1.15)))

def fixture_kickoff(row):
    date=datetime.strptime(row["date"],"%Y-%m-%d").strftime("%d/%m/%Y") if row["date"] else "Date à définir"
    return "VS\n"+date+"\n"+(row["time"] or "Heure à définir")

def apply_ffhb_fixtures(overlay,rows,page):
    """Use global slot labels, preserving old 4-match overlays and new 6-match layouts."""
    result=[]
    for layer in overlay["layout"]:
        match=re.fullmatch(r"(Match|Logo match) ([0-9]+) · (Domicile|Date et heure|Extérieur)",layer["name"])
        if match:
            index=int(match[2])-1; shown=0<=index<len(rows); row=rows[index] if shown else {}
            if match[1]=="Logo match":
                field="home" if match[3]=="Domicile" else "away"
                layer=club_badge(layer,row.get(field+"_logo",""),row.get(field,""),shown)
            else:
                layer={**layer,"visible":shown}
                if shown:
                    if match[3]=="Date et heure": layer["text"]=fixture_kickoff(row)
                    else: layer["text"],layer["size"]=fixture_team(row["home" if match[3]=="Domicile" else "away"],layer["w"],layer["h"])
                else: layer["text"]=""
        result.append(layer)
    return result

def build_pack(data, defaults, default_layout):
    if not isinstance(data, dict) or data.get("pack") not in PACKS:
        raise ValueError("Choisis un pack.")
    pack = data["pack"]
    def field(key, default="", limit=60):
        val = data.get(key, default)
        if not isinstance(val,str) or len(val)>limit or (val and not val.isprintable()):
            raise ValueError("Champ invalide : "+key)
        return val.strip() or default
    event = field("event",PACKS[pack],120)
    show_event_date=data.get("show_event_date",False)
    if type(show_event_date) is not bool: raise ValueError("Affichage de la date invalide.")
    event_date=field("event_date","",10)
    event_time=field("event_time","",5)
    if event_time and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",event_time):
        raise ValueError("Heure de l’événement invalide (HH:MM).")
    event_stamp=""
    if event_date or show_event_date:
        try:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",event_date): raise ValueError()
            event_stamp=datetime.strptime(event_date,"%Y-%m-%d").strftime("%d/%m/%Y")
        except ValueError: raise ValueError("Renseigne la date de l’événement.")
    if event_time and event_stamp: event_stamp+=" · "+event_time.replace(":","h")
    subtitle = field("subtitle","",100)
    primary = field("primary","#10243b",7)
    accent = field("accent","#13b9d1",7)
    for color in (primary,accent):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}",color):
            raise ValueError("Couleur invalide.")
    for key in ("start","pause"):
        t=field(key,"",40)
        if t:
            try:
                dt=datetime.fromisoformat(t.replace("Z","+00:00"))
                if dt.tzinfo is None: raise ValueError()
            except ValueError:
                raise ValueError("Date de compte à rebours invalide.")
    logo=data.get("logo","")
    if not isinstance(logo,str) or len(logo)>350000:
        raise ValueError("Logo trop volumineux.")
    count=data.get("camera_count",4 if data.get("cam4") else 3)
    if type(count) is not int or not 1<=count<=8:
        raise ValueError("Nombre de caméras invalide (1 à 8).")
    cameras=[field("cam"+str(i),"",220) for i in range(1,count+1)]
    camera_names=[field("cam_name"+str(i),"",35) for i in range(1,count+1)]
    interview_camera=data.get("interview_camera",min(2,count))
    if type(interview_camera) is not int or not 1<=interview_camera<=count:
        raise ValueError("Caméra interview invalide.")
    presenter_camera=data.get("presenter_camera",interview_camera)
    if type(presenter_camera) is not int or not 1<=presenter_camera<=count:
        raise ValueError("Caméra présentateur invalide.")
    seven_camera=data.get("seven_camera",1)
    if type(seven_camera) is not int or not 1<=seven_camera<=count: raise ValueError("Caméra 7 m invalide.")
    wide_camera=data.get("wide_camera",1)
    if type(wide_camera) is not int or not 1<=wide_camera<=count:
        raise ValueError("Caméra plan large invalide.")
    partners=data.get("partners","")
    if not isinstance(partners,str) or len(partners)>2000:
        raise ValueError("Liste de partenaires invalide (2000 caractères maximum).")
    partner_names=[name.strip() for name in partners.splitlines() if name.strip()]
    if any(not name.isprintable() for name in partner_names):
        raise ValueError("Nom de partenaire invalide.")
    partner_text="   •   ".join(partner_names)
    if len(partner_text)>4000:
        raise ValueError("Liste de partenaires trop longue.")
    show_period=data.get("show_period",True)
    show_penalties=data.get("show_penalties",False)
    use_stinger=data.get("use_stinger",True)
    if any(type(v) is not bool for v in (show_period,show_penalties,use_stinger)):
        raise ValueError("Options Sport invalides.")
    stinger_path=field("stinger_path","C:/SoundLive/GO-Replay-1080p60.webm",500)
    if pack=="sport" and use_stinger:
        stinger_path=stinger_path.replace("\\","/")
        if not (re.match(r"^(?:[A-Za-z]:/|/)",stinger_path) and stinger_path.rsplit("/",1)[-1]=="GO-Replay-1080p60.webm"):
            raise ValueError("Indique le chemin absolu du fichier GO-Replay-1080p60.webm sur le PC OBS.")
    seven_stinger_path=field("seven_stinger_path","C:/SoundLive/JET-7M-1080p60.webm",500).replace("\\","/")
    if pack=="sport" and use_stinger and not (re.match(r"^(?:[A-Za-z]:/|/)",seven_stinger_path) and seven_stinger_path.rsplit("/",1)[-1]=="JET-7M-1080p60.webm"):
        raise ValueError("Indique le chemin absolu du fichier JET-7M-1080p60.webm sur le PC OBS.")
    pause_minutes=data.get("pause_minutes",15)
    if type(pause_minutes) is not int or not 0<=pause_minutes<=180:
        raise ValueError("Durée de pause invalide (0 à 180 minutes).")
    pause_ocr=data.get("pause_ocr",False)
    if type(pause_ocr) is not bool:
        raise ValueError("Option OCR de pause invalide.")
    slides=field("slides","",220)
    home=field("home","DOMICILE",25)
    away=field("away","EXTÉRIEUR",25)
    host=field("score_host","",128)
    if pack=="sport" and pause_ocr and not host.strip():
        raise ValueError("Sélectionne un agent caméra OCR pour le chronomètre de pause.")
    guest=field("guest","Nom de l’invité",60)
    speaker=field("speaker","Nom de l’intervenant",60)
    presenter_name=field("presenter_name","",60)
    role=field("role","Fonction / organisation",75)
    scenes=[]
    def layer(kind,name,x,y,w,h,content="",size=42,bg=primary,fill=False,align="left",**extra):
        return dict(id="e"+secrets.token_hex(8),kind=kind,name=name,x=x,y=y,w=w,h=h,
                    opacity=100,locked=False,transition="fade" if kind=="text" else "none",
                    font="Arial",bold=True,italic=False,align=align,visible=True,fill=fill,
                    foreground="#ffffff",background=bg,size=size,speed=130,text=content,image="",**extra)
    def rect(name,x,y,w,h,bg=primary):
        return layer("shape",name,x,y,w,h,bg=bg,fill=True)
    def txt(name,x,y,w,h,content,size=42,align="left",bg=primary,fill=False):
        return layer("text",name,x,y,w,h,content,min(size,max(12,int(w/max(1,len(content))/.65))),bg,fill,align)
    def camera(i=0,box=(0,0,1920,1080)):
        i=min(i,count-1)
        role="CAM "+str(i+1)+(" · "+camera_names[i] if camera_names[i] else "")
        return {"role":role,"ndi":cameras[i],"box":box}
    def add(name, layers, videos=(), replay=False, clean=False, standalone=False):
        suffix=" · "+name
        row={**defaults,"name":event[:max(1,80-len(suffix))]+suffix,"title":PACKS[pack],"text":"","background":primary,
             "accent":accent,"visible":False,"clock":False,"date":False,"logo":logo,"logo_visible":bool(logo) and not clean}
        built=default_layout(row)
        row["layout"]=[built[0],*layers,built[1]]
        scenes.append({"name":name,"overlay":row,"videos":list(videos),"replay":replay,"clean":clean,"standalone":standalone})
    def slate(name,title,timekey=None):
        layers=[rect("Fond",0,0,1920,1080),rect("Accent",110,300,20,390,accent),
                txt("Événement",155,300,1550,105,event.upper(),58),
                txt("Titre",155,415,1550,150,title,96)]
        if subtitle: layers.append(txt("Sous-titre",155,580,1550,65,subtitle,38))
        if timekey=="pause" and pause_minutes:
            layers.append(layer("scene-countdown","Durée de pause (minutes)",155,710,800,130,str(pause_minutes),96))
        elif timekey=="start" and data.get(timekey):
            layers.append(layer("countdown","Compte à rebours",155,710,800,130,data[timekey],96))
        add(name,layers)
    def lower(person,detail):
        return [rect("Accent",65,845,20,145,accent),rect("Cartouche",85,845,1064,145),
                txt("Nom",105,855,990,70,person,52),txt("Fonction",105,929,990,48,detail,30)]
    def live():
        return [txt("DIRECT",65,55,180,51,"● DIRECT",28,"center",accent,True)]
    def score():
        def val(key,x,y,w,h):
            return layer("scoreboard",key,x,y,w,h,size=52,align="center",score_host=host,score_field=key)
        layers=[rect("Fond score",55,45,1030,92),rect("Accent",55,45,20,92,accent),
                txt("Domicile",78,52,240,78,home,30,"center"),
                val("home",320,52,95,78),val("away",420,52,95,78),
                txt("Extérieur",520,52,240,78,away,30,"center"),
                rect("Chrono fond",770,45,315,92,accent),val("clock",775,48,210 if show_period else 305,84)]
        if show_period:
            layers.append(layer("scoreboard","Période",985,50,90,82,size=35,align="center",score_host=host,score_field="period"))
        if show_penalties:
            for team,x in (("home",78),("away",520)):
                layers.append(layer("scoreboard","2 minutes "+("domicile" if team=="home" else "extérieur"),
                    x,139,240,125,size=29,align="center",bg="#d50925",fill=True,score_host=host,score_field="penalty_"+team))
        return layers
    def sport_slate(name,title,timekey):
        # Long names wrap over two lines, while both new slates share the original style.
        event_lines=textwrap.fill(event.upper(),width=48)
        event_font=min(58,int(1500/(max(map(len,event_lines.splitlines()))*.70)),int(145/(len(event_lines.splitlines())*1.15)))
        layers=[rect("Fond",0,0,1920,1080),rect("Accent",110,125,20,530,accent),
                layer("text","Événement",155,125,1500,145,event_lines,event_font),
                txt("Titre",155,285,1550,135,title,96)]
        if subtitle: layers.append(txt("Sous-titre",155,425,1500,55,subtitle,38))
        if show_event_date: layers.append(txt("Date",155,485,950,50,event_stamp,38))
        if timekey=="pause" and pause_ocr:
            layers.append(layer("scoreboard","Chrono pause OCR",155,550,800,130,size=96,score_host=host,score_field="clock"))
        elif timekey=="pause" and pause_minutes:
            layers.append(layer("scene-countdown","Durée de pause (minutes)",155,550,800,130,str(pause_minutes),96))
        elif timekey=="start" and data.get("start"):
            layers.append(layer("countdown","Compte à rebours",155,550,800,130,data["start"],96))
        layers.extend([txt("Plan large",1200,650,640,30,"•  PLAN LARGE EN DIRECT",24,"center",accent,True),
                       rect("Bordure gauche",1180,680,20,360,accent),
                       rect("Bordure droite",1840,680,20,360,accent),
                       rect("Bordure basse",1180,1040,680,20,accent)])
        partner_label=txt("Titre partenaires",155,860,950,48,"NOS PARTENAIRES",34)
        partner_label["visible"]=bool(partner_text)
        partner_ticker=layer("ticker","Partenaires défilants",155,915,950,105,partner_text,45,primary,True)
        partner_ticker["visible"]=bool(partner_text)
        layers.extend([partner_label,partner_ticker])
        add(name,layers,[camera(wide_camera-1,(1200,680,640,360))])
    def table_scenes(key,title):
        rows=sport_table_rows(data,key)
        standings=key=="standings"
        per_page=SPORT_TABLE_PAGE if standings else SPORT_FIXTURE_PAGE
        pages=max(1,(len(rows)+per_page-1)//per_page)
        ffhb_url=data.get("ffhb_url" if standings else "ffhb_fixtures_url","")
        ffhb_auto=data.get("ffhb_auto" if standings else "ffhb_fixtures_auto",True)
        if type(ffhb_auto) is not bool: raise ValueError("Actualisation FFHB invalide.")
        day=None
        if ffhb_url:
            if standings: ffhb_url=ffhb_reference(ffhb_url)[0]
            else: ffhb_url,_,day=ffhb_calendar_reference(ffhb_url)
        linked=bool(ffhb_url and ffhb_auto)
        def contrast(color):
            c=[int(color[i:i+2],16)/255 for i in (1,3,5)]
            lum=sum((v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)*weight for v,weight in zip(c,(.2126,.7152,.0722)))
            return "#101820" if lum>.179 else "#ffffff"
        def tint(amount):
            c=[int(primary[i:i+2],16) for i in (1,3,5)]
            return "#"+"".join(f"{round(v+(255-v)*amount):02x}" for v in c)
        def row_layer(name,y,content,bg):
            item=layer("text",name,85,y,1750,54,content,26,bg,True)
            item.update(font="monospace",foreground=contrast(bg),transition="none")
            return item
        def card_team(name,x,y,content,bg):
            content,size=fixture_team(content)
            item=layer("text",name,x,y,595,126,content,size,bg,True,"center")
            item.update(foreground=contrast(bg),transition="none")
            return item
        for page in range(pages):
            start=page*per_page
            name=title+(f" {page+1}/{pages}" if pages>1 else "")
            heading=txt("Titre",85 if standings else 125,40,1515,90,title.upper()+(f" · J{day}" if day is not None else "")+(f"  {page+1}/{pages}" if pages>1 else ""),64)
            event_layer=txt("Événement",85 if standings else 125,135,1500,65,event,34)
            heading["foreground"]=event_layer["foreground"]=contrast(primary)
            layers=[rect("Fond",0,0,1920,1080),heading,event_layer]
            page_rows=rows[start:start+per_page]
            if standings:
                layers.append(row_layer("Colonnes",218,standings_line("R","ÉQUIPE","J","G","N","P","BUTS+","BUTS-","DIFF","PTS",logos=True),accent))
                slots=SPORT_TABLE_PAGE if linked else len(page_rows)
                for index in range(slots):
                    rank=start+index+1
                    shown=index<len(page_rows)
                    row=page_rows[index] if shown else {}
                    y=284+index*60
                    item=row_layer(f"Ligne {rank}",y,standings_content(rank,row,True) if shown else "",tint(.11 if index%2 else .06))
                    item["visible"]=shown
                    layers.append(item)
                    badge=layer("text",f"Logo ligne {rank}",147,y+5,44,44,bg="#26374c",fill=True,align="center")
                    layers.append(club_badge(badge,row.get("logo",""),row.get("team",""),shown))
                if not rows and linked: layers[4].update(visible=True,text="Classement FFHB en attente de données")
            else:
                # Six broadcast cards per 1080p page, with crests on the outer edges.
                layers.append(rect("Accent",85,45,20,145,accent))
                for index in range(SPORT_FIXTURE_PAGE if linked else len(page_rows)):
                    shown=index<len(page_rows)
                    row=page_rows[index] if shown else dict(home="",away="",date="",time="")
                    y=224+index*138
                    label=f"Match {start+index+1}"
                    left_bg=tint(.12); right_bg=tint(.07)
                    home_badge=layer("text","Logo match "+str(start+index+1)+" · Domicile",85,y,95,126,bg=left_bg,fill=True,align="center")
                    away_badge=layer("text","Logo match "+str(start+index+1)+" · Extérieur",1740,y,95,126,bg=right_bg,fill=True,align="center")
                    layers.append(card_team(label+" · Domicile",180,y,row["home"],left_bg))
                    center=layer("text",label+" · Date et heure",785,y,350,126,fixture_kickoff(row),32,accent,True,"center")
                    center.update(foreground=contrast(accent),transition="none")
                    layers.append(center)
                    layers.append(card_team(label+" · Extérieur",1145,y,row["away"],right_bg))
                    if not shown:
                        for item in layers[-3:]: item.update(visible=False,text="")
                    for badge,field in ((home_badge,"home"),(away_badge,"away")):
                        badge["foreground"]=contrast(badge["background"])
                        layers.append(club_badge(badge,row.get(field+"_logo",""),row[field],shown))
            if not rows and not linked:
                empty=txt("Tableau vide",85,320,1750,90,"Aucune donnée renseignée",38,"center")
                empty["foreground"]=contrast(primary); layers.append(empty)
            add(name,layers,standalone=True)
            if linked:
                if standings: scenes[-1].update(ffhb_url=ffhb_url,ffhb_page=page)
                else: scenes[-1].update(ffhb_fixtures_url=ffhb_url,ffhb_fixtures_page=page)
            logo_layer=scenes[-1]["overlay"]["layout"][-1]
            logo_layer.update(x=1670,y=28,w=165,h=165)
    if pack=="sport": sport_slate("Attente","BIENTÔT EN DIRECT","start")
    else: slate("Attente","BIENTÔT EN DIRECT","start")
    if pack=="seminaire":
        add("Intervenant",lower(speaker,role),[camera()])
        add("Présentation",[],[{"role":"Présentation","ndi":slides,"box":(0,0,1920,1080)}])
        add("Présentation + intervenant",[rect("Fond",0,0,1920,1080),txt("Événement",55,35,1770,80,event,48),
             txt("Intervenant",1375,750,500,65,speaker,32,"center")],
            [{"role":"Présentation","ndi":slides,"box":(45,150,1300,810)},camera(0,(1370,350,500,375))])
        add("Questions / réponses",lower("QUESTIONS / RÉPONSES",event),[camera(1)])
        for i in range(2,count): add("Caméra "+str(i+1)+(" · "+camera_names[i] if camera_names[i] else ""),live(),[camera(i)])
    elif pack=="interview":
        add("Plan large",live(),[camera()])
        add("Invité",lower(guest,role),[camera(1)])
        add("Interviewer",lower(speaker,"Interview"),[camera(2)])
        if count>=2:
            add("Duo",[rect("Fond",0,0,1920,1080),txt("Événement",65,45,1790,80,event,48),
               txt("Interviewer",65,860,870,100,speaker,44,"center"),txt("Invité",985,860,870,100,guest,44,"center")],
                [camera(2 if count>=3 else 0,(65,170,870,650)),camera(1,(985,170,870,650))])
        for i in range(3,count): add("Caméra "+str(i+1)+(" · "+camera_names[i] if camera_names[i] else ""),live(),[camera(i)])
    else:
        for i in range(count):
            name="Direct – caméra "+str(i+1)+(" · "+camera_names[i] if camera_names[i] else "")
            add(name,score(),[camera(i)])
        add("Plan large sans habillage",[],[camera(wide_camera-1)],clean=True)
        add("SoundLive Replay",score()+[txt("Replay",1460,55,390,85,"GO REPLAY",49,"center",accent,True)],
            [{"role":"Replay","ndi":"","box":(0,0,1920,1080)}],True)
        add("SoundLive 7 mètres",score(),[camera(i) for i in range(count)])
        scenes[-1]["seven"]=True
        scenes[-1]["seven_camera"]=seven_camera
        add("Temps mort",score()+lower("TEMPS MORT",event),[camera()])
        add("Interview",lower(guest,role),[camera(interview_camera-1)])
        # Reuse the main and secondary NDI sources; do not duplicate identical angles.
        def wide_with_person(scene_name,secondary_camera,title,person,person_label,fallback=()):
            pip=[camera(wide_camera-1)]
            pip_layers=list(fallback)
            distinct=wide_camera!=secondary_camera and (not cameras[wide_camera-1] or cameras[wide_camera-1]!=cameras[secondary_camera-1])
            if distinct:
                pip.append(camera(secondary_camera-1,(1248,622,608,342)))
                pip_layers=[txt("Titre "+("interview" if title=="INTERVIEW" else "présentateur"),1228,576,648,46,title,28,"center",accent,True),
                            rect("Bordure gauche",1228,622,20,342,accent),
                            rect("Bordure droite",1856,622,20,342,accent),
                            rect("Bordure basse",1228,964,648,20,accent)]
                if person:
                    pip_layers.append(txt(person_label,1228,984,648,54,person,30,"center",primary,True))
            add(scene_name,pip_layers,pip,standalone=True)
        wide_with_person("Plan large + interview",interview_camera,"INTERVIEW",guest,"Invité")
        presenter_lower=lower(presenter_name or "PRÉSENTATEUR","PRÉSENTATEUR" if presenter_name else event)
        add("Présentateur",presenter_lower,[camera(presenter_camera-1)])
        wide_with_person("Plan large + présentateur",presenter_camera,"PRÉSENTATEUR",presenter_name,"Présentateur",
                         fallback=lower(presenter_name or "PRÉSENTATEUR","PRÉSENTATEUR" if presenter_name else event))
        for key,team in (("home",home),("away",away)):
            side="domicile" if key=="home" else "extérieur"
            for title,person_key in (("Coach","coach"),("Capitaine","captain")):
                person=field(person_key+"_"+key,title+" "+team,60)
                add("Interview – "+title.lower()+" "+side,lower(person,title+" · "+team),[camera(interview_camera-1)])
    # A clean technical scene compares the exact same camera inputs (and their
    # source-level delay/colour filters), not separate NDI receivers.
    columns = 1 if count == 1 else 2 if count <= 4 else 3
    rows = (count + columns - 1) // columns
    width, height = 1920 // columns, 1080 // columns
    mosaic = []
    for i in range(count):
        row, col = divmod(i, columns)
        row_count = min(columns, count - row * columns)
        x = (1920 - row_count * width) // 2 + col * width
        y = (1080 - rows * height) // 2 + row * height
        mosaic.append(camera(i, (x, y, width, height)))
    add("Multiview – contrôle synchro et couleurs", [], mosaic, clean=True)
    scenes[-1]["overlay"]["background"] = "#000000"
    if pack=="sport":
        table_scenes("standings","Classement")
        table_scenes("upcoming_matches","Prochains matchs")
        sport_slate("Pause","C'EST LA MI-TEMPS","pause")
    else: slate("Pause","ON SE RETROUVE BIENTÔT","pause")
    slate("Fin","MERCI DE NOUS AVOIR SUIVIS")
    # Full-scene backdrop must sit behind video; separate the background in OBS.
    return {"event":event,"event_date":event_date,"event_time":event_time,"pack":pack,"audio_ui24":data.get("audio_ui24") is True,"scenes":scenes,"seven_stinger_path":seven_stinger_path if pack=="sport" and use_stinger else "","stinger_path":stinger_path if pack=="sport" and use_stinger else ""}

def validate_origin(value):
    if not isinstance(value,str) or len(value)>250:
        raise ValueError("Adresse régie invalide.")
    try:
        p=urlsplit(value)
        if p.scheme not in ("http","https") or not p.hostname or p.username or p.password or p.path not in ("","/") or p.query or p.fragment or not re.fullmatch(r"[a-zA-Z0-9.:-]+",p.netloc):
            raise ValueError()
        if p.port is not None and not 1<=p.port<=65535: raise ValueError()
    except ValueError:
        raise ValueError("Adresse régie invalide : utilise http(s)://adresse:port.")
    return p.scheme+"://"+p.netloc

UI24_SOURCE = "Capture audio (entrée)"
UI24_DEVICE = "Mic/Line In 01/02 (Soundcraft MADI-USB Combo card)"


def resolve_ui24_device(obs):
    """Retrieve Windows endpoint ID, not its human-readable label.
    No source created or changed in the active collection.
    """
    sources=obs.call("GetInputList").get("inputs",[])
    candidates=[r for r in sources if r.get("inputKind")=="wasapi_input_capture" and isinstance(r.get("inputName"),str)]
    candidates.sort(key=lambda r:r["inputName"]!=UI24_SOURCE)
    for row in candidates:
        try:
            items=obs.call("GetInputPropertiesListPropertyItems",inputName=row["inputName"],propertyName="device_id").get("propertyItems",[])
        except ValueError:
            continue
        for item in items:
            value=item.get("itemValue")
            if (str(item.get("itemName","")).strip().casefold()==UI24_DEVICE.casefold()
                and item.get("itemEnabled",True) is not False and isinstance(value,str)
                and value.strip() and value.lower()!="default" and len(value)<=512):
                return value
    raise ValueError("Ui24R introuvable dans OBS. Vérifie que « Capture audio (entrée) » utilise Mic/Line In 01/02 (Soundcraft MADI-USB Combo card), ou désactive l’ajout audio du template.")


def collection(plan, tokens, origin, sport_graphics_token=None, audio_device_id=None):
    origin=validate_origin(origin)
    sources=[]
    shared={}
    def source(name,kind,settings):
        s=dict(name=name,uuid=str(uuid.uuid4()),id="color_source" if kind=="color_source_v3" else kind,versioned_id=kind,settings=settings,enabled=True,
               muted=kind=="ndi_source",volume=1.0,monitoring_type=0)
        sources.append(s)
        return s
    def item(s,box,index):
        x,y,w,h=box
        return dict(name=s["name"],source_uuid=s["uuid"],id=index,visible=True,locked=False,rot=0.0,
                    pos={"x":x,"y":y},scale={"x":1.0,"y":1.0},align=5,bounds_type=2,bounds_align=0,
                    bounds={"x":w,"y":h},crop_left=0,crop_top=0,crop_right=0,crop_bottom=0)
    audio=None
    if plan.get("audio_ui24"):
        if not isinstance(audio_device_id,str) or not audio_device_id.strip() or audio_device_id.lower()=="default" or len(audio_device_id)>512:
            raise ValueError("Identifiant Windows de l’Ui24R requis.")
        audio=source(UI24_SOURCE,"wasapi_input_capture",{"device_id":audio_device_id})
        audio["mixers"]=255
    for n,scene in enumerate(plan["scenes"]):
        items=[]
        def append(s,box=(0,0,1920,1080)):
            items.append(item(s,box,len(items)+1))
        # Non-fullscreen camera layouts use an OBS color source behind video.
        # The overlay must not cover the video windows, so the generator removes
        # the full-frame shape from its stored overlay before exporting.
        if not scene.get("clean") and any(tuple(v["box"])!=(0,0,1920,1080) for v in scene["videos"]):
            color=scene["overlay"]["background"].lstrip("#")
            r,g,b=(int(color[i:i+2],16) for i in (0,2,4))
            key=("background",color)
            if key not in shared: shared[key]=source("Fond habillage","color_source_v3",{"color":0xff000000|(b<<16)|(g<<8)|r,"width":1920,"height":1080})
            append(shared[key])
        for video in scene["videos"]:
            role,ndi=video["role"],video["ndi"]
            if role=="Replay":
                key=("replay",)
                if key not in shared: shared[key]=source("Vidéo replay SoundLive","soundlive_replay_video",{})
            elif ndi:
                key=("ndi",ndi)
                if key not in shared: shared[key]=source("NDI • "+role+" "+str(len(shared)+1),"ndi_source",{"ndi_source_name":ndi,"ndi_bw_mode":0,"ndi_audio":False})
            else:
                key=("empty",role)
                if key not in shared: shared[key]=source("À configurer • "+role,"ndi_source",{"ndi_source_name":"","ndi_bw_mode":0,"ndi_audio":False})
            # A camera source can be reused in many scenes (or even as slides).
            # Configure it once, without creating an additional NDI receiver.
            if role.startswith("CAM "):
                camera_source=shared[key]
                camera_source["settings"]["ndi_recv_hw_accel"]=True
                if "filters" not in camera_source:
                    camera_source["filters"]=[{
                        "name":"Retard vidéo (asynchrone)",
                        "id":"async_delay_filter","versioned_id":"async_delay_filter",
                        "uuid":str(uuid.uuid4()),"enabled":True,"settings":{"delay_ms":0}}]
            append(shared[key],video["box"])
            if scene.get("seven"): items[-1]["visible"]=(len(items)==scene["seven_camera"])
        if audio is not None and scene["name"].casefold() not in ("attente","pause","fin"):
            append(audio)
        if scene.get("clean"):
            source(scene["name"],"scene",{"items":items,"id_counter":len(items)})
            continue
        url=origin+"/overlay/"+tokens[n]
        browser={"url":url,"width":1920,"height":1080,"fps":30,"shutdown":False,"restart_when_active":False}
        if any(l["kind"]=="scene-countdown" for l in scene["overlay"]["layout"]):
            browser["url"]+="?"+urlencode({"scene":scene["name"]})
            browser["webpage_control_level"]=2  # Read scene state only; no OBS control.
        append(source("Habillage • "+scene["name"],"browser_source",browser))
        if plan["pack"]=="sport" and sport_graphics_token and not scene.get("standalone"):
            if not re.fullmatch(r"[a-f0-9]{48}",sport_graphics_token): raise ValueError("Lien graphique Sport invalide.")
            key=("seven-graphics",) if scene.get("seven") else ("sport-graphics",)
            if key not in shared: shared[key]=source("SoundLive · Duel 7 mètres" if scene.get("seven") else "SoundLive · Équipes et statistiques","browser_source",{"url":origin+("/sport-seven/" if scene.get("seven") else "/sport-live/")+sport_graphics_token,"width":1920,"height":1080,"fps":30,"shutdown":False,"restart_when_active":False})
            append(shared[key])
        source(scene["name"],"scene",{"items":items,"id_counter":len(items)})
    order=[{"name":s["name"]} for s in plan["scenes"]]
    result={"name":plan["event"]+" - "+PACKS[plan["pack"]]+" - "+secrets.token_hex(3),
            "version":1,"resolution":{"x":1920,"y":1080},"sources":sources,"scene_order":order,
            "current_scene":order[0]["name"],"current_program_scene":order[0]["name"]}
    if plan.get("stinger_path"):
        # Keep the regular scene transition selected. The replay plugin applies
        # this named private transition only when entering/leaving replay.
        result["transitions"]=[{"name":"GO REPLAY","id":"obs_stinger_transition","versioned_id":"obs_stinger_transition",
            "uuid":str(uuid.uuid4()),"settings":{"path":plan["stinger_path"],"tp_type":0,"transition_point":600,
            "audio_fade_style":1,"enable_monitoring":False,"track_matte_enabled":False}}]
    if plan.get("seven_stinger_path"):
        result.setdefault("transitions",[]).append({"name":"JET DE 7 MÈTRES","id":"obs_stinger_transition","versioned_id":"obs_stinger_transition","uuid":str(uuid.uuid4()),"settings":{"path":plan["seven_stinger_path"],"tp_type":0,"transition_point":600,"audio_fade_style":1,"enable_monitoring":False,"track_matte_enabled":False}})
    return result

def prepare_overlays(plan):
    """Split solid backgrounds into bars so cameras remain visible in composite scenes."""
    for scene in plan["scenes"]:
        if not scene["videos"]: continue
        row=scene["overlay"]
        row["layout"]=[l for l in row["layout"] if not (l["kind"]=="shape" and l["x"]==l["y"]==0 and l["w"]==1920 and l["h"]==1080)]
    return plan

# Configuration profiles are private to the régie and independent of generated overlays.
PROFILE_FIELDS = frozenset(("pack","logo","event","subtitle","primary","accent","slides",
    "speaker","guest","role","presenter_name","home","away","score_host","coach_home","coach_away",
    "captain_home","captain_away","partners","event_date","event_time","origin","stinger_path",
    "seven_stinger_path","show_event_date","show_period","show_penalties","use_stinger","audio_ui24",
    "camera_count","interview_camera","presenter_camera","wide_camera","seven_camera","pause_minutes","pause_ocr","start","standings","upcoming_matches","ffhb_url","ffhb_auto","ffhb_fixtures_url","ffhb_fixtures_auto")
    + tuple(key+str(i) for i in range(1,9) for key in ("cam","cam_name")))
PROFILE_ACTIONS = {"save_profile","load_profile","delete_profile","save_ffhb_preference"}
FFHB_PREF_FIELDS={"ffhb_url","ffhb_auto","ffhb_fixtures_url","ffhb_fixtures_auto"}

def read_profiles(path):
    import json
    if not path.exists():
        return {"profiles":{},"last":""}
    state=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state,dict) or not isinstance(state.get("profiles"),dict):
        raise ValueError("Configurations de templates invalides.")
    return state

def profile_view(state):
    rows=state["profiles"]
    key=state.get("last")
    return {"profiles":[{"id":k,"name":v["name"],"pack":v["config"]["pack"],"updated":v["updated"]}
                        for k,v in sorted(rows.items(),key=lambda item:item[1]["name"].casefold())],
            "active_profile":{"id":key,**rows[key]} if key in rows else None,
            "ffhb_preferences":state.get("ffhb_preferences",{}).get(key if key in rows else "",{})}

def profile_mutation(state,data,defaults,default_layout,overlay_validator):
    from datetime import timezone
    action=data.get("action")
    rows=state["profiles"]
    key=data.get("id","")
    if not isinstance(key,str) or (key and key not in rows):
        raise ValueError("Configuration introuvable.")
    preferences=state.setdefault("ffhb_preferences",{})
    if action=="save_ffhb_preference":
        field=data.get("field"); value=data.get("value")
        if not isinstance(field,str) or field not in FFHB_PREF_FIELDS: raise ValueError("Réglage FFHB invalide.")
        if field.endswith("_auto"):
            if type(value) is not bool: raise ValueError("Actualisation FFHB invalide.")
        else:
            if not isinstance(value,str): raise ValueError("Lien FFHB invalide.")
            value=value.strip()
            if value:
                # Reject arbitrary URLs but retain the user's exact valid link.
                (ffhb_reference if field=="ffhb_url" else ffhb_calendar_reference)(value)
        preferences.setdefault(key,{})[field]=value
        return {"ok":True,"ffhb_preferences":preferences[key]}
    if action=="save_profile":
        name=data.get("name","")
        if not isinstance(name,str) or not name.strip() or len(name)>120 or not name.isprintable():
            raise ValueError("Donne un nom à la configuration (120 caractères maximum).")
        name=name.strip()
        if any(k!=key and v["name"].casefold()==name.casefold() for k,v in rows.items()):
            raise ValueError("Ce nom de configuration existe déjà. Charge-la pour la modifier ou choisis un autre nom.")
        raw=data.get("config")
        if not isinstance(raw,dict): raise ValueError("Configuration invalide.")
        config={k:v for k,v in raw.items() if k in PROFILE_FIELDS}
        plan=prepare_overlays(build_pack(config,defaults,default_layout))
        for scene in plan["scenes"]: overlay_validator(scene["overlay"])
        if config.get("origin","")!="": validate_origin(config["origin"])
        if not key:
            if len(rows)>=40: raise ValueError("Limite de 40 configurations enregistrées.")
            key=secrets.token_hex(16)
        rows[key]={"name":name,"config":config,"updated":datetime.now(timezone.utc).isoformat()}
        state["last"]=key
        preferences.pop(key,None)
    elif action=="load_profile" and key:
        state["last"]=key
    elif action=="delete_profile" and key:
        del rows[key]
        preferences.pop(key,None)
        if state.get("last")==key: state["last"]=""
    else:
        raise ValueError("Action de configuration invalide.")
    return profile_view(state)
