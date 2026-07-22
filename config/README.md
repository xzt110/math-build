# config 目录

- `preflight.json`：赛前必需文件、原始数据、敏感信息和最终提交物限制；
- `modeling.example.json`：数据、目标、特征和最终留出方式；
- `validation.example.json`：交叉验证、适用性门槛、预测约束和输出路径。

创建赛题后，应先按当届规则修改 `preflight.json`，尤其是 `raw_data.require_nonempty` 和
`submission`。建模配置使用时复制为 `modeling.json` 和 `validation.json`。示例文件保留默认值，
具体文件记录当前赛题决策。阈值应在查看最终留出集之前确定，避免根据测试结果反向修改标准。
