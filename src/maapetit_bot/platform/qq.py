"""QQ 开放平台接入（C2C 私聊）。

- WebSocket 长连接与事件分发交给官方 ``botpy``；
- 富媒体（截图/图表）走官方 REST：``/v2/users/{openid}/files`` 上传后以
  ``msg_type=7`` 发送，避免需要公网 URL；
- 主动推送（告警、日报）不带 ``msg_id``，受平台主动消息频次限制；
- 断线由监督循环按指数退避重连（上限 5 分钟）。
"""

from __future__ import annotations

import asyncio
import base64
import json
import random
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from .. import settings, util
from ..core.notifications import DeliveryResult
from .image_policy import Attempt, deliver_image

try:
    import aiohttp
except Exception:  # pragma: no cover
    aiohttp = None  # type: ignore[assignment]

try:
    import botpy
    from botpy import Intents
    from botpy.message import C2CMessage
except Exception:  # pragma: no cover - 未安装时退化为 mock
    botpy = None  # type: ignore[assignment]
    Intents = None  # type: ignore[assignment]
    C2CMessage = None  # type: ignore[assignment]

MAX_CHUNK = 1200
_GLOBAL_SEEN: dict[str, float] = {}
_GLOBAL_SEEN_LOCK = threading.Lock()


def _already_seen(msg_id: str) -> bool:
    """进程级消息去重：多个客户端/重连期间同一个 msg_id 只处理一次。"""
    if not msg_id:
        return False
    now = time.monotonic()
    with _GLOBAL_SEEN_LOCK:
        if msg_id in _GLOBAL_SEEN:
            return True
        _GLOBAL_SEEN[msg_id] = now
        if len(_GLOBAL_SEEN) > 1000:
            for key, ts in list(_GLOBAL_SEEN.items()):
                if now - ts > 600:
                    _GLOBAL_SEEN.pop(key, None)
    return False
MAX_CHUNKS = 4
API_BASE = "https://api.sgroup.qq.com"
TOKEN_URL = "https://bots.qq.com/app/getAppAccessToken"


@dataclass
class QQStatus:
    connected: bool = False
    mode: str = "idle"  # idle | botpy | mock | error
    since: datetime | None = None
    reconnects: int = 0
    last_error: str = ""
    denied_count: int = 0
    pending_openids: list[str] = field(default_factory=list)
    sent: int = 0
    failed: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "mode": self.mode,
            "since": self.since.strftime("%Y-%m-%d %H:%M:%S") if self.since else None,
            "reconnects": self.reconnects,
            "last_error": self.last_error,
            "denied_count": self.denied_count,
            "pending_openids": self.pending_openids[-5:],
            "sent": self.sent,
            "failed": self.failed,
        }


class AccessTokenManager:
    """自管 access_token，用于富媒体上传（botpy 不暴露其 token）。"""

    def __init__(self, appid: str, secret: str) -> None:
        self.appid = appid
        self.secret = secret
        self._token = ""
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def get(self) -> str:
        if aiohttp is None:
            return ""
        async with self._lock:
            if self._token and time.monotonic() < self._expires_at - 60:
                return self._token
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
                    async with session.post(TOKEN_URL, json={"appId": self.appid, "clientSecret": self.secret}) as resp:
                        data = await resp.json(content_type=None)
            except Exception:
                return ""
            token = str(data.get("access_token") or "")
            expires_in = int(data.get("expires_in") or 7200)
            if token:
                self._token = token
                self._expires_at = time.monotonic() + expires_in
            return self._token

    def invalidate(self) -> None:
        self._token = ""
        self._expires_at = 0.0


def chunk_text(text: str, limit: int = MAX_CHUNK, max_parts: int = MAX_CHUNKS) -> tuple[list[str], bool]:
    """按段落/长度分片；超出上限时返回截断标记。"""
    text = (text or "").strip()
    if not text:
        return [], False
    if len(text) <= limit:
        return [text], False
    parts: list[str] = []
    remaining = text
    while remaining and len(parts) < max_parts:
        if len(remaining) <= limit:
            parts.append(remaining)
            remaining = ""
            break
        cut = remaining.rfind("\n", 0, limit)
        if cut < limit * 0.5:
            cut = limit
        parts.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    truncated = bool(remaining)
    if truncated:
        parts[-1] += "\n…（内容过长已截断，可在控制台查看完整内容）"
    return parts, truncated


