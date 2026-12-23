# 抖音作品清单抓取与单作品下载 · API 优先、浏览器回补版

**当前分支 `codex/api-browser`**

| 分支 | `crawl` 如何抓取账号作品清单 |
| --- | --- |
| [main](https://github.com/30466/douyin-downloader/tree/main)（默认） | **纯浏览器自动化**。登录检查和账号资料查询后，直接打开可见浏览器，自动滚动主页采集作品。 |
| [codex/api-browser](https://github.com/30466/douyin-downloader/tree/codex/api-browser)（当前） | **API 优先，浏览器回补**。先由客户端分页请求作品列表，遇到受限空页会等待重试，分页仍受限时默认打开浏览器回补。 |

两个分支都用 `download` 下载单个视频或图文作品。

这个分支基于 [jiji262/douyin-downloader](https://github.com/jiji262/douyin-downloader) 修改，主要提供两个命令。

| 想做什么 | 命令 | 输入 | 结果 |
| --- | --- | --- | --- |
| 列出账号发布的作品 | `crawl` | 一个账号主页链接 | JSON 和 CSV 清单，不下载媒体 |
| 保存一个视频或一组图文 | `download` | 一个作品 ID 或作品链接 | 本地媒体文件 |

已有作品链接时，登录后可以直接下载。

## 安装与登录

以下命令适用于 macOS 或 Linux 的 Bash、Zsh 环境。首次安装需要 Git、Python 3.9 或更高版本，以及可显示浏览器窗口的桌面环境。

```bash
git clone --branch codex/api-browser https://github.com/30466/douyin-downloader.git
cd douyin-downloader
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt playwright
python -m playwright install chromium
```

已有项目和环境时，在项目根目录执行 `source .venv/bin/activate`，再运行 `python run.py status`。登录有效即可跳到抓取或下载。首次使用或登录失效时，依次执行以下命令，按浏览器提示完成登录。

```bash
python run.py login
python run.py status
```

## 1. 抓取一个账号的作品清单

将引号内的示例替换成从抖音复制的完整账号主页链接。保留引号，避免终端把链接中的 `&` 当成命令分隔符。

```bash
python run.py crawl 'https://www.douyin.com/user/SEC_UID' --data-dir data
```

本分支先由 Python 客户端请求作品列表，按游标翻页。遇到受限空页时，程序会在当前游标依次等待 15、30、45、60、90、120 秒再试。分页仍受限时，默认打开浏览器尝试补齐清单。等待期间可能看不到窗口。

如出现保存登录信息的提示，选择“取消”。遇到手机验证或验证码，请在浏览器窗口中手动完成。HTTP 403 表示服务器拒绝了某次请求。请先查看最终保存提示和清单状态。

### 怎么看结果

- `--data-dir data` 指定清单根目录。每次抓取在 `data/账号名称/` 下生成带时间戳的 JSON 和 CSV，保留历史快照。
- 用 CSV 浏览标题、发布时间、标签等信息。复制目标作品的 `aweme_id` 或 `url` 用于下载。长数字 ID 在表格软件中应按文本导入，避免末位被舍入。
- JSON 中的 `works` 按作品 ID 去重。`crawl.exported_count` 是实际导出条数，主页显示数量仅供参考。
- `crawl.completed=true` 表示客户端分页自然结束。走浏览器回补后即使保存了清单，标记仍可能为 `false`，请核对作品或稍后重试。

## 2. 下载一个视频或图文作品

下面三行任选一行，将示例数字或链接换成真实作品。每次命令只接收一个作品，账号主页请交给 `crawl`。

```bash
python run.py download '1234567890123456789'
python run.py download 'https://www.douyin.com/video/1234567890123456789'
python run.py download 'https://www.douyin.com/note/1234567890123456789' --output './media'
```

默认保存到 `Downloaded/`，可通过 `config.yml` 的 `path` 设置目录，或像第三行一样用 `--output` 指定本次目录。默认优先选择原画或最高可用画质，实际清晰度取决于平台提供的媒体源。

## 本地数据与许可

请勿公开 `config/cookies.json`、个人配置、清单及下载文件。仅抓取和下载有权使用的内容。项目沿用 [MIT 许可](LICENSE)。
