# WorkBuddy 交互练习

在项目目录用 `python run.py store status` 读取当前 revision。先存课程与当前断点。精读时保存全文，按需为难句增加交互。单独的复习轮可用相同阶段的 interaction 事件附加练习。将下面的示例替换为真实课号、阶段、稳定事件 ID 和实际 revision，保存为 UTF-8 文件，再执行 `python run.py store commit --input activity.json`。在训练已处于 REVIEW 的虚拟课上可以使用这个例子。

```json
{
  "expected_revision": 1,
  "event": {
    "id": "example-contrast-01",
    "kind": "interaction",
    "lesson_id": "example-lesson",
    "body": {
      "stage": "REVIEW",
      "textFallback": "The difference ___ in the timing. 选 lies 或 lays，说明原因。",
      "nodes": [
        {"kind":"semantic_contrast","prompt":"The difference ___ in the timing.","options":["lies","lays"],"correct":0}
      ]
    }
  }
}
```

组件最多 12 个。flashcard、syntax_explorer、passage_reader、dashboard 以 prompt 呈现问题或材料，detail 放完整答案或说明。active_recall 收文字回答。sentence_builder 另有 options 词块，可选词后自行修改。error_repair 与 semantic_contrast 用 options 和从零起算的 correct 判识别结果。正式 transfer_challenge 使用已保存的 question 和 OUTPUT/RETEST 断点，浏览器只接收精确题面。过预算或未注册组件显示 textFallback。聊天可随时按原协议接管。提示保存 prepared、展示后保存 revealed。重试是新的尝试。

实际原答和待反馈断点一起提交。继续前用 store status 和 store event 读回。若答复是否独立未知，请保留 unknown。教练可用本地 CLI 提交 learning_evidence 事件，body 需要 sourceAttemptId、targetId、dimension、kind、verdict、assistance、contextId、evidenceQuote。quote 必须逐字出自同课原答。verified_unassisted 另需可说明核实范围的 verification。识别正确与词块组装只支持理解。用 `python run.py store insights` 查询画像、证据边及下一教学动作。用 lesson.body.theme 的 daily 或 work 参与主题平衡，profile.difficulty 可分别记录 lexical、grammar、topic、output 的 1–5 档。词块无需单独复制历史库。

支持 MCP Apps 的客户端可启动 stdio 命令 `python ABSOLUTE_PROJECT/run.py mcp`。read_activity 返回当前题面和资源，submit_activity 仅在学习者明确提交时使用。工作台和 MCP 指向同一数据库。授权被拒绝时可以复制原答到聊天或独立工作台；不重复使用新编号提交结果未知的原答。刷新后按 task 和 requestId 查询现有事件。离线网页只使用包内资源。

证据提交后，目标的到期日会同事务同步到旧 `review_items` 调度（行 id 为 `adaptive:<targetId>`），`store due`、工作台到期计数与 `store insights` 的 `plan.reviewTargets` 因此是同一份合并调度；旧版手写的 review_items 行保留原 id 并一并合并，不被覆盖。升级旧档案后运行一次 `python run.py store sync-reviews` 可回填既有自适应目标（幂等）。`store insights` 的知识图谱分页返回：`--graph-after <revision>` 续页、`--graph-limit 1..500`，响应含 `graphTotal`/`graphNextAfter`；工作台 `/api/insights?graph_after=&graph_limit=` 同义。
