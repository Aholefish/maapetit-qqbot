# 星布谷地 Maapetit QQ 机器人

一个由 AI 自主编写的《星布谷地》本地 QQ 私聊机器人：手机随时查看 **MaaPetit** 的挂机状态、渔获统计与全屏截图，异常时主动告警。
如果好用的话记得回来点个星星
> 当前测试版本：**v1.1.2-beta0** · 适配 MaaPetit **0.3.0-beta.4**（本机实测） · Windows 10/11 x64 · Python 3.11+

![license](https://img.shields.io/badge/license-MIT-blue.svg)

![python](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)

![platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078d4.svg)

---

## 功能特性

- **只读观测**：只读取 MaaPetit 写出的日志、账本与配置，不修改宿主目录、不注入键鼠、不启停宿主任务。
- **QQ 私聊指令**：状态、今日/昨日统计、本轮/上轮、累计总账、周报、日志、全屏截图、任务列表等，支持口语化模糊匹配。
- **统计长图**：动态画布展示全量鱼种、焕彩个体、品质分布、分模式、收益估算与近几日趋势。
- **焕彩即时通知**：钓到焕彩鱼时单独推送祝贺消息，支持去重与静默时段策略。
- **主动告警**：任务异常停止、连续失败、宿主退出、静默超时、每日 06:00 日报；带免打扰与去重。
- **本机 Web 控制台**：初始化向导、仪表盘、指令测试台、报表、日志、白名单、设置与诊断；仅监听 `127.0.0.1`。
- **守护与托盘**：单实例互斥、托盘菜单、登录自启；检测到 MaaPetit 启动自动拉起，宿主退出 5 分钟后停止。
- **QQ 官方 C2C 接入**：基于 `qq-botpy` WebSocket 与官方富媒体上传接口；AppSecret 用 Windows DPAPI 加密保存。

---

## 界面与报表预览

今日钓鱼统计（`/今日统计`）：

![今日钓鱼统计](docs/assets/fishing-daily.png)

昨日钓鱼统计（`/昨日统计`，也是日报推送内容）：

![昨日钓鱼统计](docs/assets/fishing-yesterday.png)

累计总账（`/统计`）：

![钓鱼总账](docs/assets/fishing-total.png)

---

## 快速开始

### 方式一：安装包（推荐）

1. 前往仓库 Releases 下载 `MaaPetitQQBot-Setup-*.exe` 并运行（默认按当前用户安装到 `%LOCALAPPDATA%\MaaPetitQQBot`，无需管理员权限）。
2. 安装完成后托盘出现图标，浏览器自动打开本机控制台（首次进入初始化向导）。
3. 在向导中填写 MaaPetit 目录、QQ 机器人 AppID / AppSecret（qq开放平台自行注册获取），并用手机 QQ 私聊机器人，在控制台完成白名单配对授权。
4. 之后保持 MaaPetit 运行即可，机器人会随宿主自动拉起。

### 方式二：从源码运行

前置要求：Windows 10/11 x64、Python 3.11+、已安装并运行 [MaaPetit](https://github.com/architect9331/MaaPetit) 0.3.0-beta.4（本机实测）。

```powershell
git clone <你的仓库地址> maapetit-qqbot
cd maapetit-qqbot
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt

# 数据源自检（检查 D1-D6 是否可读）
.\.venv\Scripts\python.exe launcher.py doctor

# 单次指令调试（不发 QQ，直接在终端打印回复）
.\.venv\Scripts\python.exe launcher.py ask 在干啥
.\.venv\Scripts\python.exe launcher.py ask 今日统计

# 命令行初始化机器人凭据
.\.venv\Scripts\python.exe launcher.py setup --host "D:\path\to\maapetit" --appid 你的AppID --secret 你的AppSecret --whitelist openid:你的openid

# 启动内核（未配置 QQ 时自动进入本地 mock，输出到 data\logs\mock-outbox.log）
.\.venv\Scripts\python.exe launcher.py serve --mock

# 正式形态：守护 + 托盘 + 内核
.\.venv\Scripts\python.exe launcher.py daemon
```

源码根目录也提供 5 个双击脚本（需先创建 `.venv`）：`自检.bat`、`启动插件.vbs`、`打开控制台.vbs`、`停止插件.bat`、`完全退出.bat`。

---

## QQ 指令

| 指令                 | 说明                                   | 口语化示例           |
| ------------------ | ------------------------------------ | --------------- |
| `状态`               | 当前任务、已跑时长、本轮渔获与累计概况                  | 在干啥 / 进度 / 还在跑吗 |
| `统计`               | 全部钓鱼数据（文字 + 长图）                      | 钓了多少 / 战果       |
| `赶海` | 只返回赶海总账图片 | /赶海、看看赶海统计 |
| `捕虫` | 只返回捕虫总账图片 | /捕虫、查一下捕虫记录 |
| `今日统计`             | 今天（06:00 起）的钓鱼数据（带图）                 | 今日钓况 / 今天钓了几条   |
| `昨日统计`             | 昨天（06:00 起）的钓鱼数据（带图）                 | 昨天钓况 / 昨日战果     |
| `本轮`               | 当前这一轮的实时数据（带图）                       | 本轮统计 / 这轮钓了多少   |
| `上轮`               | 最近一场已结束的钓鱼（带图，重启后仍可查）                | 上一轮 / 最近一场      |
| `截图`               | 抓取当前全屏（优先原分辨率、高画质，慢网自适应）                       | 看看画面 / 来张图      |
| `日志 [N]`           | 最近事件，可带条数，如 `日志 20`                  | 报错了吗 / 咋停了      |
| `任务`               | 已启用任务列表与运行状态（只读）                     | 挂了哪些 / 任务列表     |
| `报表` / `日报` / `周报` | 默认昨日日报，`报表 今天` 看当天，周报看近 7 个统计日       | 今天总结 / 一周战报     |
| `详情`               | 展开上一条被截断的长内容                         | 展开 / 全文         |
| `启动`               | 宿主自动流确认空闲时发送开始快捷键（默认关闭，需白名单和二次核实） | 开始              |
| `停止`               | 默认提示到 MXU 停止，开启远程停止后发送一次停止快捷键                      | 停 / 收工          |
| `帮助`               | 返回指令速查                               | 能用啥 / 你会什么      |

说明：

- 仅响应 **C2C 私聊** 且在白名单内的用户；群聊与 `@` 消息不响应，非白名单只计数不回复。
- 模糊匹配：NFKC 归一化 → 繁简映射 → 精确别名 → 关键词打分，每次命中会写入插件日志。
- 统计口径以宿主账本为准，游戏日按 **06:00** 划分（00:00–05:59 归前一天）。
- 消息中包含“赶海”或“捕虫”即可查询对应总账，无需斜杠。两者同时出现时查询先出现的关键词。按当前钓鱼账号读取常驻收获统计，成功时仅发一张累计总账图，不受远程截图开关影响。
- 钓到**焕彩个体**时自动推送祝贺消息（不受静默时段限制，按竿去重）。请在 MaaPetit 对应钓鱼任务中开启「焕彩鱼获自动截图」，建议保持「遮挡截图中的 UID」开启。截图文件夹留空使用 `config/fishing_screenshots/`，自定义时请在机器人设置中填写相同的绝对路径或相对宿主目录的路径。
- 机器人默认优先等待宿主截图 3 秒（可调 500–10000 毫秒）。关闭优先开关、未找到宿主图、宿主图上传失败或图片被明确拒收时，允许远程截图会发送**整个桌面**，可能暴露 UID 和其他窗口，建议将游戏置于前台。关闭远程截图可禁止全屏回退，不影响宿主图；两个开关都关闭时仅发文字。

---

## 工作方式

```text
MaaPetit（只读）
  ├─ debug/messages/*.log              D1 事件流（JSONL，增量 tail）
  ├─ debug/client-main.log             桌面自动流生命周期、提交的任务 ID
  ├─ config/runs.json                  整轮结束时间、任务 ID、结果；与桌面生命周期交叉核对
  ├─ logs/performance/*.json           D2 任务性能与成功率
  ├─ config/fishing_stats/*.json       D3 渔获账本（日桶/场次/鱼种/品质/焕彩）
  ├─ config/mxu-MaaPetit.json          D4 宿主任务与配置（只读）
  ├─ resource/i18n/zh_cn.json          D5 中文任务标签
  └─ debug/on_error/*.png              D6 失败现场图（截图兜底）
                │
                ▼
        MaaPetit QQ 助手
  ├─ sources/   只读适配 D1–D6，缺失/漂移时降级并登记健康状态
  ├─ core/      指令路由、会话状态、告警、定时调度
  ├─ render/    文案卡片、统计长图、截图处理
  ├─ platform/  QQ 网关（botpy WS + 官方 REST 富媒体）
  ├─ win32/     全屏 GDI 抓帧、窗口探测、全局热键
  ├─ web/       FastAPI 本机控制台
  └─ daemon/    单实例、托盘、自启、内核看护
```

### 设计边界

- **只读宿主**：不写入 MaaPetit 目录，不修改宿主配置，不读取聚合站凭据等敏感文件。
- **不做键鼠注入**：除用户主动配置并触发的「启动」热键外，不发送任何模拟输入。
- **截图走全屏 GDI**：不接触游戏截屏链路，限频 + 单飞 + 黑图检测，失败回退失败现场图。
- **本地优先**：控制台只监听 `127.0.0.1` 并带会话鉴权；配置保存在 `%LOCALAPPDATA%\MaaPetitQQBot`。

---

## 本地控制台

- 启动守护后访问 `http://127.0.0.1:<随机端口>/`（端口写入 `%LOCALAPPDATA%\MaaPetitQQBot\port.txt`）。
- 首次启动进入初始化向导；也可使用 `launcher.py setup ...` 命令行完成。
- 页面包含：概览、日志、报表、指令测试台、设置、诊断。
- AppSecret 以 `dpapi:` 前缀密文保存，界面只显示后四位。

---

## 开发与测试

```powershell
# 全量测试
.\.venv\Scripts\python.exe -m pytest -q

# 数据源自检
.\.venv\Scripts\python.exe launcher.py doctor

# 单次指令（--save-images 可指定图片输出目录）
.\.venv\Scripts\python.exe launcher.py ask 今日统计 --save-images .\tmp
```

目录结构：

```text
├─ src/maapetit_bot/    核心源码（sources / core / render / platform / win32 / web / daemon）
├─ tests/               pytest 用例
├─ installer/           Inno Setup 安装脚本
├─ packaging/           打包脚本（Inno Setup 直收源码与 Python 3.13 运行库）
├─ docs/                优化计划与报表预览图
├─ launcher.py          开发启动入口
└─ *.bat / *.vbs        Windows 双击快捷脚本
```

---

## 打包发布

```powershell
# 运行全部测试（发布前应通过）
.\.venv\Scripts\python.exe -m pytest -q

# 用 Inno Setup 直接收录当前源码与 Python 3.13 运行库
# 输出 release-artifacts\MaaPetitQQBot-Setup-<版本>.exe
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

### 版本更新与发布说明

控制台「版本更新」可离线查看随包附带的本版及历史日志。打开控制台时及保持打开期间每 6 小时检查一次 [GitHub Releases](https://github.com/Aholefish/maapetit-qqbot/releases)，手动检查最短间隔 1 分钟。在「版本更新」切换渠道后会自动保存并刷新最新发布说明。正式版渠道仅接收正式版提醒，测试版渠道同时接收预发布与正式版提醒。首次默认跟随安装版本，切换不会自动安装或降级。请从发布页手动下载安装包。

每次打包前在 `CHANGELOG.md` 添加 `## [版本号] - 日期` 和更新内容，并同步程序、安装脚本版本。发布时创建对应的公开 GitHub Release，标签例如 `v1.1.1-beta7`，将本版更新日志复制到发布说明中，上传安装包。测试版勾选 Pre-release。仅推送提交或标签不会触发更新提示。

> 安装脚本默认版本号在 `installer\MaaPetitQQBot.iss` 的 `AppVersion` 中维护；`packaging\build.ps1` 会读取 `src/maapetit_bot/__init__.py` 的 `__version__`、校验 `CHANGELOG.md` 后通过 ISCC `/DAppVersion` 传入，也可手动覆盖。

---

## 已知限制

- 仅支持 Windows 10/11 x64（依赖 Win32 GDI 抓帧、DPAPI 与托盘）。
- 采用全屏 GDI 截图（不接触宿主 FramePool），会包含桌面上的其他窗口；想让机器人看到游戏画面，请先把游戏切到前台。
- **远程停止**默认关闭。开启 MaaPetit「设置 → 快捷键 → 全局快捷键」，再在机器人控制台开启远程停止，将快捷键设成与「停止当前自动流」相同（默认 F11）。白名单 QQ 私聊单独发 `/停止`，确认单宿主、运行任务及配置未变化后仅发送一次，冷却 8 秒，最多观察 5 秒，不重试。前台程序占用、锁屏、UAC 或权限差异可能使操作失败。`/启动` 仍只启动当前选中的自动流，不切换或按编号启动，不支持宿主 Bot 的 `/开始自动流 [编号]`、`/停止自动流`。
- **无渔获提醒**默认关闭。机器人控制台和宿主对应任务的「连续 5 分钟无渔获时提醒」必须同时开启。仅海岸、鱼塘、星空街市绕桥钓鱼有效；同名任务任一已启用且勾选即生效。宿主在线、会话存在且账本可读才计时，连续 5 分钟无新增只提醒一次，钓到鱼重新计时，免打扰中不补发。内部暂停不可见时可能继续计时。无需开启宿主外部通知，两边都推送可能重复，建议二选一。
- 不写宿主配置、任务或账本，不杀进程，不点击窗口，不接入宿主 Web、MCP、maapetitd 或原生 Bot 网关。建议保持 botCommands、botControl 关闭，避免争用连接。项目采用 MIT，按行为独立实现，未复制 MaaPetit 的 AGPL-3.0 源码。
- 统计长图依赖系统中文字体（优先 `msyh.ttc`），精简系统可能回退默认字体。
- 主动 QQ 消息受平台频次限制，失败会记录在插件日志。

---

## 参与贡献

欢迎提交 Issue 与 Pull Request。开始前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)、[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) 与 [SECURITY.md](SECURITY.md)。

## 开源许可

本项目代码采用 [MIT License](LICENSE)。

## 免责声明

- 本项目为个人开源的本地辅助观测工具，与 MaaPetit 项目、腾讯 QQ 及《星布谷地》游戏官方均无关联。
- 请遵守游戏用户协议与相关平台规则，合理使用自动化工具。
- 使用本工具产生的任何后果由使用者自行承担。
