# 项目实现总结（dy-downloader）

## 1. 项目概览

- **项目名称**: Douyin Downloader (`dy-downloader`)
- **版本**: `2.0.0`
- **更新时间**: `2026-09-06`
- **当前状态**: ✅ 核心功能可用，自动化测试通过


## 2. 当前实现能力（按代码现状）

### 2.1 已支持

- 单个视频下载（`/video/{aweme_id}`）
- 单个图文下载（`/note/{note_id}`）
- 抖音短链下载（`https://v.douyin.com/...`，会先解析后下载）
- 用户主页完整作品清单抓取（JSON + CSV，不下载媒体）
- 清单分别保存唯一上传者 `author` 与多人共创数组 `co_creators`
- 下载入口一次只接受一个视频或图文作品；账号主页会被拒绝
- 无水印优先下载，支持封面/音乐/头像/原始 JSON
- 单作品内部媒体并发、重试、速率限制
- 基于作品发布时间（`create_time`）生成文件名/目录日期前缀（`YYYY-MM-DD_...`）
- 生成独立下载清单文件 `download_manifest.jsonl`
- 时间过滤（`start_time` / `end_time`）
- 数量限制（当前对 `number.post` 生效）
- 基于磁盘主文件的增量下载：文件存在则跳过，缺失或为空则重新下载
- 完整主页清单以登录态 API 多页抓取为主；同一游标冷却重试仍受限时，浏览器拦截作品分页 JSON 作回补与交叉确认
- 抖音主页统计数与分页作品数差异说明见 [`docs/douyin-crawl-data-notes.md`](docs/douyin-crawl-data-notes.md)

### 2.2 两阶段公开接口

- `python run.py crawl <账号主页链接>`：抓取完整发布作品列表
- `python run.py download <作品ID或链接>`：下载一个作品
- 多作品筛选、循环、并发与失败续跑由项目级 Skill 指导 Agent 编排
- `crawl` 和 `download` 均在目标请求前强制执行本地登录态结构校验和在线校验
- `crawl.completed` 依据分页是否自然结束；主页展示数量只作为非权威对照


## 3. 架构与模块

```text
dy-downloader/
├── cli/               # CLI 入口与展示
├── core/              # 清单抓取、单作品下载、URL解析、API客户端
├── data/              # 账号稳定作品清单（本地数据，不提交）
├── storage/           # 文件、元数据、数据库
├── auth/              # Cookie / token 管理
├── control/           # 限速、重试、并发队列
├── config/            # 配置加载与默认配置
└── utils/             # 日志与通用工具
```


## 4. 下载数据落盘策略

### 4.1 文件系统（主数据）

默认目录结构（`folderstyle: true`）：

```text
Downloaded/
├── download_manifest.jsonl
└── 作者名/
    └── post/
        └── 2024-02-07_作品标题_aweme_id/
            ├── 2024-02-07_作品标题_aweme_id.mp4
            ├── 2024-02-07_作品标题_aweme_id_cover.jpg
            ├── 2024-02-07_作品标题_aweme_id_music.mp3
            ├── 2024-02-07_作品标题_aweme_id_avatar.jpg
            └── 2024-02-07_作品标题_aweme_id_data.json
```

命名日期优先使用作品发布时间 `create_time`；若缺失或非法，会回退到当前日期并记录告警。

### 4.2 独立下载清单（新增）

- 文件：`{path}/download_manifest.jsonl`
- 形式：每行一条 JSON（append-only）
- 典型字段：
  - `date`（作品发布日期）
  - `aweme_id`
  - `author_name`
  - `desc`
  - `media_type`
  - `tags`（来自 `text_extra`、`cha_list`、`desc` 中 `#`）
  - `file_names`
  - `file_paths`
  - `publish_timestamp`（若可解析）
  - `recorded_at`（写入时间）

### 4.3 SQLite 数据库（可开关）

- 默认开关：`database: true`
- 默认库文件：`dy_downloader.db`
- 表结构：
  - `aweme`：作品明细、作者、发布时间、下载时间、保存路径、原始 metadata
  - `download_history`：每次任务 URL、类型、总数、成功数、配置快照

> SQLite 只记录历史，不参与增量跳过判断。当 `database: false` 时，不写 SQLite，
> 但**仍会写**媒体文件和 `download_manifest.jsonl`。


## 5. 关键流程（简版）

1. 运行 `status`；有效时复用本地 Cookie，无效时先运行 `login`
2. 对已确认的账号主页链接运行 `crawl`
3. 登录态 API 按游标完整翻页；受限时在同一游标冷却重试，仍失败才由浏览器拦截分页 JSON 回补
4. Agent 读取清单并按标题、正文、艾特、标签、时间或统计字段筛选
5. 每个选中 `aweme_id` 独立调用一次 `download`
6. 单作品下载阶段即时解析最高可用无水印媒体源并保存媒体
7. Agent 汇总多个独立命令的成功、跳过与失败结果


## 6. 近期更新（2026-09-06）

- ✅ 新增独立 `crawl` 阶段，稳定保存标题、正文、艾特、标签、时间和统计数据
- ✅ `crawl` 只接受已确认的账号主页链接，避免名称搜索触发验证码或误匹配
- ✅ CLI 与 REST 下载入口都限制为一个视频或图文作品
- ✅ 抓取与下载都先验证本地登录态；失效时先登录，不再游客尝试后补救
- ✅ 原画模式逐作品探测无水印原画候选，并保留最高可用尺寸回退
- ✅ 新增项目级 Skill，由 Agent 负责清单筛选、循环、并发和失败汇总


## 7. 测试与验证

执行命令：

```bash
./.venv/bin/python -m pytest tests/
./.venv/bin/ruff check .
```

结果：

```text
661 passed, 1 skipped
```

说明：当前两条 warning 来自 FastAPI/Starlette 测试依赖的弃用提示，不影响功能正确性。


## 8. 后续建议

1. 为 `download_manifest.jsonl` 增加轮转或归档策略（长期运行场景）。
2. 补充数据库查询 CLI（例如按作者/日期/标签检索）。
