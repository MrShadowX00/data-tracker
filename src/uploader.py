from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)


class RcloneUploader:
    def __init__(
        self,
        local_root: Path,
        remote: str,
        remote_path: str,
        interval_sec: int,
        delete_after: bool,
    ):
        self.local_root = local_root
        self.remote = remote
        self.remote_path = remote_path
        self.interval = interval_sec
        self.delete_after = delete_after
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _check_rclone(self) -> bool:
        if shutil.which("rclone") is None:
            log.error("rclone topilmadi — `brew install rclone` qiling va `rclone config` ishga tushiring")
            return False
        return True

    def sync_once(self) -> bool:
        if not self._check_rclone():
            return False
        cmd = [
            "rclone",
            "copy" if not self.delete_after else "move",
            str(self.local_root),
            f"{self.remote}:{self.remote_path}",
            "--transfers=4",
            "--checkers=8",
            "--retries=3",
            "--low-level-retries=10",
            "--exclude=.DS_Store",
        ]
        log.info("rclone: %s", " ".join(cmd))
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            if res.returncode != 0:
                log.warning("rclone exit=%s stderr=%s", res.returncode, res.stderr.strip()[:500])
                return False
            log.info("rclone sync done")
            return True
        except subprocess.TimeoutExpired:
            log.warning("rclone timeout")
            return False
        except Exception as e:
            log.exception("rclone error: %s", e)
            return False

    def _loop(self):
        while not self._stop.wait(self.interval):
            self.sync_once()

    def start(self):
        if self._thread is not None:
            return
        if not self._check_rclone():
            log.warning("uploader o'chirildi (rclone yo'q)")
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="uploader")
        self._thread.start()
        log.info("uploader boshlandi (har %ss)", self.interval)

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
