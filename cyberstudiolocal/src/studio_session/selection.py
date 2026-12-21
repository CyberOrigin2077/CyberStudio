"""Per-session experiment settings shared by the terminal, stdio gateway and viewer."""
from __future__ import annotations

import re

from . import env as E
from . import recipes

SESSION = re.compile(r"studio-[0-9]{4}-[0-9]{6}-[a-f0-9]{6}")
PUBLIC = ('id','host','robot','hand','scene','device','server','gpu','task','scope','title',
          'mode','iterations','state','active_run','created','project_id')
LOCAL = (
    ('dynamics', E.A, '在手承托与扣压', 'MuJoCo · 反馈策略训练与配对复验'),
    ('kinematic', E.A, '点火与放回', '参考准备 · 检查接触时序'),
    ('kinematic', E.B, '双手拉椅', '参考准备 · 检查双手接触和代偿'),
    ('kinematic', 'all', '点火、放回与拉椅', '参考准备 · 检查完整动作序列'),
)
REMOTE = (('gpu', E.A, '取枪与按压 · T2a', '强化学习 · 基线与接触奖励对照'),)


def hardware(room):
    # Only offer the robot/hand that the registered F501 adapters can execute.
    if room.get('package'):
        manifest = E.read(E.package()/'manifest.json')
        if manifest.get('scene_id') != 'F501' or manifest.get('robot') != 'Apollo + CyberHand':
            raise ValueError('场景与已登记的 Apollo + CyberHand 不匹配，请检查素材包。')
    return 'Apollo', 'CyberHand'


def tasks(room, device):
    if device == 'server':
        return REMOTE
    assets = room['assets']
    return tuple(row for row in LOCAL if
                 ('dynamics' in assets if row[0]=='dynamics' else all(k in assets for k in E.stage_names(row[1]))))


def _path(session):
    if not SESSION.fullmatch(session):
        raise ValueError('无效的工作区编号')
    return E.home()/'selections'/(session+'.json')


def create(host, robot, hand, device, task, profile=None, *, recipe=None, gpu_seconds=10800, parent=None):
    from .gpu_remote import _digest
    room = E.settings()
    if host not in ('Codex','Claude Code','本机演练') or (robot,hand) != hardware(room):
        raise ValueError('宿主或机器人配置不可用')
    if host=='本机演练' and device!='local':
        raise ValueError('离线演练只允许本机实验')
    if recipe is not None:
        item=recipes.BY_ID[recipe]
        if task!=item.option or device!=item.device or (item.asset and item.asset not in room['assets']):
            raise ValueError('此任务没有匹配的素材或运行环境')
    if device not in ('local','server') or bool(profile)!=(device=='server') or (not recipe and task not in tasks(room,device)):
        raise ValueError('当前环境无法执行所选任务')
    scope, task_id, title, _ = task
    setup = dict(id='studio-'+E.make_id(), host=host, robot=robot, hand=hand, device=device, scene='F501',
                 task=task_id, title=title, scope=scope, mode='both', iterations=6 if scope=='dynamics' else 500 if scope=='gpu' else 80,
                 server=profile['host'] if profile else None, gpu=profile['gpu'] if profile else None,
                 profile_digest=_digest(profile) if profile else None,
                 scene_sha256=room.get('scene_sha256'), seed_sha256=room.get('seed_sha256'),
                 assets=room['assets'], created=E.stamp(), state='ready', active_run=None, project_id=None)
    if recipe:
        setup.update(recipe=recipe,iterations=item.iterations,mission=item.brief(),approved=False)
    if recipe=='pickup' and gpu_seconds is None:
        # Legacy import only. Never reinterpret the user's pre-upgrade approval.
        setup.update(iterations=500)
        setup['mission'].update(iterations=500,budget='旧授权 · 1 次训练 500 轮，原权重和新策略各复验一次')
    if recipe=='pickup' and gpu_seconds is not None:
        from . import adaptive
        if type(gpu_seconds) is not int or gpu_seconds<=0:
            raise ValueError('请设置正数 GPU 授权时长')
        setup.update(gpu_seconds=gpu_seconds,iterations=None,imported=None)
        if parent:
            rec=adaptive.source(parent,profile)
            setup['imported']=dict(id=parent,action=rec['job'],iteration=adaptive.checkpoint(rec)[1],
                                   receipt_sha256=rec['receipt_sha256'],spec=rec.get('spec'))
        setup['mission'].update(iterations=None,budget=recipes.grant(gpu_seconds))
    E.write(_path(setup['id']),setup)
    return setup


