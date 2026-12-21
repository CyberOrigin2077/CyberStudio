# 随带的素材

## f501-kit · F501 示范素材包

一段 F501 录像里两个任务（点火 `01_ignite`、拉椅 `02_chair`）做研究要用的全部输入，格式是 `F501.Demonstration.v2`。它由第二位同事整理的素材包生成，共 223 个文件，约 216 MB。

| 内容 | 文件 | 说明 |
|---|---|---|
| 场景与机器人模型 | `scene.xml`、`apollo/`、`objects/` | MuJoCo 场景：Apollo 人形、双侧 CyberHand、点火枪、椅子和环境 |
| 示范数据 | `source.npz` | 人体、双手、物体位姿、触觉标注，另含同事给的运动学种子。字段和证据类型见 `KIT.md`、`DATA.md` |
| 任务定义 | `tasks.json`、`kit.json` | 两个任务的帧范围与说明；文件清单与摘要 |
| 预览 | `index.html`、`*.mp4`、`*.jpg` | 给人看的：原始录像的截段、并排对比、封面图。平台做研究不读它们 |

怎么用：

```bash
cyberstudio studio research-lab prepare --kit assets/f501-kit --runs <放研究记录的目录> \
  --server <ssh 别名> --work <服务器上的作业目录> --python <服务器上的 python> --gpu <卡号> --install-backend --activate
```

要注意的几点：

- 平台登记时会按 `kit.json` 核对 208 个文件的摘要。不要改这个目录里的文件，改了校验不过。
- 视频是真实采集的录像，只在公司内部看，不要外传。
- `KIT.md` 里写的验收协议版本是 v3。平台现在的协议是 v4，只改了点亮的判定，以 `src/studio_session/lab_physics.py` 的文件头为准。`KIT.md` 在摘要里，所以没有直接改它。
- 在开发检出里，这份素材包不在这个位置，而在被忽略的 `var/first-use/` 下；公司仓库的 `cyberstudiolocal/` 里才随带在这里。

## LICENSE.robot

Apollo 机器人模型的许可（Apache-2.0）。它只涵盖原机器人模型，不涵盖公司自有的手部资产。
