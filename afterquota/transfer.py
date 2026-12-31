"""Read data only. No extraction of chat archives onto disk."""
import io
import json
import re
import zipfile
from pathlib import Path
from . import folders
from .schedule import normalize, string

FORMAT = "afterquota-local/v1"
MAX_JSON = 128 * 1024 * 1024
SHARD = re.compile(r"(?:.*/)?(?:conversations?|chats)(?:[-_ .]?\d+)?\.json$", re.I)


def document(title, body, origin):
    return dict(title=string(title, 300, "Title"), body=string(body, 12000000, "Document"),
                origin=string(origin, 80, "Source"))


def packaged_document(raw):
    d = document(raw.get("title"),raw.get("body"),raw.get("origin"))
    if "folder" in raw and d["origin"] in folders.ORIGINS:
        d["folder"] = folders.name_key(raw["folder"])[0]
    return d


def extract(parts):
    if isinstance(parts, str):
        return parts.strip()
    if isinstance(parts, dict):
        if parts.get("type", parts.get("content_type", "text")) in ("text", "input_text", "output_text", "multimodal_text"):
            return extract(parts.get("parts") or parts.get("text") or "")
    if isinstance(parts, list):
        return "\n".join(t for p in parts if (t := extract(p)))
    return ""


def branch(chat):
    mapping, current = chat["mapping"], chat.get("current_node")
    if not isinstance(mapping, dict):
        raise ValueError("Invalid message mapping.")
    if not current:
        parents = {x.get("parent") for x in mapping.values() if isinstance(x, dict)}
        leaves = [k for k in mapping if k not in parents]
        if len(leaves) != 1:
            raise ValueError("Multiple branches with no active branch. Save the desired text separately.")
        current = leaves[0]
    seen, path = set(), []
    while current:
        if not isinstance(current, str) or current in seen or not isinstance(mapping.get(current), dict):
            raise ValueError("Incomplete or circular conversation.")
        seen.add(current)
        path.append(mapping[current].get("message"))
        current = mapping[current].get("parent")
    return reversed(path)


def conversation(chat, replies):
    if not isinstance(chat, dict):
        return
    if "mapping" in chat:
        messages, source = branch(chat), "ChatGPT"
    elif "chat_messages" in chat:
        messages, source = chat["chat_messages"], "Claude"
    else:
        messages, source = chat.get("messages"), "Conversation"
    lines = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        meta = m.get("metadata") or {}
        if not isinstance(meta, dict) or meta.get("is_visually_hidden_from_conversation") or meta.get("is_hidden"):
            continue
        author = m.get("author") or {}
        role = (author.get("role") if isinstance(author, dict) else None) or m.get("sender") or m.get("role")
        if role in ("user", "human"):
            label = "You"
        elif role == "assistant" and replies and m.get("recipient") in (None, "all") and m.get("channel") in (None, "final"):
            label = "Assistant"
        else:
            continue
        body = extract(m.get("content")) or extract(m.get("text"))
        if body:
            lines.append(f"{label} · {body}")
    if lines:
        title = chat.get("title") or chat.get("name") or "Untitled chat"
        return document(str(title)[:300], "\n\n".join(lines), source)


def decode(data, replies, archive=False):
    obj = json.loads(data.decode("utf-8-sig"))
    if not archive and isinstance(obj, dict) and obj.get("format") == FORMAT:
        docs, tasks = obj.get("documents", []), obj.get("tasks", [])
        if not isinstance(docs, list) or not isinstance(tasks, list) or any(not isinstance(d, dict) for d in docs):
            raise ValueError("Invalid package.")
        return dict(documents=[packaged_document(d) for d in docs],
                    tasks=[normalize(t) for t in tasks],
                    profile=string(obj.get("profile", ""), 4000, "Instructions", True), skipped=0)
    chats = obj.get("conversations", [obj]) if isinstance(obj, dict) else obj
    if not isinstance(chats, list):
        raise ValueError("Expected a list of conversations.")
    if chats and isinstance(chats[0], dict) and "role" in chats[0]:
        chats = [{"messages": chats}]
    docs = [d for c in chats if (d := conversation(c, replies))]
    return dict(documents=docs, tasks=[], profile="", skipped=len(chats)-len(docs))


def parse(data, filename, replies=False):
    suffix = Path(filename).suffix.lower()
    result = dict(documents=[], tasks=[], profile="", skipped=0)
    if suffix == ".zip":
        with zipfile.ZipFile(io.BytesIO(data) if isinstance(data, bytes) else data) as z:
            shards = [m for m in z.infolist() if SHARD.fullmatch(m.filename)]
            if not shards or len(shards) > 256 or sum(i.file_size for i in shards) > MAX_JSON:
                raise ValueError("Choose a ZIP containing conversation JSON up to 128 MiB or load individual shards.")
            for info in shards:
                if info.flag_bits & 1 or info.compress_type not in (0, 8):
                    raise ValueError("Choose unencrypted JSON or standard ZIP.")
                with z.open(info) as f:
                    raw = f.read(MAX_JSON+1)
                if len(raw) > MAX_JSON:
                    raise ValueError("File too large.")
                batch = decode(raw, replies, True)
                result["documents"].extend(batch["documents"])
                result["skipped"] += batch["skipped"]
    else:
        if not isinstance(data, bytes):
            with data.open("rb") as f:
                data = f.read(MAX_JSON+1)
        if len(data) > MAX_JSON:
            raise ValueError("Select up to 128 MiB.")
        if suffix == ".json":
            result = decode(data, replies)
        elif suffix in (".txt", ".md", ".csv"):
            result["documents"].append(document(Path(filename).stem[:300], data.decode("utf-8-sig"), "File"))
    if not any(result[k] for k in ("documents", "tasks", "profile")):
        raise ValueError("No supported text or tasks found. Try a different export or text file.")
    return result


def export(store, documents=True, tasks=True, profile=True, include_folders=True):
    with store.db() as db:
        db.execute("BEGIN")
        result = {"format": FORMAT, "profile": store.profile(db) if profile else "",
                  "tasks": [json.loads(r[0]) for r in db.execute("SELECT spec FROM jobs ORDER BY id")] if tasks else [],
                  "documents": []}
        if documents:
            for r in db.execute("""SELECT d.title,d.body,d.origin,g.name folder FROM docs d
                                   LEFT JOIN filing f ON f.doc=d.id LEFT JOIN folders g ON g.id=f.folder
                                   ORDER BY d.id"""):
                doc = dict(r)
                if not include_folders or r["folder"] is None:
                    del doc["folder"]
                result["documents"].append(doc)
    if not any(result[k] for k in ("documents", "tasks", "profile")):
        raise ValueError("Nothing to export.")
    raw = json.dumps(result, ensure_ascii=False, indent=2).encode()
    if len(raw) > MAX_JSON:
        raise ValueError("Package exceeds 128 MiB. Export categories separately or back up the database.")
    return raw
