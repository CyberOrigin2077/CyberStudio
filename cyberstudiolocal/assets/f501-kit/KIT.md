# F501 示范素材包（F501.Demonstration.v2）

本目录是一次新研究可用的全部输入。数据字典见 DATA.md（同事素材包原文）；DATA.md 提到、本目录没有的文件（smplx.npz、raw_L/R.npz、layout.png、gsplat.npz、load.py、物体库、预览视频）都没有带来。

## source.npz（allow_pickle=False 读取，帧号 F206–1380，共 1175 帧）

| 字段 | 内容 | 证据类型 |
|---|---|---|
| frame、timestamp_ns、body55、hand21、T_world_head/wrist/pelvis/cam0、footing52、foot_contact、tactile_*、apollo_pad_local | 人体示范与原始标注 | human（H） |
| object_names、T_world_object | 物体的重建位姿估计 | human 派生 |
| T_task_object | 同事经支撑和交互调整的物体工作参考 | 工作参考，不是真值，不要在物理步里写回物体 |
| press_hint | 点火枪、热熔枪的阶段提示 | 工作参考，不是真值，也不是验收条件 |
| robot_seed | 同事素材包的 81 维 Apollo 运动学种子（reference/robot_seed.npz 的 apollo_qpos），与示范同帧；两个任务首帧与 scene.xml 同名关键帧逐项相同 | kinematic，不是物理结果 |
| raw_ik | 首轮 IK（F181 起算的旧映射），首帧和任务初态不一致：拉椅根部约 4 cm、点火约 14 cm | kinematic |

平台的参考动作默认用 robot_seed；reference(..., source="raw_ik") 可换回首轮 IK。DATA.md 写明种子“仅供对照或初始化”，评估“从人类参考独立重定向”的能力时不提供它；这里研究的是动力学执行，不评估重定向，所以提供。种子不是控制序列，物理执行仍由你的控制器或策略产生。

## 其他文件

scene.xml 与 apollo/、objects/ 下的模型资产；tasks.json 是两个任务的定义；ego.mp4 是原片左目在 F210–1380 的截段（不进训练机）。

验收判据写在 lab_physics.py 的文件头（协议 F501.whole-window.sim.v3，冻结）。
