#!/usr/bin/env python3
"""Agent de diagnostic en lecture seule SoundLive NDI, Windows/Linux."""
import argparse
import configparser
import math
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import platform
import re
import socket
import sys
import time
import threading
import struct
import subprocess
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

from diagnostic import Diagnostic, battery_info, CpuTemperature
from commun import RegieTransport, release_number
from agent_update import checked_package, fetch_package, install_linux, stage_windows

VERSION = "1.1.8"
LOGGER = logging.getLogger("emetteur")

def usbmon_header(packet):
    if len(packet)!=48 or packet[8] not in (ord("C"),ord("E")) or packet[9] not in (0,3):
        return None
    bus=struct.unpack_from("=H",packet,12)[0]
    status,length=struct.unpack_from("=iI",packet,28)
    error=bool(status or packet[8]==ord("E"))
    if packet[9]==0:
        error=error or struct.unpack_from("=i",packet,40)[0]>0
    return bus,packet[11],bool(packet[10]&128),length if not status and packet[8]==ord("C") else 0,int(error)

def usbpcap_header(packet):
    if len(packet)!=27:
        return None
    header,_,status,_,info,bus,dev,endpoint,transfer,length=struct.unpack("<HQIHBHHBBI",packet)
    if header<27 or transfer not in (0,3) or not 1<=dev<=127:
        return None
    incoming=bool(endpoint&128)
    completed=bool(info&1)
    # IN payload is reported on completion; OUT payload on submission.
    # USBPcap OUT is submitted bytes, not confirmed wire throughput.
    count=length if incoming==completed and (not completed or status==0) else 0
    return bus,dev,incoming,count,int(completed and status!=0)

def usbpcap_devices(output):
    """Extcap lists real USB addresses separately from composite child nodes."""
    result={}
    children={}
    for line in output.splitlines():
        if not line.startswith("value "):continue
        fields=dict(re.findall(r"\{([a-z]+)=([^{}]*)\}",line))
        value=fields.get("value","")
        child=re.fullmatch(r"([1-9][0-9]{0,2})_[0-9]+",value)
        if child:
            address=int(child.group(1))
            label=fields.get("display","").strip()
            if address<=127 and label and label not in children.setdefault(address,[]):
                children[address].append(label)
            continue
        if not re.fullmatch(r"[1-9][0-9]{0,2}",value) or fields.get("enabled")!="true":continue
        address=int(value)
        if address>127:continue
        name=re.sub(r"^\[\d+\]\s*","",fields.get("display","")).strip()
        if name:result[address]=name[:100]
    for address,name in list(result.items()):
        # Composite devices can expose their actual product name in a child.
        labels=[x for x in children.get(address,[]) if x!=name]
        if labels:result[address]=(name+" / "+ " / ".join(labels))[:100]
    return result

def usbpcap_root_instance(link):
    # Compare locally with Win32_PnPEntity.PNPDeviceID; never export the instance.
    match=re.search(r"(USB#ROOT_HUB[^#]*#[^#]+)#\{[0-9a-f-]+\}",link,re.I)
    return match.group(1).replace("#","\\").casefold() if match else ""

