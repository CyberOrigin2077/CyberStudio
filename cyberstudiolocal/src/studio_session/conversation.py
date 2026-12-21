"""Run a user-submitted request inside the CyberStudio terminal, using their selected CLI."""
from __future__ import annotations

import json
import subprocess
import sys
import os
import re
import time
import uuid

from . import env as E, selection

EXAMPLES = {
    'dynamics': '先查承托和扣压经验，再按受力训练反馈策略，复验哪些扰动下仍会失败。',
    'kinematic': '检查参考中最早的接触异常，说明能修哪一段、怎么复核。',
    'gpu': '查 T2a 的接触调参经验，解释这次对照要验证什么，再查看当前进度。',
}


def ask(setup):
    print('\n  CyberStudio  /  '+setup['host']+'  ·  '+setup['title'])
    print('  '+setup['robot']+' + '+setup['hand']+'   /   '+
          (setup['server']+' · GPU '+setup['gpu'] if setup['server'] else '本机 · CPU'))
    print('\n  示例  '+EXAMPLES[setup['scope']])
    print('  输入目标并回车会调用所选模型。直接回车返回，勿输入凭证。')
    while True:
        text=input('\n  CyberStudio › ').strip()
        if not text or text in ('/back','/q'):
            return ''
        if len(text)<=450 and text.isprintable():
            return text
        print('  请把目标写成一句话，最多 450 个字符。')


def _command(host, command, setup, resume=None, session_id=None):
    # Let the native client retain its normal account and sandbox. Pass user text on stdin.
    # resume continues an earlier host conversation of this research (codex exec resume / claude --resume).
    if host=='codex':
        extra=["--skip-git-repo-check"] if setup.get("fresh") else []
        if resume:
            # `codex exec resume` has no -C; the working directory comes from the process cwd.
            rest=[a for i,a in enumerate(command[1:]) if a!='-C' and (i==0 or command[i]!='-C')]
            return [command[0],'exec','resume','--json',*extra,*rest,resume,'-']
        return [command[0],'exec','--json',*extra,*command[1:],'-']
    # Add approval for the project workflow in print mode, without replacing the
    # host's native tools, permission policy, settings, or other MCP connections.
    tools=['studio_status','studio_archive','studio_gpu','team_view','skill_read','memory_search','artifact_describe','run_status','skill_list','capability_search','capability_describe']
    if setup['scope']!='gpu' or setup.get('recipe')=='pickup':
        tools+=['studio_open','studio_decide','studio_finish','team_delegate','team_report', 'memory_add']
        if setup['scope']!='gpu':tools.append('studio_dynamics' if setup['scope']=='dynamics' else 'studio_step')
    if setup.get("fresh"):
        from .fresh import TOOLS
        tools=sorted(TOOLS)
    defaults=['Agent']
    if setup.get("fresh"):
        defaults+=['Read(./**)','Edit(./**)','Write(./**)','Bash(./research:*)','Bash(./remote:*)']
    allowed=','.join(defaults+['mcp__cyberstudio__'+tool for tool in tools])
    session=['--resume',resume] if resume else ['--session-id',session_id] if session_id else []
    return [*command,'--print','--output-format','json','--allowedTools',allowed,*session]


THREAD=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{5,79}')


def thread(host,setup):
    """The host conversation this research continues, if the earlier turn left one."""
    f=E.home()/'host-thread.json'
    if not setup.get('fresh') or not f.is_file():
        return None
    doc=E.read(f)
    return doc['thread'] if doc.get('session')==setup['id'] and doc.get('host')==host and THREAD.fullmatch(str(doc.get('thread',''))) else None


def forget(setup):
    (E.home()/'host-thread.json').unlink(missing_ok=True)


def _remember(host,setup,output,planned=None):
    found=None
    if host=='codex':
        for line in output.splitlines():
            try:
                row=json.loads(line)
            except ValueError:
                continue
            if isinstance(row,dict) and row.get('type')=='thread.started' and row.get('thread_id'):
                found=str(row['thread_id'])
                break
    else:
        try:
            obj=json.loads(output)
            found=obj.get('session_id') if isinstance(obj,dict) else None
        except ValueError:
            pass
        found=found or planned
    if found and THREAD.fullmatch(str(found)):
        E.write(E.home()/'host-thread.json',dict(session=setup['id'],host=host,thread=str(found),at=E.stamp()))
    return found


def _answer(host,output):
    """Show final answer text only. Never render raw tool payloads or hidden reasoning."""
    if host=='claude-code':
        try:
            obj=json.loads(output)
        except ValueError:
            return ''
        return str(obj.get('result') or '') if isinstance(obj,dict) else ''
    result=''
    for line in output.splitlines():
        try:
            row=json.loads(line)
        except ValueError:
            continue
        if not isinstance(row,dict):
            continue
        item=row.get('item') or {}
        if row.get('type')=='item.completed' and item.get('type')=='agent_message':
            result=item.get('text') or ''
    return result


