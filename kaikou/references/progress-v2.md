# 进度与证据协议

从本人的空档案初始化。字段名适用于 JSON 或数据库，保留现有数据和未知字段。仅迁移本人的明确来源，接受旧版 schema v3 / immersion_v2，旧历史按原样保存。

建议结构：
- version: 2
- cursor: lesson_id, stage, sentence_index (从0起), review_shown, pending_question, repair_round, updated_at；保存原文、句子数组与目标ID，另存最近纠错语料，确保断点可恢复。
- 兼容 2.2 增量字段：repair_passage、repair_sentences、repair_sentence_index（从0起，表示下一句）、repair_review_shown、repair_after_review（RETEST 或 COMPLETE）。已展示整篇不代表精讲完成。2.3 新增 repair_passages，按稳定作答事件ID追加每篇升级稿的原答引用、完整文本、句子数组、作答顺序、精讲状态、回顾状态，保留旧 cursor 字段作为当前稿件指针，不覆盖先前稿件。一次性精讲全部待讲稿件后推进各稿索引至句数；未讲完不标完成。旧数据根据已核实原答、已有升级稿和笔记懒初始化，不伪造缺失记录；旧 RETEST 已出题先处理真实答复，用户要求补精读则按原顺序恢复所有已核实稿件。每次完整精讲、回顾及明确跳过分别保存事件；事件ID包含课程和作答事件ID。只展示不产生独立掌握证据。
- items: 以稳定类型+规范化词块/句型标识索引，每项含 type, canonical, legacy_id (如匹配), level, due, interval_step, last_review, evidence_ids。
- events: 追加记录，唯一 event_id（同一实际回答或展示阶段与目标ID的稳定组合，重试复用）、lesson_id, time, topic, item_id, event_type, prompt, learner_excerpt, hint, correctness, naturalness, evidence_note, modality。event_type 区分 exposure, comprehension, guided, recall, transfer, failure, not_observed, correction, stage_change；hint: full, keyword, none_reported, unknown。明确无提示但是否回看无法确定时记录 none_reported，不声称监控到用户行为。
- weaknesses: 语法或搭配模式，真实原句、改法、观察次数、最近时间、待练状态；疑似转写不计。
- daily_memory: 按 [每日记忆协议](daily-memory.md) 保存日期索引、待写队列与已确认事件引用；不修改旧字段，不把日志当成新的独立回忆证据。

证据原则：
- exposure 只证明展示，不证明用户理解或完成朗读；用户报告朗读记自报。
- comprehension 需用户释义、选择或实答显示理解，不凭教练讲解升级。
- guided/即时模仿最多 S3；同日无提示正确可 S4，但不视为延迟记忆；不同话题且无提示证据为 S5；S6 需跨日证据（两次不同日不同情境，其中一次至少7天后）。
- 未使用、合理同义表达、题面没有合适机会 -> not_observed，不记失败或降低等级；提示后使用只证明 guided；明确尝试后搭配错误或主动说想不起来 -> failure。
- 单词块与整段语法/内容分别评价；不以华丽程度评记忆。失败不删除历史证据，当前掌握可降一级，安排次日。
- 初次接触 due=次日；间隔独立成功（非同日重复）逐级 1→3→7→14→30天，上限30天；失败回到1天；没有观察则保留到期日。不得仅阅读即重置 due，允许优先排入新语料进行教学。
- 旧 chunks 按原 due 和 introduced 状态进入候选复习库，逾期最早优先。若新 item 与旧词块匹配，保存 legacy_id，旧 q、reps、evidence、history、due 原值不改写；新证据使用 immersion_v2 独立调度。新 item 有新 due 后只用它调度，避免双重重复；未迁移项目仍使用旧 due。
- 每个阶段及答复保存实际增量。版本冲突时重读最新记录，按 event_id 去重追加，维护其他会话字段。cursor 冲突不得覆盖更新的另一课，保留各 lesson cursor 并选最近明确活跃课；不要重复增加次数。保存前校验数据结构、唯一 ID 和引用有效性。

调度借鉴（不是内置算法）：Lute https://github.com/LuteOrg/lute-v3 的文本学习、FluentAnyLang https://github.com/Jim-Elijah/fluent-any-lang 的逐句听读、FSRS https://github.com/open-spaced-repetition/fsrs4anki 的按复习表现调度。研究参考 https://doi.org/10.1002/tesq.445 和 https://doi.org/10.1177/13621688211053525。固定间隔是可调的初始策略，并非声称最佳。