class QQService:
    """QQ 私聊网关：白名单、指令分发、分片、主动推送、重连。"""

    def __init__(
        self,
        config_provider: Callable[[], settings.Config],
        handle_text: Callable[[str, str], Awaitable[Any]],
        logger,
        mock: bool = False,
        on_pair: Callable[[str], bool] | None = None,
    ) -> None:
        self.config = config_provider
        self.handle_text = handle_text
        self.log = logger
        self.force_mock = mock
        self.on_pair = on_pair
        self.status = QQStatus()
        self._client = None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._backoff = 5
        self._session: aiohttp.ClientSession | None = None
        self._tokens: AccessTokenManager | None = None
        self._seen_msgs: dict[str, float] = {}
        self._openids_seen: set[str] = set()
        self._outbox = settings.data_dir() / "logs" / "mock-outbox.log"
        self._pending_file = settings.data_dir() / "pending_openids.json"
        self._load_pending()

    # -- 生命周期
    async def start(self) -> None:
        cfg = self.config()
        if self.force_mock or not cfg.qq.configured or not cfg.qq.enabled:
            self.status.mode = "mock"
            self.status.connected = True
            self.status.since = util.now_local()
            reason = "未配置 AppID/Secret" if not cfg.qq.configured else ("已在设置中关闭" if not cfg.qq.enabled else "强制 mock")
            self.log.info("QQ 以本地 mock 模式运行（%s）", reason)
            return
        if botpy is None or Intents is None:
            self.status.mode = "error"
            self.status.last_error = "未安装 qq-botpy"
            self.log.warning("未安装 qq-botpy，QQ 无法连接")
            return
        self._tokens = AccessTokenManager(cfg.qq.appid, cfg.qq.secret)
        self.status.mode = "botpy"
        self._task = asyncio.create_task(self._supervise(), name="qq-supervisor")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        if self._client is not None:
            try:
                await self._client.close()
            except Exception:
                pass
            self._client = None
        if self._session and aiohttp:
            await self._session.close()
        self.status.connected = False

    async def _supervise(self) -> None:
        cfg = self.config()
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                await self._run_client(cfg)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.status.connected = False
                self.status.last_error = str(exc)[:200]
                self.log.warning("QQ 连接中断：%s", exc)
            finally:
                self.status.connected = False
            if self._stop.is_set():
                break
            self.status.reconnects += 1
            delay = min(300, self._backoff)
            self.log.info("%s 秒后重连 QQ（第 %s 次）", delay, self.status.reconnects)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
                break
            except asyncio.TimeoutError:
                pass
            self._backoff = 300 if delay >= 300 else min(300, self._backoff * 2)

    async def _run_client(self, cfg: settings.Config) -> None:
        service = self

        class _Client(botpy.Client):  # type: ignore[misc]
            async def on_ready(self):
                service.status.connected = True
                service.status.since = util.now_local()
                service._backoff = 5
                service.log.info("QQ 机器人已连接：%s", getattr(self.robot, "name", "bot"))
                if service.status.reconnects:
                    await service.broadcast("✅ QQ 已重连，指令恢复可用。")

            async def on_c2c_message_create(self, message):  # noqa: ANN001
                asyncio.create_task(service._on_c2c(message))

        intents = Intents(public_messages=True)
        client = _Client(intents=intents, timeout=30, is_sandbox=bool(cfg.qq.sandbox))
        self._client = client
        try:
            await client.start(appid=cfg.qq.appid, secret=cfg.qq.secret)
        finally:
            try:
                await client.close()
            except Exception:
                pass

    # -- 收消息
    async def _on_c2c(self, message) -> None:
        try:
            openid = getattr(getattr(message, "author", None), "user_openid", "") or ""
            content = (getattr(message, "content", "") or "").strip()
            msg_id = getattr(message, "id", "") or ""
            if not openid:
                return
            now = time.monotonic()
            if _already_seen(msg_id):
                return
            if msg_id:
                self._seen_msgs[msg_id] = now
            cfg = self.config()
            if not cfg.is_allowed(openid=openid):
                self.status.denied_count += 1
                self._remember_pending(openid)
                self.log.info("忽略非白名单私聊 openid=%s（仅计数，不记录内容）", openid)
                if cfg.qq.auto_pair and self.on_pair and not _has_openid_entry(cfg.whitelist):
                    if self.on_pair(openid):
                        self.log.info("一次性配对成功，openid=%s 已加入白名单", openid)
                        self._clear_pending(openid)
                        from ..core.router import route
                        if route(content).intent.startswith('harvest_'):
                            await self._dispatch(openid, content, message)
                            return
                        await self._reply(message, "✅ 已完成配对授权，正在处理这条消息…", msg_seq=1)
                        await self._dispatch(openid, content, message, seq_start=2)
                return
            self._openids_seen.add(openid)
            await self._dispatch(openid, content, message)
        except Exception as exc:
            self.log.warning("处理私聊消息异常：%s", exc)

    def slow_link(self):
        return time.monotonic() < getattr(self, '_slow_until', 0)

    async def _dispatch(self, openid: str, content: str, message, seq_start: int = 0) -> None:
        # 抓到画面后立即单发说明，不再另发模糊的定时提示。
        received = time.monotonic()
        task = asyncio.create_task(self.handle_text(content, openid))
        seq = seq_start
        try:
            from ..core.router import route
            intent = route(content).intent
            if intent.startswith('harvest_') or intent == 'screenshot':
                reply = await task  # 截图使用独立说明，不重复发送进度。
            else:
                reply = await asyncio.wait_for(asyncio.shield(task), timeout=8)
        except asyncio.TimeoutError:
            seq = 1
            await self._reply(message, "⏳ 处理中…", msg_seq=seq)
            reply = await task
        except Exception as exc:
            self.log.warning("指令执行失败：%s", exc)
            await self._reply(message, f"😵 出错了：{exc}", msg_seq=1)
            return
        text = getattr(reply, "text", str(reply))
        images = list(getattr(reply, "images", []) or [])
        if getattr(reply, 'intent', '') == 'screenshot' and len(images) == 1 and self._tokens:
            started = time.monotonic()
            async def mark_slow():
                await asyncio.sleep(1.7)
                self._slow_until = time.monotonic() + 120

            timer = asyncio.create_task(mark_slow())
            try:
                # 说明与图片使用独立序号；发送文字时并行上传图片。
                _, ok = await asyncio.gather(
                    self._reply(message, text, msg_seq=seq + 1),
                    self._upload_and_send(openid, images[0], msg_id=getattr(message, 'id', ''), msg_seq=seq + 2, screen=True))
            finally:
                timer.cancel()
                await asyncio.gather(timer, return_exceptions=True)
            elapsed = time.monotonic() - received
            report = self.log.warning if elapsed > 3 or not ok else self.log.info
            report('截图抓取及准备 %.0f ms，机器人收到指令至接口返回 %.0f ms，成功=%s，超过3秒=%s',
                   (started-received)*1000, elapsed*1000, ok, elapsed > 3)
            if not ok:
                await self._reply(message, '截图未确认送达，请稍后重试。上传耗时和失败原因已记录。', msg_seq=seq + 3)
            return
        parts = chunk_text(text)[0] if text else []
        async def send_text():
            for index, part in enumerate(parts, seq + 1):
                await self._reply(message, part, msg_seq=index)

        if images and self._tokens and getattr(reply, 'intent', '') in (
                'stats', 'fishing_daily', 'fishing_yesterday', 'fishing_round', 'fishing_last'):
            started = time.monotonic()
            _, ok = await asyncio.gather(send_text(), self._upload_and_send(
                openid, images[0], msg_id=getattr(message, 'id', ''), msg_seq=seq + len(parts) + 1))
            self.log.info('统计图准备 %.0f ms，收到指令至接口返回 %.0f ms，成功=%s',
                          (started-received)*1000, (time.monotonic()-received)*1000, ok)
            if not ok:
                await self._reply(message, '统计图未确认送达，请稍后重试。', msg_seq=seq + len(parts) + 2)
            images = images[1:]
            seq += 1
        else:
            await send_text()
        if images and self._tokens:
            await self._send_images(
                openid, images, msg_id=getattr(message, "id", ""), start_seq=seq + len(parts) + 1
            )

    async def _reply(self, message, text: str, msg_seq: int = 1) -> None:
        if not text:
            return
        try:
            await message.reply(content=text, msg_seq=msg_seq)
            self.status.sent += 1
        except Exception as exc:
            self.status.failed += 1
            self.log.warning("回复失败：%s", exc)

    # -- 待授权 openid（持久化，重启不丢）
    def _load_pending(self) -> None:
        try:
            data = json.loads(self._pending_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                self.status.pending_openids = [str(x) for x in data][-20:]
        except (OSError, json.JSONDecodeError):
            pass

    def _save_pending(self) -> None:
        try:
            self._pending_file.parent.mkdir(parents=True, exist_ok=True)
            self._pending_file.write_text(
                json.dumps(self.status.pending_openids, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            pass

    def _remember_pending(self, openid: str) -> None:
        if openid not in self.status.pending_openids:
            self.status.pending_openids.append(openid)
            if len(self.status.pending_openids) > 20:
                self.status.pending_openids = self.status.pending_openids[-20:]
            self._save_pending()

    def _clear_pending(self, openid: str) -> None:
        self.status.pending_openids = [x for x in self.status.pending_openids if x != openid]
        self._save_pending()

    # -- 主动推送
    async def broadcast(self, text: str, images: list[bytes] | None = None, *,
                        delivered: set[tuple[str, str, int]] | None = None, radiant=False, fallback=None, screen=False) -> DeliveryResult:
        cfg = self.config()
        targets = [item[7:] for item in cfg.whitelist if item.lower().startswith("openid:")]
        targets += list(self._openids_seen)
        targets = list(dict.fromkeys(t for t in targets if t and cfg.is_allowed(openid=t)))
        if not targets or self.status.mode != "botpy" or not self._tokens:
            self._write_outbox(text, images)
            return DeliveryResult(False)
        done = delivered if delivered is not None else set()
        parts, _ = chunk_text(text)
        success = True
        for openid in targets:
            if radiant:
                # 每位收件人只选一种形式。消息提交后超时不能断定未送达。
                if (openid, 'unknown', 0) in done:
                    success = False
                    continue
                if (openid, 'image', 0) in done or (openid, 'text', 1) in done:
                    continue
                done.add((openid, 'unknown', 0))
                if images:
                    rejected = asyncio.Event()
                    if await self._upload_and_send(openid, images[0], radiant=True, on_rejected=rejected.set):
                        done.remove((openid, 'unknown', 0))
                        done.add((openid, 'image', 0))
                        self.log.info('焕彩纪念卡已获 QQ 消息接口成功响应')
                        continue
                    if not rejected.is_set() or not self.config().is_allowed(openid=openid):
                        self.log.warning('焕彩纪念卡未确认，未补发文字')
                        success = False
                        continue
                    self.log.warning('焕彩纪念卡上传失败或媒体被拒，仅发送文字')
                if await self._active_send(openid, text, 1):
                    done.remove((openid, 'unknown', 0))
                    done.add((openid, 'text', 1))
                else:
                    success = False
                continue
            for index, part in enumerate(parts, start=1):
                key = (openid, "text", index)
                if key in done:
                    continue
                if not await self._active_send(openid, part, index):
                    success = False
                    break
                done.add(key)
            else:
                for index, image in enumerate(images or []):
                    key = (openid, "image", index)
                    if key in done:
                        continue
                    if not await self._upload_and_send(openid, image, caption=''):
                        success = False
                        continue
                    done.add(key)
        text_ok = bool(parts) and all((target, 'text', i) in done for target in targets
                                      for i in range(1, len(parts) + 1))
        return DeliveryResult(success, text_accepted=text_ok)

    async def _active_send(self, openid: str, content: str, seq: int) -> bool:
        token = await self._tokens.get() if self._tokens else ""
        if not token or aiohttp is None:
            return False
        payload = {"content": content, "msg_type": 0, "msg_seq": seq}
        return await self._post(f"/v2/users/{openid}/messages", payload)

    async def _post(self, path: str, payload: dict[str, Any]) -> bool:
        token = await self._tokens.get() if self._tokens else ""
        if not token or aiohttp is None:
            return False
        headers = {"Authorization": f"QQBot {token}", "Content-Type": "application/json"}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
                async with session.post(API_BASE + path, json=payload, headers=headers) as resp:
                    if resp.status >= 300:
                        body = await resp.text()
                        self.status.failed += 1
                        self.log.warning("QQ 主动消息失败 %s：%s", resp.status, body[:200])
                        return False
            self.status.sent += 1
            return True
        except Exception as exc:
            self.status.failed += 1
            self.log.warning("QQ 主动消息异常：%s", exc)
            return False

    async def _send_images(
        self, openid: str, images: list[bytes], msg_id: str = "", start_seq: int = 2
    ) -> None:
        seq = start_seq
        for image in images:
            await self._upload_and_send(openid, image, msg_id=msg_id, msg_seq=seq)
            seq += 1

    def _allowed_for_active(self, openid):
        return self.config().is_allowed(openid=openid) and openid in (
            [x[7:] for x in self.config().whitelist if x.lower().startswith('openid:')]
            + list(self._openids_seen)
        )

    async def _upload_and_send(
        self, openid: str, jpeg: bytes, caption: str = "", msg_id: str = "", msg_seq: int = 2, *, radiant=False, fallback=None, screen=False, on_rejected=None
    ) -> bool:
        def allowed(is_screen):
            return (self.status.mode == 'botpy' and self._allowed_for_active(openid)
                    and (not is_screen or self.config().ui.screenshot_enabled))

        async def attempt(data, is_screen):
            return await self._post_image(openid, data, caption, msg_id, msg_seq, lambda: allowed(is_screen))

        return await deliver_image(jpeg, attempt, radiant=radiant, screen=screen,
                                   fallback=fallback, allowed=allowed, log=self.log, on_rejected=on_rejected)

    async def _post_image(self, openid, jpeg, caption, msg_id, msg_seq, allowed) -> Attempt:
        prepared = time.monotonic()
        token = await self._tokens.get() if self._tokens else ""
        if not token or aiohttp is None:
            self.log.info("无 token，图片未发送（本地 mock 输出）")
            return Attempt.FAILED
        headers = {"Authorization": f"QQBot {token}", "Content-Type": "application/json"}
        authorized = time.monotonic()
        if not allowed():
            return Attempt.FAILED
        # Base64 是 QQ 接口传输格式，解码后文件字节不变。直接拼固定 JSON，避免大字符串二次序列化。
        filename = b'image.png' if jpeg.startswith(b'\x89PNG') else b'image.jpg'
        payload = await asyncio.to_thread(lambda: b'{"file_type":1,"file_name":"' + filename +
                                          b'","file_data":"' + base64.b64encode(jpeg) + b'","srv_send_msg":false}')
        if not allowed():
            return Attempt.FAILED
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12, connect=4))
        session = self._session
        uploading = time.monotonic()
        file_info = ''
        try:
            async with session.post(API_BASE + f'/v2/users/{openid}/files', data=payload, headers=headers) as resp:
                body = await resp.text()
                if resp.status >= 300:
                    try:
                        code = int(json.loads(body)['code'])
                    except (KeyError, ValueError, TypeError, OverflowError):
                        code = None
                    self.log.warning('QQ 图片上传失败 HTTP %s，平台码 %s，%d 字节', resp.status, code, len(jpeg))
                else:
                    file_info = str(json.loads(body or '{}').get('file_info') or '')
        except Exception as exc:
            self.log.warning('QQ 图片上传异常：%s，%d 字节', type(exc).__name__, len(jpeg))
        finally:
            self.log.info('鉴权 %.0f ms，封装 %.0f ms，上传 %.0f ms，%d 字节',
                          (authorized-prepared)*1000, (uploading-authorized)*1000,
                          (time.monotonic()-uploading)*1000, len(jpeg))
        if not file_info:
            self.log.warning("QQ 图片上传未返回 file_info")
            return Attempt.REJECTED_MEDIA
        message = {"msg_type": 7, "media": {"file_info": file_info}}
        if caption:
            message["content"] = caption
        if msg_id:
            message["msg_id"] = msg_id
            message["msg_seq"] = msg_seq
        sending = time.monotonic()
        try:
            if not allowed():
                return Attempt.FAILED
            url = API_BASE + f'/v2/users/{openid}/messages'
            async with session.post(url, json=message, headers=headers) as resp:
                body = await resp.text()
                if resp.status < 300:
                    self.status.sent += 1
                    return Attempt.ACCEPTED
                self.log.warning('QQ 图片发送失败 HTTP %s', resp.status)
                if '40054005' not in body and '去重' not in body:
                    if resp.status in (400, 413, 415, 422):
                        return Attempt.REJECTED_MEDIA
                    return Attempt.FAILED
                if not msg_id:
                    return Attempt.FAILED
            # 仅明确序号冲突时复用已上传的原图，不重复上传。
            if not allowed():
                return Attempt.FAILED
            message.pop('msg_id', None)
            message.pop('msg_seq', None)
            async with session.post(url, json=message, headers=headers) as retry:
                if retry.status < 300:
                    self.status.sent += 1
                    return Attempt.ACCEPTED
                return Attempt.FAILED
        except Exception as exc:
            self.log.warning('QQ 图片发送异常：%s', type(exc).__name__)
            return Attempt.FAILED
        finally:
            self.log.info('图片消息发送 %.0f ms', (time.monotonic()-sending)*1000)

    # -- mock 输出（开发/无凭据时）
    def _write_outbox(self, text: str, images: list[bytes] | None = None) -> None:
        try:
            self._outbox.parent.mkdir(parents=True, exist_ok=True)
            with self._outbox.open("a", encoding="utf-8") as fh:
                stamp = util.now_local().strftime("%Y-%m-%d %H:%M:%S")
                fh.write(f"--- {stamp} ---\n{text}\n")
                if images:
                    fh.write(f"[{len(images)} 张图片已生成，未发送]\n")
            self.log.info("mock 输出已写入 %s", self._outbox)
        except OSError:
            pass

    # -- 控制台自检
    async def selfcheck(self) -> dict[str, Any]:
        cfg = self.config()
        result: dict[str, Any] = {"configured": cfg.qq.configured, "mode": self.status.mode}
        if not cfg.qq.configured:
            result["detail"] = "未填写 AppID / AppSecret"
            return result
        if self.status.mode == "mock":
            result["detail"] = "本地 mock 模式（不会真的发 QQ）"
            return result
        token = await self._tokens.get() if self._tokens else ""
        result["token_ok"] = bool(token)
        result["connected"] = self.status.connected
        result["detail"] = "已连接" if self.status.connected else (self.status.last_error or "未连接")
        return result


class MockQQService(QQService):
    """测试用：不发网络请求，把回复留在内存供断言。"""

    def __init__(self, config_provider, handle_text, logger) -> None:
        super().__init__(config_provider, handle_text, logger, mock=True)
        self.sent: list[str] = []

    async def broadcast(self, text: str, images: list[bytes] | None = None, *, delivered=None, radiant=False, fallback=None, screen=False) -> bool:
        self.sent.append(text)
        return False

    async def _reply(self, message, text: str, msg_seq: int = 1) -> None:
        self.sent.append(text)


def _has_openid_entry(whitelist: list[str]) -> bool:
    return any(str(item).lower().startswith("openid:") for item in whitelist)