def _printable(text):
    return ''.join(c for c in str(text) if c.isprintable() or c in '\n\t')


def _progress(session, seen):
    setup=selection.read(session)
    rid=setup['active_run']
    if not rid:
        return False
    data=E.read(E.run_path(rid)/'run.json')
    if data.get('host_session')!=session or data.get('origin')!='mcp':
        return False
    if rid not in seen:
        print('\n  研究项目  '+data['project_id']+'    '+E.url()+'/#run/'+rid,flush=True)
    rows=data.get('events',[])
    if setup.get("fresh"):
        from .fresh_view import write,changed
        if len(rows)!=seen.get(rid) or changed(seen):write(setup,data)
    for event in rows[seen.get(rid,0):]:
        title=_printable(event['title']).replace('\n',' ')
        if os.environ.get('CYBERSTUDIO_VERBOSE')!='1':
            if title.startswith(('已读取技能','读取 ·','已检索经验','回报 ·','研究项目已建立')):
                continue
            if title.startswith('收到委派'):
                title='已接手'
            if setup.get("fresh") and title.startswith("参考预检") and event.get("no",0)>1:
                last=rows[event["no"]-2]
                if last["title"].startswith("参考预检"):continue
            if title.startswith('提交 GPU 作业'):
                title=title.replace('提交 GPU 作业 · ','已提交 ')
            title=title[:38]
        print('  '+_printable(event.get('role_name','CyberStudio'))+'  ›  '+title,flush=True)
    seen[rid]=len(rows)
    return True


def _turn(host, cmd, prompt, path, env, setup, seen):
    """One host process, with the local memory guard on its whole process tree."""
    from . import host_guard
    print('  '+setup['host']+' · 处理中',flush=True)
    start=time.monotonic()
    tick=0
    session=setup['id']
    # Use separate pipes. The client cannot consume future menu keypresses.
    with subprocess.Popen(cmd,cwd=path,env=env,
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          text=True,encoding='utf8',errors='replace') as child:
        guard=host_guard.Guard(child.pid,E.home()/'guard.jsonl',echo=True)
        with guard:
            try:
                payload=prompt+'\n'
                while True:
                    try:
                        output,stderr=child.communicate(input=payload,timeout=.55)
                        break
                    except subprocess.TimeoutExpired:
                        payload=None
                        _progress(session,seen)
                        elapsed=int(time.monotonic()-start)
                        if elapsed-tick>=120:
                            print(f'  等待宿主 · 已用 {elapsed} 秒',flush=True)
                            tick=elapsed
            except BaseException:
                if child.poll() is None:
                    child.terminate()
                    try:child.wait(timeout=4)
                    except subprocess.TimeoutExpired:child.kill()
                raise
            finally:
                guard.cleanup()
    return child.returncode,output,stderr,time.monotonic()-start


def run(host, command, prompt, path, env, setup, recap=None):
    session=setup['id']
    seen={}
    if setup.get('active_run'):
        rid=setup['active_run']
        prior=E.read(E.run_path(rid)/'run.json')
        if prior.get('host_session')==session:
            seen[rid]=len(prior['events'])
    resume=thread(host,setup)
    planned=str(uuid.uuid4()) if setup.get('fresh') and host=='claude-code' and not resume else None
    rc,output,stderr,took=_turn(host,_command(host,command,setup,resume=resume,session_id=planned),prompt,path,env,setup,seen)
    if resume and rc and took<90:
        # The earlier conversation could not be continued (a failed lookup returns at once):
        # start a new one and hand it the progress so far.
        print('  未能接续上一段宿主对话，改用新会话并附上进展摘要',flush=True)
        if setup.get('fresh'):
            from .fresh import host_receipt
            host_receipt(host,output,stderr,rc,setup)
        forget(setup)
        planned=str(uuid.uuid4()) if host=='claude-code' else None
        prompt=((recap()+'\n\n') if recap else '')+prompt
        rc,output,stderr,took=_turn(host,_command(host,command,setup,session_id=planned),prompt,path,env,setup,seen)
    if setup.get('fresh'):
        if not rc:_remember(host,setup,output,planned)
        from .research_run import reconcile
        reconcile()
    has_run=_progress(session,seen)
    result=_answer(host,output)
    if result:
        text=_printable(result)
        if setup.get('recipe') and os.environ.get('CYBERSTUDIO_VERBOSE')!='1':
            lines=[s.strip() for s in text.splitlines() if s.strip()]
            text='\n'.join(lines[:3])
            if len(text)>250:text=text[:249]+'…'
        print('\n'+text,flush=True)
    if setup.get("fresh"):
        from .fresh import host_receipt
        host_receipt(host,output,stderr,rc,setup)
    if rc or not result:
        print('\n  宿主未完成，请检查登录和本次工具授权。' if setup.get('fresh') else '\n  未收到完整回答。可在工作区选择原生界面，核对登录、信任与工具授权。')
    if setup['scope']=='gpu' and not setup.get('recipe'):
        print('  GPU 作业请在实验工作区单独确认。本次提问不会自动提交。')
    elif not has_run:
        print('  本会话未收到新建项目的回执。')
    return rc or (0 if result else 1)


