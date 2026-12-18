# 安全策略

## 支持的版本

| 版本 | 是否接收安全修复 |
| --- | --- |
| 1.0.x | ✅ |
| < 1.0 | ❌ |

## 报告安全问题

如果你发现安全漏洞（例如凭据泄露、本机控制台鉴权绕过、远程消息越权、日志明文泄露密钥等），**请不要在公开 Issue 中披露细节**。

请通过仓库维护者的 GitHub 主页所列联系方式私下报告，或使用 GitHub 的 Private vulnerability reporting 功能。报告时请尽量包含：

- 问题描述与影响范围；
- 复现步骤或概念验证；
- 受影响的版本与运行环境。

我们会在确认后尽快修复并致谢（如你愿意）。

## 设计上的安全边界

- 本工具只读取 MaaPetit 数据文件，不写入宿主目录，不读取宿主凭据与聚合站 token。
- QQ 机器人仅响应白名单内用户的 C2C 私聊；群聊与非白名单消息被忽略。
- 本机 Web 控制台只监听 `127.0.0.1`，并使用本地会话鉴权。
- AppSecret 使用 Windows DPAPI（当前用户作用域）加密存储在 `%LOCALAPPDATA%\MaaPetitQQBot\data\config.json`。
- 日志系统会对密钥字段做脱敏；提交 Issue 前仍请自行检查日志内容。

## 提醒

- 不要将 `%LOCALAPPDATA%\MaaPetitQQBot\data\` 目录、`config.json`、`whitelist.json` 或包含凭据的截图上传到公开网络。
- 若怀疑 AppSecret 泄露，请立即前往 QQ 开放平台重置。
