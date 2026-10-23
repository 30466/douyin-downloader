from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

import aiofiles

from core.user_downloader import UserDownloader
from utils.validators import sanitize_filename

BEIJING_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")


@dataclass(frozen=True)
class CrawlExportPaths:
    json_path: Path
    csv_path: Path
    count: int


class UserCrawler:
    """Collect a creator's stable work metadata without downloading media."""

    def __init__(self, collector: UserDownloader):
        self.collector = collector

    async def crawl(self, parsed_url: Dict[str, Any]) -> Dict[str, Any]:
        if parsed_url.get("type") != "user":
            raise ValueError("抓取阶段只接受抖音账号主页链接")

        sec_uid = str(parsed_url.get("sec_uid") or "").strip()
        if not sec_uid:
            raise ValueError("无法从账号主页链接解析 sec_uid")

        self._configure_full_post_crawl()
        modes = ["post"]
        sec_uid = await self.collector._resolve_self_alias(sec_uid, modes)
        user_info = await self.collector._resolve_user_info_logged(sec_uid, modes)
        strategy = self.collector._get_mode_strategy("post")
        if strategy is None:
            raise RuntimeError("post 作品列表抓取策略不可用")

        items = await strategy.collect_items(sec_uid, user_info)
        works: Dict[str, Dict[str, Any]] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            aweme_id = str(item.get("aweme_id") or "").strip()
            if not aweme_id or aweme_id in works:
                continue
            works[aweme_id] = self._project_work(item)

        reported_count = self._positive_int(user_info.get("aweme_count"))
        completed = bool(getattr(strategy, "last_collection_complete", True))
        count_matches_profile = reported_count == 0 or len(works) == reported_count
        generated_at = datetime.now(BEIJING_TZ).isoformat(timespec="seconds")
        return {
            "schema_version": 2,
            "platform": "douyin",
            "generated_at": generated_at,
            "timezone": "Asia/Shanghai",
            "source_url": str(parsed_url.get("original_url") or ""),
            "account": self._project_account(user_info, fallback_sec_uid=sec_uid),
            "crawl": {
                "mode": "post",
                "requested_all": True,
                "completed": completed,
                "profile_reported_count": reported_count,
                "exported_count": len(works),
                "profile_count_matches": count_matches_profile,
                "profile_count_delta": len(works) - reported_count if reported_count else 0,
            },
            "works": works,
        }

    def _configure_full_post_crawl(self) -> None:
        number = dict(self.collector.config.get("number", {}) or {})
        number["post"] = 0
        self.collector.config.update(
            mode=["post"],
            number=number,
            crawl_full_list=True,
            crawl_browser_first=False,
            start_time="",
            end_time="",
            media_types=["video", "gallery"],
            download_pinned=True,
        )

    def _project_work(self, item: Dict[str, Any]) -> Dict[str, Any]:
        aweme_id = str(item.get("aweme_id") or "")
        media_type = self.collector._detect_media_type(item)
        path_kind = "note" if media_type == "gallery" else "video"
        create_time = self._positive_int(item.get("create_time"))
        published_at = (
            datetime.fromtimestamp(create_time, BEIJING_TZ).isoformat(timespec="seconds")
            if create_time
            else ""
        )
        description = str(item.get("desc") or "")
        title = str(item.get("item_title") or description or f"作品 {aweme_id}")
        statistics = item.get("statistics") if isinstance(item.get("statistics"), dict) else {}
        video = item.get("video") if isinstance(item.get("video"), dict) else {}
        images = self.collector._iter_gallery_items(item)
        author = item.get("author") if isinstance(item.get("author"), dict) else {}
        co_creators = self._project_co_creators(item)

        return {
            "selected": True,
            "aweme_id": aweme_id,
            "url": f"https://www.douyin.com/{path_kind}/{aweme_id}",
            "title": title,
            "description": description,
            "create_time": create_time,
            "published_at": published_at,
            "media_type": media_type,
            "is_pinned": self.collector._is_pinned_aweme(item),
            "author": {
                "nickname": str(author.get("nickname") or ""),
                "uid": str(author.get("uid") or ""),
                "sec_uid": str(author.get("sec_uid") or ""),
            },
            "co_creators": co_creators,
            "tags": self.collector._extract_tags(item),
            "mentions": self._extract_mentions(item),
            "statistics": {
                "play": self._positive_int(statistics.get("play_count")),
                "like": self._positive_int(statistics.get("digg_count")),
                "comment": self._positive_int(statistics.get("comment_count")),
                "share": self._positive_int(statistics.get("share_count")),
                "collect": self._positive_int(statistics.get("collect_count")),
            },
            "media": {
                "image_count": len(images),
                "duration_ms": self._positive_int(video.get("duration")),
                "width": self._positive_int(video.get("width")),
                "height": self._positive_int(video.get("height")),
            },
        }

    @classmethod
    def _project_co_creators(cls, item: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Return the explicit, potentially multi-user Douyin co-creator list."""

        cooperation = item.get("cooperation_info")
        if not isinstance(cooperation, dict):
            return []
        values = cooperation.get("co_creators")
        if not isinstance(values, list):
            return []

        projected: List[Dict[str, Any]] = []
        seen = set()
        for value in values:
            if not isinstance(value, dict):
                continue
            creator = {
                "nickname": str(value.get("nickname") or ""),
                "uid": str(value.get("uid") or value.get("user_id") or ""),
                "sec_uid": str(value.get("sec_uid") or value.get("sec_user_id") or ""),
                "role_id": cls._positive_int(value.get("role_id")),
                "role_title": str(value.get("role_title") or ""),
                "invite_status": cls._positive_int(value.get("invite_status")),
                "index": cls._positive_int(value.get("index")),
            }
            key = creator["sec_uid"] or creator["uid"] or creator["nickname"]
            if not key or key in seen:
                continue
            seen.add(key)
            projected.append(creator)
        return projected

    @staticmethod
    def _project_account(user_info: Dict[str, Any], *, fallback_sec_uid: str) -> Dict[str, Any]:
        return {
            "nickname": str(user_info.get("nickname") or "unknown"),
            "uid": str(user_info.get("uid") or ""),
            "sec_uid": str(user_info.get("sec_uid") or fallback_sec_uid),
            "short_id": str(user_info.get("short_id") or ""),
            "unique_id": str(user_info.get("unique_id") or ""),
            "signature": str(user_info.get("signature") or ""),
        }

    @staticmethod
    def _extract_mentions(item: Dict[str, Any]) -> List[str]:
        mentions: List[str] = []

        def append(value: Any) -> None:
            text = str(value or "").strip().lstrip("@")
            if text and text not in mentions:
                mentions.append(text)

        for extra in item.get("text_extra") or []:
            if not isinstance(extra, dict):
                continue
            for key in ("user_unique_id", "at_user_nickname", "nickname", "sec_uid"):
                append(extra.get(key))

        description = str(item.get("desc") or "")
        for match in re.findall(r"@([^@\s#，。！？,:：;；]+)", description):
            append(match)
        return mentions

    @staticmethod
    def _positive_int(value: Any) -> int:
        try:
            number = int(value or 0)
        except (TypeError, ValueError):
            return 0
        return max(0, number)


def _reserve_snapshot_paths(output_dir: Path, account_id: str, saved_at: datetime):
    stamp = saved_at.strftime("%Y%m%d_%H%M%S_") + f"{saved_at.microsecond // 1000:03d}"
    index = 0
    while True:
        stem = f"{account_id}_{stamp}" + (f"_{index}" if index else "")
        json_path = output_dir / f"{stem}.json"
        csv_path = output_dir / f"{stem}.csv"
        index += 1
        try:
            with json_path.open("x", encoding="utf-8"):
                pass
        except FileExistsError:
            continue
        try:
            with csv_path.open("x", encoding="utf-8"):
                pass
        except FileExistsError:
            json_path.unlink()
            continue
        except OSError:
            json_path.unlink()
            raise
        return json_path, csv_path


async def export_crawl_result(
    result: Dict[str, Any], output_root: Path
) -> CrawlExportPaths:
    account = result.get("account") if isinstance(result.get("account"), dict) else {}
    nickname = sanitize_filename(str(account.get("nickname") or "unknown"))
    sec_uid = sanitize_filename(str(account.get("sec_uid") or "unknown"), max_length=160)
    output_dir = output_root / nickname
    await asyncio.to_thread(output_dir.mkdir, parents=True, exist_ok=True)

    saved_at = datetime.now(BEIJING_TZ)
    json_path, csv_path = await asyncio.to_thread(
        _reserve_snapshot_paths, output_dir, sec_uid, saved_at
    )
    result = {**result, "generated_at": saved_at.isoformat(timespec="milliseconds")}
    works = result.get("works") if isinstance(result.get("works"), dict) else {}

    json_text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    csv_text = _build_csv_text(works)
    await _atomic_write_text(json_path, json_text)
    await _atomic_write_text(csv_path, csv_text)
    return CrawlExportPaths(json_path=json_path, csv_path=csv_path, count=len(works))


def _build_csv_text(works: Dict[str, Any]) -> str:
    columns = [
        "selected",
        "aweme_id",
        "url",
        "title",
        "description",
        "published_at",
        "create_time",
        "media_type",
        "is_pinned",
        "author_name",
        "author_sec_uid",
        "co_creators",
        "tags",
        "mentions",
        "play_count",
        "like_count",
        "comment_count",
        "share_count",
        "collect_count",
        "image_count",
        "duration_ms",
        "width",
        "height",
    ]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    for work in works.values():
        if not isinstance(work, dict):
            continue
        statistics = work.get("statistics") if isinstance(work.get("statistics"), dict) else {}
        media = work.get("media") if isinstance(work.get("media"), dict) else {}
        author = work.get("author") if isinstance(work.get("author"), dict) else {}
        writer.writerow(
            {
                "selected": "true" if work.get("selected", True) else "false",
                "aweme_id": work.get("aweme_id", ""),
                "url": work.get("url", ""),
                "title": work.get("title", ""),
                "description": work.get("description", ""),
                "published_at": work.get("published_at", ""),
                "create_time": work.get("create_time", 0),
                "media_type": work.get("media_type", ""),
                "is_pinned": "true" if work.get("is_pinned") else "false",
                "author_name": author.get("nickname", ""),
                "author_sec_uid": author.get("sec_uid", ""),
                "co_creators": json.dumps(work.get("co_creators") or [], ensure_ascii=False),
                "tags": json.dumps(work.get("tags") or [], ensure_ascii=False),
                "mentions": json.dumps(work.get("mentions") or [], ensure_ascii=False),
                "play_count": statistics.get("play", 0),
                "like_count": statistics.get("like", 0),
                "comment_count": statistics.get("comment", 0),
                "share_count": statistics.get("share", 0),
                "collect_count": statistics.get("collect", 0),
                "image_count": media.get("image_count", 0),
                "duration_ms": media.get("duration_ms", 0),
                "width": media.get("width", 0),
                "height": media.get("height", 0),
            }
        )
    return buffer.getvalue()


async def _atomic_write_text(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    async with aiofiles.open(temporary, "w", encoding="utf-8", newline="") as handle:
        await handle.write(text)
    await asyncio.to_thread(os.replace, temporary, path)
