"""CyberStudio RunSpec adapter for immutable, source-only F501 execution plans.

0.3.0: a plan names its device (cpu / cuda, GPU picked on the server from idle cards) and, for probe / verify,
the frozen object it re-runs (trained policy, controller snapshot, gait config or plain reference).
0.4.0: lab_physics acceptance protocol F501.whole-window.sim.v4 (a wick lights once its condition has held for 100 ms).
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path

ALGORITHM="ext.f501.open-research"
VERSION="0.4.0"
OP=ALGORITHM+"@"+VERSION
FILES=("lab_physics.py","lab_program.py","lab_worker.py","lab_gait.py","lab_pyctrl.py")
HERE=Path(__file__).resolve().parent


def manifest():
    return dict(schema_version="AlgorithmManifest.v1",version=VERSION,algorithm_id=ALGORITHM,
                revision="whole-body-3",owner="platform",stage="prepare",
                entrypoint="cmd:python -B -m studio_session.lab_contract",
                inputs={},outputs={"launch":"F501LaunchPlan"},capabilities=["generate"],
                capability="s2s/prepare-experiment",code_paths=["lab_contract.py",*FILES],
                config={"request":{"type":"object","description":"绑定人类示范、初始 IK、执行参数及本项目派生物"}},
                deterministic=True,evidence_kind="human",timeout_s=60,
                known_limits=["只登记与核验来源和试验请求，不是物理结果。仿真结果单独校验训练机回执。"])


def register(svc):
    result=svc.register(manifest(),base_dir=HERE)
    if not result["ok"]:raise ValueError(str(result["errors"])[:380])
    return OP


def prepare(svc,project,did,request):
    spec=dict(schema_version="RunSpec.v1",title="源数据到研究计划 · "+request["action"],seed=0,
              tags={"studio":request["session"],"delegation":did},conditions={"task":request["task"]},
              nodes=[dict(id="prepare",op=OP,inputs={},config={"request":request},cache="off")])
    plan=svc.plan(spec)
    if not plan["ok"]:raise ValueError(str(plan["errors"])[:450])
    sub=svc.run(spec,project_id=project,detach=False)
    if not sub.get("run_id"):raise ValueError(str(sub.get("errors"))[:450])
    rec=svc.store.run(sub["run_id"])
    if rec["status"]!="succeeded":raise ValueError("申请未通过运行器校验 "+sub["run_id"])
    aid=rec["result"]["outputs"]["prepare.launch"]
    doc=svc.store.read_json(aid)
    if doc["request"]!=request or doc["executed"] is not False:
        raise ValueError("调度计划与研究请求不符")
    return {"run_id":sub["run_id"],"artifact":aid,"op":OP}


def build(request):
    code={k:hashlib.sha256((HERE/k).read_bytes()).hexdigest() for k in FILES}
    if request["code"]!=code or request["task"] not in ("01_ignite","02_chair"):
        raise ValueError("运行器或任务不匹配")
    if request["plan"]["lineage"]=="new" and (request["parent"] or request["parent_sha"]):
        raise ValueError("首用计划禁止继承历史权重")
    target=request.get("target")
    if request.get("device") not in ("cpu","cuda") or (request["device"]=="cuda")!=bool(request.get("gpu")):
        raise ValueError("计划须写明设备，GPU 作业须带选卡要求")
    if (request["action"] in ("probe","verify"))!=bool(target) or (target and (
            target.get("kind") not in ("policy","controller","gait","reference") or target.get("parent")!=request["parent"])):
        raise ValueError("复验计划须指明本项目内的冻结对象")
    return dict(schema_version="F501LaunchPlan.v1",request=request,executed=False,task_success=None)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--input",type=Path,required=True)
    job=json.loads(p.parse_args().input.read_bytes())
    target=Path(job["output_dir"])
    data=build(job["config"]["request"])
    (target/"launch.json").write_text(json.dumps(data,allow_nan=False))
    result=dict(evidence_kind="human",outputs={"launch":dict(kind="F501LaunchPlan",path="launch.json",
                summary={"task":data["request"]["task"],"executed":False})},metrics={},metric_units={},events=[])
    (target/"outputs.json").write_text(json.dumps(result))

