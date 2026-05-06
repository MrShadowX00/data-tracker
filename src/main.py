from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

import cv2
import yaml

from .capture import BurstCapture
from .storage import EventStore
from .trigger import Trigger
from .uploader import RcloneUploader

log = logging.getLogger("collector")


def setup_logging(verbose: bool):
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


_USB_FOURCC = 0x75736220  # 'usb '
_TRANSPORT_PRIORITY = {_USB_FOURCC: 0}  # USB tashqi → birinchi (OpenCV ham shunday qiladi)


def _enumerate_cameras():
    """AVFoundation kameralarini OpenCV indeks tartibida qaytaradi.

    OpenCV macOS'da USB tashqi kameralarni AVFoundation'dagi o'rnidan oldinga olib chiqadi.
    Shuning uchun biz transportType bo'yicha priortizatsiya qilamiz: USB → boshqalari.
    Har bir element: ``(opencv_index, name, transport_fourcc)``.
    """
    from AVFoundation import AVCaptureDevice, AVMediaTypeVideo

    devs = AVCaptureDevice.devicesWithMediaType_(AVMediaTypeVideo)
    enriched = []
    for original_idx, d in enumerate(devs):
        try:
            tt = int(d.transportType())
        except Exception:
            tt = 0
        prio = _TRANSPORT_PRIORITY.get(tt, 1)  # USB=0, qolganlari=1
        enriched.append((prio, original_idx, str(d.localizedName()), tt))
    # Stable sort: USB birinchi, ichida AVFoundation tartibi saqlanadi
    enriched.sort(key=lambda x: (x[0], x[1]))
    return [(i, name, tt) for i, (_, _, name, tt) in enumerate(enriched)]


def _resolve_source(src):
    """`source` qiymatini OpenCV qabul qiladigan holatga keltiradi.

    - int yoki raqam-string → o'zicha indeks.
    - "rtsp://..." / "http://..." → URL.
    - boshqa string (masalan "logitech") → macOS AVFoundation orqali USB tashqi
      kameralar orasidan nom bo'yicha topib, OpenCV indeksga aylantiriladi.
    """
    if isinstance(src, int):
        return src
    if not isinstance(src, str):
        return src
    s = src.strip()
    if s.isdigit():
        return int(s)
    if "://" in s:
        return s
    try:
        cams = _enumerate_cameras()
    except ImportError as e:
        raise RuntimeError(
            f"kamerani nom bo'yicha ('{s}') topish uchun pyobjc-framework-AVFoundation kerak"
        ) from e

    usb_cams = [(i, name) for i, name, tt in cams if tt == _USB_FOURCC]
    if not usb_cams:
        raise RuntimeError(
            f"USB tashqi kamera topilmadi. Mavjudlar: {[(n, hex(t)) for _, n, t in cams]}"
        )

    needle = s.lower()
    for i, name in usb_cams:
        if needle in name.lower():
            log.info("kamera tanlandi: index=%d name=%r (qidiruv: %r)", i, name, s)
            return i
    raise RuntimeError(
        f"USB kamera '{s}' topilmadi. USB kameralar: {[n for _, n in usb_cams]}"
    )


def open_camera(cfg: dict):
    raw = cfg["source"]
    src = _resolve_source(raw)
    if isinstance(src, str):
        cap = cv2.VideoCapture(src)
    else:
        cap = cv2.VideoCapture(int(src))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg["width"])
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg["height"])
    cap.set(cv2.CAP_PROP_FPS, cfg["fps_target"])
    if not cap.isOpened():
        raise RuntimeError(f"kamera ochilmadi: {src}")

    # macOS kamerasi auto-exposure'ga ~1-2s kerak — qora freymlarni tashlaymiz.
    deadline = time.monotonic() + 3.0
    stable = 0
    while time.monotonic() < deadline:
        ok, frame = cap.read()
        if not ok or frame is None:
            time.sleep(0.05)
            continue
        if frame.mean() > 5:
            stable += 1
            if stable >= 5:
                break
        else:
            stable = 0
    return cap


