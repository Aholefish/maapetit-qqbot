"""D6 数据源：``debug/on_error/`` 失败现场截图（唯一落盘截图，仅在任务失败时产生）。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .base import SourceHub

_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")


@dataclass
class FailureShot:
    image_path: Path
    meta_path: Path | None
    at: datetime
    stage: str = ""
    reason: str = ""
    node: str = ""
    frame_size: tuple[int, int] | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "image": str(self.image_path),
            "at": self.at.strftime("%Y-%m-%d %H:%M:%S"),
            "stage": self.stage,
            "reason": self.reason,
            "node": self.node,
            "size": self.frame_size,
        }


class ShotsSource:
    def __init__(self, hub: SourceHub) -> None:
        self.hub = hub

    @property
    def shots_dir(self) -> Path:
        return self.hub.path("debug", "on_error")

    def latest(self) -> FailureShot | None:
        try:
            files = [p for p in self.shots_dir.iterdir() if p.suffix.lower() in _IMAGE_SUFFIXES]
        except OSError:
            self.hub.set_health("shots", "失败现场图 (D6)", False, "目录不可读", str(self.shots_dir))
            return None
        if not files:
            self.hub.set_health("shots", "失败现场图 (D6)", False, "暂无失败截图（未发生过失败）", str(self.shots_dir))
            return None
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        latest = files[0]
        meta = self._match_meta(latest)
        shot = FailureShot(
            image_path=latest,
            meta_path=meta,
            at=datetime.fromtimestamp(latest.stat().st_mtime),
        )
        if meta:
            try:
                raw = json.loads(meta.read_text(encoding="utf-8-sig"))
                shot.stage = str(raw.get("stage") or "")
                shot.reason = str(raw.get("reason") or "")
                details = raw.get("details") or {}
                shot.node = str(details.get("node") or "") if isinstance(details, dict) else ""
                size = raw.get("frame_size")
                if isinstance(size, list) and len(size) == 2:
                    shot.frame_size = (int(size[0]), int(size[1]))
            except (OSError, json.JSONDecodeError):
                pass
        self.hub.set_health("shots", "失败现场图 (D6)", True, f"{len(files)} 张，最新 {latest.name}", str(self.shots_dir))
        return shot

    def _match_meta(self, image: Path) -> Path | None:
        if image.suffix.lower() == ".png":
            # PNG 现场图没有同名 json，选最新的 json
            try:
                metas = sorted(self.shots_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            except OSError:
                return None
            return metas[0] if metas else None
        candidate = image.with_suffix(".json")
        return candidate if candidate.exists() else None
