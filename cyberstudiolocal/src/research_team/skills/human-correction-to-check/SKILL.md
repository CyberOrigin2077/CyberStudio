---
version: 0.3.0
name: human-correction-to-check
description: 把人的自然语言纠正（“没抓稳”“先拿起来再伸食指”“椅子应该用手拉”“前面很好不要改”）写成以后能自动检查的事件规格，并用负例自检
---

# 人的纠正 → 自动检查

人每指出一次“不像”，就把这句话落成下次能自动算的量，以后不用再问人。写成事件规格（PhysEventSpec.v1），交给 `ext.physdiag.event-check`。

## 四句常见的话怎么写

| 人说 | 写成 |
|---|---|
| “没有抓稳” | 指定接触面（哪几根手指碰物体的哪个区域）、持续受力（`min_force`，要策略回放或物理执行才有）、相对滑移（物体在手掌系里的位移）、物体相对手的转动；持续多少帧 |
| “应该先拿起来再伸食指” | 先核逐指持续承重、离桌和通道净空，再测指体首次穿过入口面。分别记录护圈接触、滑块接触、轴向力、行程和点亮。没有入口面或力数据时相应项未知 |
| “椅子应该用手拉” | 核实双侧扶手区、有效拉动窗口和持续施力。分开记录几何擦碰与代偿施力。明确合力或单点、峰值或均值、采样单位、方向、直立、撤手和邻物约束 |
| “前面的动作已经很好了，不要改” | 锁定那几个窗口：修复后的参考在锁定窗口里与原来逐帧一致（关节差 ≤ 容差）；只在相关窗口里改；改完检查下一段的入口（交接状态）还在已验证的范围里 |

## 规格的结构

以下是字段片段，不能整段提交。示例中只有几何代理量，未定义的事件和阈值需依据任务核实。

```json
{"schema_version": "PhysEventSpec.v1", "id": "<场景>/<任务>", "version": "0.1.0",
 "human_corrections": [{"said": "人的原话（短）", "became": "写成了哪条事件或禁止"}],
 "groups": {"L_index": {"bodies": ["L_P9", "L_P10"]}, "trigger": {"geom_prefix": ["trigger_contact"]},
            "armrest_L": {"region": {"body": "chair0", "lo": [x, y, z], "hi": [x, y, z]}}},
 "structure": [{"id": "trigger_joint", "joint_exists": "trigger_slide", "why": "…"}],
 "events": [{"id": "left_lift", "when": {"all": [{"contact": ["L_thumb", "igniter"]}, {"lifted": ["igniter", 8]}]}, "min_frames": 3}],
 "order": ["left_lift"],
 "forbidden": [{"id": "guard_only", "when": {"all": [{"contact": ["L_index", "guard"]}, {"no_contact": ["L_index", "trigger"]}]},
                "window": ["点蜡烛 3"], "min_frames": 10, "why": "只碰护圈、没推动滑块"}],
 "selftest": [{"id": "neg-guard-only", "variants": [{"type": "shift_object", "body": "igniter", "local_mm": [-12, 0, 0], "windows": ["点蜡烛 3"]}],
               "expect": {"forbidden": {"guard_only": "violated"}}}]}
```

谓词：`contact`（可加 `min_force`）、`no_contact`、`count`、`near`（毫米，小的组）、`lifted`、`moving`、`displaced`、`site_near`、`joint_above`、
`tactile`（示范里人手的触觉，证据是 human，不是机器人的）、`all` / `any` / `not`。分组可以按物体名、名字前缀、子树、几何名，或物体局部坐标系里的框。

## 必须做的

1. **先负例自检**：规格里写 `selftest`，造“机制错了、结果看着对”的负例（挪物体、冻结关节、挪基座），用 `ext.physdiag.spec-selftest` 跑，
   每个负例都必须被判出来；至少覆盖：碰护圈没压滑块、放下后手还托着、腿推椅子到终点。
2. 区域与阈值是推出来的就写明是推出来的（例如扶手区取自示范掌心在椅子系里的均值），要对着几何与画面确认。
3. 需要受力而输入里没有的，让它报未知；不要为了“有结果”改成只看几何。
4. 改规格就升 `version`；平台带的规格在清单的 `code_paths` 里，改了要升检查器的版本。

5. 检查几何分组是否为空、正例能否触发、负例是否只改变目标条件。命中其他原有禁项不能充当新规则的负例。有效分母为零时记录未验证，不能通过。
