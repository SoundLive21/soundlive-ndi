"""Generate independent OBS scene collections and editable SoundLive graphics."""
import re
import secrets
import uuid
import textwrap
from urllib.parse import urlsplit, urlencode
from datetime import datetime

PACKS = {"seminaire": "Séminaire", "interview": "Interview", "sport": "Sport"}
SPORT_TABLE_LIMIT = 36
SPORT_TABLE_PAGE = 12

def sport_table_rows(data, key):
    """Validate editable rows; never turn missing results into invented zeroes."""
    raw=data.get(key,[])
    if not isinstance(raw,list) or len(raw)>SPORT_TABLE_LIMIT:
        raise ValueError("Maximum 36 lignes par tableau Sport.")
    fields={"standings":("team","played","won","drawn","lost","difference","points"),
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
            limit=36 if field=="team" else 30 if field in ("home","away") else 10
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
                if not re.fullmatch(r"[+-]?[0-9]{1,3}" if signed else r"[0-9]{1,3}",v):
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
        result.append(cleaned)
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
    if show_event_date:
        try: event_date=datetime.strptime(event_date,"%Y-%m-%d").strftime("%d/%m/%Y")
        except ValueError: raise ValueError("Renseigne la date de l’événement.")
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
    slides=field("slides","",220)
    home=field("home","DOMICILE",25)
    away=field("away","EXTÉRIEUR",25)
    host=field("score_host","",128)
    guest=field("guest","Nom de l’invité",60)
    speaker=field("speaker","Nom de l’intervenant",60)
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
        if show_event_date: layers.append(txt("Date",155,485,950,50,event_date,38))
        if timekey=="pause" and pause_minutes:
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
        pages=max(1,(len(rows)+SPORT_TABLE_PAGE-1)//SPORT_TABLE_PAGE)
        standings=key=="standings"
        def line(*values):
            if standings:
                rank,team,j,g,n,p,diff,points=values
                return f"{rank:>3}  {team:<36}  {j:>3}  {g:>3}  {n:>3}  {p:>3}  {diff:>5}  {points:>4}"
            date,time,local,visitor=values
            return f"{date:<10}  {time:<5}  {local:<30}  {visitor:<30}"
        def row_layer(name,y,content,bg,foreground="#ffffff"):
            item=layer("text",name,85,y,1750,54,content,34,bg,True)
            item.update(font="monospace",foreground=foreground,transition="none")
            return item
        def tint(amount):
            c=[int(primary[i:i+2],16) for i in (1,3,5)]
            return "#"+"".join(f"{round(v+(255-v)*amount):02x}" for v in c)
        # One independently editable layer per row; 12 rows fit the existing 18-layer ceiling.
        header_fg="#101820" if sum(int(accent[i:i+2],16)*w for i,w in ((1,.299),(3,.587),(5,.114)))>168 else "#ffffff"
        for page in range(pages):
            start=page*SPORT_TABLE_PAGE
            name=title+(f" {page+1}/{pages}" if pages>1 else "")
            layers=[rect("Fond",0,0,1920,1080),
                    txt("Titre",85,40,1550,90,title.upper()+(f"  {page+1}/{pages}" if pages>1 else ""),64),
                    txt("Événement",85,135,1550,65,event,34),
                    row_layer("Colonnes",218,line("R","ÉQUIPE","J","G","N","P","DIFF","PTS") if standings else
                              line("DATE","HEURE","DOMICILE","EXTÉRIEUR"),accent,header_fg)]
            for index,row in enumerate(rows[start:start+SPORT_TABLE_PAGE]):
                if standings:
                    rank=start+index+1
                    content=line(str(rank),row["team"],*(row[k] or "—" for k in ("played","won","drawn","lost","difference","points")))
                    label=f"Ligne {rank}"
                else:
                    date=datetime.strptime(row["date"],"%Y-%m-%d").strftime("%d/%m/%Y") if row["date"] else "—"
                    content=line(date,row["time"] or "—",row["home"],row["away"])
                    label=f"Match {start+index+1}"
                layers.append(row_layer(label,284+index*60,content,tint(.11 if index%2 else .06)))
            if not rows:
                layers.append(txt("Tableau vide",85,320,1750,90,"Aucune donnée renseignée",38,"center"))
            add(name,layers,standalone=True)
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
        # A duplicate camera cannot supply an independent interview angle.
        pip=[camera(wide_camera-1)]
        pip_layers=[]
        distinct=wide_camera!=interview_camera and (not cameras[wide_camera-1] or cameras[wide_camera-1]!=cameras[interview_camera-1])
        if distinct:
            pip.append(camera(interview_camera-1,(1248,622,608,342)))
            pip_layers=[txt("Titre interview",1228,576,648,46,"INTERVIEW",28,"center",accent,True),
                        rect("Bordure gauche",1228,622,20,342,accent),
                        rect("Bordure droite",1856,622,20,342,accent),
                        rect("Bordure basse",1228,964,648,20,accent),
                        txt("Invité",1228,984,648,54,guest,30,"center",primary,True)]
        add("Plan large + interview",pip_layers,pip,standalone=True)
        for key,team in (("home",home),("away",away)):
            side="domicile" if key=="home" else "extérieur"
            for title,person_key in (("Coach","coach"),("Capitaine","captain")):
                person=field(person_key+"_"+key,title+" "+team,60)
                add("Interview – "+title.lower()+" "+side,lower(person,title+" · "+team),[camera(interview_camera-1)])
    if pack=="sport":
        table_scenes("standings","Classement")
        table_scenes("upcoming_matches","Prochains matchs")
        sport_slate("Pause","C'EST LA MI-TEMPS","pause")
    else: slate("Pause","ON SE RETROUVE BIENTÔT","pause")
    slate("Fin","MERCI DE NOUS AVOIR SUIVIS")
    # Full-scene backdrop must sit behind video; separate the background in OBS.
    return {"event":event,"pack":pack,"scenes":scenes,"seven_stinger_path":seven_stinger_path if pack=="sport" and use_stinger else "","stinger_path":stinger_path if pack=="sport" and use_stinger else ""}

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

def collection(plan, tokens, origin, sport_graphics_token=None):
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
    for n,scene in enumerate(plan["scenes"]):
        items=[]
        def append(s,box=(0,0,1920,1080)):
            items.append(item(s,box,len(items)+1))
        # Non-fullscreen camera layouts use an OBS color source behind video.
        # The overlay must not cover the video windows, so the generator removes
        # the full-frame shape from its stored overlay before exporting.
        if any(tuple(v["box"])!=(0,0,1920,1080) for v in scene["videos"]):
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
            append(shared[key],video["box"])
            if scene.get("seven"): items[-1]["visible"]=(len(items)==scene["seven_camera"])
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
    "speaker","guest","role","home","away","score_host","coach_home","coach_away",
    "captain_home","captain_away","partners","event_date","origin","stinger_path",
    "seven_stinger_path","show_event_date","show_period","show_penalties","use_stinger",
    "camera_count","interview_camera","wide_camera","seven_camera","pause_minutes","start","standings","upcoming_matches")
    + tuple(key+str(i) for i in range(1,9) for key in ("cam","cam_name")))
PROFILE_ACTIONS = {"save_profile","load_profile","delete_profile"}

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
            "active_profile":{"id":key,**rows[key]} if key in rows else None}

def profile_mutation(state,data,defaults,default_layout,overlay_validator):
    from datetime import timezone
    action=data.get("action")
    rows=state["profiles"]
    key=data.get("id","")
    if not isinstance(key,str) or (key and key not in rows):
        raise ValueError("Configuration introuvable.")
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
    elif action=="load_profile" and key:
        state["last"]=key
    elif action=="delete_profile" and key:
        del rows[key]
        if state.get("last")==key: state["last"]=""
    else:
        raise ValueError("Action de configuration invalide.")
    return profile_view(state)
