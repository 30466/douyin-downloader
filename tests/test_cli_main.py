import importlib
from types import SimpleNamespace

import pytest

main_module = importlib.import_module("cli.main")


class _FakeCookieManager:
    def get_cookies(self):
        return {"msToken": "token-1"}


class _FakeAPIClient:
    def __init__(self, _cookies, proxy=None):
        self.proxy = proxy
        self.resolved_urls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def resolve_short_url(self, short_url: str):
        self.resolved_urls.append(short_url)
        return "https://www.douyin.com/video/7604129988555574538"


class _FakeDownloader:
    async def download(self, parsed):
        return SimpleNamespace(total=1, success=1, failed=0, skipped=0, parsed=parsed)


class _PreflightCookieManager:
    def __init__(self, cookies):
        self.cookies = dict(cookies)
        self.set_calls = []

    def get_cookies(self):
        return self.cookies

    def validate_cookies(self):
        required = {"ttwid", "odin_tt", "passport_csrf_token"}
        return required.issubset(self.cookies)

    def set_cookies(self, cookies):
        self.cookies = dict(cookies)
        self.set_calls.append(dict(cookies))


class _PreflightAPIClient:
    def __init__(self, _cookies, proxy=None):
        self.proxy = proxy

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def get_self_info(self):
        return {"nickname": "local"}


@pytest.mark.asyncio
async def test_login_preflight_uses_local_session_before_download(monkeypatch):
    config = main_module.ConfigLoader()
    cookies = {"ttwid": "t", "odin_tt": "o", "passport_csrf_token": "p"}
    cookie_manager = _PreflightCookieManager(cookies)
    monkeypatch.setattr(main_module, "DouyinAPIClient", _PreflightAPIClient)
    monkeypatch.setattr(main_module.display, "print_success", lambda _message: None)

    assert await main_module._ensure_login_before_download(config, cookie_manager) is True
    assert cookie_manager.set_calls == []


@pytest.mark.asyncio
async def test_login_preflight_relogs_before_crawling_when_cookie_is_invalid(monkeypatch):
    config = main_module.ConfigLoader()
    cookie_manager = _PreflightCookieManager({})
    fresh = {
        "ttwid": "t",
        "odin_tt": "o",
        "passport_csrf_token": "p",
        "sessionid": "s",
    }
    monkeypatch.setattr(main_module, "DouyinAPIClient", _PreflightAPIClient)
    monkeypatch.setattr(main_module, "can_interactive_login", lambda *, serve=False: True)
    monkeypatch.setattr(
        main_module,
        "interactive_relogin",
        lambda **_kwargs: _async_value(fresh),
    )
    monkeypatch.setattr(main_module.display, "print_warning", lambda _message: None)
    monkeypatch.setattr(main_module.display, "print_success", lambda _message: None)

    assert await main_module._ensure_login_before_download(config, cookie_manager) is True
    assert cookie_manager.cookies == fresh


async def _async_value(value):
    return value


@pytest.mark.asyncio
async def test_download_url_resolves_short_link_before_parsing(monkeypatch, tmp_path):
    config = main_module.ConfigLoader()
    config.update(path=str(tmp_path))

    parsed_inputs = []

    def _fake_parse(url: str):
        parsed_inputs.append(url)
        return {"type": "video", "aweme_id": "7604129988555574538"}

    fake_downloader = _FakeDownloader()

    monkeypatch.setattr(main_module, "DouyinAPIClient", _FakeAPIClient)
    monkeypatch.setattr(main_module.URLParser, "parse", _fake_parse)
    monkeypatch.setattr(
        main_module.DownloaderFactory,
        "create",
        lambda *_args, **_kwargs: fake_downloader,
    )

    result = await main_module.download_url(
        "https://v.douyin.com/short-link/",
        config,
        _FakeCookieManager(),
        database=None,
        progress_reporter=None,
    )

    assert result is not None
    assert result.success == 1
    assert parsed_inputs == ["https://www.douyin.com/video/7604129988555574538"]


@pytest.mark.asyncio
async def test_download_url_passes_proxy_to_api_client(monkeypatch, tmp_path):
    config = main_module.ConfigLoader()
    config.update(path=str(tmp_path), proxy="http://127.0.0.1:8899")

    captured = {}

    class _ProxyAPIClient(_FakeAPIClient):
        def __init__(self, cookies, proxy=None):
            captured["cookies"] = cookies
            captured["proxy"] = proxy
            super().__init__(cookies, proxy=proxy)

    monkeypatch.setattr(main_module, "DouyinAPIClient", _ProxyAPIClient)
    monkeypatch.setattr(
        main_module.URLParser,
        "parse",
        lambda _url: {"type": "video", "aweme_id": "7604129988555574538"},
    )
    monkeypatch.setattr(
        main_module.DownloaderFactory,
        "create",
        lambda *_args, **_kwargs: _FakeDownloader(),
    )

    result = await main_module.download_url(
        "https://www.douyin.com/video/7604129988555574538",
        config,
        _FakeCookieManager(),
        database=None,
        progress_reporter=None,
    )

    assert result is not None
    assert result.success == 1
    assert captured["proxy"] == "http://127.0.0.1:8899"


