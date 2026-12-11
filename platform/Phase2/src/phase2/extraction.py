"""Review-only extraction helpers. Never grant ingestion approval.
HTML is conservatively flattened; PDF/DOCX require human visual/layout checks.
Markdown review spans preserve exact lines and fenced code.
"""
from __future__ import annotations
from html.parser import HTMLParser
from pathlib import Path
import csv
import io
import re
from .common import *
from .knowledge import markdown_sections

class TechnicalHTML(HTMLParser):
    SKIP={"script","style","nav","footer","header","noscript","svg","template"}
    BLOCK={"p","div","section","article","main","li","ul","ol","blockquote","dl","dt","dd","tr","table","pre","h1","h2","h3","h4","h5","h6","br"}
    def __init__(self): super().__init__(convert_charrefs=True); self.out=[]; self.hidden=[]; self.pre=0
    def handle_starttag(self,tag,attrs):
        if self.hidden or tag in self.SKIP:
            if tag in self.SKIP: self.hidden.append(tag)
            return
        if tag in self.BLOCK: self.out.append("\n")
        if tag in {"h1","h2","h3","h4","h5","h6"}: self.out.append("#"*int(tag[1])+" ")
        if tag=="pre": self.pre+=1; self.out.append("````\n")
        if tag in {"td","th"}: self.out.append(" | ")
        if tag=="li": self.out.append("- ")
    def handle_endtag(self,tag):
        if self.hidden:
            if tag==self.hidden[-1]: self.hidden.pop()
            return
        if tag=="pre": self.pre=max(0,self.pre-1); self.out.append("\n````\n")
        if tag in self.BLOCK: self.out.append("\n")
    def handle_data(self,data):
        if not self.hidden: self.out.append(data if self.pre else re.sub(r"\s+"," ",data))


def extract_draft(source: Path):
    raw=read_bytes(source); suffix=source.suffix.lower(); issues=[]
    if suffix in {".md",".txt",".rst"}:
        text=raw.decode("utf-8")
        if suffix==".rst": issues.append("RST structure and external includes require review")
        if re.search(r"\.\.\s+(?:literalinclude|include)::",text): issues.append("UNRESOLVED_EXTERNAL_INCLUDE")
    elif suffix in {".html",".htm"}:
        p=TechnicalHTML(); p.feed(raw.decode("utf-8")); p.close(); text="".join(p.out)
        issues.append("HTML navigation, table layout, source locators and completeness require review")
    elif suffix==".pdf":
        from pypdf import PdfReader
        pdf=PdfReader(io.BytesIO(raw)); require(not pdf.is_encrypted,"encrypted PDF requires authorized manual extraction")
        require(len(pdf.pages)<=1000,"PDF page limit")
        parts=[]
        for i,page in enumerate(pdf.pages,1):
            value=page.extract_text() or ""; parts.append(f"# Page {i}\n{value}\n")
            if not value.strip(): issues.append(f"PAGE_{i}_NO_TEXT")
        text="\n".join(parts); issues.append("PDF layout, diagrams, OCR and table accuracy require visual review")
    elif suffix==".docx":
        # zip XML parsing, no office automation or macro execution
        from docx import Document
        from docx.oxml.ns import qn
        from docx.text.paragraph import Paragraph
        from docx.table import Table
        doc=Document(io.BytesIO(raw)); parts=[]
        for el in doc.element.body:
            if el.tag==qn("w:p"):
                p=Paragraph(el,doc); style=p.style.name if p.style else ""; match=re.fullmatch(r"Heading (\d+)",style)
                parts.append(("#"*min(6,int(match.group(1)))+" " if match else "")+p.text)
            elif el.tag==qn("w:tbl"):
                t=Table(el,doc); parts.append("\n".join(" | ".join(cell.text for cell in row.cells) for row in t.rows))
        text="\n\n".join(parts)+"\n"; issues.append("DOCX tables, equations, footnotes, drawings and locators require review")
    else: raise ContractError("unsupported extraction format")
    require(len(text.encode())<=MAX_FILE,"extraction too large")
    lines=text.splitlines(keepends=True); proposed=[]
    try:
        for name,a,b in markdown_sections(text):
            s="".join(lines[a-1:b]); proposed.append({"section":name,"start_line":a,"end_line":b,"sha256":sha(s.encode()),"locator":"REVIEW_REQUIRED","chars":len(s),"oversized":len(s)>16000,"out_of_scope":bool(re.search(r"\b(?:MISRA|AUTOSAR)\b",s,re.I))})
    except ContractError as exc: issues.append(str(exc))
    return text,{"status":"DRAFT_NOT_APPROVED","original_sha256":sha(raw),"extracted_sha256":sha(text.encode()),"issues":issues,"proposed_sections":proposed,"source_name":source.name}


def audit_allowlist(csv_path: Path, root: Path):
    rows=list(csv.DictReader(io.StringIO(read_bytes(csv_path).decode("utf-8-sig"))))
    require(rows and all({"document_id","filename","category","sha256","ingestion_decision"}<=r.keys() for r in rows),"invalid allowlist")
    ids=set(); results=[]
    for r in rows:
        did=r["document_id"]; require(did not in ids,"duplicate allowlist ID"); ids.add(did)
        p=confined(root,str(Path(r["category"])/r["filename"])); actual=file_sha(p)
        results.append({"document_id":did,"decision":r["ingestion_decision"],"hash_matches":actual==r["sha256"],"actual_sha256":actual})
    return {"count":len(results),"matches":sum(r["hash_matches"] for r in results),"decision_counts":{k:sum(r["decision"]==k for r in results) for k in sorted({r["decision"] for r in results})},"rows":results,"status":"AUDIT_ONLY_NO_INGESTION_AUTHORIZATION"}
