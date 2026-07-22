# data 目录

- `raw/`：题目原始附件，只读留档，禁止手工覆盖。
- `interim/`：合并、格式转换或阶段性清洗后的中间数据。
- `processed/`：经过审计并可直接用于建模的规范数据。

推荐数据血缘：

```text
raw → interim → processed → models/results
```

任何删除、填补、截尾、单位转换或标签处理都应由代码完成并留下审计记录。