@pytest.mark.asyncio
async def test_single_work_download_rejects_user_profile_before_factory(monkeypatch, tmp_path):
    config = main_module.ConfigLoader()
    config.update(path=str(tmp_path))
    created = []
    errors = []

    monkeypatch.setattr(main_module, "DouyinAPIClient", _FakeAPIClient)
    monkeypatch.setattr(
        main_module.URLParser,
        "parse",
        lambda _url: {"type": "user", "sec_uid": "creator-sec-uid"},
    )
    monkeypatch.setattr(
        main_module.DownloaderFactory,
        "create",
        lambda *args, **kwargs: created.append((args, kwargs)),
    )
    monkeypatch.setattr(main_module.display, "print_error", errors.append)

    result = await main_module.download_url(
        "https://www.douyin.com/user/creator-sec-uid",
        config,
        _FakeCookieManager(),
        single_work_only=True,
    )

    assert result is None
    assert created == []
    assert errors == [
        "download 只接受一个作品 ID、视频链接或图文链接；账号主页请先使用 crawl 导出清单。"
    ]


def test_normalize_single_work_input_accepts_aweme_id():
    assert main_module._normalize_single_work_input(" 7604129988555574538 ") == (
        "https://www.douyin.com/video/7604129988555574538"
    )
    gallery_url = "https://www.douyin.com/note/7604129988555574538"
    assert main_module._normalize_single_work_input(gallery_url) == gallery_url


def test_crawl_rate_limit_caps_long_pagination_requests():
    assert main_module._crawl_rate_limit(2) == 0.25
    assert main_module._crawl_rate_limit(0.1) == 0.1
    assert main_module._crawl_rate_limit("invalid") == 0.25


@pytest.mark.asyncio
async def test_crawl_command_rejects_account_name(monkeypatch, tmp_path):
    config = main_module.ConfigLoader(None)
    config.update(path=str(tmp_path / "downloads"))
    errors = []
    monkeypatch.setattr(main_module, "DouyinAPIClient", _FakeAPIClient)
    monkeypatch.setattr(main_module.display, "print_error", errors.append)

    result = await main_module._run_user_crawl_command(
        "帽子小孩",
        config,
        _FakeCookieManager(),
        output_root=tmp_path / "data",
    )

    assert result is None
    assert errors == ["crawl 只接受抖音账号主页链接，不再支持账号名称或抖音号搜索。"]


@pytest.mark.asyncio
async def test_discovery_subcommand_passes_proxy_to_api_client(monkeypatch, tmp_path):
    """--hot-board / --search 与下载共用 DouyinAPIClient,同样必须透传代理。

    与桌面仓的同名测试有意分叉:本仓的 _run_discovery_subcommand 多一个
    cookie_manager 参数(重登录流程),直接注入 fake 即可。
    """
    config = main_module.ConfigLoader()
    config.update(path=str(tmp_path), proxy="http://127.0.0.1:8899")

    captured = {}

    class _ProxyAPIClient(_FakeAPIClient):
        def __init__(self, cookies, proxy=None):
            captured["proxy"] = proxy
            super().__init__(cookies, proxy=proxy)

    async def _fake_dump_hot_board(_api_client, base_path, limit=0):
        return {"count": 0, "path": str(base_path)}

    from core import discovery

    monkeypatch.setattr(main_module, "DouyinAPIClient", _ProxyAPIClient)
    monkeypatch.setattr(discovery, "dump_hot_board", _fake_dump_hot_board)

    args = SimpleNamespace(hot_board=0, search=None, search_max=None)
    await main_module._run_discovery_subcommand(args, config, _FakeCookieManager())

    assert captured["proxy"] == "http://127.0.0.1:8899"


@pytest.mark.asyncio
async def test_download_url_gates_lvdetail_before_building_a_downloader(monkeypatch, tmp_path):
    """放映厅版权影视：CLI 必须给出真实原因，而不是
    "No downloader found for type: lvdetail"。

    门禁要早于 DownloaderFactory.create —— 工厂对这个类型返回 None，
    真让它走到那一步，用户看到的就是一条毫无信息量的内部错误。
    """
    config = main_module.ConfigLoader()
    config.update(path=str(tmp_path))

    created = []
    errors = []

    monkeypatch.setattr(main_module, "DouyinAPIClient", _FakeAPIClient)
    monkeypatch.setattr(
        main_module.DownloaderFactory,
        "create",
        lambda *a, **kw: created.append(a) or None,
    )
    monkeypatch.setattr(main_module.display, "print_error", lambda msg: errors.append(msg))

    result = await main_module.download_url(
        "https://www.douyin.com/lvdetail/6828500371023856142",
        config,
        _FakeCookieManager(),
        database=None,
        progress_reporter=None,
    )

    assert result is None
    assert created == []
    assert errors == [main_module.UNSUPPORTED_URL_TYPE_DETAIL["lvdetail"]]
