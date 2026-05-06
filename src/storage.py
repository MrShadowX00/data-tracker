from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np


class EventStore:
    def __init__(self, root: Path, thumbnail_max_dim: int, jpg_quality: int):
        self.root = root
        self.thumb_dim = thumbnail_max_dim
        self.jpg_quality = jpg_quality
        self._counter_cache: dict[str, int] = {}

    def new_event_dir(self, ts: datetime) -> Path:
        day = ts.strftime("%Y-%m-%d")
        seq = self._next_seq(day)
        name = f"{ts.strftime('%H-%M-%S')}_event-{seq:03d}"
        path = self.root / day / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _next_seq(self, day: str) -> int:
        if day in self._counter_cache:
            self._counter_cache[day] += 1
            return self._counter_cache[day]
        day_dir = self.root / day
        if not day_dir.exists():
            self._counter_cache[day] = 1
            return 1
        existing = [p.name for p in day_dir.iterdir() if p.is_dir()]
        seqs = []
        for name in existing:
            parts = name.rsplit("event-", 1)
            if len(parts) == 2 and parts[1].isdigit():
                seqs.append(int(parts[1]))
        seq = (max(seqs) + 1) if seqs else 1
        self._counter_cache[day] = seq
        return seq

    def save_frame(self, event_dir: Path, idx: int, frame: np.ndarray) -> Path:
        path = event_dir / f"frame_{idx:03d}.jpg"
        cv2.imwrite(str(path), frame, [cv2.IMWRITE_JPEG_QUALITY, self.jpg_quality])
        return path

    def save_thumbnail(self, event_dir: Path, frame: np.ndarray) -> Path:
        h, w = frame.shape[:2]
        scale = self.thumb_dim / max(h, w)
        if scale < 1.0:
            new_size = (int(w * scale), int(h * scale))
            thumb = cv2.resize(frame, new_size, interpolation=cv2.INTER_AREA)
        else:
            thumb = frame
        path = event_dir / "thumbnail.jpg"
        cv2.imwrite(str(path), thumb, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return path

    def write_meta(self, event_dir: Path, meta: dict) -> Path:
        path = event_dir / "meta.json"
        path.write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
        return path
