---
name: douyin-downloader
description: "Operate the local douyin-downloader project with its two-stage workflow: verify local login; export complete stable work lists from a confirmed Douyin creator profile URL without media; filter JSON/CSV metadata; and download one selected work at a time in original/highest available quality. Use whenever a user asks to抓取账号作品列表、筛选标题正文标签或艾特、下载抖音视频或图文、按年份批量下载、检查抖音登录，或处理本项目。"
---

# Douyin Downloader

在包含 `run.py`、`core/` 和 `.venv/` 的项目根目录工作。该项目只有两个业务阶段：账号作品清单抓取，以及单作品媒体下载。批量筛选、循环和并发由当前 Agent 编排，不向项目添加批量下载器或临时批处理脚本。

## 开始前

1. 优先使用项目环境：`./.venv/bin/python`。只有依赖确实缺失时才安装 `requirements.txt`；不要重复下载已有 Chromium。
2. 在每次抓取或下载工作流开始时运行 `./.venv/bin/python run.py status`。
3. 登录态有效时直接复用本地 Cookie，不要重复登录。无效时先运行 `./.venv/bin/python run.py login`，待浏览器登录和在线校验完成后才能继续。
4. Cookie 只保存在本机配置文件中。不要读取、显示、复制到提示词、终端摘要、清单或日志；不要展示浏览器网络请求中的 Cookie 和临时媒体 URL。
5. `proxy` 为空时 CLI 会在运行时读取当前系统 HTTPS 代理；地址只存在于进程内，不写回配置。VPN 未提供系统代理时自动直连。

## 第一阶段：抓取账号清单

运行：

```bash
./.venv/bin/python run.py crawl '<账号主页链接>' --data-dir data
```

`crawl` 只接受用户已确认的抖音账号主页链接。不要按账号名称或抖音号调用搜索接口，也不要打开 Playwright 搜索页；抖音用户搜索经常触发验证码或中间页，无法稳定、安全地确定主页。用户只给名称时，请其提供主页链接。

`crawl` 默认使用登录态 API 按游标多页抓取；遇到 403、异常空页或游标停滞时，在同一游标冷却重试。API 分页仍无法继续时，才启动项目自带的 Playwright 浏览器，滚动主页并拦截页面发出的 `post` 分页响应作回补与交叉确认。随后输出：

```text
data/{账号名称}/{sec_uid}.json
data/{账号名称}/{sec_uid}.csv
```

这一阶段不下载图片、视频、音乐或封面。清单只保存适合长期筛选的稳定数据，不保存会过期的 CDN 地址，也不保存 Cookie。

JSON 顶层包含 `account`、`crawl` 和 `works`；`works` 是以 `aweme_id` 为键的对象。每个作品包含：

- `selected`、`aweme_id`、稳定作品 `url`
- `title`、`description`、`published_at`、`create_time`
- `media_type`、`is_pinned`、`tags`、`mentions`
- `statistics.play/like/comment/share/collect`
- `media.image_count/duration_ms/width/height`
- `author` 是唯一上传者；`co_creators` 来自 `cooperation_info.co_creators`，可以包含多个共创者。不要把 `relation_label.user_list` 或好友推荐字段当作共创者。

`published_at` 是带 `+08:00` 时区的北京时间。`crawl.requested_all=true` 表示请求了全部作品；`crawl.completed=true` 表示分页自然结束。`profile_reported_count` 只是主页展示统计，`profile_count_matches` 和 `profile_count_delta` 仅供对照，不能用来判定完整性。若 `completed=false`，先报告分页可能不完整并重试抓取。

## 筛选清单

- 用程序读取 JSON 的 `Object.values(works)` 等价序列；读取 CSV 必须使用标准 CSV 解析器，不能按逗号切分。
- 可按北京时间年份、标题、正文、`mentions`、`tags`、媒体类型及统计字段筛选。用户说“标题、正文、艾特或标签包含关键词”时，对这些字段做 OR 匹配。
- 保持原清单顺序并按 `aweme_id` 去重；先筛选，再应用用户指定的数量上限。
- 不要覆盖用户编辑过的源 JSON/CSV。需要留存筛选结果时，另存新文件，并保留 `aweme_id`、标题及选择理由。
- 如果用户只要求抓取、查看或筛选清单，到这里停止，不自动下载。
- 主页显示数量与接口去重作品数量可能不一致；主页统计只用于对照，以分页接口实际返回并按 `aweme_id` 去重的作品为清单结果。不要为了凑主页统计数伪造记录，也不要因接口数量超过统计数自动删除作品。详细边界见 `docs/douyin-crawl-data-notes.md`。

## 第二阶段：下载一个作品

运行以下任一形式：

```bash
./.venv/bin/python run.py download '<aweme_id>'
./.venv/bin/python run.py download '<视频或图文作品链接>'
./.venv/bin/python run.py download '<作品链接>' --output '<输出目录>'
```

`download` 只接受一个作品 ID、视频链接或图文链接；账号主页应被拒绝。每次调用都先通过登录预检，再即时获取该作品当前可用媒体源。

默认 `video_quality: original`：每个视频都会探测无水印原画候选，并与可见的最高转码档比较后选择更合适的最高尺寸源；失败时回退到最高可用档。图文选择最高可用原图并排除明确的水印地址。创作者上传前已经写进画面的水印无法靠更换源移除。不要额外安装“去水印”项目，除非用户明确要求后期图像处理。

## Agent 批量编排

多个作品不是项目的第三种业务。Agent 从第一阶段清单得到一组 `aweme_id`，然后对每个 ID 独立调用一次 `download`：

1. 下载前报告原始条数、匹配条数、标题预览和采用的 Agent 并发数。
2. 用户未指定时，同时运行 2 个独立作品；通常不要主动超过 4。出现限流、登录校验失败或连续网络错误时降为 1，并保留失败项供重试。
3. 单个作品失败后继续其他作品，记录其 `aweme_id`、标题和错误；不要把一个失败扩大成整批重跑。
4. 已存在的完整文件按项目规则跳过；不要覆盖或删除用户媒体，除非用户明确要求。
5. 完成后按作品数和媒体文件数核对成功、跳过、失败及输出路径。不要只根据进程退出码声称全部成功。

不要为了多个作品修改源码、恢复账号批量下载入口、调用配置文件中的主页链接批量下载，或新增专用 for-loop 脚本。循环与并发必须留在 Agent 当前执行层。

## 本地数据边界

- `config/cookies.json`、本地 `config*.yml`、`data/` 和 `Downloaded/` 都视为用户本地数据，不提交到 Git。
- 浏览器负责取得或刷新登录态，并在 API 分页受限时回补清单；单作品下载由本地 Python 客户端完成。
- Playwright 抓取主页时拦截页面自身的作品接口 JSON，不从 DOM 文本猜测清单，也不用于搜索账号名称。
- 浏览器出现“服务异常，请刷新”，或没有捕获到该主页的 `post` 分页响应时，本次回补必须判定失败；页面 DOM 还可能包含推荐作品 ID，不能把它们并入账号清单。
- 第一阶段保存完整可筛选元数据；“不让 Cookie 进入对话上下文”不等于减少作品正文、标题、标签或统计字段。
- 不在回答中粘贴整份真实作品清单。报告数量、筛选逻辑和本地文件路径即可。

## 修改后的验证

只有用户要求改项目时才修改源码。修改后运行：

```bash
./.venv/bin/python -m pytest tests/
./.venv/bin/ruff check .
```

共享桌面仓可用时，按根目录 `AGENTS.md` 检查共享逻辑同步；不可用时在交付中说明未同步原因。
