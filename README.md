# Douyin Downloader · 纯浏览器自动化抓取版

**主分支 `main` 采用纯浏览器自动化抓取账号作品清单。** 登录检查和账号资料查询完成后，`crawl` 直接打开可见浏览器，自动滚动主页并收集作品，跳过客户端 API 分页和重试等待。

[中文使用指南](README.zh-CN.md) · [API 优先、浏览器回补版](https://github.com/30466/douyin-downloader/tree/codex/api-browser)

**The default branch (`main`) uses browser-only automation for post listings.** After session and profile checks, `crawl` opens a visible browser and scrolls the profile without first trying direct API pagination.

This fork of [jiji262/douyin-downloader](https://github.com/jiji262/douyin-downloader) has two main commands. Use `crawl` to export a creator’s posts as JSON and CSV. Use `download` to save one video or photo post. If you already have a post URL, skip the export.

## Install and sign in

Use Git, Python 3.9+ and a graphical desktop. These examples use Bash or Zsh on macOS or Linux.

```bash
git clone --branch main https://github.com/30466/douyin-downloader.git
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

After checking the session and fetching profile details, the app opens a visible browser and scrolls the profile. It reads the page’s own post responses and skips direct client pagination. Session checks, profile lookup and downloads still use network APIs. A final page response sets `crawl.completed=true`.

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
