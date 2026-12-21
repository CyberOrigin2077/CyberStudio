"""Full Python policy extensions run separately from the simulator and its evaluator."""
from __future__ import annotations
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import atexit

import numpy as np


def load(path):
    sys.path.insert(0,str(path.parent))
    spec=importlib.util.spec_from_file_location("research_controller",path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    if not callable(getattr(module,"control",None)):
        raise ValueError("控制器需定义 control(ctx)")
    return module


def state(d,s,target,a,names):
    return dict(qpos=d.qpos.tolist(),qvel=d.qvel.tolist(),signals=s,target=target.tolist(),
                action=a.tolist(),names=names,time=float(d.time))


def vector(out,names):
    if isinstance(out,dict):
        unknown=set(out)-set(names)
        if unknown:raise ValueError("未知执行器 "+str(sorted(unknown))[:140])
        out=[out.get(n,0.) for n in names]
    values=np.asarray(out,dtype=np.float64)
    if values.shape!=(len(names),) or not np.isfinite(values).all():
        raise ValueError("控制输出应为有限弧度偏移，按关节名映射或 74 维向量")
    return values


class Local:
    """Called only by the researcher's native local Python process."""
    def __init__(self,path,names):
        self.module=load(path)
        self.names=names

    def reset(self):
        if hasattr(self.module,"reset"):self.module.reset()

    def offset(self,d,s,target,a):
        return vector(self.module.control(state(d,s,target,a,self.names)),self.names)


class Remote:
    """No project, credential, server home, GPU, evaluation or network mounts."""
    def __init__(self,base,folder,entry,names):
        self.names=names
        image=(base/"controller-image").read_text().strip()
        if not re.fullmatch(r"sha256:[0-9a-f]{64}",image):raise ValueError("未知控制器运行时")
        args=["docker","run","--rm","-i","--network","none","--read-only","--cap-drop=ALL",
              "--security-opt=no-new-privileges","--pids-limit","64","--memory","1g","--cpus","2",
              "--tmpfs","/tmp:rw,nosuid,nodev,size=128m","--user",f"{os.getuid()}:{os.getgid()}",
              "-e","OPENBLAS_NUM_THREADS=1","-e","OMP_NUM_THREADS=1","-e","HOME=/tmp",
              "--mount",f"type=bind,src={folder}/experiments,dst=/src,readonly",
              "--mount",f"type=bind,src={folder}/lab_pyctrl.py,dst=/runner.py,readonly",
              "-w","/tmp",image,"/usr/bin/python","-I","-B","-u","-c",
              "import sys,runpy;sys.path[:0]=['/packages','/src'];runpy.run_path('/runner.py',run_name='__main__')",entry]
        self.proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
        self.image=image
        atexit.register(self.close)

    def call(self,data):
        self.proc.stdin.write(json.dumps(data,allow_nan=False)+"\n")
        self.proc.stdin.flush()
        line=self.proc.stdout.readline(50000)
        if not line:raise RuntimeError("控制器已退出；查看本次作业日志中的 Python 异常")
        return json.loads(line)

    def reset(self):
        self.call(None)

    def offset(self,d,s,target,a):
        return vector(self.call(state(d,s,target,a,self.names)),self.names)

    def close(self):
        if self.proc.poll() is None:
            self.proc.stdin.close()
            try:self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                self.proc.wait(timeout=5)


if __name__=="__main__":
    output=sys.stdout
    sys.stdout=sys.stderr
    mod=load(Path("/src")/sys.argv[1])
    for line in sys.stdin:
        ctx=json.loads(line)
        if ctx is None:
            if hasattr(mod,"reset"):mod.reset()
            out=None
        else:out=vector(mod.control(ctx),ctx["names"]).tolist()
        print(json.dumps(out,allow_nan=False),file=output,flush=True)

