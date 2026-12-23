import argparse
import asyncio
import json
import logging
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

from auth import CookieManager
from cli.login_flow import can_interactive_login, interactive_relogin
from cli.progress_display import ProgressDisplay
from config import ConfigLoader
from control import QueueManager, RateLimiter, RetryHandler
from core import (
    UNSUPPORTED_URL_TYPE_DETAIL,
    DouyinAPIClient,
    DownloaderFactory,
    LoginRequiredError,
    URLParser,
    UserCrawler,
    export_crawl_result,
)
from storage import Database, FileManager
from utils.logger import set_console_log_level, setup_logger
from utils.notifier import build_notifier
from utils.proxy import resolve_effective_proxy
from utils.validators import is_short_url, normalize_short_url

logger = setup_logger("CLI")
display = ProgressDisplay()


def _as_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


async def _probe_authenticated_session(config: ConfigLoader, cookies) -> bool:
    try:
        async with DouyinAPIClient(cookies, proxy=config.get("proxy")) as api_client:
            return bool(await api_client.get_self_info())
    except LoginRequiredError:
        return False
    except Exception as exc:  # noqa: BLE001 - fail closed before crawling
        logger.warning("Login preflight failed: %s", exc)
        return False


async def _ensure_authenticated_session(
    config: ConfigLoader, cookie_manager: CookieManager
) -> bool:
    """Verify the local session before any crawl or download starts.

    A structurally incomplete/expired session is refreshed first; the caller
    must not start work and wait for a later API failure to discover it.
    Cookie values are kept inside the local process and are never logged.
    """

    if cookie_manager.validate_cookies() and await _probe_authenticated_session(
        config, cookie_manager.get_cookies()
    ):
        display.print_success("登录态已确认。")
        return True

    if not can_interactive_login(serve=False):
        display.print_error("登录预检失败，未开始任务；请先运行 login。")
        return False

    display.print_warning("本地登录态不可用，先打开浏览器登录，登录完成后才开始任务。")
    config_path = Path(config.config_path) if config.config_path else None
    fresh_cookies = await interactive_relogin(config_path=config_path)
    config.update(cookies=fresh_cookies or {})
    cookie_manager.set_cookies(fresh_cookies or {})
    if not fresh_cookies or not cookie_manager.validate_cookies():
        display.print_error("登录预检未通过，已停止任务。")
        return False
    if not await _probe_authenticated_session(config, cookie_manager.get_cookies()):
        display.print_error("新登录态预检未通过，已停止任务。")
        return False
    display.print_success("登录态已确认。")
    return True


async def _ensure_login_before_download(
    config: ConfigLoader, cookie_manager: CookieManager
) -> bool:
    """Backward-compatible name for the mandatory auth preflight."""
    return await _ensure_authenticated_session(config, cookie_manager)


async def _run_with_relogin(make_coro, cookie_manager, *, serve=False):
    """Run make_coro(); on LoginRequiredError, relogin once and retry.

    make_coro is a zero-arg callable returning a fresh coroutine each call,
    so the retry re-creates its own DouyinAPIClient with refreshed cookies.
    Refreshed cookies propagate through ``cookie_manager`` as a clean replace
    (not a merge), and both call sites read their cookies from it on retry.
    """
    for attempt in range(2):
        try:
            return await make_coro()
        except LoginRequiredError as exc:
            interactive = can_interactive_login(serve=serve)
            if attempt == 1 or not interactive:
                display.print_error(
                    f"登录态失效，需要重新登录（status {exc.status_code}）："
                    f"{exc.status_msg or '请先登录'}。"
                )
                if not interactive:
                    display.print_warning(
                        "当前为非交互环境，未自动打开浏览器。请手动更新 "
                        "config/cookies.json（或运行 python tools/cookie_fetcher.py 登录）。"
                    )
                raise
            display.print_warning(
                f"检测到未登录（status {exc.status_code}），开始重新登录…"
            )
            new_cookies = await interactive_relogin()
            if not new_cookies:
                display.print_error("重新登录未完成，已中止。")
                raise
            cookie_manager.set_cookies(new_cookies)
            display.print_success("已更新登录态，正在重试…")


