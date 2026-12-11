"""Approval-gated, exact-span local corpus and retrieval.
The approval manifest is a trusted local operator input, not a digital signature.
Only reviewed UTF-8 text/Markdown derivatives are indexed; original provenance is mandatory.
"""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass, asdict
import math
from pathlib import Path
import re
from .common import *

CATEGORIES = {"PROJECT_REQUIREMENT", "COMPANY_METHOD", "PUBLIC_METHOD"}
TOKEN = re.compile(r"[A-Za-z_][A-Za-z_0-9]*(?:::[A-Za-z_][A-Za-z_0-9]*)*|0[xX][0-9A-Fa-f]+|\d+(?:\.\d+)?|>=|<=|==|!=|&&|\|\||[<>]", re.ASCII)


def terms(text: str) -> list[str]:
    # Preserve exact symbols, operators and numbers; case-fold for lexical recall.
    return [m.group().casefold() for m in TOKEN.finditer(text)]

@dataclass(frozen=True)
class Chunk:
    evidence_id: str
    document_id: str
    version: str
    category: str
    project: str
    languages: tuple[str, ...]
    function_ids: tuple[str, ...]
    configurations: tuple[str, ...]
    original_sha256: str
    extracted_sha256: str
    section: str
    locator: str
    start_line: int
    end_line: int
    text: str
    content_sha256: str
    approval_id: str
    def packet(self):
        return asdict(self)


def markdown_sections(text: str):
    """Split at headings outside fenced code; retain heading ancestry and exact lines.
    Does not slice tables/code/paragraphs. Oversized sections require reviewed spans.
    """
    stack = []
    start = 1
    lines = text.splitlines(keepends=True)
    fence = None
    for i, line in enumerate(lines, 1):
        mark = re.match(r"^\s{0,3}(`{3,}|~{3,})(.*)$", line)
        if mark:
            marker = mark.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence) and not mark.group(2).strip():
                fence = None
            continue
        heading = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$", line) if fence is None else None
        if heading:
            if i > start and "".join(lines[start-1:i-1]).strip():
                yield (" / ".join(v for _, v in stack) or "Preamble", start, i-1)
            level, title = len(heading.group(1)), heading.group(2)
            stack = [(n,v) for n,v in stack if n < level] + [(level,title)]
            start = i
    require(fence is None, "unclosed Markdown fence: extraction needs review")
    if len(lines) >= start and "".join(lines[start-1:]).strip():
        yield (" / ".join(v for _, v in stack) or "Preamble", start, len(lines))


def load_corpus(root: Path, manifest: dict, *, project: str, max_section_chars: int = 16000) -> list[Chunk]:
    """Fail closed. No CONDITIONAL/HOLD/EXCLUDE, no wildcard project requirements.
    Every approved section carries the exact reviewed text hash and original locator.
    """
    obj_keys(manifest, {"version", "project", "documents"})
    require(manifest["version"] == "1.0" and manifest["project"] == project, "corpus scope/version mismatch")
    require(isinstance(manifest["documents"], list) and len(manifest["documents"]) <= 10000, "invalid corpus documents")
    chunks = []; seen = set(); seen_ids = set()
    for d in manifest["documents"]:
        obj_keys(d, {"document_id","version","category","project","languages","function_ids","configurations","original_path","original_sha256","extracted_path","extracted_sha256","license","status","reviewer","approval_id","sections"})
        did = string(d["document_id"], "document_id", 200)
        require(did not in seen, "duplicate active document ID/version; resolve supersession first")
        seen.add(did)
        require(d["status"] == "APPROVED", "non-approved document in runtime manifest")
        require(d["category"] in CATEGORIES, "developer/evaluation/governance documents forbidden in runtime corpus")
        require(d["project"] == project or (d["category"] == "PUBLIC_METHOD" and d["project"] == "*"), "wrong project")
        languages = strings(d["languages"], "languages")
        require(bool(languages) and set(languages) <= {"C", "C++"}, "invalid language applicability")
        fids = strings(d["function_ids"], "function_ids", 10000)
        configs = strings(d["configurations"], "configurations", 10000)
        require(d["category"] != "PROJECT_REQUIREMENT" or (fids and configs), "behavior requirements need exact function/config applicability")
        for key in ("version", "license", "reviewer", "approval_id"):
            string(d[key], key, 300)
        require(d["license"].upper() not in {"UNKNOWN","PENDING","UNVERIFIED"}, "unresolved license")
        orig = confined(root, d["original_path"]); ext = confined(root, d["extracted_path"])
        require(file_sha(orig) == digest(d["original_sha256"], "original_sha256"), "original document hash mismatch")
        require(ext.suffix.lower() in {".txt", ".md"}, "only reviewed text derivatives supported")
        raw = read_bytes(ext)
        require(sha(raw) == digest(d["extracted_sha256"], "extracted_sha256"), "extraction hash mismatch")
        text = raw.decode("utf-8", errors="strict"); lines = text.splitlines(keepends=True)
        require(isinstance(d["sections"], list) and bool(d["sections"]), "no approved sections")
        intervals = []
        for s in d["sections"]:
            obj_keys(s, {"section", "locator", "start_line", "end_line", "sha256"})
            start = integer(s["start_line"], "start_line", 1, len(lines))
            end = integer(s["end_line"], "end_line", start, len(lines))
            require(not any(start <= b and a <= end for a,b in intervals), "overlapping approved spans")
            intervals.append((start,end)); body = "".join(lines[start-1:end])
            require(bool(body.strip()) and len(body) <= max_section_chars, "empty/oversized approved span; split and review without truncation")
            require(sha(body.encode()) == digest(s["sha256"], "section hash"), "section hash mismatch")
            # Match source policy: no MISRA/AUTOSAR content in our corpus.
            require(not re.search(r"\b(?:MISRA|AUTOSAR)\b", body, re.I), "out-of-scope standard reference in approved span")
            section = string(s["section"], "section"); locator = string(s["locator"], "locator")
            eid = "doc:" + identity([project,did,d["version"],d["original_sha256"],d["extracted_sha256"],start,end,s["sha256"],d["approval_id"]])
            require(eid not in seen_ids, "duplicate evidence ID"); seen_ids.add(eid)
            chunks.append(Chunk(eid,did,d["version"],d["category"],d["project"],tuple(languages),tuple(fids),tuple(configs),d["original_sha256"],d["extracted_sha256"],section,locator,start,end,body,s["sha256"],d["approval_id"]))
    return sorted(chunks, key=lambda c:c.evidence_id)


