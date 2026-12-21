"""Sim2Sim Research Lab：冻结策略在不同仿真后端之间的对照实验工具。

分层（导入约束由 tests/sim2sim/test_layering.py 检查）：
  rot / profile / bundle / analysis   纯 numpy，CyberAgent 与上游两个虚拟环境都能导入
  deploy/                             CPU MuJoCo 独立部署环境（numpy + mujoco + onnxruntime），不依赖 mjlab / torch
  source/、adapters/                  依赖上游（mjlab / torch），只在上游虚拟环境里导入
  experiments/                        S01–S07 的执行入口（上游虚拟环境）
  integrate                           把产物包导入 CyberAgent（依赖 cyberstudio，只在 CyberAgent 虚拟环境里导入）

公共框架不写死任何机器人的关节数或参数：机器人、任务、控制器、仿真环境四者的参数都来自
Source 侧导出的环境画像（EnvProfile），见 profile.py。
"""

__version__ = "0.4.1"