async def download_url(
    url: str,
    config: ConfigLoader,
    cookie_manager: CookieManager,
    database: Database = None,
    progress_reporter: ProgressDisplay = None,
    *,
    single_work_only: bool = False,
):
    if progress_reporter:
        progress_reporter.advance_step("初始化", "创建下载组件")
    file_manager = FileManager(config.get("path"))
    rate_limiter = RateLimiter(max_per_second=float(config.get("rate_limit", 2) or 2))
    retry_handler = RetryHandler(max_retries=config.get("retry_times", 3))
    queue_manager = QueueManager(max_workers=int(config.get("thread", 5) or 5))

    original_url = url

    async with DouyinAPIClient(
        cookie_manager.get_cookies(),
        proxy=config.get("proxy"),
    ) as api_client:
        if progress_reporter:
            progress_reporter.advance_step("解析链接", "检查短链并解析 URL")
        # 支持多种短链变体：v.douyin.com / v.iesdouyin.com / 无 scheme 的裸链接
        if is_short_url(url):
            resolved_url = await api_client.resolve_short_url(normalize_short_url(url))
            if resolved_url:
                url = resolved_url
            else:
                if progress_reporter:
                    progress_reporter.update_step("解析链接", "短链解析失败")
                display.print_error(f"Failed to resolve short URL: {url}")
                return None

        parsed = URLParser.parse(url)
        if not parsed:
            if progress_reporter:
                progress_reporter.update_step("解析链接", "URL 解析失败")
            display.print_error(f"Failed to parse URL: {url}")
            return None

        if single_work_only and parsed.get("type") not in {"video", "gallery"}:
            display.print_error(
                "download 只接受一个作品 ID、视频链接或图文链接；"
                "账号主页请先使用 crawl 导出清单。"
            )
            return None

        # 能力门禁：这些类型解析得出来，但永远不会有下载器（见
        # core.downloader_factory.UNSUPPORTED_URL_TYPE_DETAIL）。在建下载器之前
        # 拦，用户才能看到真实原因而不是 "No downloader found for type: ..."。
        gated_detail = UNSUPPORTED_URL_TYPE_DETAIL.get(str(parsed.get("type") or ""))
        if gated_detail:
            if progress_reporter:
                progress_reporter.update_step("解析链接", gated_detail)
            display.print_error(gated_detail)
            return None

        if not progress_reporter:
            display.print_info(f"URL type: {parsed['type']}")
        if progress_reporter:
            progress_reporter.advance_step("创建下载器", f"URL 类型: {parsed['type']}")

        downloader = DownloaderFactory.create(
            parsed["type"],
            config,
            api_client,
            file_manager,
            cookie_manager,
            database,
            rate_limiter,
            retry_handler,
            queue_manager,
            progress_reporter=progress_reporter,
        )

        if not downloader:
            if progress_reporter:
                progress_reporter.update_step("创建下载器", "未找到匹配下载器")
            display.print_error(f"No downloader found for type: {parsed['type']}")
            return None

        if progress_reporter:
            progress_reporter.advance_step("执行下载", "开始拉取与下载资源")
        try:
            result = await downloader.download(parsed)
        except Exception as exc:
            # Surface fatal downloader errors (e.g. user_info fetch failed
            # because cookies are invalid) as a per-URL failure instead of
            # crashing the whole batch. Keeps multi-URL CLI runs robust while
            # still telling the user why the URL was skipped.
            if progress_reporter:
                progress_reporter.update_step("执行下载", f"失败：{exc}")
            display.print_error(f"Download failed for {url}: {exc}")
            return None

        if progress_reporter:
            progress_reporter.advance_step(
                "记录历史",
                "写入数据库历史" if (result and database) else "数据库未启用，跳过",
            )
        if result and database:
            safe_config = {
                k: v
                for k, v in config.config.items()
                if k not in ("cookies", "cookie", "transcript")
            }
            await database.add_history(
                {
                    "url": original_url,
                    "url_type": parsed["type"],
                    "total_count": result.total,
                    "success_count": result.success,
                    "config": json.dumps(safe_config, ensure_ascii=False),
                }
            )

        if progress_reporter:
            if result:
                progress_reporter.advance_step(
                    "收尾",
                    f"成功 {result.success} / 失败 {result.failed} / 跳过 {result.skipped}",
                )
            else:
                progress_reporter.advance_step("收尾", "无可统计结果")

        return result


def _clone_config(config: ConfigLoader) -> ConfigLoader:
    cloned = ConfigLoader(None)
    cloned.config = deepcopy(config.config)
    return cloned


def _normalize_single_work_input(value: str) -> str:
    target = str(value or "").strip()
    if target.isdigit():
        return f"https://www.douyin.com/video/{target}"
    return target


def _crawl_rate_limit(value: Any) -> float:
    """Keep long creator pagination below Douyin's burst-sensitive threshold."""
    try:
        configured = float(value or 0)
    except (TypeError, ValueError):
        configured = 0
    return min(configured, 0.25) if configured > 0 else 0.25