def read(session):
    if not SESSION.fullmatch(session):
        return None
    path = _path(session)
    if not path.is_file():
        return None
    data = E.read(path)
    if data.get('id') != session:
        raise ValueError('工作区配置与会话不匹配')
    return data


def update(session, **changes):
    if changes.keys() - {'state','active_run','project_id'}:
        raise ValueError('不能重写已确认的实验条件')
    with E.locked(_path(session).parent):
        data = read(session)
        if data is None:
            raise ValueError('工作区不存在')
        data.update(changes)
        E.write(_path(session),data)
        return data


def validate(data):
    room = E.settings()
    if data.get('fresh'):
        from .gpu_remote import profile,_digest
        if (not room.get("fresh") or data["kit"]!=room["kit"] or data["id"]!=room["session"]
                or data["profile_digest"]!=_digest(profile())):
            raise ValueError("独立实验或服务器授权不匹配")
        return
    if (any(room['assets'].get(k)!=v for k,v in data['assets'].items()) or hardware(room)!=(data['robot'],data['hand'])
            or any(room.get(k)!=data.get(k) for k in ('scene_sha256','seed_sha256'))):
        raise ValueError('登记的场景已变，请在 CyberStudio 重新选择实验。')
    if data['device']=='server':
        from .gpu_remote import profile, _digest
        if _digest(profile())!=data['profile_digest']:
            raise ValueError('服务器配置已变化，请重新选择计算环境。')


def public(data):
    out = {k:data[k] for k in PUBLIC}
    if data.get('recipe'):
        if data.get('gpu_seconds'):
            out.update(gpu_seconds=data['gpu_seconds'],imported=data.get('imported'))
        out.update(recipe=data['recipe'],mission=data['mission'],approved=data.get('approved',False))
    out['dashboard'] = ((E.home()/"index.html").as_uri() if data.get("fresh") else E.url()+'/#session/'+data['id'])
    if data['scope']=='gpu' and not data.get('recipe'):
        from . import gpu_remote
        out['gpu_study'] = gpu_remote.session_study(data['id'])
    return out


def guide(data):
    if data and data.get("fresh"):
        from .fresh import guide
        return guide(data)
    if not data:
        return ''
    if data.get('recipe'):
        return '\n\n## 本次确认的实验\n'+recipes.instructions(data)+'\n工作台 '+E.url()+'/#session/'+data['id']
    details = f"CyberStudio · {data['scene']} / {data['robot']} + {data['hand']} / {data['title']}"
    if data['scope']=='gpu':
        target = (f"GPU 服务器 {data['server']}，卡 {data['gpu']}。只使用 studio_gpu 读取本次计划、进度和结果。"
                  "该会话只做 T2a 强化学习对照。本地项目可自由调试，远端计算使用本次授权的作业入口。"
                  "需要运行时，请用户在 CyberStudio 实验工作区选择启动 GPU 对照，等待本人确认。")
    else:
        target = (f"本机 CPU。新项目使用 studio_open(task='{data['task']}',scope='{data['scope']}',goal=用户目标)。"
                  "不要改设备、任务或运行范围。"
                  + ("只执行参考准备，不能宣称已做物理实验。" if data['scope']=='kinematic' else "只覆盖在手承托与扣压短窗。"))
    return (f"\n\n## 本次实验配置\n{details}\n{target}\n"
            f"会话页 {E.url()}/#session/{data['id']}\n"
            "先读取 studio_status 的 selection，已有未完成项目时按 project_id 接续。仅在用户要求执行后开始。"
            "用中文简述实际操作、依据和链接。不要复述历史数据作为本次成果。")



def approve(session):
    """The terminal's Start action grants exactly this session its displayed budget."""
    with E.locked(_path(session).parent):
        row=read(session)
        if not row or not row.get('recipe') or row.get('approved'):
            raise ValueError('此实验已启动或缺少任务配置')
        validate(row)
        row.update(approved=True,approved_at=E.stamp())
        E.write(_path(session),row)
        return row
