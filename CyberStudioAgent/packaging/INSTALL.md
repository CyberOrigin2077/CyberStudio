# CyberStudio: install on your own machine

CyberStudio gives an AI assistant two Virtual CyberDex hands to direct: a 3D workspace page, a command line and a
tool server that Claude and ChatGPT can call. It runs on your computer. Nothing is uploaded.

**Everything it shows is simulation.** Practice numbers come from a practice model with no physics (evidence level
`surrogate`). They are not physics results and not real-robot results.

## What is in this folder

| File | What it is for |
|---|---|
| `install.sh` | Installs the program on macOS or Linux |
| `Install CyberStudio.command` | The same, by double-click on a Mac |
| `cyberstudio-…-py3-none-any.whl` | The program itself (a Python package with no dependencies) |
| `cyberstudio-….mcpb` | A bundle for the Claude desktop app: double-click it there to add CyberStudio without installing anything else |

You need **Python 3.9 or newer**. Nothing else is downloaded.

## Install

```bash
sh install.sh
```

On a Mac you can double-click `Install CyberStudio.command` instead. If macOS says the file is from an unidentified
developer, use the line above in Terminal: it does the same thing.

The program goes to `~/.cyberstudio/venv`, the command to `~/.local/bin/cyberstudio`, and your bodies to
`~/.cyberstudio/workspaces`. `sh install.sh --uninstall` removes the program and keeps your bodies.

On Windows there is no installer script. `pip install cyberstudio-…-py3-none-any.whl` installs the same package; that
route has not been tested.

## Use it

```bash
cyberstudio run --open     # the 3D workspace in your browser, at http://127.0.0.1:8791
cyberstudio                # the same body in a terminal session
```

## Let Claude or ChatGPT call it

```bash
cyberstudio connect            # lists the AI apps on this machine and whether each is connected; writes nothing
cyberstudio connect claude     # the Claude desktop app
cyberstudio connect chatgpt    # the ChatGPT desktop app (Codex uses the same setting)
cyberstudio connect claude-code
cyberstudio connect all        # every app that was found
```

Each command says which file it changed and keeps a copy of the file as it was. Quit the app and open it again, then
ask in plain words, for example: *"Adopt a body called Eve, practice the Christmas assembly and tell me where it
breaks."* `--remove` takes the server out again.

**Claude desktop app, without the installer:** open Claude, then double-click the `.mcpb` file and confirm. That copy
needs `python3` on the machine and keeps its bodies in `~/.cyberstudio` too.

**ChatGPT in a browser** cannot start a program on your computer. `cyberstudio connect chatgpt-web` prints how to
give it an address instead. That route needs your own OpenAI account and has no password of its own, so read the
warning it prints.

---

# CyberStudio：装到自己的电脑上

CyberStudio 给 AI 助手一双可以指挥的 Virtual CyberDex 手：一个 3D 工作台网页、一个命令行，还有一个 Claude 和
ChatGPT 可以直接调用的工具服务。它在你自己的电脑上运行，不上传任何东西。

**这里看到的全部是仿真。** 练习成功率来自一个没有物理的练习模型（证据级别 `surrogate`），不是物理仿真结果，
也不是真机结果。

## 文件夹里有什么

| 文件 | 用途 |
|---|---|
| `install.sh` | 在 macOS 或 Linux 上安装 |
| `Install CyberStudio.command` | 同上，在 Mac 上双击即可 |
| `cyberstudio-…-py3-none-any.whl` | 程序本体（一个没有第三方依赖的 Python 包） |
| `cyberstudio-….mcpb` | 给 Claude 桌面版用的扩展包：在 Claude 里双击它，不用装别的就能接入 |

电脑上需要有 **Python 3.9 或更新的版本**。安装过程不联网，不下载其他东西。

## 安装

```bash
sh install.sh
```

在 Mac 上也可以双击 `Install CyberStudio.command`。如果 macOS 提示“无法验证开发者”，就在“终端”里运行上面那一行，
效果一样。

程序装在 `~/.cyberstudio/venv`，命令在 `~/.local/bin/cyberstudio`，你的身体（body）存在
`~/.cyberstudio/workspaces`。`sh install.sh --uninstall` 会删除程序，保留你的身体。

Windows 没有安装脚本。`pip install cyberstudio-…-py3-none-any.whl` 装的是同一个包，这条路没有测试过。

## 使用

```bash
cyberstudio run --open     # 在浏览器里打开 3D 工作台，地址 http://127.0.0.1:8791
cyberstudio                # 在终端里和同一个身体对话
```

## 让 Claude 或 ChatGPT 直接调用

```bash
cyberstudio connect            # 列出本机的 AI 应用以及是否已接入，不写任何文件
cyberstudio connect claude     # Claude 桌面版
cyberstudio connect chatgpt    # ChatGPT 桌面版（Codex 用的是同一份设置）
cyberstudio connect claude-code
cyberstudio connect all        # 接入找到的所有应用
```

每条命令都会说明它改了哪个文件，并保留改动前的副本。退出应用再重新打开，然后用大白话提要求，例如：
*“领一个叫 Eve 的身体，练习组装圣诞树，告诉我它断在哪一步。”* 加上 `--remove` 可以撤销接入。

**Claude 桌面版，不想运行安装脚本：** 打开 Claude，双击 `.mcpb` 文件并确认即可。这种方式需要电脑上有
`python3`，身体同样存在 `~/.cyberstudio`。

**浏览器里的 ChatGPT** 不能启动你电脑上的程序。`cyberstudio connect chatgpt-web` 会打印怎么给它一个可访问的
地址。这条路需要你自己的 OpenAI 账号，而且这个地址本身没有密码，请先看它打印的提醒。
