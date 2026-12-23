"""所有 QQ 图片共用的预算、回退边界和端到接口耗时。"""
import asyncio
import time
from enum import Enum, auto

from ..render import screenshot


class Attempt(Enum):
    ACCEPTED = auto()
    REJECTED_MEDIA = auto()
    FAILED = auto()


async def deliver_image(data, attempt, *, radiant, screen, fallback, allowed, log):
    started = time.monotonic()
    accepted = False
    retried = False
    try:
        for index in range(2):
            if not allowed(screen):
                return False
            try:
                if len(data) > screenshot.DIRECT_LIMIT:
                    size = len(data)
                    data = await asyncio.to_thread(screenshot.for_upload, data, radiant=radiant)
                    log.info('图片适配：原图 %d 字节，发送副本 %d 字节', size, len(data))
                if not data or len(data) > screenshot.DIRECT_LIMIT:
                    raise ValueError('图片不符合直传预算')
            except (OSError, ValueError) as exc:
                log.warning('图片准备失败：%s', type(exc).__name__)
                outcome = Attempt.REJECTED_MEDIA
            else:
                if not allowed(screen):
                    return False
                outcome = await attempt(data, screen)
            accepted = outcome is Attempt.ACCEPTED
            if (outcome is not Attempt.REJECTED_MEDIA or index or screen or not radiant
                    or not fallback or not allowed(True)):
                return accepted
            retried = True
            screen = True
            data = await fallback()
            if not data:
                return False
        return False
    finally:
        log.info('图片投递 %.0f ms，回退=%s，接口接受=%s，设备收件未知',
                 (time.monotonic() - started) * 1000, retried, accepted)
