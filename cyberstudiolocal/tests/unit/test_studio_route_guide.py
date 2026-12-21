"""The opening guide carries the recommended route as a recommendation: its full text when the route content exists,
nothing (and no error) when it does not. No model, server or host."""
import pytest

from studio_session import app_mode as M, fresh as F, playbook, recipes


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_ROOM", str(tmp_path / "room"))
    (tmp_path / "room").mkdir()
    return tmp_path / "room"


def _setup(recipe="full-ignite"):
    return dict(id="studio-1221-000000-abcdef", fresh=True, recipe=recipe, server="fuwuqi", gpu="7", gpu_seconds=1800,
                mission=dict(goal="点燃三根蜡烛"))


def test_brief_carries_the_route_and_its_eight_steps(room):
    if not playbook.route_text("01_ignite"):pytest.skip("没有路线内容")
    s = _setup()
    text = M.brief(s)
    assert "\n推荐路线\n" in text and playbook.route_text(recipes.BY_ID[s["recipe"]].task) in text
    for i, step in enumerate(playbook.steps(), 1):
        assert f"第 {i} 步 {playbook.step_card(step)['title']}" in text
    guide = F.guide(s)
    assert guide.index("- 工具：") < guide.index("\n推荐路线\n") < guide.index("\n记录\n")
    assert "--step" in guide and "studio.review" in guide and "不写也能运行" in guide
    assert "推荐路线" in recipes.mission(s) and "第几步" in recipes.mission(s)
    chair = F.guide(_setup("full-chair"))
    assert playbook.route_text("02_chair") in chair


def test_guide_without_route_content_omits_the_section(room, monkeypatch):
    monkeypatch.setattr(playbook, "route_text", lambda task: "")
    text = F.guide(_setup())
    assert "\n推荐路线\n" not in text and "\n记录\n" in text and "正式验收" in text
    assert "推荐路线" not in text and "--step" not in text and "studio.review" not in text
