"""Explicit local server startup. Never downloads weights or launches a remote endpoint."""
from pathlib import Path
from urllib.parse import urlsplit
import subprocess
from phase2.cli import load_config
from phase2.common import require, file_sha, digest, string


def server_command(config: Path, binary: Path, gpu_layers: int=0, threads: int=4):
    m=load_config(config)['model'];require(m['backend']=='llama.cpp','local backend required')
    url=urlsplit(m['url']);require(url.scheme=='http' and url.hostname=='127.0.0.1' and url.port and url.path in {'','/'} and not url.query and not url.fragment and not url.username and not url.password,'literal 127.0.0.1 endpoint required')
    path=Path(m['gguf_path']);require(path.is_absolute() and path.is_file() and path.suffix.lower()=='.gguf','absolute GGUF required')
    require(file_sha(path)==digest(m['gguf_sha256'],'GGUF SHA-256'),'GGUF hash mismatch')
    require(not string(m['operator_attestation'],'operator attestation',4000).startswith('REPLACE_'),'explicit deployment attestation required')
    require(type(gpu_layers) is int and 0<=gpu_layers<=999 and type(threads) is int and 1<=threads<=256,'invalid local hardware settings')
    require(binary.is_file(),'llama-server executable missing')
    return [str(binary.resolve()),'--model',str(path.resolve()),'--alias',m['alias'],'--host','127.0.0.1','--port',str(url.port),'--ctx-size',str(m['context_size']),'--parallel','1','--n-gpu-layers',str(gpu_layers),'--threads',str(threads)]


def serve(config,binary,gpu_layers,threads):
    cmd=server_command(config,binary,gpu_layers,threads)
    return subprocess.call(cmd, shell=False)
