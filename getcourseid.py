"""Read BJCE's normal course-list response in the user's browser."""
from __future__ import annotations

import math
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import TimeoutError as BrowserTimeout

from custom_topic import SITE_ORIGIN


_LIST_URL = SITE_ORIGIN + "/api-course/portal/open/usercourse/listCourse"
ROWS = ".iv-template-every > ul > li"
_NEXT = ".iv-classList-footer .iv-page-next:not(.iv-not-select):visible"


class CourseListError(Exception):
    """The portal did not provide a usable list. This does not mean it ran out of courses."""


def parse_courses(payload):
    if not isinstance(payload, dict) or str(payload.get("code", 2000)) not in ("2000", "0", "200"):
        raise CourseListError("专题课程请求未成功，请核对登录状态和专题权限。")
    rows = payload.get("data")
    if payload.get("success") is False or not isinstance(rows, list):
        raise CourseListError("未能读取专题课程列表，请检查网页提示。")
    result = []
    for index, row in enumerate(rows):
        if (not isinstance(row, dict) or not row.get("courseID")
                or not isinstance(row.get("courseName"), str) or not row["courseName"].strip()):
            raise CourseListError("专题课程信息不完整，已停止以避免误选课程。")
        user_course = row.get("userCourse") or {}
        if not isinstance(user_course, dict):
            raise CourseListError("专题学习记录格式异常，请检查网页。")
        progress = row.get("learningProgress")
        if progress is None:
            progress = user_course.get("learningProgress")
        try:
            progress = float(progress or 0)
        except (ValueError, TypeError) as exc:
            raise CourseListError("无法读取专题课程进度。") from exc
        if not math.isfinite(progress) or not 0 <= progress <= 1:
            raise CourseListError("专题课程进度格式异常，请检查网页。")
        passed = str(row.get("passState", user_course.get("passState"))) == "1"
        if progress >= 1 or passed:
            continue
        result.append({
            "index": index, "id": str(row["courseID"]), "name": row["courseName"].strip(),
            "progress": progress, "setType": row.get("setType"),
        })
    return result


def _for_page(response, channel_id, number):
    url = response.url
    if response.request.method != "GET" or not url.startswith(_LIST_URL + "?"):
        return False
    params = parse_qs(urlsplit(url).query, keep_blank_values=True)
    return (params.get("searchCategoryID") == [channel_id]
            and params.get("currentPage") == [str(number)])


class TopicCatalog:
    """Follow the site's own controls. No copying cookies or constructing a second client."""

    def __init__(self, page, channel_id):
        self.page = page
        self.channel_id = channel_id
        self.number = 0
        self.courses = []
        self.seen = set()
        self.has_rows = False

    async def _read(self, button):
        number = self.number + 1
        async with self.page.expect_response(
            lambda r: _for_page(r, self.channel_id, number), timeout=20000
        ) as pending:
            await button.click(timeout=5000)
        response = await pending.value
        if response.status in (401, 403):
            raise CourseListError("登录失效或无权查看该专题，请重新登录或核对账号。")
        if not response.ok:
            raise ConnectionError(f"课程列表请求失败（HTTP {response.status}）。")
        try:
            payload = await response.json()
        except ValueError as exc:
            raise CourseListError("课程列表返回格式异常，请检查登录状态。") from exc
        courses = parse_courses(payload)
        rows = payload["data"]
        signature = tuple(str(row["courseID"]) for row in rows)
        if signature in self.seen:
            raise CourseListError("专题翻页后课程没有变化，已停止以避免重复播放。")
        self.seen.add(signature)
        if rows:
            # Images load asynchronously. The old cards can outlive the response.
            try:
                ready = await self.page.wait_for_function(
                    """({selector, titles}) => {
                        const rows = Array.from(document.querySelectorAll(selector));
                        return rows.length === titles.length && rows.every((row, i) => {
                            const title = row.querySelector('.iv-zhezhao-courseName');
                            return title && !row.querySelector('.iv-bao') &&
                                   title.textContent.trim() === titles[i];
                        });
                    }""",
                    arg={"selector": ROWS, "titles": [r["courseName"].strip() for r in rows]},
                    timeout=12000,
                )
                await ready.dispose()
            except BrowserTimeout as exc:
                raise CourseListError("专题列表与网页显示不一致，请检查是否选中了「全部课程」。") from exc
        self.number = number
        self.courses = courses
        self.has_rows = bool(rows)

    async def available(self, attempted):
        if not self.number:
            # On mount the site loads both packages and courses. Whichever
            # response finishes last wins. Explicitly select the course view.
            dropdown = self.page.locator(".iv-other-title-sel .ivu-select-selection:visible").first
            try:
                await dropdown.click(timeout=15000)
            except BrowserTimeout as exc:
                raise CourseListError("未找到专题筛选框，请确认账号已登录并检查专题页面。") from exc
            option = self.page.locator(
                '.iv-other-title-sel .ivu-select-dropdown-list li:visible:text-is("全部课程")'
            ).first
            await self._read(option)
        while True:
            available = [c for c in self.courses if c["id"] not in attempted]
            if available or not self.has_rows:
                return available
            button = self.page.locator(_NEXT).first
            if not await button.count():
                return []
            await self._read(button)
