from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import cv2
import numpy as np

log = logging.getLogger(__name__)


@dataclass
class TriggerResult:
    fired: bool
    reason: str
    motion_area: int = 0
    food_count: int = 0
    food_conf: float = 0.0


class MotionTrigger:
    def __init__(self, min_area: int, var_threshold: int, roi: list[int] | None = None):
        self.min_area = min_area
        self.bg = cv2.createBackgroundSubtractorMOG2(
            history=500, varThreshold=var_threshold, detectShadows=True
        )
        self._kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        self.roi = tuple(roi) if roi else None  # (x1, y1, x2, y2)

    def check(self, frame: np.ndarray) -> tuple[bool, int]:
        if self.roi is not None:
            x1, y1, x2, y2 = self.roi
            region = frame[y1:y2, x1:x2]
        else:
            region = frame
        mask = self.bg.apply(region)
        # 127 — soya, 255 — haqiqiy harakat. Faqat 255-larni olamiz.
        _, mask = cv2.threshold(mask, 200, 255, cv2.THRESH_BINARY)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self._kernel)
        mask = cv2.dilate(mask, self._kernel, iterations=2)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        total_area = sum(int(cv2.contourArea(c)) for c in contours)
        return total_area >= self.min_area, total_area


# COCO indekslari: idish va ovqat (patnis ustida tipik ko'rinadi)
# 39=bottle, 40=wine glass, 41=cup, 42=fork, 43=knife, 44=spoon, 45=bowl,
# 46=banana, 47=apple, 48=sandwich, 49=orange, 50=broccoli, 51=carrot,
# 52=hot dog, 53=pizza, 54=donut, 55=cake, 60=dining table
FOOD_COCO_CLASSES = [39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 60]


class FoodDetector:
    """Patnisning xarakterli obyektlarini (ovqat/idish) aniqlaydi.

    YOLOv8 COCO modelini ishlatadi. Custom patnis modeli o'qitilmaguncha vaqtinchalik
    yechim — rasm ichida ovqat yoki idish bor bo'lsa, demak patnis ham bor.

    Filtrlar (chetda yoki kichik ko'ringan ovqatlarni rad etish):
    - ``edge_margin`` — bbox ROI chetidan shu pikseldan yaqin bo'lsa, rad
    - ``min_box_area_ratio`` — bbox maydoni ROI maydonining shu nisbatidan kichik bo'lsa, rad
    """

    def __init__(
        self,
        model_path: str,
        conf_threshold: float,
        classes: list[int] | None = None,
        edge_margin: int = 0,
        min_box_area_ratio: float = 0.0,
    ):
        from ultralytics import YOLO

        self.model = YOLO(model_path)
        self.conf = conf_threshold
        self.classes = classes if classes is not None else FOOD_COCO_CLASSES
        self.edge_margin = edge_margin
        self.min_box_area_ratio = min_box_area_ratio

    def check(self, frame: np.ndarray) -> tuple[int, float]:
        results = self.model.predict(
            frame, classes=self.classes, conf=self.conf, verbose=False, imgsz=640
        )
        if not results:
            return 0, 0.0
        boxes = results[0].boxes
        if boxes is None or len(boxes) == 0:
            return 0, 0.0

        h, w = frame.shape[:2]
        m = self.edge_margin
        min_area = self.min_box_area_ratio * h * w

        kept = 0
        max_conf = 0.0
        rejected = []
        names = results[0].names
        cls_arr = boxes.cls.cpu().numpy() if boxes.cls is not None else np.zeros(len(boxes))
        xyxy = boxes.xyxy.cpu().numpy()
        confs = boxes.conf.cpu().numpy() if boxes.conf is not None else np.zeros(len(xyxy))
        for (x1, y1, x2, y2), conf, cls in zip(xyxy, confs, cls_arr):
            cls_name = names.get(int(cls), str(int(cls)))
            box_area = (x2 - x1) * (y2 - y1)
            # Chet filtri
            if x1 < m or y1 < m or x2 > w - m or y2 > h - m:
                rejected.append(f"{cls_name}@{conf:.2f}:edge")
                continue
            # Min bbox maydoni
            if box_area < min_area:
                rejected.append(f"{cls_name}@{conf:.2f}:small({int(box_area)}<{int(min_area)})")
                continue
            kept += 1
            if conf > max_conf:
                max_conf = float(conf)
        if rejected and kept == 0:
            log.debug("food rejected: %s", ", ".join(rejected))
        return kept, max_conf


class Trigger:
    def __init__(self, cfg: dict):
        self.mode = cfg["mode"]
        self.cooldown = float(cfg["cooldown_sec"])
        self._last_fire = 0.0
        self.roi = cfg.get("roi")

        self.motion = None
        if self.mode in ("motion", "motion+food"):
            self.motion = MotionTrigger(
                min_area=int(cfg["motion_min_area"]),
                var_threshold=int(cfg["motion_var_threshold"]),
                roi=self.roi,
            )

        self.food = None
        if self.mode in ("food", "motion+food"):
            self.food = FoodDetector(
                model_path=cfg["yolo_model"],
                conf_threshold=float(cfg.get("food_conf", 0.35)),
                edge_margin=int(cfg.get("food_edge_margin", 0)),
                min_box_area_ratio=float(cfg.get("food_min_box_ratio", 0.0)),
            )

    def _crop_roi(self, frame: np.ndarray) -> np.ndarray:
        if self.roi is None:
            return frame
        x1, y1, x2, y2 = self.roi
        return frame[y1:y2, x1:x2]

    def check(self, frame: np.ndarray) -> TriggerResult:
        now = time.monotonic()
        if now - self._last_fire < self.cooldown and self._last_fire > 0:
            return TriggerResult(fired=False, reason="cooldown")

        if self.mode == "always":
            self._last_fire = now
            return TriggerResult(fired=True, reason="always")

        motion_ok = True
        motion_area = 0
        if self.motion is not None:
            motion_ok, motion_area = self.motion.check(frame)
            if not motion_ok:
                return TriggerResult(fired=False, reason="no-motion", motion_area=motion_area)

        food_count = 0
        food_conf = 0.0
        if self.food is not None:
            # YOLO faqat ROI ichida — odam yurganda triggerlanmasligi uchun
            food_count, food_conf = self.food.check(self._crop_roi(frame))
            if food_count == 0:
                return TriggerResult(
                    fired=False,
                    reason="no-food",
                    motion_area=motion_area,
                )

        self._last_fire = now
        return TriggerResult(
            fired=True,
            reason=self.mode,
            motion_area=motion_area,
            food_count=food_count,
            food_conf=food_conf,
        )

    def mark_event_end(self):
        # Burst tugaganda cooldown'ni qayta boshlash
        self._last_fire = time.monotonic()
