# 贡献指南

感谢你愿意改进 MaaPetit QQ 助手！请先花两分钟阅读以下约定。

## 行为准则

参与本项目即表示你同意遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。

## 报告问题

- 提交 Issue 前请先搜索是否已有相同问题。
- 使用仓库的 Issue 模板，尽量提供：系统版本、Python 版本、MaaPetit 版本、复现步骤、预期与实际结果、相关日志片段（**请先脱敏**）。
- 请勿在 Issue 中粘贴 AppID/AppSecret、openid、账号 UID、本机用户名或完整磁盘路径。

## 提交代码

1. Fork 仓库并基于 `main` 创建分支。
2. 保持改动聚焦，一个 PR 解决一件事。
3. 代码风格遵循现有源码（PEP 8、4 空格缩进、类型注解、`from __future__ import annotations`）。
4. 新增/修改行为时请同步补充 `tests/` 下用例，并确保 `pytest -q` 全部通过：

   ```powershell
   .\.venv\Scripts\python.exe -m pytest -q
   .\.venv\Scripts\python.exe launcher.py doctor
   ```

5. 提交前确认没有把本机数据、密钥、日志、`data/`、`dist/`、`.venv/` 等提交进仓库。
6. PR 描述中说明改动动机、实现方式与验证结果，并关联相关 Issue。

## 设计约定

- **只读宿主**：不得写入 MaaPetit 目录，不读取宿主凭据或聚合站 token。
- **降级优先**：数据源缺失、字段漂移时返回明确提示并登记健康状态，不崩溃、不伪造数字。
- **统计口径**：以宿主账本为准，统计日按 06:00 划分；本轮/上轮以完整连续任务为准。
- **默认安全**：新增网络监听仅限 `127.0.0.1`；新增配置默认关闭或保持向后兼容。

## 提交信息

推荐使用简洁的祈使句（中文或英文均可），例如：

```text
feat: 支持 /赶海 /捕虫 收获统计查询
fix: 修复跨日轮次回溯时用时显示错误
docs: 更新 README 指令表
```
