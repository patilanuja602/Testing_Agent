"""Bind existing local model files and approved deployment records to a new config."""
from pathlib import Path
from phase2.common import require,file_sha,identity,string,integer,digest,write_new,loads
from phase2.cli import load_config
from phase2.model import LocalLlama
from time import perf_counter


def model_config(config,output,gguf,authorization,expected=None,context=4096,max_output=1200,port=8080,timeout=600):
    path=gguf.resolve(strict=True);require(path.is_file() and path.suffix.lower()=='.gguf','local GGUF required')
    with path.open('rb') as f:require(f.read(4)==b'GGUF','invalid GGUF magic')
    sha=file_sha(path)
    if expected is not None:require(sha==digest(expected,'expected trusted SHA-256'),'GGUF expected hash mismatch')
    string(authorization,'deployment attestation',4000);require(not authorization.startswith('REPLACE_'),'deployment attestation required')
    integer(context,'context',1024,131072);integer(max_output,'max output',256,context-256);integer(port,'port',1024,65535);integer(timeout,'timeout',1,1800)
    cfg=load_config(config);cfg['model']={'backend':'llama.cpp','url':f'http://127.0.0.1:{port}','alias':'qwen-local','gguf_path':str(path),'gguf_sha256':sha,'context_size':context,'max_output':max_output,'timeout':timeout,'seed':42,'operator_attestation':authorization}
    write_new(output,cfg);return {'config':str(output),'local_sha256':sha,'trusted_expected_hash_checked':expected is not None,'status':'CONFIGURED_NOT_MODEL_APPROVAL'}


def embedding_config(config,output,model_dir,device,cutoff,cache):
    import math
    root=model_dir.resolve(strict=True);require(root.is_dir(),'local model directory required');files=sorted(p for p in root.rglob('*') if p.is_file());require(files and all(p.resolve().is_relative_to(root) for p in files),'empty model directory or symlink escape')
    require(any(p.suffix=='.safetensors' for p in files),'local safetensors weights required');require(device in {'cpu','cuda'} and math.isfinite(cutoff) and -1<=cutoff<=1,'invalid embedding settings')
    snapshot=identity([(str(p.relative_to(root)),file_sha(p)) for p in files]);cfg=load_config(config);cfg['dense']={'model_dir':str(root),'snapshot_sha256':snapshot,'device':device,'min_score':cutoff}
    if cache:cfg['dense']['cache_path']=str(cache.resolve())
    cfg['retrieval_mode']='hybrid';write_new(output,cfg);return {'config':str(output),'model_snapshot_sha256':snapshot,'status':'EMBEDDING_CANDIDATE_NOT_BENCHMARKED'}


def probe_model(config):
    m=load_config(config)['model'];require(m['backend']=='llama.cpp','local llama.cpp config required');start=perf_counter()
    model=LocalLlama(m['url'],m['alias'],Path(m['gguf_path']),m['gguf_sha256'],m['context_size'],m['max_output'],m['timeout'],m['seed'])
    messages=[{'role':'system','content':'Return only a JSON object, no explanation.'},{'role':'user','content':'For a synthetic protocol probe only, return {"cases":[],"unresolved":[]}.'}]
    response=model.generate(messages);result=loads(response['text']);require(response['finish_reason']=='stop' and isinstance(result,dict) and result.get('cases')==[] and result.get('unresolved')==[],'schema constrained probe not completed')
    return {'status':'LOCAL_PROTOCOL_PROBE_PASSED_NOT_ACCURACY_EVIDENCE','elapsed_seconds':perf_counter()-start,'model':model.snapshot,'usage':response['usage'],'prompt_tokens':response['prompt_tokens_preflight']}
