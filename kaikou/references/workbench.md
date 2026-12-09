# WorkBuddy 项目调用方式

当使用开口工作台发行包时，在解压包的根目录运行 `python run.py`。该目录含 `run.py`、`kaikou/` 和 `workbench/`。WorkBuddy 导入的技能路径可能在单独目录，执行命令时始终使用解压包项目根目录。若当前项目无法定位该目录，请学习者打开正确的解压目录。读取不到既有档案时先核对路径，避免在其他目录新建正式档案。

## 稳定调用

- 开始前读取 `python run.py store status`。首次启动网站已初始化 `data/learning.sqlite`。使用 Windows 的 `py -3` 启动器时把命令前缀替换成 `py -3 run.py`。
- 过往实答或原题用 `python run.py store event --id <事件ID>`。整课用 `python run.py store history --lesson <课程ID>`，当天用 `history --date YYYY-MM-DD`。有 `next_after` 时附 `--after` 读取后续页。到期项用 `python run.py store due`。
- `python run.py store commit --input <本地UTF-8-JSON文件>` 保存事件。命令参数用引号包住路径。用本地文件编辑能力写 JSON，不把学习者原话拼进 Shell 命令。也可用 UTF-8 标准输入。在包内 `data/` 下使用临时请求文件，写入确认后移除。相同事件内容重试复用事件 ID。
- 默认数据库固定到 `run.py` 所在项目的 `data/learning.sqlite`。网站启动命令 `python run.py serve` 使用同一个文件。为保留正常跨会话接续，每个新聊天都从这一个入口恢复。

## 给网页看的事件内容

| 事件 kind | 推荐 body |
| --- | --- |
| `material` | `title` 课题、`passage` 完整原文、`targets` 可选训练目标 |
| `close_reading` | `title` 精读标题、`sentences` 全部逐句精讲或 `text` 全部解析 |
| `review` | `title`、`text` 完整复习材料 |
| `question` | `prompt` 精确题目 |
| `answer` | `question_id`、`answer` 实际原话 |
| `feedback` | `question_id`、`answer_id`、`corrections`、`upgrade`、按需保存所示详细解析 |
| `complete` | `title`、`text` 实际总结和下一步 |

每次保存沿用同一课的 `lesson_id`。需要调度的表达可用 `review_updates` 保存 `id`、`due`、`expression`、`meaning`、`example`、`level` 和实际证据。工作台会显示这些字段。具体写入语义见 [存档协议](daily-memory.md)。
