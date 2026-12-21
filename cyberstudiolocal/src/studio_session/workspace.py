"""An interactive experiment setup and a home to return to after a host call."""
from __future__ import annotations

from dataclasses import dataclass
import os
import select
import shutil
import subprocess
import sys

from . import christmas as ui, env as E, gpu_remote, selection, recipes

STEPS = ('选择任务', '确认条件', '自主研究')


@dataclass(frozen=True)
class Option:
    title: str
    hint: str = ''
    enabled: bool = True


def _cut(text, width):
    text = ''.join(ch if ch.isprintable() else ' ' for ch in str(text))
    if ui._width(text) <= width:
        return text
    used = 0
    for i,ch in enumerate(text):
        used += ui._width(ch)
        if used >= width:
            return text[:i]+'…'
    return text


def _render(host, stage, title, choices, selected, summary, message, size, navigation=True):
    columns, height = size
    color = ui._color()
    light = ui.background()
    _,accent,secondary,divider = ui._TEXT[light]
    width = max(12, min(columns-5, 88))
    full = height >= 21 and width >= 62
    def paint(text, fg, bold=False):
        if not color:
            return text
        style = ('1;' if bold else '') + ('39' if fg == -1 else f'38;5;{fg}')
        return f"\033[{style}m{text}\033[0m"
    def line(text, fg=-1, bold=False):
        return '  '+paint(_cut(text,width),fg,bold)
    def pad(text,n):
        return text + ' '*max(0,n-ui._width(text))
    brand = '◈  CyberStudio  /  '+host
    meter = 'F501    '+STEPS[min(stage,2)]
    rows = [line(pad(brand,width-ui._width(meter))+meter,accent,True)]
    if height>=15:
        rows.append(line('─'*width,divider))
    if full:
        tabs=[]
        for i,label in enumerate(STEPS):
            tabs.append(paint(('✓ ' if stage>i else '● ' if i==stage else '○ ')+label,
                              accent if stage>=i else secondary,i==stage))
        rows += ['  '+paint('  ──  ',divider).join(tabs),'']
    if full and stage==0 and color and len(summary)==1:
        # The same half-cell pixel style as the welcome view. Keep the controls visible at 80x24.
        icon = (
            ('   GGGGG   ', '  GWNNNWG  ', ' GBBBBBBBG ', ' GBMMBMMBG ', ' GBBBBBBBG ', '  GWHHHWG  ', '    GGG    ', ' GGGHMHGGG '),
            ('     M     ', '   M M M   ', '   M M M M ', '   G G G M ', ' M HHHHHHG ', '  MGWWWWG  ', '   GHHHHG  ', '    GMMG   '),
            (' GGGGGGGGG ', ' GMMMMBBMG ', ' GBBBBBBBG ', '           ', ' GGGGGGGGG ', ' GMMMMBBMG ', ' GBBBBBBBG ', '   G   G   '),
            ('     MM    ', '    GHGG   ', '    G  MG  ', '  GGG  HG  ', '   M   HG  ', '  MMM GHHG ', '  GGG GGGG ', ' GMMMMMMMG '),
        )[stage]
        bitmap=ui._pixels(icon,ui._DARK if light is False else ui._LIGHT)
        left=['',title,summary[0],'']
        for i,(text,pixels) in enumerate(zip(left,bitmap)):
            rows.append('  '+paint(pad(_cut(text,width-14),width-14),-1 if i==1 else secondary,i==1)+pixels)
    else:
        rows += [line(title, -1, True)]
        if summary:
            rows += [line(text, secondary) for text in summary]
    if height>=16:
        rows.append('')
    for i,opt in enumerate(choices):
        active = i == selected
        lead = '›' if active else ' '
        number = f'[{i+1}]' if opt.enabled else ' · '
        label = f'{lead} {number} {opt.title}'
        if opt.hint and (full or not opt.enabled):
            label = pad(label,max(27,width//2-2) if full else ui._width(label)+2)+' '+opt.hint
        label = pad(_cut(label,width),width)
        if active and color:
            fg,bg = (16,121) if light is False else (231,23)
            row=f'  \033[1;38;5;{fg};48;5;{bg}m{label}\033[0m'
        else:
            row='  '+(paint(label,secondary) if not opt.enabled else label)
        rows.append(row)
        if full:
            rows.append('')
    if not full and height>=13 and choices[selected].hint:
        rows.append(line(choices[selected].hint,secondary))
    if height>=17:
        rows.append(line('─'*width,divider))
    if message:
        rows.append(line(message,accent))
    keys = '↑ ↓ ← → 选择    ↵ 确认    Esc 返回    Q 退出' if width>=46 else '↑↓ 选择  ↵ 确认  Esc 返回  Q 退出'
    rows.append(line(keys if navigation else '输入编号并回车    B 返回    Q 退出',secondary))
    if len(rows) >= height:
        rows = [row for row in rows if row and '──' not in row]
    if len(rows) >= height and stage==1:
        # A compact confirmation must still show where and how much will run.
        details=[summary[i] for i in (0,3,4) if i<len(summary)]
        rows=[line(title,accent,True),*(line(x) for x in details)]+[
            line(('› ' if i==selected else '  ')+f'[{i+1}] '+x.title,accent if i==selected else -1)
            for i,x in enumerate(choices) if x.enabled]+[line('↵ 确认  Esc 返回  Q 退出')]
        return '\n'.join(rows)
    if len(rows) >= height:
        # Keep all actions available on a short terminal.
        rows = [line(title,accent,True)] + [
            line(('› ' if i==selected else '  ')+f'[{i+1}] '+x.title,accent if i==selected else -1)
            for i,x in enumerate(choices) if x.enabled] + [line('↵ 确认  Esc 返回  Q 退出')]
    return '\n'.join(rows)


def pick(host, stage, title, choices, summary=(), message='', initial=0):
    valid=[i for i,x in enumerate(choices) if x.enabled]
    if not valid:
        raise ValueError('没有可用选项，请检查素材和计算环境。')
    focus=initial if initial in valid else valid[0]
    try:
        fd=sys.stdin.fileno()
    except (OSError,AttributeError):
        fd=-1
    live=os.name=='posix' and os.isatty(fd) and sys.stdout.isatty() and os.getenv('TERM')!='dumb'

    def handle(key):
        nonlocal focus
        if key in ('quit','q','exit'):
            return 'quit'
        if key in ('back','b'):
            return 'back'
        if key=='enter':
            return focus
        if key and key.isdecimal() and int(key)-1 in valid:
            return int(key)-1
        if key in ('up','left','backtab','down','right','tab'):
            delta=-1 if key in ('up','left','backtab') else 1
            focus=valid[(valid.index(focus)+delta)%len(valid)]
        return None

    if not live:
        while True:
            print(_render(host,stage,title,choices,focus,summary,message,shutil.get_terminal_size(),False))
            answer=handle(input('  CyberStudio › ').strip().lower() or 'enter')
            if answer is not None:
                return answer
    with ui._screen(fd):
        last=None
        while True:
            size=shutil.get_terminal_size()
            if last!=(size,focus):
                screen=_render(host,stage,title,choices,focus,summary,message,size)
                sys.stdout.write('\033[H\033[2J'+screen)
                sys.stdout.flush()
                last=(size,focus)
            if select.select([fd],[],[],.25)[0]:
                result=handle(ui._read_key(fd))
                if result is not None:
                    return result


def _configure(current):
    """Stage changes locally, only replace the active server after confirmation."""
    print('\n  CyberStudio  /  训练服务器\n  填写 SSH 别名和远端路径。不要输入密码或私钥。输入 /q 返回。')
    entries={}
    for key,label in (('host','SSH 别名'),('root','Training 目录'),('work','作业目录'),('python','Python 3.11 解释器'),('gpu','GPU 编号')):
        default=(current or {}).get(key,'')
        value=input(f'  {label}'+(f' [{default}]' if default else '')+' › ').strip()
        if value=='/q':
            return
        entries[key]=value or default
    profile=gpu_remote.validate(**entries)
    if input('  保存为当前服务器配置？[y/N] ').lower().strip()=='y':
        E.write(gpu_remote._profile_path(),profile)
        gpu_remote._profile_path().chmod(0o600)


def _device(profile):
    return f"{profile['host']}  /  GPU {profile['gpu']}" if profile else '本机  /  CPU'


def _profile():
    try:
        return gpu_remote.profile()
    except (ValueError, KeyError, OSError, TypeError):
        return None


def _details(host,item,config,seconds=10800,parent=None):
    budget=recipes.grant(seconds) if item.remote else item.budget
    origin=('接续 '+parent if parent else '从 V17 原权重开始')
    if item.remote and (shutil.get_terminal_size().columns<54 or shutil.get_terminal_size().lines<14):
        return [_device(config) if config else '请配置训练机','Apollo × CyberHand','T2a 仿真',
                budget,origin]
    return [f"Apollo × CyberHand（CyberDex）    /    {_device(config)}",
            item.window, item.criteria, budget,
            origin+' · 指定空闲卡 · 仅本次' if item.remote else '本机 CPU · 无需远程训练机']


def _unfinished(label,profile):
    if not profile:return None
    for f in sorted((E.home()/'selections').glob('studio-*.json'),reverse=True):
        try:
            s=selection.read(f.stem)
            if (s and s.get('approved') and s.get('recipe')=='pickup' and s['host']==label
                    and s.get('state')=='returned' and s.get('profile_digest')==gpu_remote._digest(profile)
                    and s.get('active_run') and E.read(E.run_path(s['active_run'])/'run.json')['status']=='running'):
                return s
        except (KeyError,ValueError,OSError):
            continue


def _training(label,config,seconds,parent):
    from .adaptive import previous
    while True:
        actions=[Option('返回确认页'),Option('GPU 时长',f'{seconds/3600:g} 小时'),
                 Option('起始权重',parent or '同事 V17 · model_5500')]
        n=pick(label,1,'训练条件',actions,['按项目累计用时，包含编译、训练和复验。','原生续训恢复网络与优化器，重新收集回放数据。'])
        if n in ('back','quit',0):return seconds,parent
        if n==1:
            raw=input('  GPU 授权分钟数 · 回车保留当前值 › ').strip()
            if raw.isdecimal() and 0<int(raw)<=6000000:seconds=60*int(raw)
            elif raw:print('请输入有效的分钟数。')
        if n==2:
            items=previous(config)
            choices=[Option('同事 V17','model_5500 · 热启动')]
            choices.extend(Option(k,f'{n} 轮 · {action}') for k,action,n in items)
            chosen=pick(label,1,'起始权重',choices,['已核验的本机用户作业 · '+config['host']])
            if isinstance(chosen,int):parent=items[chosen-1][0] if chosen else None


def _after(host, setup, launch, viewer, open_browser, message):
    """The user may inspect results or continue the same project. No implicit resubmission."""
    session=setup['id']
    while True:
        current=selection.read(session)
        item=recipes.BY_ID[current['recipe']]
        rid=current['active_run']
        state=E.read(E.run_path(rid)/'run.json') if rid else {}
        done=state.get('status') in ('done','stopped')
        description=[item.title+'   /   '+_device({'host':setup['server'],'gpu':setup['gpu']} if item.remote else None)]
        if rid:
            description.extend(['实验  '+rid,state.get('conclusion') or '项目已建立，保留当前进度。'])
        else:
            description.append('尚未收到研究项目编号。可以继续本次请求，或检查模型授权。')
        actions=[Option('查看本次研究','打开工作台和实验记录'),
                 Option('追问本次结果' if done else '继续本次研究','保留任务与预算'),
                 Option('选择其他任务','返回任务库'),
                 Option('进入原生对话','核对登录、权限或补充要求')]
        fits=[j for j in state.get('gpu',{}).get('jobs',[]) if j['action'].startswith('train-') and j['status'] in ('completed','partial')]
        if fits:
            actions.append(Option('取回本次策略','按回执校验 .pt 和训练日志'))
        choice=pick(setup['host'],2,'研究工作区',actions,description,message)
        if choice=='quit':return 'quit'
        if choice in ('back',2):return 'edit'
        try:
            if choice==4 and fits:
                from .adaptive import fetch
                selected=state.get('selected') or {}
                choices=[Option(j['id'],j['action']+' · '+str(j['iteration'])+' 轮') for j in fits]
                if selected:
                    choices.insert(0,Option('正式复验所用策略',selected['training']+' · '+str(selected['checkpoint'])+' 轮'))
                value=pick(setup['host'],2,'取回策略',choices,['保存至实验库 exports 目录。'])
                if not isinstance(value,int):continue
                if selected and value==0:
                    key,step=selected['training'],selected['checkpoint']
                else:
                    key,step=fits[value-int(bool(selected))]['id'],None
                print('  正在取回并校验 · '+key,flush=True)
                fetch(key,step)
                message='已校验并保存至实验库 exports/'+key
            elif choice==0:
                url=viewer()+'/#session/'+session
                open_browser(url)
                message=url
            else:
                request='' if choice==3 else (None if done else
                    '继续上次已授权的 CyberStudio 研究。先从平台读取当前状态，不重复提交已有作业。'+recipes.mission(current))
                rc=launch(host,request,current)
                message='已返回当前研究。' if not rc else '未完成。请核对宿主登录及工具授权。'
        except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as exc:
            message=_cut(str(exc),110)
        except KeyboardInterrupt:
            message='已停止本机等待。已提交的作业可按原编号接续。'


def run(host, label, room, launch, viewer, open_browser, initial=None):
    robot,hand=selection.hardware(room)
    task_index=recipes.TASKS.index(recipes.BY_ID[initial]) if initial else 0
    notice=''
    while True:
        profile=_profile()
        options=[]
        for item in recipes.TASKS:
            if item.remote:
                text=_device(profile) if profile else '待配置训练机'
                options.append(Option(item.title,text+' · 强化学习'))
            else:
                ready=item.asset in room['assets']
                options.append(Option(item.title+' · CPU 局部实验',item.window if ready else '缺少物理快照',ready))
        if initial:
            if not options[task_index].enabled:raise ValueError('该任务缺少素材或本机环境。')
            selected=task_index
            initial=None
        else:
            selected=pick(label,0,'选择实验任务',options,
                          [f'{robot} × {hand}（CyberDex）  /  F501 全身操作'],
                          notice or '预置示范、控制参考与验收条件。选任务后确认一次即可。',task_index)
        notice=''
        if selected in ('back','quit'):
            return selected
        task_index=selected
        task=recipes.TASKS[selected]
        seconds,parent=10800,None
        while True:
            config=_profile() if task.remote else None
            available=not task.remote or (config and (E.home()/'t2a.zip').is_file())
            actions=[Option('开始自主研究','交给 '+label+' 调度，自动训练与复验',bool(available)),
                     Option('查看任务说明','成功条件、范围和来源')]
            if task.remote:
                actions.append(Option('设置训练服务器','更改 SSH 别名和 GPU'))
                actions.append(Option('训练条件','选择已有策略或调整 GPU 时长',bool(available)))
                pending=_unfinished(label,config)
                if pending:
                    actions.append(Option('继续上次研究',pending['active_run']+' · 沿用旧授权'))
            details=_details(label,task,config,seconds,parent)
            if task.remote and not available:
                details[0]='Apollo × CyberHand   /   尚未配置可用训练机'
            message=notice or ('开始即授权上方 GPU 预算，先检查空闲卡。' if task.remote else
                               '确认后调用所选模型，自动传入任务说明。')
            choice=pick(label,1,task.title,actions,details,message)
            notice=''
            if choice=='quit':return 'quit'
            if choice=='back':break
            if choice==1:
                result=pick(label,1,task.title,[Option('返回确认页')],
                            [task.goal,task.criteria,task.limits,recipes.grant(seconds) if task.remote else task.budget],
                            'F501  /  Apollo + CyberHand  /  仿真实验')
                if result=='quit':return 'quit'
                continue
            if choice==2:
                try:
                    _configure(config)
                    parent=None
                except ValueError as exc:notice=str(exc)
                continue
            if choice==3:
                seconds,parent=_training(label,config,seconds,parent)
                continue
            if choice==4:
                if _after(host,pending,launch,viewer,open_browser,'原项目 · 查看进度或继续研究')=='quit':
                    return 'quit'
                break
            setup=selection.create(label,robot,hand,task.device,task.option,config,recipe=task.key,
                                   gpu_seconds=seconds,parent=parent)
            setup=selection.approve(setup['id'])
            try:
                rc=launch(host,recipes.mission(setup),setup)
                message='研究已返回。查看本次实验或继续。' if not rc else '没有收到完整回答，请检查宿主授权。'
            except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as exc:
                message=_cut(str(exc),110)
            except KeyboardInterrupt:
                message='已中断等待。远程作业未自动取消，请按原会话接续。'
            if _after(host,setup,launch,viewer,open_browser,message)=='quit':
                return 'quit'
            break

