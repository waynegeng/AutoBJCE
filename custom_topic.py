"""Parse a pasted BJCE course-list link."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlencode, urlsplit


def parse_topic_url(value: str) -> tuple[str, str]:
    """Return the canonical URL and its channel ID."""
    error = "请粘贴京网院专题课程列表的完整 HTTPS 链接（需含专题 id）。"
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
    if route != "/course/courseResources" or not separator:
        raise ValueError(error)
    params = parse_qs(query, keep_blank_values=True)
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
