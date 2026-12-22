"""MaaPetit QQ 助手 — 本地运行的挂机观测机器人。

分层：
- ``sources``  只读适配 MaaPetit 的文件数据源（D1-D6）
- ``core``     指令解析、意图路由、会话状态、告警
- ``render``   文案卡片、图表、截图后处理
- ``platform`` QQ 网关
- ``win32``    PrintWindow 旁路抓帧与窗口定位
- ``web``      本机 Web 控制台
- ``daemon``   守护进程与托盘
"""

__version__ = "1.1.1-beta11"
