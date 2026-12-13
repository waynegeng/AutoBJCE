"""Monitor the course video and use the visible xgplayer controls on a pause."""
from __future__ import annotations

import asyncio
import time

from playwright.async_api import TimeoutError as BrowserTimeout


STALL_SECONDS = 180
RETRY_SECONDS = 8
MAX_ATTEMPTS = 3

# The central xg-start hides after its animation. The bottom xg-icon button
# is a toggle, so only activate it after rechecking the video in the same
# browser turn. Never click through a modal or operate a second player.
_PLAYER = r"""action => {
    const host = document.getElementById('iv-course-play-video');
    const videos = (host || document).querySelectorAll('video');
    if (videos.length !== 1) return null;
    const video = videos[0];
    const root = host || video.closest('.xgplayer') || video.parentElement;
    const visible = el => {
        if (!el || !el.isConnected) return false;
        const box = el.getBoundingClientRect(), style = getComputedStyle(el);
        return box.width > 0 && box.height > 0 && style.visibility === 'visible' && style.opacity !== '0';
    };
    const autoStop = () => {
        const notice = document.getElementById('alert');
        return visible(notice) && /自动停止播放/.test(notice.textContent);
    };
    const blocked = () => Array.from(document.querySelectorAll(
        '.iv-index-window1,.ivu-modal-wrap,.ivu-modal-mask,dialog[open],[role=dialog],'
        + '[role=alertdialog],[aria-modal=true],input[placeholder*="验证码"]'
    )).some(visible);
    const read = () => ({
        ended: video.ended, paused: video.paused, position: video.currentTime,
        error: !!video.error, started: video.played.length > 0,
        auto: autoStop(), blocked: video.paused && blocked()
    });
    if (action === 'read' || action === 'confirm') {
        if (video.ended || video.error || video.paused) return read();
        // A series can replace the video in the site's own ended handler.
        return new Promise(resolve => {
            const finish = event => {
                clearTimeout(timer);
                video.removeEventListener('ended', finish, true);
                resolve(event ? {ended: true} : read());
            };
            const timer = setTimeout(finish, action === 'confirm' ? 500 : 3000);
            video.addEventListener('ended', finish, true);
        });
    }
    if (video.ended || video.error || blocked()) return null;
    if (action === 'dismiss') {
        const close = autoStop() && document.querySelector('#alert .uit-alert-close');
        if (!video.paused && visible(close)) close.click();
        return null;
    }
    if (!video.paused || video.seeking) return null;
    if (action === 'resume' ? !autoStop() : video.played.length > 0) return null;

    const bottom = 'xg-icon.xgplayer-play:not([data-state="play"])';
    const center = 'xg-start.xgplayer-start';
    const selectors = action === 'resume' ? [bottom, center] : [center, bottom];
    for (const selector of selectors) {
        const button = Array.from(root.querySelectorAll(selector)).find(visible);
        if (!button || button.matches('[disabled],[aria-disabled=true]')) continue;
        const rect = button.getBoundingClientRect();
        const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
        if (!hit || !button.contains(hit)) continue;
        button.click();
        return selector === bottom ? '左下角' : '中央';
    }
    const bar = root.querySelector(bottom);
    return host && bar && !bar.hidden && !visible(bar) && visible(video) ? 'hidden' : null;
}"""


async def _request_play(page, action, stopped):
    button = await page.evaluate(_PLAYER, action)
    if button == "hidden" and not stopped():
        # Some skins hide the control bar until the video is hovered.
        try:
            await page.locator("#iv-course-play-video video:visible").first.hover(timeout=1200)
        except BrowserTimeout:
            return None
        if not stopped():
            button = await page.evaluate(_PLAYER, action)
    return button if button in ("中央", "左下角") else None


async def monitor_playback(page, course_name, log, stopped):
    """Confirm actual playback progress, with bounded retries for each incident."""
    initial_url = page.url
    last_progress = time.monotonic()
    position = None
    started = False
    attempts = 0
    next_attempt = 0
    pending_position = None
    last_action = None
    last_reason = None
    log("监控播放状态中...")
    while not stopped():
        state = await page.evaluate(_PLAYER, "confirm" if pending_position is not None else "read")
        if stopped():
            return False
        if page.url != initial_url:
            log("已离开当前播放器，任务已停止。")
            return False
        now = time.monotonic()
        if state and state["ended"]:
            log(f"《{course_name}》播放结束。学习进度以网站记录为准。")
            await asyncio.sleep(1)
            return not stopped()
        if state and state["error"]:
            log("播放器报告视频加载失败，未确认课程播放完成。")
            return False
        if state and state["position"] != position:
            position = state["position"]
            last_progress = now
        if now - last_progress >= STALL_SECONDS:
            log("视频连续 3 分钟没有进展，请检查网络或网页提示。")
            return False
        if not state:
            await asyncio.sleep(1)
            continue

        started = started or state["started"] or not state["paused"]
        if not state["paused"]:
            if pending_position is not None and position > pending_position:
                if last_action == "resume":
                    log("已恢复播放，视频进度正在前进。")
                    await page.evaluate(_PLAYER, "dismiss")
                pending_position = None
            if pending_position is None:
                attempts = next_attempt = 0
                last_reason = None
            continue

        action = None
        if state["blocked"]:
            reason = "播放器有弹窗需要本人处理，请在浏览器中确认。"
        elif state["auto"]:
            action = "resume"
            reason = "检测到网页提示「自动停止播放」，正在尝试续播。"
        elif started:
            reason = "视频已暂停，请在播放器中点击播放继续。"
        else:
            action = "start"
            reason = "正在等待播放器开始播放。"
        if reason != last_reason:
            log(reason)
            last_reason = reason

        # A pause may arrive before the first progress sample of a new
        # chapter. Starting the chapter must not consume a resume attempt.
        if action and action != last_action:
            last_action = action
            attempts = next_attempt = 0
            pending_position = None
        if action and now >= next_attempt:
            if attempts == MAX_ATTEMPTS:
                log("未能确认播放进度，请在浏览器中手动继续。")
                next_attempt = float("inf")
            else:
                button = await _request_play(page, action, stopped)
                attempts += 1
                next_attempt = now + RETRY_SECONDS
                if button:
                    pending_position = position
                    log(f"已点击播放器{button}的播放按钮，正在确认进度（第 {attempts} 次）。")
                    continue
        await asyncio.sleep(1)
    return False
