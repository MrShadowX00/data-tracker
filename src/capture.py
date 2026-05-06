from __future__ import annotations

import time
from dataclasses import dataclass, field

import imagehash
from PIL import Image
import cv2
import numpy as np


@dataclass
class BurstResult:
    saved: int
    skipped_dup: int
    duration_sec: float
    hashes: list[str] = field(default_factory=list)


class BurstCapture:
    def __init__(self, burst_seconds: float, dedup_threshold: int, fps_target: int):
        self.burst_seconds = burst_seconds
        self.dedup_threshold = dedup_threshold
        self.frame_interval = 1.0 / fps_target

    def _phash(self, frame: np.ndarray) -> imagehash.ImageHash:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        return imagehash.phash(Image.fromarray(rgb))

    def run(self, capture, save_fn, first_frame: np.ndarray) -> BurstResult:
        """Burst rejimida frame yig'adi.

        capture: bound ``read()`` qaytaradigan kamera obyekti.
        save_fn: ``(idx:int, frame:ndarray) -> None``.
        first_frame: trigger paytida olingan freym (qayta o'qilmaydi).
        """
        start = time.monotonic()
        seen: list[imagehash.ImageHash] = []
        saved = 0
        skipped = 0
        idx = 0

        # birinchi freymni saqlaymiz
        h0 = self._phash(first_frame)
        save_fn(idx, first_frame)
        seen.append(h0)
        saved += 1
        idx += 1
        next_tick = start + self.frame_interval

        while time.monotonic() - start < self.burst_seconds:
            now = time.monotonic()
            if now < next_tick:
                time.sleep(min(0.01, next_tick - now))
                continue
            next_tick += self.frame_interval

            ok, frame = capture.read()
            if not ok or frame is None:
                continue

            h = self._phash(frame)
            is_dup = any((h - prev) < self.dedup_threshold for prev in seen)
            if is_dup:
                skipped += 1
                continue
            save_fn(idx, frame)
            seen.append(h)
            saved += 1
            idx += 1

        return BurstResult(
            saved=saved,
            skipped_dup=skipped,
            duration_sec=time.monotonic() - start,
            hashes=[str(h) for h in seen],
        )
