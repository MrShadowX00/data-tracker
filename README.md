# aiba-tray-collector

Kameradan patnis bilan o'tayotgan xodimlarni motion-trigger asosida tushiruvchi
freym yig'uvchi. Yig'ilgan rasmlar Google Drive'ga `rclone` orqali sinxronlanadi
va keyinchalik ovqat aniqlash modeli o'qitilishi uchun dataset bo'lib xizmat qiladi.

## Talablar

- Python 3.11–3.12 (`uv` orqali boshqariladi)
- Mac (Apple Silicon yaxshiroq), USB yoki RTSP kamera
- Google Drive akkaunti
- `rclone` (`brew install rclone`)

## O'rnatish

```bash
cd ~/Documents/aiba-tray-collector
uv sync                        # virtualenv + asosiy paketlar
# (ixtiyoriy) person filtri uchun YOLO:
uv sync --extra person-filter
```

## Google Drive ulash (bir martalik)

```bash
bash scripts/setup_rclone.sh
```

`config.yaml` ichidagi `uploader.rclone_remote` qiymati `rclone config` da
yaratgan remote nomi bilan mos kelishi shart (default — `gdrive`).

## Ishga tushirish

```bash
# Test: bitta freym tushirib chiqib ketadi
uv run python -m src.main --once

# Asosiy rejim
uv run python -m src.main

# Debug — oynada preview ko'rsatish (faqat lokalda)
uv run python -m src.main --show -v
```

To'xtatish — `Ctrl+C`. Shu paytda oxirgi sync chaqiriladi.

## Konfiguratsiya — `config.yaml`

| Soha | Sozlama | Tavsif |
|------|---------|--------|
| `camera.source` | `0` yoki `"rtsp://..."` | USB indeksi yoki RTSP URL |
| `camera.fps_target` | `5` | asosiy loop FPS — bo'g'iladi |
| `trigger.mode` | `motion` / `person` / `motion+person` / `always` | tetiklash strategiyasi |
| `trigger.motion_min_area` | `8000` | shu pikseldan kichik harakat e'tiborga olinmaydi |
| `trigger.cooldown_sec` | `1.5` | event'lar orasidagi minimal tanaffus |
| `capture.burst_seconds` | `3.0` | trigger paytida frame yozish davomiyligi |
| `capture.dedup_phash_threshold` | `5` | undan kichik hamming distance — duplikat |
| `uploader.sync_interval_sec` | `300` | har 5 minutda sync |
| `uploader.delete_local_after_upload` | `false` | `true` qilsangiz mahalliy nusxa olib tashlanadi |

## Saqlash strukturasi

```
~/captures/
└── 2026-05-06/
    ├── 14-23-15_event-001/
    │   ├── frame_001.jpg
    │   ├── frame_002.jpg
    │   ├── frame_003.jpg
    │   ├── thumbnail.jpg
    │   └── meta.json
    └── 14-58-02_event-002/...
```

GDrive ichidagi struktura bir xil bo'ladi (`aiba-tray-dataset/2026-05-06/...`).

## Mac mini M4'da avtoyurish

Lokalda sinab bo'lgach:

```bash
# 1. Loyihani M4'ga ko'chirish (yo'lni `/Users/<USER>` ga moslang)
rsync -av --exclude=captures --exclude=.venv ~/Documents/aiba-tray-collector/ \
    user@aiba.local:~/Documents/aiba-tray-collector/

# 2. M4'da uv + sync
ssh user@aiba.local "cd ~/Documents/aiba-tray-collector && uv sync"

# 3. rclone config'ni nusxalash (OAuth qaytadan kerak emas)
scp ~/.config/rclone/rclone.conf user@aiba.local:~/.config/rclone/

# 4. launchd plist (M4'da)
cp launch/com.aiba.tray-collector.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.aiba.tray-collector.plist

# Holatini ko'rish
launchctl list | grep aiba
tail -f ~/Library/Logs/aiba-tray-collector.out.log
```

Kameraga kirish ruxsati: System Settings → Privacy & Security → Camera →
Terminal/uv ga ruxsat berilishi kerak (birinchi marta launchd dan turtilganda
so'rab oladi — Mac mini'da headless bo'lgani uchun TCC promptini SSH orqali
bosib bo'lmaydi, shuning uchun **birinchi marta lokal monitor yoki VNC bilan
bir marta ishga tushiring**).

## Keyingi qadamlar (dataset → model)

1. ~500–1000 freym yig'iladi (sinflar bo'yicha balanslangan).
2. [Roboflow](https://roboflow.com) ga yuklash → bounding box bilan annotatsiya
   (palov, lagman, manti, ...).
3. YOLOv11n custom o'qitish:
   ```bash
   uv run yolo detect train data=tray.yaml model=yolov11n.pt epochs=100 imgsz=640
   ```
4. Eksport: `yolo export model=runs/.../best.pt format=coreml` — Mac mini Neural
   Engine'da ishlash uchun.
5. `config.yaml` ichida `trigger.mode: person` ni custom modelga almashtirish.
