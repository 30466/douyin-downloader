# Douyin Downloader · API-First Post Collection with Browser Fallback

**Current branch** `codex/api-browser` · [Simplified Chinese guide](README.zh-CN.md)

| Branch | How `crawl` collects posts |
| --- | --- |
| [main](https://github.com/30466/douyin-downloader/tree/main) (default) | After checking the session and fetching profile details, the app opens a visible browser and scrolls the profile to collect posts. |
| [codex/api-browser](https://github.com/30466/douyin-downloader/tree/codex/api-browser) (current) | The client requests posts through the API first. It retries restricted empty pages and opens a browser by default if pagination remains blocked. |

This fork of [jiji262/douyin-downloader](https://github.com/jiji262/douyin-downloader) has two main commands. Use `crawl` to export a creator’s posts as JSON and CSV. Use `download` to save one video or photo post. If you already have a post URL, skip the export.

## Install and sign in

Use Git, Python 3.9+ and a graphical desktop. These examples use Bash or Zsh on macOS or Linux.

```bash
git clone --branch codex/api-browser https://github.com/30466/douyin-downloader.git
cd douyin-downloader
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt playwright
```

### Check Playwright and Chromium

Run these commands from the repository root after installing the Python dependencies. The check opens a temporary window, displays `Browser OK` and prints the expected executable, actual executable and browser version. It needs a desktop and uses no account data or network access.

```bash
python -m playwright --version
python tools/browser_runtime.py
```

If no cached browser works, or an upgrade causes compatibility problems, install the full Chromium build for this Playwright version and check again.

```bash
python -m playwright install chromium
python tools/browser_runtime.py
```

The launcher tries the matching build first, then other full Chromium builds in the active Playwright cache, newest revision first. Only launch failures trigger another attempt. If the cache is empty or every build fails to launch, Playwright tries system Chrome with a temporary profile. If that fails, install Chromium using the command above. No browser is downloaded automatically. Website errors do not trigger this switch. Shared executables keep project login data separate. Compatibility across revisions is not guaranteed.

Default caches are `~/Library/Caches/ms-playwright` (macOS), `~/.cache/ms-playwright` (Linux) and `%USERPROFILE%\AppData\Local\ms-playwright` (Windows). For an isolated cache set `PLAYWRIGHT_BROWSERS_PATH` to the same absolute directory during installation, checks and normal use. On Linux, missing libraries may require `python -m playwright install --with-deps chromium` with administrator privileges.

### Login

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
