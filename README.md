# Douyin Downloader · API 优先、浏览器回补版

**当前分支 `codex/api-browser`** · [中文使用指南](README.zh-CN.md)

| 分支 | `crawl` 如何抓取账号作品清单 |
| --- | --- |
| [main](https://github.com/30466/douyin-downloader/tree/main)（默认） | **纯浏览器自动化**。登录检查和账号资料查询后，直接打开可见浏览器，自动滚动主页采集作品。 |
| [codex/api-browser](https://github.com/30466/douyin-downloader/tree/codex/api-browser)（当前） | **API 优先，浏览器回补**。先由客户端分页请求作品列表，遇到受限空页会等待重试，分页仍受限时默认打开浏览器回补。 |

两个分支都用 `download` 下载单个视频或图文作品。

**Current branch: `codex/api-browser`** — API-first listing with browser fallback. The default branch uses a visible browser from the start of post collection.

This fork of [jiji262/douyin-downloader](https://github.com/jiji262/douyin-downloader) has two main commands. Use `crawl` to export a creator’s posts as JSON and CSV. Use `download` to save one video or photo post. If you already have a post URL, skip the export.

## Install and sign in

Use Git, Python 3.9+ and a graphical desktop. These examples use Bash or Zsh on macOS or Linux.

```bash
git clone --branch codex/api-browser https://github.com/30466/douyin-downloader.git
cd douyin-downloader
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt playwright
python -m playwright install chromium
```

In an existing checkout, activate the environment with `source .venv/bin/activate` and run `python run.py status`. If your session is valid, skip login. Otherwise sign in through the browser and check the session.

```bash
python run.py login
python run.py status
```

## Export a profile

Replace the quoted example with a full Douyin profile URL. Keep the quotes around URLs containing query parameters.

```bash
python run.py crawl 'https://www.douyin.com/user/SEC_UID' --data-dir data
```

The Python client pages through the posts API first. On restricted empty pages it retries after 15, 30, 45, 60, 90 and 120 seconds. If pagination remains restricted, browser fallback is enabled by default. A browser-assisted export may still have `crawl.completed=false` because direct pagination did not finish.

Cancel prompts to save login information. Complete phone verification in the browser if requested. If `crawl.completed` is false, check the export for missing posts and retry if needed.

Each run saves timestamped JSON and CSV snapshots under `data/<creator>/` without downloading media. Change the root with `--data-dir`. JSON stores posts by ID in `works`. The exported count can differ from the profile count.

## Download one post

Choose one example and replace the sample ID or URL with the post’s `aweme_id` or `url`. Import IDs as text in spreadsheet apps to preserve all digits.

```bash
python run.py download '1234567890123456789'
python run.py download 'https://www.douyin.com/video/1234567890123456789'
python run.py download 'https://www.douyin.com/note/1234567890123456789' --output './media'
```

Downloads go to `Downloaded/` by default. Set `path` in `config.yml` or use `--output` for one run. The downloader prefers original or highest available quality.

Keep cookies, local configuration, exports and media private. Only use content you have permission to access and download. [MIT license](LICENSE).
