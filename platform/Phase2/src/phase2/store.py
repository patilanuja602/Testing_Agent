"""SQLite checkpointing and hash-linked events. Local filesystem trust boundary."""
from __future__ import annotations
import sqlite3
import fcntl
from pathlib import Path
from datetime import datetime,timezone
from .common import *

class Store:
    def __init__(self, path: Path, snapshot: dict):
        path.parent.mkdir(parents=True,exist_ok=True)
        self.lock=path.with_suffix(path.suffix+".lock").open("a+b")
        try:
            fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock.close(); raise ContractError("run is already active")
        try:
            self.db=sqlite3.connect(path,timeout=10)
            self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA synchronous=FULL")
            self.db.executescript("""CREATE TABLE IF NOT EXISTS run(id INTEGER PRIMARY KEY CHECK(id=1), snapshot TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS results(row_index INTEGER PRIMARY KEY, result TEXT NOT NULL, sha256 TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, previous TEXT NOT NULL, payload TEXT NOT NULL, sha256 TEXT NOT NULL);""")
            old=self.db.execute("SELECT snapshot FROM run WHERE id=1").fetchone()
            if old: require(old[0]==canonical(snapshot).decode(),"resume snapshot mismatch; create a new run")
            else:
                with self.db: self.db.execute("INSERT INTO run VALUES(1,?)",(canonical(snapshot).decode(),))
            self.verify()
        except BaseException:
            if hasattr(self,"db"): self.db.close()
            self.lock.close(); raise
    def __enter__(self): return self
    def __exit__(self,*args): self.db.close(); self.lock.close()
    def _event(self, kind, payload):
        last=self.db.execute("SELECT seq,sha256 FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        seq,previous=(last[0]+1,last[1]) if last else (1,"0"*64)
        data=canonical({"kind":kind,"at":datetime.now(timezone.utc).isoformat(),"data":payload}).decode(); h=identity([seq,previous,data])
        self.db.execute("INSERT INTO events VALUES(?,?,?,?)",(seq,previous,data,h))
    def event(self,kind,payload):
        with self.db: self._event(kind,payload)
    def completed(self,row_index):
        return self.db.execute("SELECT 1 FROM results WHERE row_index=?",(row_index,)).fetchone() is not None
    def save(self,row_index,result):
        data=canonical(result).decode(); h=sha(data.encode())
        with self.db:
            self.db.execute("INSERT INTO results VALUES(?,?,?)",(row_index,data,h)); self._event("FUNCTION_TERMINAL",{"row_index":row_index,"sha256":h,"status":result["status"]})
    def verify(self):
        prev="0"*64; expected_seq=1; links={}
        for seq,p,data,h in self.db.execute("SELECT seq,previous,payload,sha256 FROM events ORDER BY seq"):
            require(seq==expected_seq and p==prev and h==identity([seq,p,data]),"audit chain integrity failure")
            evt=loads(data)
            if evt["kind"]=="FUNCTION_TERMINAL":
                item=evt["data"]; require(item["row_index"] not in links,"duplicate terminal event"); links[item["row_index"]]=item["sha256"]
            prev=h; expected_seq+=1
        rows={}
        for idx,data,h in self.db.execute("SELECT row_index,result,sha256 FROM results"):
            require(h==sha(data.encode()),"stored result digest mismatch"); rows[idx]=h
        require(rows==links,"terminal event/result mismatch")
        return prev
    def results(self):
        return [loads(r[0]) for r in self.db.execute("SELECT result FROM results ORDER BY row_index")]
    def export(self):
        self.verify()
        return {"snapshot":loads(self.db.execute("SELECT snapshot FROM run").fetchone()[0]),"audit_head":self.verify(),"results":self.results(),"events":[{"seq":s,"previous":p,"payload":loads(d),"sha256":h} for s,p,d,h in self.db.execute("SELECT seq,previous,payload,sha256 FROM events ORDER BY seq")]}


def verify_export(run):
    """Reconcile exported event chain, terminal row hashes and selection accounting.
    Not protection against an actor who can rewrite the entire run and all hashes.
    """
    obj_keys(run,{"snapshot","audit_head","results","events"})
    prev="0"*64; links={}
    for seq,e in enumerate(run['events'],1):
        require(e['seq']==seq and e['previous']==prev and e['sha256']==identity([seq,prev,canonical(e['payload']).decode()]),"export audit chain invalid")
        if e['payload']['kind']=='FUNCTION_TERMINAL':
            d=e['payload']['data']; require(d['row_index'] not in links,"duplicate terminal row"); links[d['row_index']]=d['sha256']
        prev=e['sha256']
    require(prev==run['audit_head'],"audit head mismatch")
    rows={}; counts={"selected":0,"excluded":0,"unclassified":0}
    for r in run['results']:
        idx=r['row_index'];require(idx not in rows,"duplicate row in export");rows[idx]=identity(r);counts[r['selection']]+=1
    require(rows==links,"export terminal rows mismatch")
    expected=run['snapshot'].get('selection_counts')
    require(isinstance(expected,dict) and all(counts[k]==expected.get(k) for k in counts),"selection counts mismatch")
    require(sorted(rows)==list(range(len(rows))),"row accounting incomplete")
    return True
