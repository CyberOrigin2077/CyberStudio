"""Host handoff and scoped session checks. Never run the user's coding assistants."""
from pathlib import Path
import json
import re
import sys
import tomllib

import pytest

from studio_session import conversation, env as E, gpu_remote, launcher, selection, workspace
from studio_session import gateway


@pytest.fixture()
def room(tmp_path,monkeypatch):
    monkeypatch.setenv('CYBERSTUDIO_ROOM',str(tmp_path))
    E.write(tmp_path/'room.json',dict(port=4343,assets={'dynamics':'artifact:d',E.A:'artifact:a',E.B:'artifact:b'}))
    cfg=gpu_remote.validate('fixture','/private/fixtures','/private/runs','/private/python','7')
    E.write(tmp_path/'training-host.json',cfg)
    monkeypatch.setattr(gateway,'install',lambda:None)
    monkeypatch.setattr(gpu_remote,'_ssh',lambda *args:pytest.fail("Unexpected SSH"))
    return cfg


@pytest.mark.parametrize('host',['codex','claude-code'])
def test_configured_command_and_answer(room,tmp_path,host,monkeypatch,capsys):
    setup=selection.create(launcher.HOSTS[host],'Apollo','CyberHand','local',selection.LOCAL[2])
    monkeypatch.setattr(launcher.shutil,'which',lambda cmd:sys.executable)
    folder=tmp_path/'workspace'
    folder.mkdir()
    args=launcher._command(host,setup['id'],folder,'',setup)
    if host=='codex':
        all_cfg=tomllib.loads('\n'.join(args[i+1] for i,k in enumerate(args) if k=='-c'))
        assert "developer_instructions" not in all_cfg
        guide=launcher._guide(setup)
        mcp=all_cfg['mcp_servers']['cyberstudio']
    else:
        guide=args[args.index('--append-system-prompt')+1]
        mcp=json.loads(args[args.index('--mcp-config')+1])['mcpServers']['cyberstudio']
    assert '02_chair' in guide and "scope='kinematic'" in guide
    assert setup['id'] in mcp['args']
    assert str(tmp_path)==mcp['env']['CYBERSTUDIO_ROOM']
    assert '/private/' not in guide
    # Only run a test helper that emits sample terminal protocol messages.
    helper=folder/'stub'
    helper.write_text("#!"+sys.executable+"\n"+'''
import json,sys,time
assert sys.stdin.read().strip()=='示例任务'
time.sleep(.61)
if '--print' in sys.argv:
    print(json.dumps(dict(result='测试回应')))
else:
    assert sys.argv[1]=='exec' and '--json' in sys.argv
    for tag,text in [('reasoning','hidden'),('agent_message','测试回应')]:
        print(json.dumps(dict(type='item.completed',item=dict(type=tag,text=text))))
''')
    helper.chmod(0o700)
    assert conversation.run(host,[str(helper)],'示例任务',folder,{'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':str(tmp_path)},setup)==0
    output=capsys.readouterr().out
    assert '测试回应' in output and 'hidden' not in output


def test_chair_defaults_and_conflict(room,monkeypatch):
    cfg=selection.create('Codex','Apollo','CyberHand','local',selection.LOCAL[2])
    g=gateway.SessionGateway('Codex',cfg['id'])
    info=g.dispatch(None,'studio_status',{})
    assert info['selection']['task']==E.B
    assert 'studio_dynamics' in g.hidden
    with pytest.raises(ValueError,match='与已选任务'):
        g.dispatch(None,'studio_open',dict(goal='x',scope='dynamics'))
    def open_project(svc,**kwargs):
        assert kwargs['task']==E.B and kwargs['scope']=='kinematic'
        return dict(project_id='proj-fixture',session='1220-120000-000001')
    monkeypatch.setattr(gateway.W,'open_project',open_project)
    g.dispatch(None,'studio_open',dict(goal='x'))
    assert selection.read(cfg['id'])['active_run']=='1220-120000-000001'


def test_server_has_no_implicit_local_execution(room):
    cfg=selection.create('Codex','Apollo','CyberHand','server',selection.REMOTE[0],room)
    g=gateway.SessionGateway('Codex',cfg['id'])
    status=g.dispatch(None,'studio_status',{})
    assert status['selection']['server']=='fixture' and '/private/' not in json.dumps(status)
    assert {'studio_open','studio_step','studio_dynamics'}<=g.hidden
    with pytest.raises(ValueError):
        g.dispatch(None,'studio_open',dict(goal='local'))
    assert g.dispatch(None,'studio_gpu',{'action':'results'})['executed'] is False
    E.write(E.home()/'training-host.json',room|dict(gpu='3'))
    with pytest.raises(ValueError):
        g.dispatch(None,'studio_gpu',dict(action='plan'))


@pytest.mark.parametrize('dims',[(44,15),(66,21),(80,24),(120,34)])
def test_setup_fits_terminal(dims,monkeypatch):
    monkeypatch.setattr(workspace.ui,'_color',lambda:True)
    opts=[workspace.Option(x[2],x[3]) for x in selection.LOCAL]
    for stage in range(5):
        view=workspace._render('Claude Code',stage,'选择实验任务',opts,1,['Apollo + CyberHand','本机'], '配置', dims)
        plain=re.sub(r'\x1b\[[0-9;]+m','',view)
        assert '› [2]' in plain
        assert len(plain.splitlines())<=dims[1]
        assert all(workspace.ui._width(row)<dims[0] for row in plain.splitlines())

