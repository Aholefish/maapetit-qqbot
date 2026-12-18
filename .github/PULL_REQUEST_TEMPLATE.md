## 改动说明

<!-- 这个 PR 解决什么问题？关联 Issue：# -->

## 实现方式

<!-- 简述核心改动、涉及模块与设计取舍 -->

## 验证结果

- [ ] `.\.venv\Scripts\python.exe -m pytest -q` 全部通过
- [ ] `.\.venv\Scripts\python.exe launcher.py doctor` 六源正常（如涉及数据源）
- [ ] 已用真实/脱敏 MaaPetit 0.2.6 数据回归（如适用）

## 自查清单

- [ ] 未提交密钥、本机数据、日志、构建产物与个人路径
- [ ] 新增/修改行为已补充或更新测试
- [ ] 保持「只读宿主」边界，未引入写宿主或键鼠注入
- [ ] 文档（README / CHANGELOG 等）已按需更新
