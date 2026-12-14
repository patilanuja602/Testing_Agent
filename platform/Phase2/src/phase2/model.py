"""Loopback-only llama.cpp adapter. No external API, tools, model downloads or shell execution."""
from __future__ import annotations
import urllib.request
import urllib.error
from urllib.parse import urlsplit
from .common import *
from .contracts import response_schema, scoped_response_schema

class InferenceTimeout(ContractError):
    """A local request timed out; server completion is unknown."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ContractError("HTTP redirect prohibited")

class LocalLlama:
    def __init__(self, url, model, model_file: Path, expected_sha, context_size=4096, max_output=1200, timeout=180, seed=42, *, max_cases=6):
        u=urlsplit(url)
        require(u.scheme=="http" and u.hostname in {"127.0.0.1","::1"} and u.port is not None and not u.username and not u.password and u.path in {"","/"} and not u.query and not u.fragment,"literal loopback HTTP endpoint required")
        self.url=url.rstrip("/"); self.model=string(model,"model alias",300)
        self.context_size=integer(context_size,"context size",1024,131072); self.max_output=integer(max_output,"output budget",256,self.context_size-256)
        self.seed=integer(seed,"seed",0,2**31-1); self.timeout=integer(timeout,"timeout",1,1800)
        self.response_schema=response_schema(max_cases)
        require(model_file.is_file() and model_file.suffix.lower()==".gguf","local GGUF model file required")
        require(file_sha(model_file)==digest(expected_sha,"model SHA-256"),"model file hash mismatch")
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
        models=self._request("/v1/models")
        entries=models.get("data")
        require(isinstance(entries,list) and all(isinstance(x,dict) for x in entries),"invalid model inventory response")
        require(any(x.get("id")==self.model for x in entries),"requested alias not advertised by server")
        props=self._request("/props")
        settings=props.get("default_generation_settings")
        require(isinstance(settings,dict),"server default settings unavailable")
        nctx=settings.get("n_ctx")
        require(type(nctx) is int and nctx>=self.context_size,"server context size not established")
        server_path=props.get("model_path")
        require(isinstance(server_path,str) and Path(server_path).is_absolute() and Path(server_path).resolve()==model_file.resolve(),"server must advertise the same absolute local model path")
        template=props.get("chat_template"); require(isinstance(template,str) and bool(template),"server chat template not established")
        self.snapshot={"server_build":props.get("build_info","UNKNOWN"),"chat_template_sha256":sha(template.encode()),"backend":"llama.cpp-loopback","model_alias":model,"local_gguf_sha256":expected_sha,"context_size":context_size,"max_output":max_output,"seed":seed,"server_context_size":nctx,"server_model_identity":"OPERATOR_ATTESTATION_REQUIRED"}
    def _request(self,path,data=None):
        req=urllib.request.Request(self.url+path,data=None if data is None else canonical(data),headers={"Content-Type":"application/json","Accept":"application/json"})
        try:
            with self.opener.open(req,timeout=self.timeout) as r:
                raw=r.read(8*1024*1024+1); require(len(raw)<=8*1024*1024,"server response too large")
                result=loads(raw)
                require(isinstance(result,dict),"server response must be a JSON object")
                return result
        except (urllib.error.URLError,TimeoutError,OSError) as e:
            if isinstance(e, TimeoutError) or (isinstance(e, urllib.error.URLError) and isinstance(e.reason, TimeoutError)):
                raise InferenceTimeout("local inference request failed: TimeoutError") from e
            raise ContractError(f"local inference request failed: {type(e).__name__}") from e
    def count(self,messages):
        key=identity(messages)
        cached=getattr(self,"_last_prompt_count",None)
        if cached is not None and cached[0]==key:return cached[1]
        prompt=self._request("/apply-template",{"messages":messages}).get("prompt")
        require(isinstance(prompt,str),"server template API unavailable")
        tokens=self._request("/tokenize",{"content":prompt,"add_special":True,"parse_special":True}).get("tokens")
        require(isinstance(tokens,list) and all(type(t) is int for t in tokens),"server tokenizer API unavailable")
        self._last_prompt_count=(key,len(tokens))
        return len(tokens)
    def generate(self,messages):
        n=self.count(messages); require(n+self.max_output+32<=self.context_size,"prompt exceeds exact token budget")
        response=self._request("/v1/chat/completions",{"model":self.model,"messages":messages,"stream":False,"temperature":0.0,"seed":self.seed,"max_tokens":self.max_output,"response_format":{"type":"json_object","schema":scoped_response_schema(self.response_schema,messages)}})
        choices=response.get("choices"); require(isinstance(choices,list) and len(choices)==1,"invalid generation choices")
        choice=choices[0]
        require(isinstance(choice,dict) and isinstance(choice.get("message"),dict),"invalid generation message")
        content=choice["message"].get("content")
        require(isinstance(content,str),"missing model response")
        return {"text":content,"finish_reason":choice.get("finish_reason"),"usage":response.get("usage",{}),"prompt_tokens_preflight":n}

class FixtureModel:
    """Synthetic testing backend. Never represents actual model quality."""
    def __init__(self, responses, context_size=12000,max_output=1500):
        self.responses=list(responses); self.index=0; self.context_size=context_size; self.max_output=max_output
        self.snapshot={"backend":"FIXTURE_NOT_REAL_MODEL","responses_sha256":identity(responses),"context_size":context_size,"max_output":max_output}
    def count(self,messages):
        # Conservative bytes for the fixture only; actual backend uses its own tokenizer.
        return len(canonical(messages))
    def generate(self,messages):
        require(self.index<len(self.responses),"fixture responses exhausted")
        response=self.responses[self.index]; self.index+=1
        return {"text":canonical(response).decode(),"finish_reason":"stop","usage":{},"prompt_tokens_preflight":self.count(messages)}
