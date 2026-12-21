"""Host lifecycle evidence. The stdin document is never saved. No prompt, answer, or raw invocation payload is kept."""
from __future__ import annotations
import json, os, re, sys
from . import env as E

def observe(session, incoming):
    from cyberstudio.agent.mcp_server import host_events
    from cyberstudio.service import Cyber
    if not re.fullmatch(r'studio-[0-9]{4}-[0-9]{6}-[0-9a-f]{6}',session):return
    if incoming.get('hook_event_name') not in ('SubagentStart','SubagentStop'):return
    data={k:str(incoming.get(k) or '')[:120] for k in ('agent_id','agent_type','session_id','hook_event_name')}
    if not data['agent_id']:return
    docs=host_events('claude-code',data)
    E.bind()
    svc=Cyber(role='researcher',session=session)
    try:svc.observe(docs)
    finally:svc.close()
    stamp={'time':E.stamp(),'kind':docs[0]['kind'],'agent':data['agent_id'],'role':data['agent_type']}
    with E.locked(E.home()/'observations'):
        with (E.home()/'observations'/(session+'.jsonl')).open('a',encoding='utf-8') as f:
            print(json.dumps(stamp,ensure_ascii=False),file=f)

if __name__=='__main__':
    try:observe(sys.argv[1],json.load(sys.stdin))
    except Exception as error:
        print('CyberStudio 观测未写入',type(error).__name__,file=sys.stderr)