async def _run_user_crawl_command(
    target: str,
    config: ConfigLoader,
    cookie_manager: CookieManager,
    *,
    output_root: Path,
):
    crawl_config = _clone_config(config)
    file_manager = FileManager(crawl_config.get("path") or "./Downloaded/")
    rate_limiter = RateLimiter(
        max_per_second=_crawl_rate_limit(crawl_config.get("rate_limit", 2))
    )
    retry_handler = RetryHandler(max_retries=int(crawl_config.get("retry_times", 3) or 3))
    queue_manager = QueueManager(max_workers=1)

    async with DouyinAPIClient(
        cookie_manager.get_cookies(),
        proxy=crawl_config.get("proxy"),
    ) as api_client:
        resolved = str(target or "").strip()
        if "://" not in resolved and "douyin.com" not in resolved.lower():
            display.print_error("crawl 只接受抖音账号主页链接，不再支持账号名称或抖音号搜索。")
            return None
        if "://" not in resolved:
            resolved = f"https://{resolved.lstrip('/')}"
        if is_short_url(resolved):
            resolved = await api_client.resolve_short_url(normalize_short_url(resolved)) or ""
        parsed = URLParser.parse(resolved)
        if not parsed or parsed.get("type") != "user":
            display.print_error("crawl 只接受抖音账号主页链接，不接受单作品链接。")
            return None

        collector = DownloaderFactory.create(
            "user",
            crawl_config,
            api_client,
            file_manager,
            cookie_manager,
            database=None,
            rate_limiter=rate_limiter,
            retry_handler=retry_handler,
            queue_manager=queue_manager,
            progress_reporter=None,
        )
        if collector is None:
            display.print_error("无法创建账号作品列表抓取器。")
            return None

        display.print_info("正在打开浏览器抓取作品，如出现手机验证请在窗口中完成。")
        result = await UserCrawler(collector).crawl(parsed)
        paths = await export_crawl_result(result, output_root)
        account = result.get("account", {})
        display.print_success(
            f"作品清单已保存：{account.get('nickname', 'unknown')} / {paths.count} 条"
        )
        if result.get("crawl", {}).get("completed") is False:
            display.print_warning("未确认翻到末页，已保存的作品清单可能不完整。")
        display.print_info(f"JSON: {paths.json_path.resolve()}")
        display.print_info(f"CSV: {paths.csv_path.resolve()}")
        return paths


async def _run_login_command(config: ConfigLoader, cookie_manager: CookieManager) -> bool:
    if not can_interactive_login(serve=False):
        display.print_error("当前终端不能进行交互登录，请在可交互终端运行 login。")
        return False
    config_path = Path(config.config_path) if config.config_path else None
    fresh_cookies = await interactive_relogin(config_path=config_path)
    if not fresh_cookies:
        return False
    config.update(cookies=fresh_cookies)
    cookie_manager.set_cookies(fresh_cookies)
    if not cookie_manager.validate_cookies() or not await _probe_authenticated_session(
        config, cookie_manager.get_cookies()
    ):
        display.print_error("登录完成，但在线校验未通过。")
        return False
    display.print_success("登录态有效，已保存到本地。")
    return True


