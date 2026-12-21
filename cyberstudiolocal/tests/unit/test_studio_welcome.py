"""Check the interactive front door without starting a host or an experiment."""
import io
import re
import sys
import unicodedata

import pytest

from studio_session import assembly, christmas, launcher


@pytest.mark.parametrize('cols,rows', [(25,12),(32,14),(44,15),(63,19),(64,20),(79,22),(80,24),(110,30)])
@pytest.mark.parametrize('color,light', [(False,None),(True,None),(True,True),(True,False)])
def test_welcome_fits(cols,rows,color,light):
    banner=christmas.draw(cols,rows,color=color,light=light,elapsed=assembly.RELEASED)
    text=re.sub(r'\033\[[0-9;]+m','',banner)
    assert all(key in text for key in ('[1]','[2]','[3]','[4]','[q]'))
    if color and cols>=44:
        assert 'CHRISTMAS EDITION' in text and 'F501' in text
        assert 'Apollo + CyberHand' in text
    if not color:assert banner==text
    if light is not False:assert '38;5;121m' not in banner
    assert len(text.splitlines())+1+int(rows>=22)<=rows
    for line in text.splitlines():
        width=sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in line)
        assert width<cols,(width,line)


@pytest.mark.parametrize('value,expected',[('', 'claude'),('1','claude'),('2','codex'),('3','demo'),('4','web'),('q',None),('bad\n2','codex')])
def test_animated_menu_keeps_live_actions(monkeypatch,capsys,value,expected):
    stream=io.StringIO(value+'\n')
    monkeypatch.setattr(sys,'stdin',stream)
    monkeypatch.setattr(sys.stdout,'isatty',lambda:True)
    monkeypatch.setenv('TERM','xterm-256color')
    monkeypatch.delenv('NO_COLOR',raising=False)
    monkeypatch.delenv('CYBERSTUDIO_MOTION',raising=False)
    monkeypatch.setattr(christmas.shutil,'get_terminal_size',lambda:(80,24))
    assert launcher._menu()==expected
    output=capsys.readouterr().out
    assert 'CHRISTMAS EDITION' in output
    assert all(k in output for k in ('Claude Code','Codex','本机动力学演练','打开工作台'))


@pytest.mark.parametrize('cols,rows', [(44,15),(64,20),(80,24)])
def test_frames_only_change_art_and_enter_takes_priority(monkeypatch,capsys,cols,rows):
    monkeypatch.setattr(christmas.shutil,'get_terminal_size',lambda:(cols,rows))
    monkeypatch.setattr(sys.stdout,'isatty',lambda:True)
    monkeypatch.setenv('TERM','xterm-256color')
    monkeypatch.delenv('NO_COLOR',raising=False)
    monkeypatch.delenv('CYBERSTUDIO_MOTION',raising=False)
    monkeypatch.setattr(sys.stdin,'fileno',lambda:42)
    monkeypatch.setattr(christmas.select,'select',lambda r,*_:(r,[],[]))
    christmas.show()
    output=capsys.readouterr().out
    assert '\0337' not in output
    frames=[christmas.artwork(cols,rows,True,t) for t in (0.,1.65,2.2,3.36,4.6)]
    for a,b in zip(frames,frames[1:]):
        patch=christmas._update(a,b,len(output.splitlines())-1)
        assert patch.startswith('\0337') and patch.endswith('\0338')
        assert 'Claude' not in patch and '\n' not in patch
