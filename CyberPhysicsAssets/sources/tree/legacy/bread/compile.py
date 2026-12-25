"""Compile against a pinned, upstream constraint projector with a configurable porous volume term."""
from pathlib import Path
import os,sys,hashlib,subprocess
SRC=Path(os.environ.get('STRING_SRC','upstream/String_World/solvers/realtime/src'))
source=(SRC/'soft.hpp').read_bytes()
assert hashlib.sha256(source).hexdigest()=='e83d0662eb2af88d70b3103863a94c901aa9cce8c25dba12cb09d6087ccc48ca'
s=source.decode().replace('/50000.;','/600.;')
# Wrap the edge / tet setup and XPBD implementation. No upstream example scene or gravity is used.
Path('kernel.hpp').write_text('#include "common.hpp"\nnamespace rt { struct Body {\n'+s.split('class Soft {',1)[1].split('public:',1)[0]+'''vector<V> x,v;
#include "model.inc"
};}
''')
subprocess.run(['g++','-std=c++17','-O3','-march=native','-fPIC','-shared','-I'+str(SRC),'sim.cpp','-o','sim.so'],check=True)