async def main_async(args):
    command = getattr(args, "command", None)
    if not args.serve:
        display.show_banner()

    if args.config:
        config_path = args.config
    else:
        config_path = "config.yml"

    # 若 config 不存在且使用了独立子命令，允许以内存默认配置运行。
    if not Path(config_path).exists():
        standalone_command = command in {"crawl", "download", "login", "status"}
        if not (args.hot_board is not None or args.search or args.serve or standalone_command):
            display.print_error(f"Config file not found: {config_path}")
            return
        # For ``--serve`` we still pass the (yet-missing) path so later
        # ``config.save()`` calls from the REST settings endpoint create
        # the file in the right place (e.g. Electron's userData dir).
        # Other subcommands keep the historical behaviour of in-memory
        # defaults.
        if args.serve and args.config:
            config = ConfigLoader(config_path)
        else:
            config = ConfigLoader(None)
    else:
        config = ConfigLoader(config_path)

    if args.path:
        config.update(path=args.path)

    # Resolve the current system proxy in memory only. This lets CLI requests
    # follow a running VPN without storing a machine-specific address in YAML.
    config.update(proxy=resolve_effective_proxy(config.get("proxy")))

    cookies = config.get_cookies()
    cookie_manager = CookieManager("config/cookies.json")
    if cookies:
        cookie_manager.set_cookies(cookies)

    if command == "login":
        await _run_login_command(config, cookie_manager)
        return
    if command == "status":
        valid = cookie_manager.validate_cookies() and await _probe_authenticated_session(
            config, cookie_manager.get_cookies()
        )
        if valid:
            display.print_success("登录态有效。")
        else:
            display.print_error("登录态无效；请先运行 login。")
        return
    if command == "crawl":
        crawl_target = str(args.target or "").strip()
        if "://" not in crawl_target and "douyin.com" not in crawl_target.lower():
            display.print_error("crawl 只接受抖音账号主页链接，不再支持账号名称或抖音号搜索。")
            return
        if not await _ensure_authenticated_session(config, cookie_manager):
            return
        await _run_user_crawl_command(
            crawl_target,
            config,
            cookie_manager,
            output_root=Path(args.data_dir or "data"),
        )
        return
    if command == "download":
        target = _normalize_single_work_input(args.target)
        config.update(link=[target])
        if args.single_output:
            config.update(path=args.single_output)

    # 独立子命令：热榜 / 搜索 / 服务
    if args.hot_board is not None or args.search:
        if not await _ensure_authenticated_session(config, cookie_manager):
            return
        await _run_with_relogin(
            lambda: _run_discovery_subcommand(args, config, cookie_manager),
            cookie_manager,
            serve=False,
        )
        return
    if args.serve:
        await _run_serve_subcommand(args, config)
        return

    if args.url:
        config.update(link=[_normalize_single_work_input(args.url)])

    if args.thread:
        config.update(thread=args.thread)

    if not config.validate():
        display.print_error("Invalid configuration: missing required fields")
        return

    urls = config.get_links()
    if len(urls) != 1:
        display.print_error(
            "下载阶段一次只接受一个作品；多个作品请由 Agent 根据 crawl 清单逐个调用 download。"
        )
        return

    if not await _ensure_authenticated_session(config, cookie_manager):
        return

    database = None
    if config.get("database"):
        db_path = config.get("database_path", "dy_downloader.db") or "dy_downloader.db"
        database = Database(db_path=str(db_path))
        await database.initialize()
        display.print_success("Database initialized")

    display.print_info("Found 1 URL to process")

    all_results = []
    progress_config = config.get("progress", {}) or {}
    quiet_by_config = _as_bool(progress_config.get("quiet_logs", True), default=True)
    quiet_progress_logs = quiet_by_config and not (args.verbose or args.show_warnings)
    if quiet_progress_logs:
        # Progress 运行期间若有大量错误日志会触发 rich 反复重绘，导致屏幕出现重复块。
        # 默认静默控制台日志，下载完成后再恢复。
        set_console_log_level(logging.CRITICAL)

    display.start_download_session(1)
    try:
        url = urls[0]
        display.start_url(1, 1, url)
        result = await _run_with_relogin(
            lambda: download_url(
                url,
                config,
                cookie_manager,
                database,
                progress_reporter=display,
                single_work_only=True,
            ),
            cookie_manager,
            serve=False,
        )
        if result:
            all_results.append(result)
            display.complete_url(result)
        else:
            display.fail_url("下载失败或链接无效")
    finally:
        display.stop_download_session()
        if database is not None:
            await database.close()
        if quiet_progress_logs:
            set_console_log_level(logging.ERROR)

    if all_results:
        from core.downloader_base import DownloadResult

        total_result = DownloadResult()
        for r in all_results:
            total_result.total += r.total
            total_result.success += r.success
            total_result.failed += r.failed
            total_result.skipped += r.skipped

        display.print_success("\n=== Overall Summary ===")
        display.show_result(total_result)

        await _dispatch_notifications(config, total_result, len(urls))
    else:
        # 所有链接都失败时，也发通知（若启用）
        await _dispatch_notifications(config, None, len(urls))


async def _run_discovery_subcommand(
    args, config: ConfigLoader, cookie_manager: CookieManager
) -> None:
    """处理 --hot-board 与 --search 子命令。"""
    from core.discovery import dump_hot_board, search_and_dump

    base_path = Path(config.get("path") or "./Downloaded/")

    async with DouyinAPIClient(
        cookie_manager.get_cookies(),
        proxy=config.get("proxy"),
    ) as api_client:
        if args.hot_board is not None:
            display.print_info("拉取抖音热搜榜...")
            result = await dump_hot_board(api_client, base_path, limit=int(args.hot_board or 0))
            display.print_success(f"热榜已保存：{result['count']} 条 -> {result['path']}")
        if args.search:
            display.print_info(f"搜索关键词：{args.search}")
            result = await search_and_dump(
                api_client,
                args.search,
                base_path,
                max_items=int(args.search_max or 50),
            )
            display.print_success(f"搜索结果已保存：{result['count']} 条 -> {result['path']}")


