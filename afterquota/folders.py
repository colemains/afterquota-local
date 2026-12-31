"""Local chat folders. Only explicit choices teach the matcher."""
import math
import re
import unicodedata
from collections import Counter, defaultdict

from .schedule import string

ORIGINS = ("ChatGPT", "Claude", "Conversation", "Local chat")
CHAT = "d.origin IN ('ChatGPT','Claude','Conversation','Local chat')"
SCHEMA = """
CREATE TABLE IF NOT EXISTS folders(
 id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,key TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS filing(
 doc INTEGER PRIMARY KEY REFERENCES docs(id) ON DELETE CASCADE,
 folder INTEGER REFERENCES folders(id) ON DELETE CASCADE,
 method TEXT NOT NULL CHECK(method IN ('manual','auto','held','restored')),
 example INTEGER REFERENCES docs(id) ON DELETE SET NULL,
 similarity REAL);
CREATE INDEX IF NOT EXISTS by_folder ON filing(folder,method);
"""
STOP = frozenset("""a an and any are as at about be been by can chat conversation could did do
does for from had has have hello help here how i if in is it just like me more my need new of on
or our please should some tell than that the their them there these they this to untitled use want
was we what when where which who why will with would you your assistant make also again continue""".split())


def name_key(value):
    name = unicodedata.normalize("NFC",string(value,64,"Folder name"))
    if not name.isprintable():
        raise ValueError("Choose a printable folder name.")
    return name,name.casefold()


def folder(db, name, fid=None, reuse=False):
    name,key = name_key(name)
    row = db.execute("SELECT id FROM folders WHERE key=?",(key,)).fetchone()
    if row and row[0]!=fid:
        if reuse:
            return row[0]
        raise ValueError("A folder with this name already exists.")
    if fid is None:
        return db.execute("INSERT INTO folders(name,key) VALUES(?,?)",(name,key)).lastrowid
    if not db.execute("UPDATE folders SET name=?,key=? WHERE id=?",(name,key,fid)).rowcount:
        raise ValueError("Folder no longer exists.")
    return fid


def move(db,doc,fid):
    if not db.execute("SELECT 1 FROM docs d WHERE id=? AND "+CHAT,(doc,)).fetchone():
        raise ValueError("Choose an imported or saved chat.")
    if fid is not None and not db.execute("SELECT 1 FROM folders WHERE id=?",(fid,)).fetchone():
        raise ValueError("Folder no longer exists.")
    db.execute("INSERT OR REPLACE INTO filing(doc,folder,method) VALUES(?,?,?)",
               (doc,fid,"manual" if fid else "held"))


def enabled(db):
    return bool(db.execute("SELECT 1 FROM settings WHERE key='auto_file' AND value='1'").fetchone())


def terms(title,body):
    def words(text):
        return [w for w in re.findall(r"[^\W_]+",text.casefold())
                if 2<=len(w)<=48 and w not in STOP and not w.isdecimal()]
    # Ignore generated replies. Only a bounded excerpt is used for matching.
    body = re.sub(r"(?s)(?:^|\n\n)Assistant · .*?(?=\n\nYou · |$)"," ",body)
    tf = Counter(words(body))
    for w in set(words(title)):
        tf[w] += 3
    return dict(tf.most_common(96))