class USBMonitor:
    """Optional header-only accounting; never stores packet payloads."""
    def __init__(self, config, folder):
        self.lock=threading.Lock()
        self.inventory_wakeup=threading.Event()
        self.controllers=[]
        self.buses={}
        self.bus_numbers={}
        self.capture_devices={}
        self.capture_roots={}
        self.capture_exe=None
        self.counters={}
        self.dropped=0
        self.inventory_state="pending"
        self.measure_state="disabled"
        self.last=time.monotonic()
        enabled=config.get("usb_capture") is True
        try:
            local=json.loads((folder/"usb-monitor.json").read_text(encoding="utf-8-sig"))
            enabled=local.get("enabled") is True
        except (OSError,ValueError,AttributeError):
            pass
        threading.Thread(target=self.inventory,daemon=True).start()
        if enabled:
            self.measure_state="pending"
            threading.Thread(target=self.measure,daemon=True).start()

    def inventory(self):
        while True:
            try:
                controllers=self.windows_inventory() if sys.platform=="win32" else self.linux_inventory()
                if sys.platform=="win32":self.refresh_windows_topology(controllers)
                with self.lock:
                    self.controllers=controllers
                    self.inventory_state="ready"
            except (OSError,ValueError,subprocess.SubprocessError):
                with self.lock:
                    self.inventory_state="unavailable"
                    self.controllers=[]
            self.inventory_wakeup.wait(30)
            self.inventory_wakeup.clear()

    @staticmethod
    def linux_inventory():
        root=Path("/sys/bus/usb/devices")
        controllers={}
        buses={}
        def read(p,key,default=""):
            try:return (p/key).read_text().strip()
            except OSError:return default
        for p in sorted(root.glob("usb[0-9]*")):
            bus=int(read(p,"busnum","0"))
            if not bus:continue
            parent=p.resolve().parent
            controller=controllers.setdefault(str(parent),{"name":parent.name,"id":parent.name,"buses":[],"devices":[]})
            try:speed=float(read(p,"speed","0"))
            except ValueError:speed=0
            controller["buses"].append({"bus":bus,"speed":speed})
            buses[bus]=controller
        for p in sorted(root.iterdir()):
            if ":" in p.name or p.name.startswith("usb"):continue
            if not (p/"idVendor").is_file():continue
            try:bus=int(read(p,"busnum"));dev=int(read(p,"devnum"));speed=float(read(p,"speed","0"))
            except ValueError:continue
            if bus not in buses:continue
            c=buses[bus]
            if len(c["devices"])>=24:continue
            label=read(p,"product") or read(p,"manufacturer") or p.name
            c["devices"].append({"name":label[:100],"id":(read(p,"idVendor")+":"+read(p,"idProduct"))[:80],
                "bus":bus,"address":dev,"port":p.name,"speed":speed})
        return list(controllers.values())[:8]

    @staticmethod
    def windows_inventory():
        script=r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$rows = @(
 Get-CimInstance Win32_USBController | ForEach-Object {
  $c = $_
  $associated = @(Get-CimAssociatedInstance -InputObject $c -Association Win32_USBControllerDevice)
  $roots = @($associated | Where-Object { $_.PNPDeviceID -match '^USB\\ROOT_HUB' } | ForEach-Object { [string]$_.PNPDeviceID })
  $dev = @($associated |
   Where-Object { $_.PNPDeviceID -match '^USB\\(VID_|ROOT_HUB)' -and $_.PNPDeviceID -notmatch '&MI_[0-9A-F]{2}' } |
   Sort-Object PNPDeviceID -Unique | Select-Object -First 24 |
   ForEach-Object { @{name=[string]$_.Name; id=[string](($_.PNPDeviceID -split '\\')[1]); problem=[int]$_.ConfigManagerErrorCode} })
  @{name=[string]$c.Name; id=[string]$c.PNPDeviceID; devices=$dev; buses=@(); roots=$roots}
 }
)
ConvertTo-Json -InputObject $rows -Depth 5 -Compress
"""
        exe=Path(os.environ.get("SystemRoot",r"C:\Windows"))/"System32/WindowsPowerShell/v1.0/powershell.exe"
        result=subprocess.run([str(exe),"-NoProfile","-NonInteractive","-Command",script],
            capture_output=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW,check=True)
        rows=json.loads(result.stdout.decode("utf-8-sig"))
        if not isinstance(rows,list):raise ValueError("Inventaire USB invalide")
        return [{"name":str(c.get("name",""))[:100],"id":str(c.get("id",""))[:100],"buses":[],"roots":[str(x).casefold() for x in c.get("roots",[])],
            "devices":[{"name":str(d.get("name",""))[:100],"id":str(d.get("id",""))[:80],"problem":d.get("problem")}
                       for d in c.get("devices",[])[:24] if isinstance(d,dict)]}
                for c in rows[:8] if isinstance(c,dict)]

    @staticmethod
    def windows_root(name):
        import ctypes as c
        from ctypes import wintypes as w
        k=c.WinDLL("kernel32",use_last_error=True)
        k.CreateFileW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,c.c_void_p,w.DWORD,w.DWORD,w.HANDLE]
        k.CreateFileW.restype=w.HANDLE
        k.DeviceIoControl.argtypes=[w.HANDLE,w.DWORD,c.c_void_p,w.DWORD,c.c_void_p,w.DWORD,c.POINTER(w.DWORD),c.c_void_p]
        k.DeviceIoControl.restype=w.BOOL
        k.CloseHandle.argtypes=[w.HANDLE];k.CloseHandle.restype=w.BOOL
        handle=k.CreateFileW("\\\\.\\"+name,0,3,None,3,0,None)
        if handle==c.c_void_p(-1).value or not handle:return ""
        try:
            buf=c.create_unicode_buffer(2048);size=w.DWORD()
            # IOCTL_USBPCAP_GET_HUB_SYMLINK (read-only).
            if k.DeviceIoControl(handle,0x22200c,None,0,buf,c.sizeof(buf),c.byref(size),None):
                return usbpcap_root_instance(buf.value)
            return ""
        finally:k.CloseHandle(handle)

    def refresh_windows_topology(self,controllers):
        with self.lock:
            exe=self.capture_exe
            names=list(self.buses)
            roots=dict(self.capture_roots)
        devices={}
        if exe:
            for name in names:
                if not roots.get(name):
                    try:roots[name]=self.windows_root(name)
                    except OSError:pass
                try:
                    output=subprocess.run([str(exe),"--extcap-interface","\\\\.\\"+name,"--extcap-config"],
                        capture_output=True,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW,check=True)
                    devices[name]=usbpcap_devices(output.stdout.decode("utf-8","replace"))
                except (OSError,ValueError,subprocess.SubprocessError):
                    devices[name]={}
        for c in controllers:
            root_ids=c.pop("roots",[])
            c["capture_sources"]=[name for name,root in roots.items() if root and root in root_ids]
        with self.lock:
            self.capture_roots.update(roots)
            self.capture_devices=devices

    def count(self, row, source):
        if row is None:return
        bus,dev,incoming,length,error=row
        if not 1<=bus<=65535 or not 1<=dev<=127:return
        with self.lock:
            self.bus_numbers[source]=bus
            key=(source,bus,dev)
            c=self.counters.setdefault(key,[0,0,0])
            c[0 if incoming else 1]+=length
            c[2]+=error

    def measure(self):
        if sys.platform=="win32":
            try:self.windows_measure()
            except (OSError,ValueError,subprocess.SubprocessError):
                with self.lock:self.measure_state="unavailable"
            return
        try:
            if not Path("/dev/usbmon0").exists() and os.geteuid()==0:
                subprocess.run(["modprobe","usbmon"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5,check=False)
            import fcntl
            import ctypes as c
            import select
            fd=os.open("/dev/usbmon0",os.O_RDONLY)
            try:
                # MON_IOCX_GET with alloc=0 retrieves the header and discards
                # the captured payload in the kernel; read(2) would leave it queued.
                header=c.create_string_buffer(48)
                args=struct.pack("@PPP",c.addressof(header),0,0)
                command=0x40009206 | (len(args)<<16)
                poll=select.poll();poll.register(fd,select.POLLIN)
                with self.lock:self.measure_state="ready"
                check=time.monotonic()
                while True:
                    events=poll.poll(1000)
                    if events:
                        if not events[0][1]&select.POLLIN:raise OSError("USB monitor closed")
                        fcntl.ioctl(fd,command,args)
                        self.count(usbmon_header(header.raw),"usbmon")
                    if time.monotonic()-check>=3:
                        check=time.monotonic()
                        stats=bytearray(8)
                        try:
                            fcntl.ioctl(fd,0x80089203,stats,True)
                            with self.lock:self.dropped+=struct.unpack("=II",stats)[1]
                        except OSError:pass
            finally:os.close(fd)
        except PermissionError:
            with self.lock:self.measure_state="permission"
        except (OSError,ValueError,subprocess.SubprocessError):
            with self.lock:self.measure_state="driver_missing" if not Path("/dev/usbmon0").exists() else "unavailable"

    @staticmethod
    def windows_job(proc):
        # Kill capture subprocesses even if the agent is terminated from the tray.
        import ctypes as c
        from ctypes import wintypes as w
        class Basic(c.Structure):
            _fields_=[("process",c.c_int64),("job",c.c_int64),("flags",w.DWORD),
                ("min",c.c_size_t),("max",c.c_size_t),("active",w.DWORD),("affinity",c.c_size_t),
                ("priority",w.DWORD),("scheduling",w.DWORD)]
        class IO(c.Structure):
            _fields_=[(x,c.c_uint64) for x in ("read","write","other","read_bytes","write_bytes","other_bytes")]
        class Extended(c.Structure):
            _fields_=[("basic",Basic),("io",IO),("process_memory",c.c_size_t),("job_memory",c.c_size_t),
                ("peak_process",c.c_size_t),("peak_job",c.c_size_t)]
        k=c.WinDLL("kernel32",use_last_error=True)
        k.CreateJobObjectW.argtypes=[c.c_void_p,w.LPCWSTR];k.CreateJobObjectW.restype=w.HANDLE
        k.SetInformationJobObject.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD];k.SetInformationJobObject.restype=w.BOOL
        k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE];k.AssignProcessToJobObject.restype=w.BOOL
        k.CloseHandle.argtypes=[w.HANDLE];k.CloseHandle.restype=w.BOOL
        job=k.CreateJobObjectW(None,None)
        if not job:raise OSError("USB capture job unavailable")
        info=Extended();info.basic.flags=0x2000
        if not k.SetInformationJobObject(job,9,c.byref(info),c.sizeof(info)) or not k.AssignProcessToJobObject(job,int(proc._handle)):
            k.CloseHandle(job);raise OSError("USB capture job unavailable")
        return k,job

    def windows_measure(self):
        import ctypes as c
        from ctypes import wintypes as w
        roots=[Path(os.environ[k]) for k in ("ProgramFiles","ProgramFiles(x86)") if os.environ.get(k)]
        paths=[root/relative for root in roots for relative in ("USBPcap/USBPcapCMD.exe","Wireshark/extcap/USBPcapCMD.exe")]
        exe=next((p for p in paths if p.is_file()),None)
        if exe is None:
            with self.lock:self.measure_state="driver_missing"
            return
        if not c.windll.shell32.IsUserAnAdmin():
            with self.lock:self.measure_state="permission"
            return
        k=c.WinDLL("kernel32",use_last_error=True)
        query=k.QueryDosDeviceW;query.argtypes=[w.LPCWSTR,w.LPWSTR,w.DWORD];query.restype=w.DWORD
        buf=c.create_unicode_buffer(65536)
        n=query(None,buf,len(buf))
        names=sorted({x for x in buf[:n].split("\0") if re.fullmatch(r"USBPcap[1-9][0-9]*",x,re.I)})[:8] if n else []
        if not names:
            with self.lock:self.measure_state="driver_missing"
            return
        roots={}
        for name in names:
            try:roots[name]=self.windows_root(name)
            except OSError:pass
        with self.lock:
            self.capture_exe=exe
            self.capture_roots=roots
            for name in names:self.buses[name]="pending"
            self.measure_state="ready"
        for name in names:
            threading.Thread(target=self.windows_bus,args=(exe,name),daemon=True).start()
        self.inventory_wakeup.set()

    def windows_bus(self,exe,name):
        proc=None;job=None
        try:
            proc=subprocess.Popen([str(exe),"-d","\\\\.\\"+name,"-A","-s","27","-o","-"],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
            k,job=self.windows_job(proc)
            stream=proc.stdout
            header=stream.read(24)
            if len(header)!=24 or header[:4] not in (b"\xd4\xc3\xb2\xa1",b"\x4d\x3c\xb2\xa1") or struct.unpack_from("<I",header,20)[0]!=249:
                raise ValueError("Unexpected USBPcap header")
            with self.lock:self.buses[name]="ready"
            while True:
                rec=stream.read(16)
                if len(rec)!=16:break
                _,_,size,_=struct.unpack("<IIII",rec)
                if size>27:raise ValueError("Unexpected USBPcap snapshot")
                packet=stream.read(size)
                if len(packet)!=size:break
                self.count(usbpcap_header(packet),name)
        except (OSError,ValueError,subprocess.SubprocessError):
            pass
        finally:
            if job:k.CloseHandle(job)
            if proc:
                if proc.poll() is None:proc.kill()
                try:proc.wait(timeout=2)
                except subprocess.TimeoutExpired:pass
            with self.lock:self.buses[name]="unavailable"

    def sample(self):
        now=time.monotonic()
        with self.lock:
            interval=max(.01,now-self.last);self.last=now
            counts=self.counters;self.counters={}
            controllers=self.controllers
            state=self.measure_state
            inventory=self.inventory_state
            sources=dict(self.buses)
            bus_numbers=dict(self.bus_numbers)
            device_names=dict(self.capture_devices)
            dropped=self.dropped;self.dropped=0
        if sources and all(v=="unavailable" for v in sources.values()):state="unavailable"
        elif sources and not any(v=="ready" for v in sources.values()):state="pending"
        grouped={}
        for (source,bus,dev),(rx,tx,errors) in counts.items():
            row=grouped.setdefault((source,bus),{"source":source,"bus":bus,"rx":0,"tx":0,"errors":0,"devices":[]})
            row["rx"]+=rx;row["tx"]+=tx;row["errors"]+=errors
            row["devices"].append({"address":dev,"name":device_names.get(source,{}).get(dev,""),"rx":round(rx*8/interval/1e6,3),"tx":round(tx*8/interval/1e6,3),"errors":errors})
        if sys.platform!="win32" and state=="ready":
            for controller in controllers:
                for bus in controller["buses"]:
                    b=bus["bus"];row=grouped.setdefault(("usbmon",b),{"source":"usbmon","bus":b,"rx":0,"tx":0,"errors":0,"devices":[]})
                    seen={d["address"] for d in row["devices"]}
                    for d in controller["devices"]:
                        if d["bus"]==b and d["address"] not in seen:
                            row["devices"].append({"address":d["address"],"name":d["name"],"rx":0,"tx":0,"errors":0})
        if sys.platform=="win32":
            for source,source_state in sources.items():
                if source_state!="ready":continue
                bus=bus_numbers.get(source)
                grouped.setdefault((source,bus),{"source":source,"bus":bus,"rx":0,"tx":0,"errors":0,"devices":[]})
            for row in grouped.values():
                if sources.get(row["source"])!="ready":continue
                seen={d["address"] for d in row["devices"]}
                for addr,name in device_names.get(row["source"],{}).items():
                    if addr not in seen:row["devices"].append({"address":addr,"name":name,"rx":0,"tx":0,"errors":0})
        for row in grouped.values():
            row["rx"]=round(row["rx"]*8/interval/1e6,3);row["tx"]=round(row["tx"]*8/interval/1e6,3)
            row["devices"]=sorted(row["devices"],key=lambda d:(bool(d["errors"]),d["rx"]+d["tx"]),reverse=True)[:24]
        # Prioritize active/error devices; retain idle devices up to the report limit.
        return {"usb":{"inventory":inventory,"state":state,"method":"USBPcap" if sys.platform=="win32" else "usbmon",
            "controllers":controllers,"buses":list(grouped.values())[:16],"sources":sources,"dropped":dropped,"interval":round(interval,2)}}

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def capture_metrics():
    """Read fresh local Capture telemetry; never accept remote commands. Reports expire after 8 seconds."""
    if sys.platform != "win32" or not os.environ.get("LOCALAPPDATA"):
        return {}
    path = Path(os.environ["LOCALAPPDATA"]) / "SoundLiveCapture" / "capture-status.ini"
    try:
        raw = path.read_bytes()
        if len(raw) > 32768:
            return {}
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "mbcs"))
        c = parser["Capture"]
        if abs(time.time() - c.getint("Heartbeat")) > 8:
            return {}
        fps = c.getfloat("FPS")
        if not math.isfinite(fps):
            return {}
        return {"capture_active": c.getboolean("Active"), "capture_name": c.get("Name", "")[:128],
                "capture_fps": max(0, min(240, fps)), "capture_receivers": max(0, min(10000, c.getint("Receivers"))),
                "capture_width": max(0, min(16384, c.getint("Width"))), "capture_height": max(0, min(16384, c.getint("Height"))),
                "capture_audio": c.getboolean("Audio"), "capture_duration": max(0, c.getint("Duration"))}
    except (OSError, UnicodeError, ValueError, KeyError, configparser.Error):
        return {}

def run(config, status_path=None, cache_path=None):
    opener = None
    previous_transport = None
    previous_state = None
    update = {}
    update_lock = threading.Lock()
    restart = threading.Event()
    attempted = set()
    def update_status(job,state,detail=''):
        with update_lock:
            update.clear(); update.update(id=job['id'],target=job['target'],release=job['release'],state=state,detail=detail[:250])
        LOGGER.info('Mise à jour agent %s : %s',job['target'],state)
    def update_snapshot():
        with update_lock: return dict(update)
    def status(state, detail="", last_success=None):
        nonlocal previous_state
        if state != previous_state:
            labels = {"connecting": "Connexion à la régie en cours", "online": "Agent connecté à la régie", "offline": "Connexion à la régie perdue"}
            LOGGER.log(logging.WARNING if state == "offline" else logging.INFO,
                       "%s%s", labels.get(state, state), f" : {detail}" if detail else "")
            previous_state = state
        if status_path is None:
            return
        try:
            tmp = status_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"state":state,"detail":detail,"last_success":last_success,"version":VERSION,"updated":time.time(),"transport":opener.active_kind if opener else None,"address":opener.active_address if opener else None,"update":update_snapshot()}), encoding="utf-8")
            tmp.replace(status_path)
        except OSError:
            pass
    last_success = None
    status("connecting")
    server = config["server"].rstrip("/")
    url = urlsplit(server)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.path or url.query or url.fragment:
        raise ValueError("Adresse de régie invalide.")
    token = config["token"]
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        raise ValueError("Jeton invalide.")
    host = config.get("host") or socket.gethostname()
    if not isinstance(host,str) or not 1 <= len(host) <= 128 or not host.isprintable():
        raise ValueError("Nom d'émetteur invalide.")
    opener = RegieTransport(server, host, token, "agent", cache_path=cache_path)
    diag = Diagnostic()
    temperature = CpuTemperature()
    usb = USBMonitor(config, status_path.parent if status_path else cache_path.parent if cache_path else Path(__file__).resolve().parent)
    latency = None
    def apply_update(job):
        try:
            transport=RegieTransport(server,host,token,"agent",cache_path=cache_path)
            archive,signature=fetch_package(transport,server,host,token,job)
            files=checked_package(archive,signature,job["release"],job["target"],VERSION)
            if sys.platform=="win32":
                if status_path is None:
                    raise RuntimeError("Lance l'agent depuis son icône Windows.")
                stage_windows(status_path.parent,job,archive,signature)
                update_status(job,"awaiting_approval")
            else:
                update_status(job,"installing")
                install_linux(Path(__file__).resolve().parent,files)
                restart.set()
        except Exception as exc:
            update_status(job,"failed",str(exc))
            LOGGER.warning("Mise à jour agent refusée : %s",str(exc))
    while True:
        if restart.is_set():
            logging.shutdown()
            os.execv(sys.executable,[sys.executable,*sys.argv])
        started = time.monotonic()
        try:
            profile = opener.discover()
            data = diag.sample(profile.get("private") or server)
            data = {k:data.get(k) for k in ("cpu_pct","ram_total","ram_used","disk_total","disk_used","disk_free","interfaces","os","architecture")}
            data.update(battery_info())
            data.update(temperature.sample())
            data.update(usb.sample())
            data.update(capture_metrics())
            payload = json.dumps({"host":host,"version":VERSION,"timestamp":int(time.time()),"latency_ms":latency,"diagnostic":data,"update_capable":True,"update":update_snapshot()},allow_nan=False).encode()
            signature = hmac.new(bytes.fromhex(token),payload,hashlib.sha256).hexdigest()
            request = Request(server+"/api/emetteur/poll",data=payload,headers={"Content-Type":"application/json","X-SoundLive-Agent":signature})
            before = time.monotonic()
            with opener.open(request,timeout=5) as response:
                answer=json.loads(response.read(16384))
            job=answer.get("update")
            if isinstance(job,dict) and isinstance(job.get("id"),str) and re.fullmatch(r"[a-f0-9]{32}",job["id"]) and release_number(job.get("target"))>release_number(VERSION) and release_number(job.get("release")):
                if job["id"] not in attempted:
                    attempted.add(job["id"])
                    update_status(job,"downloading")
                    threading.Thread(target=apply_update,args=(job,),daemon=True).start()
            latency = round((time.monotonic()-before)*1000,1)
            last_success = time.time()
            current_transport = (opener.active_kind, opener.active_address)
            if current_transport != previous_transport:
                LOGGER.info("Transport HTTPS : %s — %s", "ACME/public" if opener.active_kind == "public" else "privé SoundLive", opener.active_address)
                previous_transport = current_transport
            status("online", last_success=last_success)
        except Exception as exc:
            print("Diagnostic non transmis : "+str(exc),file=sys.stderr,flush=True)
            latency = None
            status("offline", str(exc), last_success)
        time.sleep(max(0.25,3-(time.monotonic()-started)))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--config",type=Path,required=True)
    parser.add_argument("--status",type=Path)
    parser.add_argument("--log",type=Path)
    args=parser.parse_args()
    if sys.platform != "win32" and not sys.platform.startswith("linux"):
        parser.error("Windows et Linux uniquement.")
    if args.log:
        from logging.handlers import RotatingFileHandler
        handler = RotatingFileHandler(args.log, maxBytes=512_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s.%(msecs)03d [%(levelname)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"))
        class LogStream:
            def write(self, message):
                if message.strip():
                    logger.error(message.strip())
            def flush(self):
                pass
        logger = LOGGER
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        sys.stderr = LogStream()
        logger.info("Agent démarré — version %s", VERSION)
    try:
        run(json.loads(args.config.read_text(encoding="utf-8-sig")), args.status,
            (args.status.parent if args.status else args.config.parent) / "transport.json")
    except Exception:
        if args.log:
            logger.exception("Arrêt de l’agent")
        raise

if __name__ == "__main__":
    main()
