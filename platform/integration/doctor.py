"""Report actual runtime import/probe state; do not install anything."""
from __future__ import annotations
from importlib import util,metadata
from pathlib import Path
import subprocess,sys,shutil,platform,os
from .paths import P1


def doctor():
    modules={}
    for mod,dist in [('clang','libclang'),('streamlit','streamlit'),('pandas','pandas'),('openpyxl','openpyxl'),('pytest','pytest'),('pypdf','pypdf'),('docx','python-docx'),('sentence_transformers','sentence-transformers')]:
        available=util.find_spec(mod) is not None
        try:version=metadata.version(dist)
        except metadata.PackageNotFoundError:version=None
        modules[mod]={'available':available,'version':version}
    env=os.environ.copy();env['PYTHONPATH']=str(P1);env['PYTHONDONTWRITEBYTECODE']='1'
    try:
        p=subprocess.run([sys.executable,'-c','from core.complexity import ComplexityEngine; print(ComplexityEngine().version)'],cwd=P1,env=env,capture_output=True,text=True,timeout=60)
        clang={'passed':p.returncode==0,'detail':(p.stdout if p.returncode==0 else p.stderr)[-1200:].strip()}
    except (OSError,subprocess.TimeoutExpired) as e:clang={'passed':False,'detail':str(e)}
    return {'platform':platform.platform(),'python':sys.version.split()[0],'modules':modules,'phase1_runtime_probe':clang,'core_ready':clang['passed'] and all(modules[k]['available'] for k in ['streamlit','pandas','openpyxl','pytest']), 'llama_server_on_path':shutil.which('llama-server'),'model_and_embedding_status':'NOT_PROBED_USE_PROJECT_CONFIG','notes':['No network or package install performed.','A ready runtime is not a production approval.']}