class Matcher:
    """Cosine similarity to the closest confirmed example per folder."""
    def __init__(self, db):
        self.postings = defaultdict(list)
        self.idf = {}
        self.labels = {}
        examples = {}
        freq = Counter()
        for r in db.execute("""SELECT d.id,d.title,substr(d.body,1,6000) body,f.folder
                             FROM filing f JOIN docs d ON d.id=f.doc
                             WHERE f.method='manual' ORDER BY d.id"""):
            vec = terms(r["title"],r["body"])
            if vec:
                examples[r["id"]] = vec
                self.labels[r["id"]] = r["folder"]
                freq.update(vec.keys())
        for word,n in freq.items():
            self.idf[word] = 1 + math.log((len(examples)+1)/(n+1))
        for doc,vec in examples.items():
            for word,w in self.unit(vec).items():
                self.postings[word].append((doc,w))

    def unit(self,counts):
        weights = {t:(1+math.log(n))*self.idf.get(t,1.3) for t,n in counts.items()}
        norm = math.sqrt(sum(w*w for w in weights.values()))
        return {t:w/norm for t,w in weights.items()}

    def match(self,title,body):
        scores,shared = Counter(),Counter()
        for term,weight in self.unit(terms(title,body)).items():
            for doc,w in self.postings.get(term,()):
                scores[doc] += weight*w
                shared[doc] += 1
        best = {}
        for doc,score in scores.items():
            fid = self.labels[doc]
            if fid not in best or score>best[fid][0]:
                best[fid] = (score,doc)
        ranking = sorted(best.values(),reverse=True)
        if not ranking:
            return
        score,doc = ranking[0]
        second = ranking[1][0] if len(ranking)>1 else 0
        if shared[doc]>=2 and score>=0.42 and score-second>=0.12:
            return self.labels[doc],doc,min(1.0,score)


def organize(db,after=0):
    matcher = Matcher(db)
    scanned = filed = 0
    if not matcher.labels:
        return dict(scanned=0,filed=0,examples=0)
    # Use keyset pagination to avoid reading an entire chat collection into RAM.
    while True:
        rows = db.execute("""SELECT d.id,d.title,substr(d.body,1,6000) body FROM docs d
             WHERE d.id>? AND """+CHAT+""" AND NOT EXISTS(SELECT 1 FROM filing f WHERE f.doc=d.id)
             ORDER BY d.id LIMIT 128""",(after,)).fetchall()
        if not rows:
            break
        for r in rows:
            scanned += 1
            after = r["id"]
            candidate = matcher.match(r["title"],r["body"])
            if candidate:
                db.execute("INSERT INTO filing(doc,method,folder,example,similarity) VALUES(?,'auto',?,?,?)",
                           (after,*candidate))
                filed += 1
    return dict(scanned=scanned,filed=filed,examples=len(matcher.labels))


def listing(db,scope,query,page):
    folders = [dict(r) for r in db.execute("""SELECT g.id,g.name,count(f.doc) total,
            count(CASE WHEN f.method='manual' THEN 1 END) examples FROM folders g
            LEFT JOIN filing f ON f.folder=g.id GROUP BY g.id ORDER BY g.key""")]
    common = " FROM docs d LEFT JOIN filing f ON f.doc=d.id "
    stats = db.execute("""SELECT count(*) total,count(CASE WHEN f.folder IS NULL THEN 1 END) unfiled,
             count(CASE WHEN f.method='auto' THEN 1 END) automatic"""+common+" WHERE "+CHAT).fetchone()
    where = " WHERE "+CHAT+" AND instr(lower(d.title),lower(?))"
    params = [query]
    if scope=="unfiled":
        where += " AND f.folder IS NULL"
    elif scope=="automatic":
        where += " AND f.method='auto'"
    elif type(scope) is int and 0<scope<2**63:
        where += " AND f.folder=?"
        params.append(scope)
    elif scope!="all":
        raise ValueError("Invalid folder filter.")
    if type(page) is not int or not 0<=page<=100000000:
        raise ValueError("Invalid page.")
    count = db.execute("SELECT count(*)"+common+where,params).fetchone()[0]
    page = min(page,max(0,(count-1)//50))
    chats = [dict(r) for r in db.execute("""SELECT d.id,d.title,d.origin,f.folder,f.method,
                  f.similarity,e.title example"""+common+"""
                  LEFT JOIN docs e ON e.id=f.example"""+where+" ORDER BY d.id DESC LIMIT 50 OFFSET ?",(*params,50*page))]
    return dict(stats,folders=folders,chats=chats,page=page,count=count,enabled=enabled(db))
