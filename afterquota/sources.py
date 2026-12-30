"""Optional public feed reader. Pin public IPv4 addresses and verify TLS against the original name."""
import hashlib
import http.client
import ipaddress
import re
import socket
import ssl
import time
import xml.etree.ElementTree as ET
from html import unescape
from .schedule import check_url

MAX_FEED = 2*1024*1024


class PinnedHTTPS(http.client.HTTPSConnection):
    def connect(self):
        records = socket.getaddrinfo(self.host,443,socket.AF_INET,socket.SOCK_STREAM)
        if not records:
            raise ValueError("No IPv4 address for feed.")
        for r in records:
            ip = ipaddress.IPv4Address(r[4][0])
            if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local or ip.is_loopback:
                raise ValueError("Feed must resolve only to public addresses.")
        raw = socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        try:
            raw.settimeout(self.timeout)
            raw.connect(records[0][4])
            self.sock = self._context.wrap_socket(raw,server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def fetch(url):
    u = check_url(url)
    conn = PinnedHTTPS(u.hostname,443,timeout=10,context=ssl.create_default_context())
    try:
        path = (u.path or "/")+("?"+u.query if u.query else "")
        conn.request("GET",path,headers={"User-Agent":"AfterQuotaLocal/0.1","Accept-Encoding":"identity","Connection":"close"})
        resp = conn.getresponse()
        if resp.status != 200:
            raise ValueError(f"Feed returned HTTP {resp.status}. Use the final, direct URL.")
        chunks, deadline = bytearray(),time.monotonic()+20
        while part := resp.read1(65536):
            chunks.extend(part)
            if len(chunks)>MAX_FEED or time.monotonic()>deadline:
                raise ValueError("Feed exceeded size or time limit.")
        return parse_feed(bytes(chunks))
    finally:
        conn.close()


def parse_feed(data):
    if len(data)>MAX_FEED or b"\x00" in data or re.search(br"<!\s*(DOCTYPE|ENTITY)",data,re.I):
        raise ValueError("Unsupported feed size or XML declaration.")
    try:
        root = ET.fromstring(data.decode("utf-8-sig"))
    except (UnicodeError,ET.ParseError):
        raise ValueError("Expected a UTF-8 RSS or Atom feed.") from None
    def tag(e):
        return e.tag.split("}")[-1].lower()
    if tag(root) not in ("feed","rss","rdf"):
        raise ValueError("Expected RSS or Atom.")
    results = {}
    for item in root.iter():
        if tag(item) not in ("entry","item"):
            continue
        fields = {}
        for child in item:
            key = tag(child)
            if key == "link" and child.get("rel","alternate")!="alternate":
                continue
            if key in ("title","link","id","guid","description","summary","published","pubdate"):
                fields[key] = (child.get("href") or "".join(child.itertext())).strip()
        title,link = fields.get("title","")[:300],fields.get("link","")[:1200]
        if not link.startswith(("http://","https://")):
            link = ""
        detail = fields.get("summary") or fields.get("description","")
        detail = " ".join(unescape(re.sub(r"<[^>]{0,500}>"," ",detail[:3000])).split())[:500]
        identifier = fields.get("id") or fields.get("guid") or link or title
        if title and identifier:
            key = hashlib.sha256(identifier.encode()).hexdigest()
            results[key] = "\n".join(filter(None,(title,fields.get("published") or fields.get("pubdate"),link,detail)))
        if len(results)>=100:
            break
    return results
