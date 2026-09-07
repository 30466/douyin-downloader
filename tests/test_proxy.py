from utils.proxy import resolve_effective_proxy


def test_explicit_proxy_takes_precedence_over_system_proxy():
    assert resolve_effective_proxy(
        "http://explicit.example:8080",
        system_proxies={"https": "http://system.example:7890"},
    ) == "http://explicit.example:8080"


def test_empty_config_uses_system_https_proxy_without_persisting_it():
    assert resolve_effective_proxy(
        "",
        system_proxies={"https": "127.0.0.1:7897"},
    ) == "http://127.0.0.1:7897"


def test_empty_config_and_no_system_proxy_uses_direct_connection():
    assert resolve_effective_proxy("", system_proxies={}) == ""