def main():
    parser = argparse.ArgumentParser(description="Tray dataset collector")
    parser.add_argument(
        "--config",
        default=str(Path(__file__).parent.parent / "config.yaml"),
        help="config.yaml yo'li",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--show", action="store_true", help="oynada preview ko'rsatish (debug)")
    parser.add_argument("--once", action="store_true", help="bitta freym olib chiqib ketish (test)")
    args = parser.parse_args()

    setup_logging(args.verbose)
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))

    storage_root = Path(os.path.expanduser(cfg["storage"]["root"]))
    storage_root.mkdir(parents=True, exist_ok=True)
    log.info("storage root: %s", storage_root)

    cam = open_camera(cfg["camera"])
    log.info("kamera ochildi: %s", cfg["camera"]["source"])

    if args.once:
        ok, frame = cam.read()
        if not ok:
            log.error("freym o'qilmadi")
            sys.exit(1)
        out = storage_root / "_test_frame.jpg"
        cv2.imwrite(str(out), frame)
        log.info("test freym yozildi: %s", out)
        cam.release()
        return

    trigger = Trigger(cfg["trigger"])
    burst = BurstCapture(
        burst_seconds=float(cfg["capture"]["burst_seconds"]),
        dedup_threshold=int(cfg["capture"]["dedup_phash_threshold"]),
        fps_target=int(cfg["camera"]["fps_target"]),
    )
    store = EventStore(
        root=storage_root,
        thumbnail_max_dim=int(cfg["storage"]["thumbnail_max_dim"]),
        jpg_quality=int(cfg["capture"]["jpg_quality"]),
    )

    uploader = None
    if cfg["uploader"]["enabled"]:
        uploader = RcloneUploader(
            local_root=storage_root,
            remote=cfg["uploader"]["rclone_remote"],
            remote_path=cfg["uploader"]["rclone_path"],
            interval_sec=int(cfg["uploader"]["sync_interval_sec"]),
            delete_after=bool(cfg["uploader"]["delete_local_after_upload"]),
        )
        uploader.start()

    stop = {"flag": False}

    def handler(signum, _frame):
        log.info("signal %s — to'xtatilmoqda", signum)
        stop["flag"] = True

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)

    fps_target = int(cfg["camera"]["fps_target"])
    frame_interval = 1.0 / fps_target
    next_tick = time.monotonic()

    log.info("loop boshlandi: mode=%s fps=%s", cfg["trigger"]["mode"], fps_target)

    try:
        while not stop["flag"]:
            now = time.monotonic()
            if now < next_tick:
                time.sleep(min(0.01, next_tick - now))
                continue
            next_tick = now + frame_interval

            ok, frame = cam.read()
            if not ok or frame is None:
                log.warning("freym o'qilmadi, qayta ulanish kutilmoqda")
                time.sleep(1.0)
                continue

            result = trigger.check(frame)

            if args.show:
                preview = frame.copy()
                color = (0, 255, 0) if result.fired else (0, 0, 255)
                txt = f"{result.reason} m={result.motion_area} p={result.person_count}"
                cv2.putText(preview, txt, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
                cv2.imshow("collector", preview)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

            if not result.fired:
                continue

            ts = datetime.now()
            event_dir = store.new_event_dir(ts)
            log.info("event: %s reason=%s", event_dir.name, result.reason)

            burst_result = burst.run(
                capture=cam,
                save_fn=lambda i, f: store.save_frame(event_dir, i, f),
                first_frame=frame,
            )
            store.save_thumbnail(event_dir, frame)
            store.write_meta(
                event_dir,
                {
                    "timestamp": ts.isoformat(),
                    "trigger": {
                        "reason": result.reason,
                        "motion_area": result.motion_area,
                        "food_count": result.food_count,
                        "food_conf": round(result.food_conf, 3),
                    },
                    "burst": {
                        "saved": burst_result.saved,
                        "skipped_dup": burst_result.skipped_dup,
                        "duration_sec": round(burst_result.duration_sec, 3),
                    },
                    "camera": {
                        "source": cfg["camera"]["source"],
                        "width": cfg["camera"]["width"],
                        "height": cfg["camera"]["height"],
                    },
                },
            )
            log.info(
                "event %s yakunlandi: saved=%d dup=%d",
                event_dir.name,
                burst_result.saved,
                burst_result.skipped_dup,
            )
            trigger.mark_event_end()
            next_tick = time.monotonic() + frame_interval
    finally:
        log.info("yopilmoqda")
        cam.release()
        if args.show:
            cv2.destroyAllWindows()
        if uploader is not None:
            log.info("oxirgi sync")
            uploader.sync_once()
            uploader.stop()


if __name__ == "__main__":
    main()
