import csv
import json
from datetime import datetime

import pytest

from config import ConfigLoader
from core.user_crawler import UserCrawler, export_crawl_result


class _FakeStrategy:
    def __init__(self, items):
        self.items = items
        self.calls = []

    async def collect_items(self, sec_uid, user_info):
        self.calls.append((sec_uid, user_info))
        return self.items


class _FakeCollector:
    def __init__(self, items, *, reported_count=1):
        self.config = ConfigLoader(None)
        self.strategy = _FakeStrategy(items)
        self.reported_count = reported_count
        self.download_calls = 0

    async def _resolve_self_alias(self, sec_uid, modes):
        assert modes == ["post"]
        return sec_uid

    async def _resolve_user_info_logged(self, sec_uid, modes):
        assert modes == ["post"]
        return {
            "nickname": "谭思慧在这",
            "uid": "uid-1",
            "sec_uid": sec_uid,
            "unique_id": "tansihui",
            "short_id": "123456",
            "signature": "账号简介",
            "aweme_count": self.reported_count,
        }

    def _get_mode_strategy(self, mode):
        assert mode == "post"
        return self.strategy

    @staticmethod
    def _detect_media_type(item):
        return "gallery" if item.get("images") else "video"

    @staticmethod
    def _is_pinned_aweme(item):
        return bool(item.get("is_top"))

    @staticmethod
    def _iter_gallery_items(item):
        return item.get("images") or []

    @staticmethod
    def _extract_tags(_item):
        return ["谭思慧", "舞蹈"]

    async def download(self, _parsed):
        self.download_calls += 1
        raise AssertionError("crawl 阶段不得调用媒体下载")


def _sample_item():
    return {
        "aweme_id": "7600000000000000001",
        "item_title": "新年舞台",
        "desc": "和 @CGT48 一起跳舞 #谭思慧",
        "create_time": 1767225600,
        "is_top": 1,
        "author": {
            "nickname": "谭思慧在这",
            "uid": "uid-1",
            "sec_uid": "sec-uid-1",
        },
        "text_extra": [
            {"at_user_nickname": "CGT48", "sec_uid": "mentioned-secret-id"},
        ],
        "statistics": {
            "play_count": 100,
            "digg_count": 20,
            "comment_count": 3,
            "share_count": 4,
            "collect_count": 5,
        },
        "video": {
            "duration": 12345,
            "width": 1920,
            "height": 1080,
            "play_addr": {
                "url_list": ["https://temporary-cdn.example/video?token=do-not-export"]
            },
        },
        "cookie": "sessionid=do-not-export",
    }


@pytest.mark.asyncio
async def test_crawl_projects_filterable_metadata_without_downloading_or_transient_urls():
    collector = _FakeCollector([_sample_item()])
    crawler = UserCrawler(collector)

    result = await crawler.crawl(
        {
            "type": "user",
            "sec_uid": "sec-uid-1",
            "original_url": "https://www.douyin.com/user/sec-uid-1",
        }
    )

    assert collector.download_calls == 0
    assert collector.strategy.calls[0][0] == "sec-uid-1"
    assert collector.config.get("number")["post"] == 0
    assert collector.config.get("crawl_full_list") is True
    assert collector.config.get("crawl_browser_first") is False
    assert collector.config.get("start_time") == ""
    assert collector.config.get("end_time") == ""
    assert result["crawl"] == {
        "mode": "post",
        "requested_all": True,
        "completed": True,
        "profile_reported_count": 1,
        "exported_count": 1,
        "profile_count_matches": True,
        "profile_count_delta": 0,
    }

    work = result["works"]["7600000000000000001"]
    assert work["title"] == "新年舞台"
    assert work["description"] == "和 @CGT48 一起跳舞 #谭思慧"
    assert work["tags"] == ["谭思慧", "舞蹈"]
    assert work["mentions"] == ["CGT48", "mentioned-secret-id"]
    assert work["author"]["nickname"] == "谭思慧在这"
    assert work["co_creators"] == []
    assert work["statistics"]["play"] == 100
    assert work["media"] == {
        "image_count": 0,
        "duration_ms": 12345,
        "width": 1920,
        "height": 1080,
    }
    assert datetime.fromisoformat(work["published_at"]).utcoffset().total_seconds() == 8 * 3600

    serialized = json.dumps(result, ensure_ascii=False)
    assert "sessionid=" not in serialized
    assert "temporary-cdn.example" not in serialized
    assert "token=do-not-export" not in serialized


