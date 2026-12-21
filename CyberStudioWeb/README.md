# CyberStudio

面向研究者和开发者的全身交互技能平台。本仓库交付 **CyberStudio 独立展示版**。

**首次阅读请先看 [产品逻辑、技术路线和证据边界](PRODUCT.md)。** 当前产品是 CyberStudio。CyberStudio Internal 仅作为上游教师生产工具介绍。

## 本地运行

需要 Python 3.9 或更新版本，以及支持 WebGL 2 和 H.264 的现代浏览器。建议预留 3 GB 磁盘空间。无需安装 Python 三方包、Node.js、Git LFS 或 MuJoCo。

```bash
git clone git@github.com:CyberOrigin2077/CyberStudio.git
cd CyberStudio/CyberStudioWeb
python3 start.py
```

Windows 可运行 `py -3 start.py`。程序校验素材、还原分卷并在本机启动静态预览，默认打开 `http://127.0.0.1:8765/`。端口冲突时使用 `python3 start.py --port 9000`。按 Ctrl+C 停止预览。

只需要编译静态页面时执行 `python3 build.py`，将生成的 `dist/` 作为完整站点部署，保留目录结构。静态服务应支持 MP4 字节范围请求。请通过 HTTP 打开，直接双击 HTML 可能触发浏览器模块和文件访问限制。

## 使用

选场景 → 选机器人 → 选技能。两种手共用五组任务。左上角切换交互 3D、第一人称和示范视频，右上角切换全身、手部及精细显示。场景示范入口包含 23 段原始视频索引和同步人体轨迹。CyberDex 拉椅还可查看 3DGS 合成片。

## 文件

- `web/` 包含 HTML、CSS、JavaScript、Three.js 和 OrbitControls 源码。第三方许可见 [web/LICENSE](web/LICENSE)。
- `assets/tasks.json` 定义场景、机器人、任务和对应的执行记录。
- `assets/library/` 和 `assets/` 包含可视化网格、人体与机器人状态、交互物体轨迹和背景。共享模型会被多个任务复用。
- `assets/video/` 包含第一人称、重建与机器人示范视频。大视频按字节分卷，构建时合并并按 `SHA256.json` 校验。
- `build.py` 和 `start.py` 提供构建与本地静态预览。所有运行素材随仓库提供。

本版本只读取本地素材。没有公司服务器连接、训练任务提交、在线策略推理或内部工作流。仓库包含采集视频与机器人资产，授权范围内分享。
