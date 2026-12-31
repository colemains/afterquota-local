"""Scheduling tools for commands and MCP clients. No network listener or model required."""
import json
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

from . import __version__
from .schedule import next_due, normalize, zone

FIELDS = {
    "title": {"type":"string","maxLength":120},
    "kind": {"enum":["reminder","search","feed","ollama"],"type":"string"},
    "prompt": {"type":"string","maxLength":8000,"description":"Text, search terms, local prompt or comma-separated feed keywords."},
    "mode": {"enum":["once","interval","daily","weekly","monthly"],"type":"string"},
    "tz": {"type":"string","description":"IANA time zone. Defaults to UTC."},
    "minutes": {"type":"integer","minimum":1,"maximum":525600,"description":"Interval only."},
    "date": {"type":"string","description":"Once only, YYYY-MM-DD."},
    "time": {"type":"string","description":"24-hour HH:MM, required except for intervals."},
    "days": {"type":"array","items":{"type":"integer","minimum":0,"maximum":6},"description":"Weekly only, Monday 0 through Sunday 6."},
    "day": {"type":"integer","minimum":1,"maximum":31,"description":"Monthly day, clamped to the last day of shorter months."},
    "url": {"type":"string","description":"Public HTTPS RSS or Atom URL, required for feed. Optional for Ollama."},
    "model": {"type":"string","description":"Installed local Ollama model."},
    "memory": {"type":"boolean","description":"Include matching local notes in Ollama prompts."},
}
TASK = {"type":"object","properties":FIELDS,"required":["kind","mode","title"],"additionalProperties":False}
TOOLS = [
    {"name":"scheduler_status","description":"Return counts and recent polling status only.",
     "inputSchema":{"type":"object","properties":{},"additionalProperties":False},"annotations":{"readOnlyHint":True}},
    {"name":"preview_schedule","description":"Validate a task and show up to three projected local times without saving.",
     "inputSchema":TASK,"annotations":{"readOnlyHint":True}},
    {"name":"create_schedule","description":"Save a requested task locally. Reminders start enabled. All other actions require dashboard review and Resume. Exact replays keep the existing state. A separate scheduler must run.",
     "inputSchema":TASK,"annotations":{"destructiveHint":False,"idempotentHint":True,"openWorldHint":False}},
]
VERSIONS = ("2025-11-25","2025-06-18","2025-03-26","2024-11-05")


def validate(raw):
    if not isinstance(raw,dict) or raw.keys()-FIELDS.keys():
        raise ValueError("Use only the fields in the task schema.")
    if "memory" in raw and type(raw["memory"]) is not bool:
        raise ValueError("Memory must be true or false.")
    spec = normalize(raw)
    if any(k not in spec for k in raw if not (k=="url" and raw[k]=="" and spec["kind"]=="ollama")):
        raise ValueError("Remove fields that do not apply to this action and frequency.")
    return spec


def preview(spec, now=None):
    after = int(time.time()) if now is None else now
    times = []
    for _ in range(3):
        after = next_due(spec,after)
        if after is None:
            break
        times.append(datetime.fromtimestamp(after,zone(spec["tz"])).isoformat())
    if not times:
        raise ValueError("Choose a future time.")
    return {"times":times,"tz":spec["tz"]}


def use(store, name, args):
    if name=="scheduler_status":
        if args!={}:
            raise ValueError("This tool has no parameters.")
        return store.health()
    spec = validate(args)
    if name=="preview_schedule":
        return preview(spec)
    if name!="create_schedule":
        raise ValueError("Unknown tool.")
    job = store.add_tasks([spec],enabled=spec["kind"]=="reminder")[0]
    return dict(job,recent_heartbeat=store.health()["recent_heartbeat"],
                review_required=job["state"]=="paused")