def applicable(c: Chunk, function: dict, project: str) -> bool:
    return (c.project in {project,"*"} and function["language"] in c.languages and
            (not c.function_ids or function["function_id"] in c.function_ids) and
            (not c.configurations or function["configuration"] in c.configurations))

class Retriever:
    """Deterministic BM25; optional dense lane and RRF. Never rank across ineligible scopes."""
    def __init__(self, chunks: list[Chunk], dense=None):
        self.chunks = list(chunks); self.dense = dense
        self.tokens = {c.evidence_id: Counter(terms(c.section+"\n"+c.text)) for c in chunks}

    def retrieve(self, query: str, function: dict, project: str, k: int = 5, mode: str = "lexical") -> list[dict]:
        integer(k, "k", 1, 50); require(mode in {"lexical","dense","hybrid"}, "unknown retrieval mode")
        eligible = [c for c in self.chunks if applicable(c,function,project)]
        if not eligible:
            return []
        q = set(terms(query)); n = len(eligible)
        avg = max(1, sum(sum(self.tokens[c.evidence_id].values()) for c in eligible)/n)
        df = Counter(t for c in eligible for t in self.tokens[c.evidence_id] if t in q)
        lexical = {}
        for c in eligible:
            tf = self.tokens[c.evidence_id]; length = sum(tf.values()); score = 0.0
            for t in sorted(q):
                if tf[t]:
                    idf = math.log(1+(n-df[t]+.5)/(df[t]+.5))
                    score += idf*tf[t]*2.2/(tf[t]+1.2*(.25+.75*length/avg))
            if score > 0: lexical[c.evidence_id] = score
        dense = {}
        if mode != "lexical":
            require(self.dense is not None, "dense backend not configured")
            dense = self.dense.rank(query, eligible)
            require(set(dense) <= {c.evidence_id for c in eligible} and all(type(v) in (int,float) and math.isfinite(v) for v in dense.values()), "invalid dense rankings")
        lanes = [lexical] if mode == "lexical" else [dense] if mode == "dense" else [lexical,dense]
        scores = {}
        for lane in lanes:
            for rank, (eid, score) in enumerate(sorted(lane.items(),key=lambda p:(-p[1],p[0])),1):
                scores[eid] = scores.get(eid,0)+1/(60+rank)
        by_id = {c.evidence_id:c for c in eligible}
        return [{"evidence":by_id[eid].packet(),"rank_score":scores[eid],"bm25":lexical.get(eid),"dense_score":dense.get(eid)} for eid in sorted(scores,key=lambda eid:(-scores[eid],eid))[:k]]


def function_query(function: dict, intent: str) -> str:
    parts = [function["signature"], function.get("function", ""), intent]
    parts += [p.get("type_spelling", "")+" "+p.get("name", "") for p in function["parameters_info"]]
    parts += [(b.get("condition") or {}).get("text") or "" for b in function["branch_facts"]]
    # Exact source metadata remains separate, not indexed into the knowledge corpus.
    return "\n".join(parts)
