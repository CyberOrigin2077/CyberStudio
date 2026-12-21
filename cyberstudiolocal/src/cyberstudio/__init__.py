"""CyberStudio 本地实验框架。

模块边界（详见 docs/ARCHITECTURE.md）：
  schemas/   版本化协议（PDF 六协议 + 平台契约）
  store/     Experiment Store：SQLite 索引 + 内容寻址资产
  physics/   CyberTwin：参数化单指 MJCF、仿真、探测波形、基础控制器、Mock 响应替身
  sysid/     轨迹比较、参数拟合、可辨识性、主动探测
  targets    Source / Hidden / Audit / Mock / Real 目标适配器
  bench      CyberBench 任务协议与评分
  ops/       管线节点算子（正式算法，受保护）
  graph/runner  产物依赖图、缓存、失效传播、Full/Partial/Replay 执行
  experiments  通用 ExperimentSpec 与对照
  service    CLI / SDK / 面板共用的服务层
"""

__version__ = "0.2.0"