async def _run_serve_subcommand(args, config: ConfigLoader) -> None:
    """启动 REST API 服务模式（fastapi + uvicorn 为可选依赖）。"""
    try:
        from server.app import run_server
    except ImportError as exc:
        display.print_error(
            f"REST 服务模式需要安装可选依赖 fastapi + uvicorn："
            f"\n  pip install fastapi uvicorn\n原始错误：{exc}"
        )
        return

    display.print_info(f"启动 REST 服务：http://{args.serve_host}:{args.serve_port}")
    await run_server(config, host=args.serve_host, port=args.serve_port)


async def _dispatch_notifications(config: ConfigLoader, total_result: Any, url_count: int) -> None:
    notifier = build_notifier(config)
    if not notifier.enabled:
        return

    if total_result is None:
        title = "抖音下载器：全部失败"
        body = f"共处理 {url_count} 个链接，无成功结果"
        level = "failure"
    else:
        fail_or_partial = total_result.failed > 0 or total_result.success == 0
        level = "failure" if fail_or_partial else "success"
        title = "抖音下载完成" if level == "success" else "抖音下载部分失败"
        body = (
            f"链接 {url_count} / 总作品 {total_result.total} / "
            f"成功 {total_result.success} / 失败 {total_result.failed} / "
            f"跳过 {total_result.skipped}"
        )

    try:
        summary = await notifier.send(title=title, body=body, level=level)
        if summary:
            succ = sum(1 for ok in summary.values() if ok)
            logger.info(
                "Notification dispatched to %d provider(s), %d ok",
                len(summary),
                succ,
            )
    except Exception as exc:  # 通知失败不应影响主流程
        logger.warning("Notification dispatch error: %s", exc)


def main():
    parser = argparse.ArgumentParser(description="抖音作品清单抓取与单作品媒体下载工具")
    parser.add_argument("-u", "--url", help="Legacy single-work URL or aweme ID")
    parser.add_argument("-c", "--config", help="Config file path (default: config.yml)")
    parser.add_argument("-p", "--path", help="Save path")
    parser.add_argument("-t", "--thread", type=int, help="Thread count")
    parser.add_argument("--show-warnings", action="store_true", help="Show warning logs in console")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable verbose console logs")
    parser.add_argument(
        "--hot-board",
        type=int,
        nargs="?",
        const=0,
        default=None,
        metavar="N",
        help="拉取抖音热搜榜并导出 JSONL，可选上限 N（默认全部）",
    )
    parser.add_argument(
        "--search",
        type=str,
        default=None,
        metavar="KEYWORD",
        help="按关键词搜索作品并导出 JSONL",
    )
    parser.add_argument(
        "--search-max",
        type=int,
        default=50,
        help="--search 场景下最多拉取条数（默认 50）",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="以 REST API 服务模式运行（需要安装 fastapi + uvicorn）",
    )
    parser.add_argument("--serve-host", type=str, default="127.0.0.1", help="REST 服务监听地址")
    parser.add_argument("--serve-port", type=int, default=8000, help="REST 服务监听端口")
    try:
        from __init__ import __version__
    except ImportError:
        __version__ = "2.0.0"
    parser.add_argument("--version", action="version", version=__version__)

    commands = parser.add_subparsers(dest="command")
    commands.add_parser("status", help="验证本地登录态，不抓取也不下载")
    commands.add_parser("login", help="打开浏览器登录并把 Cookie 保存在本地")

    crawl_parser = commands.add_parser("crawl", help="按账号主页链接抓取完整作品清单")
    crawl_parser.add_argument("target", help="抖音账号主页链接")
    crawl_parser.add_argument(
        "--data-dir",
        default="data",
        help="清单输出根目录（默认 data）",
    )

    download_parser = commands.add_parser("download", help="下载一个作品")
    download_parser.add_argument("target", help="作品 ID、视频链接或图文链接")
    download_parser.add_argument(
        "--output",
        dest="single_output",
        help="媒体输出根目录（默认读取 config.yml）",
    )

    args = parser.parse_args()

    if args.verbose:
        set_console_log_level(logging.INFO)
    elif args.show_warnings:
        set_console_log_level(logging.WARNING)
    else:
        set_console_log_level(logging.ERROR)

    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        display.print_warning("\nDownload interrupted by user")
        sys.exit(0)
    except Exception as e:
        display.print_error(f"Fatal error: {e}")
        logger.exception("Fatal error occurred")
        sys.exit(1)


if __name__ == "__main__":
    main()
