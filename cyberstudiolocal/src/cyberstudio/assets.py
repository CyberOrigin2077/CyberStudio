"""资产：平台登记的、带版本的东西。M1 只有“实现”一类（算法与能力的实现），以后的契约、工作流等也登记在同一张表里。

- 一份资产由（类型、标识、版本）确定。同一个版本号不对应两份内容：内容摘要由规格与各部分的摘要一起算出。
- 版本先后按 SemVer 2.0。选“最新”另有一条规则：有稳定版就取最高的稳定版，全是预发布版才取最高的预发布版；
  点名的版本照常可用。

这个模块只有规则，不碰实验库：读写在 store，登记的权限与检查在 registry。
"""
from __future__ import annotations

import re

from .ids import digest

# 资产类型 → 说明。加类型时在这里登记，各自的规格校验放在登记它的模块里
TYPES = {"implementation": "算法与能力的实现（规格是 AlgorithmManifest）"}

SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
                       r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
                       r"(?:\+[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*)?$")


class AssetConflict(ValueError):
    """同一个版本号已经登记过，内容不同。"""


def check_type(asset_type: str) -> None:
    if asset_type not in TYPES:
        raise KeyError(f"没有这种资产：{asset_type!r}；现有的：{'、'.join(TYPES)}")


def version_key(version: str) -> tuple:
    """版本先后的比较键（SemVer 2.0 第 11 条；构建号不参与）。早先登记的、不合 SemVer 的版本号当作预发布版。"""
    m = SEMVER_RE.match(version)
    if m:
        core, pre = tuple(int(x) for x in m.group(1, 2, 3)), m.group(4)
    else:
        nums = [int(x) for x in re.findall(r"\d+", version)[:3]]
        core, pre = tuple(nums + [0] * (3 - len(nums))), version
    ids = tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre.split(".")) if pre else ()
    return (*core, 0 if pre else 1, ids)


def is_stable(version: str) -> bool:
    return bool(version_key(version)[3])


def pick_latest(rows: list[dict]) -> dict | None:
    """不点名版本时用哪一个。只差构建号的两个版本先后相同，取后登记的。"""
    stable = [r for r in rows if is_stable(r["version"])]
    return max(stable or rows, key=lambda r: (version_key(r["version"]), r["registered_at"] or ""), default=None)


def content_sha(asset_type: str, spec_sha: str, digests: dict) -> str:
    """内容摘要：规格与各部分（例如代码）的摘要一起算。"""
    return digest({"type": asset_type, "spec": spec_sha, "digests": digests})
