"""Disposable SQLite embedding cache; hash-bound to exact content and local model snapshot.
Exact cosine is the pilot baseline; approximate nearest-neighbor DB selection is deferred.
"""
import sqlite3
import math
from pathlib import Path
from .common import *

class VectorCache:
    def __init__(self,path:Path):
        path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(path,timeout=10)
        self.db.execute('CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, data TEXT NOT NULL, digest TEXT NOT NULL)')
    def close(self):self.db.close()
    def get(self,key):
        row=self.db.execute('SELECT data,digest FROM vectors WHERE key=?',(key,)).fetchone()
        if row is None:return None
        data,digest_value=row; require(sha(data.encode())==digest_value,'embedding cache integrity mismatch');v=loads(data)
        require(isinstance(v,list) and v and all(type(x) in (int,float) and math.isfinite(x) for x in v),'invalid cached vector')
        return v
    def put(self,key,value):
        data=canonical(value).decode()
        with self.db:self.db.execute('INSERT OR IGNORE INTO vectors VALUES(?,?,?)',(key,data,sha(data.encode())))