def _wait_job(client, key):
    """Waiting for a checkpoint uses local polling, not repeated model requests."""
    previous=None
    while True:
        out=client.call('studio_gpu',dict(action='poll',job_id=key))
        if not out['ok']:
            raise ValueError(out['error']['message'])
        data=out['result']
        if data['status']=='completed':
            print('  作业已完成 · 回执已核验' + ('\033[K' if sys.stdout.isatty() and os.environ.get('TERM')!='dumb' else ''),flush=True)
            return data
        if data['status'] in ('failed','partial'):
            print('  '+('已核验中途检查点' if data['status']=='partial' else '作业失败')+' · 交还主 Agent 诊断',flush=True)
            return data
        if data['status']=='interrupted':
            if not data.get('retryable'):
                print('  暂停提交 · '+data.get('error','请核对远端作业'),flush=True)
                return data
            if previous!='retry':
                print('  连接中断 · 正在重连原作业，Ctrl+C 可稍后接续',flush=True)
            previous='retry'
            time.sleep(20)
            continue
        progress=(data.get('iteration'),data.get('sim_steps'))
        if previous!=progress:
            target=data.get('spec',{}).get('target',500)
            text='等待首条训练记录' if progress[0] is None else f"日志迭代 {progress[0]} / {target}"
            if data['action'] in ('eval','probe','recheck'):text='等待评测回执'
            interactive=sys.stdout.isatty() and os.environ.get('TERM')!='dumb'
            print(f"  {data['action']} · {text}",end='\033[K\r' if interactive else '\n',flush=True)
            previous=progress
        time.sleep(15)


def research(host,command,prompt,path,env,setup):
    """The selected host plans each experiment. The terminal only creates the task and waits."""
    if not setup.get('recipe'):
        return run(host,command,prompt,path,env,setup)
    from .gateway import SessionGateway
    from .recipes import BY_ID
    session=setup['id']
    current=selection.read(session)
    if not current.get('approved') or current['state']!='active':
        raise ValueError('尚未确认任务')
    client=SessionGateway(setup['host'],session)
    client.client={'name':'cyberstudio-terminal','version':'1'}
    if not current['active_run']:
        out=client.call('studio_open',dict(goal=BY_ID[setup['recipe']].goal))
        if not out['ok']:raise ValueError(out['error']['message'])
        current=selection.read(session)
    rid=current['active_run']
    print('  '+current['title']+'  ·  '+current['host'],flush=True)
    print('  实验进度  '+E.url()+'/#run/'+rid,flush=True)
    follow=prompt
    # Wait locally while a job runs. Return control on a decision boundary or a genuine blocker.
    while True:
        state=E.read(E.run_path(rid)/'run.json')
        busy=next((j for j in state.get('gpu',{}).get('jobs',[]) if j['status'] in
                   ('reserved','running','interrupted')),None)
        if busy:
            receipt=_wait_job(client,busy['id'])
            if current.get('gpu_seconds'):
                from .adaptive import sync_view
                try:
                    sync_view(rid,receipt)
                except (ValueError,KeyError,StopIteration,OSError,subprocess.SubprocessError):
                    print('  回放尚未同步 · 可用 cyberstudio studio gpu fetch '+receipt['id']+' 重取。',flush=True)
            follow=('从上一项作业接续本次取枪与按压研究。先用 studio_status 和 team_view(detail=true) 读现有实验和委派。'
                    '不要重复提交。核对实际证据，补齐委派回报。遇到失败先检查错误或日志，根据诊断重新决策。'
                    '在剩余授权内决定续训、调整、回溯、独立复验或停止。已完成正式复验则审核和归档。'
                    f"作业 {receipt['id']} · {receipt['action']} · {receipt['status']}，委派 {receipt['delegation']}，"
                    f"记录 {receipt.get('memory_id','尚无有效回执')}。")
        rc=run(host,command,follow,path,env,current)
        final=E.read(E.run_path(rid)/'run.json')
        if final['status']!='running':
            selected=final.get('gpu',{}).get('selected')
            if selected:
                print(f"  取回策略  cyberstudio studio gpu fetch {selected['training']} --checkpoint {selected['checkpoint']}",flush=True)
            return rc
        if busy and receipt['status']=='interrupted':
            return rc or 1
        if not any(j['status'] in ('reserved','running','interrupted') for j in final.get('gpu',{}).get('jobs',[])):
            before=len(state.get('gpu',{}).get('jobs',[]))
            if not rc and before<len(final.get('gpu',{}).get('jobs',[])):
                follow='有新作业已返回。先读 studio_status 核对证据，继续决策并归档。'
                continue
            print('  尚未结案。已保留当前项目，选择「继续本次研究」可接续。')
            return rc
    return 0

