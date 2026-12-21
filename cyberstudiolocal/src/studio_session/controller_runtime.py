"""Provision an isolated numerical Python runtime for project-authored controllers.

On Linux use the distributor's interpreter and standard library plus fresh binary
wheels. No training image, private development directories or host environment
are copied. A pre-provisioned compatible image can be selected instead.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def build(base):
    home=Path(base).resolve()
    stamp=home/"controller-image"
    if stamp.exists():
        image=stamp.read_text().strip()
        if re.fullmatch(r"sha256:[0-9a-f]{64}",image) and subprocess.run(
                ["docker","image","inspect",image],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:
            return image
    binary=Path("/usr/bin/python3").resolve()
    version=subprocess.check_output([str(binary),"-I","-B","-c","import sys;print('%d.%d'%sys.version_info[:2])"],text=True).strip()
    stdlib=Path("/usr/lib/python"+version)
    if not re.fullmatch("3[.](10|11|12|13)",version) or not stdlib.is_dir():
        raise RuntimeError("请为这台主机提供独立的数值 Python 容器镜像")
    with tempfile.TemporaryDirectory(prefix="controller-",dir=home/"tmp") as temp:
        root=Path(temp)
        def copy(path):
            dest=root/path.relative_to("/")
            if dest.is_file():return
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,dest)
            dest.chmod(0o755)
        copy(binary)
        shutil.copytree(stdlib,root/stdlib.relative_to("/"),ignore=shutil.ignore_patterns(
            "__pycache__","site-packages","dist-packages","*.pyc","sitecustomize.py","usercustomize.py"))
        subprocess.run([sys.executable,"-I","-B","-m","pip","install","--disable-pip-version-check",
            "--target",str(root/"packages"),"--no-compile","--python-version",version,"--only-binary=:all:",
            "--no-deps","numpy==2.2.6","scipy==1.15.3"],check=True,stdout=sys.stderr)
        # Only trusted interpreter/distribution binaries, never user code.
        libs=set()
        for item in [binary,*root.rglob("*.so"),*root.rglob("*.so.*")]:
            res=subprocess.run(["ldd",str(item)],capture_output=True,text=True)
            libs.update(re.findall(r"\s(/(?:usr/)?lib(?:64)?/[^\s()]*)\s+\(",res.stdout))
        for x in libs:copy(Path(x))
        (root/"usr/bin/python").symlink_to(binary.name)
        for p in root.rglob("*"):
            if not p.is_symlink():p.chmod(p.stat().st_mode | (0o555 if p.is_dir() else 0o444))
        root.chmod(0o755)
        with subprocess.Popen(["tar","-C",str(root),"-cf","-","."],stdout=subprocess.PIPE) as archive:
            image=subprocess.check_output(["docker","import","-","cyberstudio/numerical-controller:v1"],
                                          stdin=archive.stdout,text=True).strip()
            if archive.wait():raise RuntimeError("创建隔离运行环境失败")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}",image):raise RuntimeError("容器版本未确认")
        subprocess.run(["docker","run","--rm","--network","none","--read-only","--user",str(os.getuid()),
                        "--cap-drop=ALL","--security-opt=no-new-privileges",image,"/usr/bin/python","-I","-B","-c",
                        "import sys;sys.path.insert(0,'/packages');import numpy,scipy.linalg;print(numpy.__version__)"],check=True)
        stamp.write_text(image)
        return image


if __name__=="__main__":
    print(build(sys.argv[1]))

