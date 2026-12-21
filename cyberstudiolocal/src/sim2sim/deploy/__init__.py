"""Deploy 环境：CPU MuJoCo 独立部署回路（numpy + mujoco + 可选 onnxruntime）。

不导入 mjlab / torch（tests/sim2sim/test_layering.py 检查）。机器人、控制器、任务、仿真四部分全部由
环境画像（EnvProfile）与 MJB 模型给出；新任务只需在 obs.py / tasks.py 里补对应的观测项与任务逻辑。
"""
