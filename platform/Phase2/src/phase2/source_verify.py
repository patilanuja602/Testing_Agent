"""Verify Phase 1's declared file hash and exact UTF-8 body byte span against local source.
No C/C++ parsing or execution. Never resolves source paths outside the owner-selected root.
"""
from pathlib import Path
from .common import *


def verify_source(function, source_root: Path):
    f=confined(source_root,function['file']); raw=read_bytes(f)
    meta=function['source_metadata']; expected=meta['file_sha256'].lower()
    require(sha(raw)==expected,"source file changed since Phase 1 export")
    span=meta.get('body_range'); require(isinstance(span,dict) and span.get('availability')=='available',"body byte span unavailable")
    a=integer(span.get('start_offset'),'body start',0,len(raw)); b=integer(span.get('end_offset'),'body end',a+1,len(raw))
    require(span.get('file')==function['file'],"body span file does not match function file")
    try: body=raw[a:b].decode('utf-8',errors='strict')
    except UnicodeDecodeError as exc: raise ContractError('body is not lossless UTF-8') from exc
    require(body==meta['source_body'],"body bytes differ from Phase 1 export")
    return {'status':'FILE_AND_BODY_BYTES_VERIFIED','file_sha256':expected,'body_sha256':sha(raw[a:b]),'start_offset':a,'end_offset':b}


def verify_selection(selection,root: Path):
    results={}
    for row in selection['rows']:
        if row['selection']!='selected' or row['readiness']!='ready_for_context':continue
        try: results[str(row['row_index'])]=verify_source(row['phase1_function'],root)
        except (ContractError,OSError,KeyError,TypeError) as exc:results[str(row['row_index'])]={'status':'SOURCE_REVIEW_REQUIRED','reason':str(exc)}
    return results
