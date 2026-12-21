"""Create an offline training bundle using only the selected IK pose targets and joint limits."""
import io,json,zipfile,re,time
from xml.etree import ElementTree as ET
import numpy as np
from . import env as E

def prepare(options):
    from f501_lab import learner
    who=str(options.get('alias','')).strip()
    dst=str(options.get('folder','')).strip()
    if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,62}',who) or not re.fullmatch(r'/[a-zA-Z0-9_./-]{1,160}',dst) or '..' in dst or dst.strip('/')=='':
        raise ValueError('请填 SSH 别名和服务器上的绝对工作目录，不要填写密码')
    task=options['task'];method=options['method'];epochs=options['epochs']
    if task not in E.TITLES or method not in ('event','bc') or epochs not in (40,80,120):raise ValueError('训练参数不合法')
    key=E.make_id()
    directory=E.run_path(key);directory.mkdir(parents=True)
    pkg=E.package()
    frames,poses=learner.reference(pkg,task)
    limits=learner._ranges(pkg/'assets/scene.xml')
    # Provide a limit table in XML form without packaging the physical scene.
    xml=ET.Element('joint_limits')
    ET.SubElement(xml,'compiler',angle='radian')
    body=ET.SubElement(xml,'worldbody')
    ET.SubElement(body,'joint',type='free')
    for lo,hi in limits:ET.SubElement(body,'joint',range=f'{lo} {hi}')
    selected=np.zeros((1175,81))
    selected[frames-206]=poses
    buf=io.BytesIO()
    np.savez_compressed(buf,frame=np.arange(206,1381),apollo_qpos=selected)
    cases={k:E.read(pkg/'tasks'/k/'task.json') for k in [E.A,E.B]}
    man={'scene':'ranges.xml','reference':{'optional_ik':'reference.npz'},'tasks':[{'id':k,'manifest':k+'.json'} for k in cases],'continuous_order':list(cases)}
    meta=dict(task=task,method=method,epochs=epochs,run=key,refine=False)
    with zipfile.ZipFile(directory/'handoff.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
        for k,t in cases.items():z.writestr(k+'.json',json.dumps({'frame_inclusive':t['frame_inclusive'],'reference_windows':t['reference_windows']},ensure_ascii=False))
        z.write(learner.__file__,'learner.py')
        z.write(E.HERE/'offline.py','train.py')
        z.writestr('job.json',json.dumps(meta))
        z.writestr('manifest.json',json.dumps(man))
        z.writestr('ranges.xml',ET.tostring(xml))
        z.writestr('reference.npz',buf.getvalue())
        z.writestr('README.txt','Internal F501 motion data. Requires Python 3.11+ with NumPy. Run python train.py. Return results/return.json in this experiment. No physics validation or data transfer.')
    meta.update(prompt=E.PROMPTS[task],host='离线交接',alias=who,folder=dst,device='server',ref='seed')
    E.write(directory/'run.json',dict(id=key,created=E.stamp(),origin='bundle',status='prepared',config=meta,events=[],elapsed=0,
        history=[],rounds=[],repairs={},checks={},predicted={},metrics=None,actual_ref='原始机器人参考',sha256=E.sha(directory/'handoff.zip')))
    return key

