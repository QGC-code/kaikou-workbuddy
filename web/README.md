# 开口 KAIKOU · 网页版

## 三种用法

1. **对话框 skill**：在 WorkBuddy 聊天里学，记录在仓库根 `data/learning.sqlite`。
2. **本地网页（与档案共通）**：仓库根运行 `python web/server.py`。网页通过 `/api/archive` 读写同一份 `data/learning.sqlite`（复用 `kaikou/scripts/learning_store.py` 的 commit_event 校验、幂等与 revision 冲突处理，证据走 learning_evidence），与对话框/工作台互通；冲突时页面提示，不静默覆盖。
3. **WorkBuddy 发布静态网页**：只发布本目录 `index.html`，浏览器直连 API，记录存 localStorage，**与本地档案不共通**。

WorkBuddy skill 的网页版：同样的语料教学状态机（原文 → 逐句精讲 → 全文复习 → 无提示作答 → 纠错升级稿 → 升级稿精讲复习 → 新情境复测 → 结课），9 种交互组件原生实现（翻卡、句法展开、纠错选择、组句、语义对照、主动回忆、篇章阅读、正式迁移题、证据仪表盘），另有雅思口语模考模式。不依赖任何宿主 UI 协议。

本页面为电脑版宽屏布局，不做手机版适配。UI 按 UI-PLAN.md 改造：两栏工作台（左导航+今日到期常驻）、阶段进度轨、原文词块高亮与词卡、折叠精讲卡、底部操作条、复习会话、流式输出+骨架屏、证据图表与可交互图谱、设置服务商卡片+连接测试、暗色模式与主题色、快捷键与命令面板（Ctrl+K）、草稿自动保存。页面零外部资源（无 CDN、无外链字体/图片），大陆网络打开即用；模型调用走你自己配置的 OpenAI 兼容接口。

## 本地运行

```bash
python server.py          # 默认 http://127.0.0.1:8765
python server.py 9000     # 指定端口
```

只需 Python 3.10+，零依赖。`server.py` 同时托管页面、提供 `/api/chat` 代理（解决 CORS），并提供 `/api/archive` 档案读写端点（仅本机回环访问，默认档案为仓库根 `data/learning.sqlite`，可用 `--db` 或环境变量 `KAIKOU_DB` 指定）。单独拷走 `web/` 时无仓库代码，档案端点自动禁用，页面降级为 localStorage + 直连 API。

## 配置 API

打开页面右上角「设置」：

- 预设含 DeepSeek（`https://api.deepseek.com/v1`，默认）、通义千问兼容模式、Moonshot Kimi、智谱 GLM、阿里云 Token Plan，均为大陆可达服务；也可填任意 OpenAI 兼容接口。注意 Token Plan 接口无跨域（CORS）头，公网静态版直连会被浏览器拦截，需本地运行 `python web/server.py` 用本机代理，或部署下面的云端代理。
- 填入你自己的 API Key 与模型名。未填 Key 时页面会明确提示，不会假装可用。
- 调用方式三选一：经本机 `server.py` 代理（推荐，仅 localhost 打开时可用）、云端代理（Cloudflare Worker，公网静态版解决 CORS，见下节）、或浏览器直连（需接口服务支持 CORS）。公网静态版会自动禁用本机代理选项。

## 云端代理（Cloudflare Worker，公网版解决 CORS）

阿里云 Token Plan 等接口没有 CORS 头，公网静态版直连会被浏览器拦截。部署一个自己的 Worker 代理即可：

1. 登录 Cloudflare Dashboard → Workers & Pages → Create → 选 Worker，起名（如 `kaikou-proxy`）→ Deploy。
2. 点 Edit code，删掉默认代码，粘贴本目录 `worker.js` 全部内容 → Deploy。
3. 复制分配的 `https://<名字>.<账号>.workers.dev` 地址。
4. 回到网页「设置」：调用方式选「云端代理（Cloudflare Worker）」，把地址填进「云端代理地址」，保存后测试连接。

安全：`worker.js` 只允许 `https://qgc-code.github.io` 来源调用、只转发到白名单 API 主机（Token Plan、DashScope、DeepSeek、Moonshot、智谱），不是开放代理；自部署域名需改文件头 `ALLOWED_ORIGINS` 后重新部署。API Key 经你自己的 Worker 转发到目标接口，不落盘；不要把代理地址公开给陌生人使用。`workers.dev` 域名在大陆网络可能不稳定，可给 Worker 绑自己的域名。

## 部署

- **云服务器**：把 `index.html` 与 `server.py` 放到服务器，`python server.py 8765` 后用 Nginx/Caddy 反代并配 HTTPS 即可。注意代理模式下 Key 会经你的服务器转发，务必走 HTTPS，且只给可信用户使用。
- **静态托管**（对象存储静态网站、GitHub Pages 等）：只上传 `index.html`，设置里切换为「浏览器直连 API」。接口是否允许浏览器跨域取决于服务商；不允许时请用上面的服务器方案。
- 本地运行 `server.py` 时记录与对话框共用 `data/learning.sqlite`；静态发布时记录存浏览器 localStorage，与本地档案不共通。可用「导出今日笔记」导出 Markdown。

## 安全说明

- API Key 只保存在本机浏览器 localStorage，不上传任何第三方；本机代理模式下仅经你自己运行的 `server.py` 转发，云端代理模式下仅经你自己部署的 Worker 转发，服务端不落盘、不记录 Key。
- 不要把填好 Key 的浏览器借给他人；公用电脑用完请在设置里清空本机数据。
- 文本模式不评估发音，雅思模考只给暂定区间，不编造官方分数。

## 测试

```bash
python tests/mock_test.py   # mock OpenAI 兼容服务 + Chromium 跑通完整一课、断点恢复、导出，并截图
```

## 与 4.0 规格（02/04）的覆盖对照

已落地：教学状态机全阶段、自主课程规划（确定性候选排序+主题轮换+决策理由，启发式权重）、Learner Twin 画像（分维度证据数/日期/无提示成功，发音标 not_observed）、个人知识图谱可视化（目标节点+到期高亮，简化投影）、九组件原生实现、证据仪表盘、错题实验室、历史档案、到期复习与间隔调度、断点恢复、Markdown 导出、雅思模考。

未实现（规格中拟议/待验证，不虚报）：图谱语义边自动推断（confusable_with 等）、贝叶斯/衰减加权画像估计、1000× 性能、多端云同步、MCP Apps 宿主适配、组件注册表动态扩展、真实音频发音评估。本地模式数据存共用 SQLite 档案，静态模式存浏览器 localStorage。
