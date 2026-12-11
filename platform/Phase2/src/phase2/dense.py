"""Optional local embedding candidate; exact cosine search, not a selected production DB."""
from pathlib import Path
import math
import os
from .common import require, file_sha, identity

class LocalDense:
    def __init__(self, model_dir: Path, expected_snapshot_sha: str, device: str = "cpu", min_score: float = 0.0, cache_path: Path | None = None):
        root = model_dir.resolve(strict=True)
        require(root.is_dir(), "embedding model must be a local directory")
        require(device in {"cpu","cuda"}, "unsupported embedding device")
        require(type(min_score) in (int,float) and math.isfinite(min_score) and -1 <= min_score <= 1, "invalid cosine cutoff")
        files = sorted(p for p in root.rglob("*") if p.is_file())
        require(all(p.resolve().is_relative_to(root) for p in files), "embedding snapshot symlink escape")
        actual = identity([(str(p.relative_to(root)),file_sha(p)) for p in files])
        require(actual == expected_snapshot_sha, "embedding snapshot mismatch")
        # Explicit opt-in dependency; no model downloads or remote code.
        os.environ["HF_HUB_OFFLINE"] = "1"; os.environ["TRANSFORMERS_OFFLINE"] = "1"
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(str(root), device=device, trust_remote_code=False, local_files_only=True, model_kwargs={"use_safetensors": True})
        self.snapshot = actual; self.cutoff = min_score; self.cache = {}
        from .vector_cache import VectorCache
        self.persistent = VectorCache(cache_path) if cache_path else None
    def _encode(self, text):
        # Do not silently embed a truncated technical passage.
        ids = self.model.tokenizer(text, truncation=False, add_special_tokens=True)["input_ids"]
        require(len(ids) <= self.model.max_seq_length, "embedding input exceeds tokenizer budget")
        v = self.model.encode([text], normalize_embeddings=True, show_progress_bar=False)[0].tolist()
        require(v and all(math.isfinite(x) for x in v), "invalid embedding")
        return v
    def rank(self, query, chunks):
        q = self._encode(query); scores = {}
        for c in chunks:
            if c.evidence_id not in self.cache:
                text=c.section+"\n"+c.text; key=identity([self.snapshot,c.evidence_id,text,"normalized-v1"])
                v=self.persistent.get(key) if self.persistent else None
                if v is None:
                    v=self._encode(text)
                    if self.persistent:self.persistent.put(key,v)
                self.cache[c.evidence_id]=v
            v = self.cache[c.evidence_id]; require(len(q)==len(v), "embedding dimension mismatch")
            score = sum(a*b for a,b in zip(q,v))
            if score >= self.cutoff: scores[c.evidence_id] = score
        return scores