@pytest.mark.asyncio
async def test_crawl_keeps_profile_count_as_non_authoritative_comparison():
    collector = _FakeCollector([_sample_item()], reported_count=2)

    result = await UserCrawler(collector).crawl(
        {"type": "user", "sec_uid": "sec-uid-1"}
    )

    assert result["crawl"]["requested_all"] is True
    assert result["crawl"]["completed"] is True
    assert result["crawl"]["profile_count_matches"] is False
    assert result["crawl"]["profile_count_delta"] == -1


@pytest.mark.asyncio
async def test_export_crawl_result_writes_json_and_standard_csv(tmp_path):
    collector = _FakeCollector([_sample_item()])
    result = await UserCrawler(collector).crawl(
        {"type": "user", "sec_uid": "sec-uid-1"}
    )

    paths = await export_crawl_result(result, tmp_path / "data")

    assert paths.count == 1
    assert paths.json_path.parent == tmp_path / "data" / "谭思慧在这"
    assert paths.json_path.stem.startswith("sec-uid-1_")
    assert paths.csv_path.stem == paths.json_path.stem
    saved = json.loads(paths.json_path.read_text(encoding="utf-8"))
    assert saved["works"]["7600000000000000001"]["selected"] is True

    with paths.csv_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["aweme_id"] == "7600000000000000001"
    assert rows[0]["selected"] == "true"
    assert json.loads(rows[0]["tags"]) == ["谭思慧", "舞蹈"]
    assert rows[0]["author_name"] == "谭思慧在这"
    assert rows[0]["author_sec_uid"] == "sec-uid-1"
    assert json.loads(rows[0]["co_creators"]) == []


@pytest.mark.asyncio
async def test_crawl_preserves_all_explicit_co_creators():
    item = _sample_item()
    item["author"] = {
        "nickname": "CGT48",
        "uid": "cgt-uid",
        "sec_uid": "cgt-sec-uid",
    }
    item["cooperation_info"] = {
        "co_creators": [
            {
                "nickname": "谭思慧在这",
                "uid": "uid-1",
                "sec_uid": "sec-uid-1",
                "role_id": 13,
                "role_title": "出镜",
                "invite_status": 1,
                "index": 0,
            },
            {
                "nickname": "另一位共创者",
                "uid": "co-uid",
                "sec_uid": "co-sec-uid",
                "role_id": 14,
                "role_title": "策划",
                "invite_status": 1,
                "index": 1,
            },
        ]
    }
    item["relation_label"] = {
        "user_list": [
            {"nickname": "推荐用户", "uid": "recommend-uid", "sec_uid": "recommend-sec"}
        ]
    }

    result = await UserCrawler(_FakeCollector([item])).crawl(
        {"type": "user", "sec_uid": "sec-uid-1"}
    )
    work = result["works"]["7600000000000000001"]

    assert work["author"]["nickname"] == "CGT48"
    assert [(creator["nickname"], creator["role_title"]) for creator in work["co_creators"]] == [
        ("谭思慧在这", "出镜"),
        ("另一位共创者", "策划"),
    ]
    assert all(creator["nickname"] != "推荐用户" for creator in work["co_creators"])


@pytest.mark.asyncio
async def test_repeated_exports_preserve_previous_snapshot(tmp_path):
    result = {"account": {"nickname": "creator", "sec_uid": "sec-1"}, "works": {}}
    first = await export_crawl_result(result, tmp_path)
    original = first.json_path.read_bytes(), first.csv_path.read_bytes()
    second = await export_crawl_result(result, tmp_path)
    assert first.json_path != second.json_path
    assert (first.json_path.read_bytes(), first.csv_path.read_bytes()) == original
    saved = json.loads(second.json_path.read_text(encoding="utf-8"))
    from datetime import datetime
    stamp = datetime.fromisoformat(saved["generated_at"]).strftime("%Y%m%d_%H%M%S_%f")[:-3]
    assert second.json_path.stem.startswith(f"sec-1_{stamp}")


def test_snapshot_name_collision_preserves_existing_files(tmp_path):
    from datetime import datetime

    from core.user_crawler import BEIJING_TZ, _reserve_snapshot_paths
    saved_at = datetime(2026, 10, 23, 0, 1, 2, 3000, tzinfo=BEIJING_TZ)
    existing = tmp_path / "123_20261023_000102_003.csv"
    existing.write_text("old CSV")
    first = _reserve_snapshot_paths(tmp_path, "123", saved_at)
    first[0].write_text("old JSON")
    second = _reserve_snapshot_paths(tmp_path, "123", saved_at)
    assert first[0].stem == "123_20261023_000102_003_1"
    assert second[0].stem == "123_20261023_000102_003_2"
    assert existing.read_text() == "old CSV"
    assert first[0].read_text() == "old JSON"
