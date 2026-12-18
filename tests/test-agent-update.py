#!/usr/bin/env python3
"""Verify signed desktop-agent update validation and rollback, without network."""
import ast
import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import threading
import time
import secrets
import sys
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import agent_update as au
from commun import release_number

assert au.agent_version(b'VERSION = "1.1.3"\n') == "1.1.3"
files={name:b'# new\n' for name in au.FILES+au.WINDOWS_FILES}
files["agent-emetteur.py"]=b'VERSION = "1.1.4"\n'
with patch.object(au,"verify_release") as verify, patch.object(au,"archive_files",return_value=files):
    assert au.checked_package(b"zip",b"sig","1.4.216","1.1.4","1.1.3")==files
    verify.assert_called_once()
    for target in ("1.1.3","1.1.5"):
        try: au.checked_package(b"zip",b"sig","1.4.216",target,"1.1.3")
        except ValueError: pass
        else: raise AssertionError("Wrong target accepted")
with patch.object(au,"verify_release",side_effect=ValueError("Invalid signature")), patch.object(au,"archive_files") as extract:
    try: au.checked_package(b"zip",b"bad","1.4.216","1.1.4","1.1.3")
    except ValueError: pass
    else: raise AssertionError("Bad signature accepted")
    extract.assert_not_called()

with tempfile.TemporaryDirectory() as folder:
    root=Path(folder)
    for name in au.FILES: (root/name).write_bytes(b"old")
    (root/"config.json").write_text('{"token":"test"}')
    real=au.replace_preserving_permissions
    def fail(source,destination):
        if Path(source).name=="diagnostic.py" and Path(source).parent.name!="backup":
            raise OSError("simulated failure")
        return real(source,destination)
    with patch.object(au,"replace_preserving_permissions",side_effect=fail):
        try: au.install_linux(root,files)
        except OSError: pass
        else: raise AssertionError("Failure not propagated")
    assert all((root/name).read_bytes()==b"old" for name in au.FILES)
    au.install_linux(root,files)
    assert all((root/name).read_bytes()==files[name] for name in au.FILES)
    assert json.loads((root/"config.json").read_text())=={"token":"test"}

src=ast.parse(Path("tableau.py").read_text(encoding="utf-8"))
names={"emitter_update_view","emitter_update_request","emitter_package","emitter_poll","scoreboard_report"}
token="a"*64
ns={"EMITTER_UPDATES":{},"EMITTER_REPORTS":{},"EMITTER_UPDATE_AGE":1800,
    "EMITTER_AGENT_VERSION":"1.1.4","SOFTWARE_VERSION":"1.4.216","ONLINE_AGE":12,
    "LOCK":threading.Lock(),"emitter_keys":lambda:{"cam":token},"release_number":release_number,
    "time":time,"secrets":secrets,"hmac":hmac,"sha256":hashlib.sha256}
exec(compile(ast.Module(body=[node for node in src.body if isinstance(node,ast.FunctionDef) and node.name in names],type_ignores=[]),"tableau.py","exec"),ns)
def poll(version,capable=True,update=None):
    value={"host":"CAM","version":version,"timestamp":int(time.time()),"diagnostic":{},"update_capable":capable,"update":update or {}}
    raw=json.dumps(value).encode()
    sig=hmac.new(bytes.fromhex(token),raw,hashlib.sha256).hexdigest()
    return ns["emitter_poll"](value,raw,sig,"127.0.0.1")
assert poll("1.1.2",False)[0]==200
assert ns["emitter_update_request"]("CAM")[0]==409
assert poll("1.1.3")[0]==200
status,result=ns["emitter_update_request"]("CAM")
assert status==200
job=result["update"]
assert ns["emitter_update_request"]("CAM")[0]==409
assert poll("1.1.3")[1]["update"]["id"]==job["id"]
assert poll("1.1.3",update={"id":job["id"],"state":"awaiting_approval"})[1]["update"]["state"]=="awaiting_approval"
assert "update" not in poll("1.1.4")[1]
assert ns["EMITTER_UPDATES"]["cam"]["state"]=="success"
assert ns["emitter_update_request"]("CAM")[0]==409
assert ns["emitter_package"]({"host":"cam","id":job["id"],"timestamp":int(time.time())},b"{}", "bad")[0]==403
print("OK: agent version, signature gate, rollback, migration, update request and confirmation.")
