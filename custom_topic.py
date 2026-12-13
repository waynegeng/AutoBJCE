"""Parse a pasted BJCE course-list link."""
from __future__ import annotations

import re
import math
from urllib.parse import parse_qs, urlencode, urlsplit


SITE_ORIGIN = "https://bjce.bjdj.gov.cn"
CLASS_ROUTE = "/class/class-detail"
COURSE_ROUTE = "/course/courseResources"
PLAYER_ROUTE = "/course/coursePlay"


def parse_topic_url(value: str) -> tuple[str, str]:
    """Return the canonical URL and its channel ID."""
    error = "请粘贴京网院专题课程列表（id）或班级详情（classID）的完整链接，不要粘贴单节视频链接。"
    value = value.strip()
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError(error)
    try:
        url = urlsplit(value)
    except ValueError as exc:
        raise ValueError(error) from exc
    if (url.scheme != "https" or url.netloc.lower() != "bjce.bjdj.gov.cn"
            or url.path != "/" or url.query):
        raise ValueError(error)
    route, separator, query = url.fragment.partition("?")
    if route not in (COURSE_ROUTE, CLASS_ROUTE) or not separator:
        raise ValueError(error)
    params = parse_qs(query, keep_blank_values=True)
    if route == CLASS_ROUTE:
        ids = params.get("classID", [])
        if len(ids) != 1 or not re.fullmatch(
            r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", ids[0]
        ):
            raise ValueError(error)
        return f"{SITE_ORIGIN}/#{CLASS_ROUTE}?{urlencode({'classID': ids[0]})}", ids[0]
    ids = params.get("id", [])
    indexes = params.get("activedIndex", [])
    if len(ids) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", ids[0]):
        raise ValueError(error)
    if indexes and (len(indexes) != 1 or not re.fullmatch(r"[0-9]{1,8}", indexes[0])):
        raise ValueError(error)
    pairs = [("id", ids[0])]
    if indexes:
        pairs.insert(0, ("activedIndex", indexes[0]))
    return "https://bjce.bjdj.gov.cn/#/course/courseResources?" + urlencode(pairs), ids[0]


def is_class_url(url: str) -> bool:
    return url.startswith(f"{SITE_ORIGIN}/#{CLASS_ROUTE}?")


def is_course_player(url: str, *, class_id: str | None = None, course_id: str | None = None) -> bool:
    """Accept one identified player on BJCE. Never inspect or return its ticket."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    route, _, query = parts.fragment.partition("?")
    params = parse_qs(query, keep_blank_values=True)
    ids = params.get("courseID", [])
    return (parts.scheme == "https" and parts.netloc == "bjce.bjdj.gov.cn"
            and parts.path == "/" and not parts.query and route == PLAYER_ROUTE
            and len(ids) == 1 and bool(ids[0].strip())
            and (course_id is None or ids == [course_id])
            and (class_id is None or params.get("classID") == [class_id]))


def is_class_player(url: str, class_id: str) -> bool:
    return is_course_player(url, class_id=class_id)


def parse_topic_hours(value) -> float | None:
    """Optional elapsed wall-clock limit; it is not a platform credit target."""
    if value is None or not str(value).strip():
        return None
    try:
        hours = float(value)
    except (ValueError, TypeError):
        hours = 0
    if not math.isfinite(hours) or not 1 <= hours * 3600 <= 168 * 3600:
        raise ValueError("专题运行上限须在 1 秒至 168 小时之间（例如 1.5 小时）。")
    return hours
