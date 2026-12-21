"""角色权限。所有检查在服务端（服务层/目标适配器）执行，拒绝写入 access_log。

默认拒绝：权限表里没有的操作一律不许。新增受保护的操作时，把它登记进 PERMISSIONS（tests/unit/test_security.py 会核对）。

单机部署时 vault 与科研进程同属一个系统用户：隔离依赖协议与审计记录（拒绝留痕、隐藏参数承诺摘要、
科研 CC 的 Claude 权限配置）。需要强隔离时把 CYBER_VAULT 放到另一系统用户/主机并设 CYBER_STRICT_TOKENS=1。
"""
from __future__ import annotations

from .config import Principal

PERMISSIONS: dict[str, set[str]] = {
    "registry.register:builtin": {"platform"},
    "registry.register:fixture": {"platform"},
    "registry.register:mock": {"platform"},
    "registry.register:ext": {"platform", "owner"},
    "registry.register:research": {"researcher", "platform", "owner"},
    "task.freeze": {"platform"},
    "task.edit": {"platform"},
    "twin.promote": {"platform", "owner"},
    "twin.create": {"platform", "owner", "researcher"},
    "target.create": {"platform"},
    "target.hidden.probe": {"researcher", "platform"},
    "target.hidden.episode": {"researcher", "platform"},
    "target.audit.run": {"auditor"},
    "target.real.execute": {"platform"},
    "artifact.read:auditor": {"auditor"},
    "artifact.read:platform": {"platform"},
    "budget.grant": {"platform"},
    "model.configure": {"researcher", "platform", "owner"},     # 登记自带代理用的模型配置
    "runtime.configure": {"platform"},   # 登记执行环境（决定正式实现用哪个解释器运行）
    "secret.grant": {"platform"},        # 授权执行环境用哪把密钥（与登记执行环境分开）；收回也是它
    "provider.setup": {"platform"},      # 执行内容提供方的登记步骤（会导入它的代码）
    "store.migrate": {"platform"},       # 迁移实验库的表结构（只演练不需要）
    "asset.register": {"researcher", "platform", "owner"},     # 登记自己的科研资产（机器人模型、录像……）；平台登记的公共资产顶不掉
    "run.submit": {"researcher", "platform", "owner", "auditor"},
    "run.cancel:any": {"platform"},
    "run.recover": {"platform", "researcher", "owner"},
    "run.recover:confirm": {"platform"},     # 人工确认失联的作业已经停了
    "record.write": {"researcher", "platform", "owner", "auditor"},     # 登记对照报告、实验报告与失败反馈
    "runtime.inspect": {"researcher", "platform", "owner"},              # 连上执行主机查看作业目录
    "memory.write": {"researcher", "platform", "owner", "auditor"},
    "org.observe": {"researcher", "platform", "owner"},      # 写入组织观测（宿主自己报的，不作授权依据）
    "project.create": {"researcher", "platform", "owner"},     # 研究项目：建、改、往下面挂东西；不按会话限制，换会话能接着做
    "project.revise": {"researcher", "platform", "owner"},
    "project.link": {"researcher", "platform", "owner"},
    "team.write": {"researcher", "platform", "owner", "auditor"},      # 研究团队的委派、回报、现场定义的角色（宿主报的协作，不作授权依据）
    "team.promote": {"platform", "owner"},     # 现场角色晋升为长期角色、停用：要人批准
    "invalidate": {"platform", "owner"},
    "lineage.backfill": {"platform"},    # 给没有上游血缘的旧报告补血缘
    "vault.read": set(),          # 没有任何 API 角色可以读取 vault
}


class PermissionDenied(Exception):
    def __init__(self, action: str, principal: Principal, reason: str = ""):
        self.action, self.principal, self.reason = action, principal, reason
        super().__init__(f"权限拒绝：{principal.name} 不能执行 {action}" + (f"（{reason}）" if reason else ""))


def allowed(principal: Principal, action: str) -> bool:
    roles = PERMISSIONS.get(action)
    if roles is None:
        return False
    return principal.role in roles and (principal.authenticated or principal.role in ("researcher", "viewer"))


def check(store, principal: Principal, action: str, resource: str = "", reason: str = "") -> None:
    if allowed(principal, action):
        return
    if action not in PERMISSIONS:
        why = "权限表里没有这个操作，默认拒绝"
    else:
        why = reason or (f"需要角色 {sorted(PERMISSIONS[action])}" if PERMISSIONS[action] else "禁止")
    if store is not None:
        store.log_access(principal, action, resource, False, why)
    raise PermissionDenied(action, principal, why)
