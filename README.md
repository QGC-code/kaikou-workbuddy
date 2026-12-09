# 开口 KAIKOU · WorkBuddy 版

在 WorkBuddy 聊天框学英语，在电脑浏览器里回看原文、逐句精读、原始作答和纠错。工作台会读取实际保存的学习记录，按日期归档，展示到期表达，也可以导出 Markdown 笔记。

本分支为 **4.0.0-rc.1 测试版**，下载本分支源码即可直接使用：运行 `python run.py serve`（或双击 `Start-KAIKOU.cmd`）启动工作台，在 WorkBuddy 中导入技能前，先运行 `python tools/build_skill_zip.py` 由当前源码生成 `kaikou-skill.zip` 再导入。`dist/` 内仍是旧版 v0.3.0 发行包，不要与本分支混用。启动工作台后可直接提交当前题，刷新读回待反馈断点。组件与证据录入示例见 [交互协议](kaikou/references/activities.md)。

**[下载 v0.3.0 完整包](https://github.com/QGC-code/kaikou-workbuddy/raw/refs/heads/main/dist/KAIKOU-WorkBuddy-v0.3.0.zip)** · [单独下载 WorkBuddy 技能](https://github.com/QGC-code/kaikou-workbuddy/raw/refs/heads/main/kaikou-skill.zip)

完整包内含复习网站、Windows 启动文件和可导入的技能 ZIP。已在干净解压目录通过 13 项自动测试，覆盖档案、续练、导出与备份；WorkBuddy 客户端导入和浏览器实机验收待验证。

## 三种用法（任选其一）

1. **WorkBuddy 对话框（skill）**：按下面步骤导入技能，在聊天里说「开口」。记录写仓库根 `data/learning.sqlite`。
2. **本地网页版（与档案共通，推荐）**：在仓库根运行 `python web/server.py`，浏览器打开 http://127.0.0.1:8765 。网页与对话框读写同一份 `data/learning.sqlite`：网页作答/证据/到期复习会写回档案，对话框和工作台能看到；反过来对话框的断点与到期项网页启动时也会读到。API Key 只存浏览器本地，不进档案。
3. **WorkBuddy 发布静态网页**：把 `web/index.html` 单独发布即可用（设置里走浏览器直连 API）。此模式记录存浏览器 localStorage，**与本地档案不共通**，换浏览器/清数据会丢，适合临时体验。

网页版详情见 [web/README.md](web/README.md)。

## Windows 快速开始

1. 下载完整 ZIP，解压到自己电脑上的固定目录。工作台使用 **Python 3.10 或更新版本**，无须安装任何 pip 包。未安装 Python 时，先从 [Python 官方网站](https://www.python.org/downloads/windows/) 安装。
2. 双击 `Start-KAIKOU.cmd`，浏览器会自动打开工作台。启动窗口显示了本次地址。关闭启动窗口可退出网站，学习档案保存在解压目录的 `data/learning.sqlite`。
3. 在 WorkBuddy 打开该解压目录作为本地任务项目。「专家 · 技能 · 连接器 → 技能 → 添加技能 → 上传技能」中选择包内的 `kaikou-skill.zip`，然后选用开口技能，说「开口」。模型使用你已经在 WorkBuddy 中配置的模型。

如果你的电脑已有 `python`，也可在解压目录运行 `python run.py serve`。安装步骤与排查见 [WorkBuddy 接入说明](workbuddy/SETUP.md)。

工作台文件都在包内，运行时使用本机数据库和前端资源。聊天使用你所选的模型服务；工作台不要求登录，也不保存模型密钥。

## 学习入口

| 在聊天里说 | 用途 |
| --- | --- |
| 开口 | 首次简短摸底，开始第一课 |
| 直接开始 | 先练，随后用实际作答校准难度 |
| 继续开口 | 接着上一次的原题、待反馈或精读断点 |
| 复习 / 复习昨天的 | 查询已学内容和到期表达 |
| 只读 / 听读 | 学原文或使用客户端可用的音频练习 |
| 今天到这里 | 保存断点后结束 |
| 雅思口语模考 | 进入考官模式，结束后反馈 |

常规课程包含原文、逐句精读、整篇复习、脱稿回答、纠错、个人升级稿精读与换场景复测。网页中的「整课档案」可跨日期查看同一课。浏览器在返回工作台时检查是否有新记录，也可以点「刷新记录」。

## 备份和更新

通过「导出 Markdown」保存当天或整课的学习笔记。要保留完整断点和复习状态，用 [备份命令](workbuddy/STORAGE.md) 生成独立 SQLite 副本。升级时停掉旧工作台，将新版本解压到新目录，把备份放进新目录的 `data/learning.sqlite`，再在 WorkBuddy 打开新目录并更新技能。不同学习者各用自己的解压目录和数据库。
