# 未发布（本地接手补完，2026-12-09）

复习建议与旧 review_items 调度联动（证据同事务同步 `adaptive:` 行、`store sync-reviews` 回填、insights 合并旧项）；知识图谱大历史分页（graph_after/graph_limit、SQL 聚合）；自适应观测校验收紧。新增 4 项回归测试（共 21 项）。根目录 kaikou-skill.zip 已按当前 kaikou/ 重建；dist/ 仍为旧版发行物，不是 4.0 安装包。

# 4.0.0-rc.1

增加独立工作台与 MCP Apps 交互、原答回执、部分证据增量投影和课程建议；按课程筛选历史时复用既有索引。保持 Python 3.10+ 无运行时 pip 依赖。开发测试使用 jsonschema 和 Playwright。