class Session:
    def __init__(self,store):
        self.store = store
        self.phase = "new"

    def process(self,req):
        rid = req.get("id") if isinstance(req,dict) else None

        def failure(code,message):
            return {"jsonrpc":"2.0","id":rid,"error":{"code":code,"message":message}}

        if (not isinstance(req,dict) or req.get("jsonrpc")!="2.0"
                or not isinstance(req.get("method"),str) or ("id" in req and type(rid) not in (int,str))):
            return failure(-32600,"Invalid request")
        method,params = req["method"],req.get("params",{})
        if "id" not in req:
            if method=="notifications/initialized" and self.phase=="initializing":
                self.phase = "ready"
            return
        if not isinstance(params,dict):
            return failure(-32602,"Invalid parameters")
        if method=="ping":
            result = {}
        elif method=="initialize" and self.phase=="new":
            version = params.get("protocolVersion")
            if not isinstance(version,str):
                return failure(-32602,"A protocol version is required")
            self.phase = "initializing"
            result = {"protocolVersion":version if version in VERSIONS else VERSIONS[0],
                      "serverInfo":{"name":"afterquota-local","version":__version__},
                      "capabilities":{"tools":{"listChanged":False}}}
        elif self.phase!="ready":
            return failure(-32002,"Complete initialization first")
        elif method=="tools/list":
            result = {"tools":TOOLS}
        elif method=="tools/call":
            if params.get("name") not in [t["name"] for t in TOOLS]:
                return failure(-32602,"Unknown tool")
            try:
                data = use(self.store,params["name"],params.get("arguments",{}))
                result = {"content":[{"type":"text","text":json.dumps(data)}],"isError":False}
            except (ValueError,TypeError,OverflowError) as e:
                result = {"content":[{"type":"text","text":str(e)[:240]}],"isError":True}
            except (sqlite3.Error,OSError):
                result = {"content":[{"type":"text","text":"Check local workspace access."}],"isError":True}
        else:
            return failure(-32601,"Method not found")
        return {"jsonrpc":"2.0","id":rid,"result":result}


def serve(store):
    session = Session(store)
    limit = 128 * 1024
    stream = sys.stdin.buffer
    while line := stream.readline(limit+1):
        try:
            if len(line)>limit:
                while line and not line.endswith(b"\n"):
                    line = stream.readline(limit)
                raise ValueError()
            response = session.process(json.loads(line.decode("utf-8")))
        except (ValueError,RecursionError):
            response = {"jsonrpc":"2.0","id":None,"error":{"code":-32700,"message":"Invalid JSON or line too large"}}
        if response is not None:
            print(json.dumps(response),flush=True)


def config(store):
    script = Path(__file__).resolve().parents[1]/"scripts"/"local_tools.py"
    return {"mcpServers":{"afterquota-local":{"command":sys.executable,
            "args":[str(script),"--home",str(store.home),"mcp"]}}}


def arguments(sub):
    sub.add_parser("mcp",help="Serve local scheduling tools via stdio").add_argument(
        "--config",action="store_true",help="Print the local launch configuration and exit")
    sub.add_parser("tick",help="Process due timers once, without a dashboard")
    tasks = sub.add_parser("tasks",help="Manage schedules using JSON").add_subparsers(dest="op",required=True)
    for op in ("add","preview"):
        cmd = tasks.add_parser(op)
        cmd.add_argument("file",help="Task JSON, array of tasks, or - for stdin")
        if op=="add":
            cmd.add_argument("--paused",action="store_true")
    tasks.add_parser("list")
    for op in ("pause","resume","delete","history","result"):
        tasks.add_parser(op).add_argument("id",type=int,help="Run ID" if op=="result" else "Task ID")


def tasks(store,args):
    if args.op=="list":
        return store.snapshot()["jobs"]
    if args.op in ("add","preview"):
        size = 16 * 1024 * 1024
        if args.file=="-":
            data = sys.stdin.buffer.read(size+1)
        else:
            with open(args.file,"rb") as f:
                data = f.read(size+1)
        if len(data)>size:
            raise ValueError("Split JSON into files up to 16 MiB.")
        raw = json.loads(data.decode("utf-8-sig"))
        specs = [validate(r) for r in (raw if isinstance(raw,list) else [raw])]
        if not specs:
            raise ValueError("Supply at least one task.")
        if args.op=="preview":
            return [preview(s) for s in specs]
        return store.add_tasks(specs,enabled=not args.paused)
    if args.op=="history":
        return store.history(args.id)
    if args.op=="result":
        return store.run(args.id)
    store.action(args.id,args.op)
    return {"id":args.id,"action":args.op}
