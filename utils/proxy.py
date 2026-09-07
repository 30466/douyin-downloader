"""Resolve an effective proxy without persisting machine-specific settings."""

from typing import Mapping, Optional
from urllib.parse import urlsplit
from urllib.request import getproxies


def resolve_effective_proxy(
    configured: object,
    *,
    system_proxies: Optional[Mapping[str, str]] = None,
) -> str:
    """Prefer explicit config, then the current OS/environment HTTPS proxy."""

    explicit = str(configured or "").strip()
    if explicit:
        return explicit

    proxies = dict(system_proxies) if system_proxies is not None else getproxies()
    for key in ("https", "http", "all"):
        candidate = str(proxies.get(key) or "").strip()
        if not candidate:
            continue
        if "://" not in candidate:
            candidate = f"http://{candidate}"
        parsed = urlsplit(candidate)
        if parsed.scheme and parsed.hostname:
            return candidate
    return ""
