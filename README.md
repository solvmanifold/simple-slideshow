## Slideshow MP4 Generator

A simple Python script to create long MP4 slideshows from hundreds of images — ideal for memorials, events, or any image collection. Supports randomized order, per-image duration, and smooth transitions (crossfade or fade-to-black).

### Features
- Randomizes images from a folder
- User-defined per-image display time (default 5s)
- Transitions:
  - Crossfade/dissolve
  - Fade to black
  - Hard cut (none)
- Handles different aspect ratios (fit or crop)
- Optional exact and near-duplicate detection to avoid repetitive photos
- Outputs MP4 with H.264 encoding, ready for playback/sharing

### Requirements
- Python 3.9+
- FFmpeg installed and on your PATH
  - macOS: `brew install ffmpeg`
  - Windows: install from the FFmpeg site and add to PATH
  - Linux: `sudo apt-get install ffmpeg` (Debian/Ubuntu) or your distro equivalent
- Python deps:
  ```bash
  pip install -r requirements.txt
  ```

Note: Near-duplicate detection uses perceptual hash. It requires `imagehash` and `Pillow` which are already included in `requirements.txt`. If you do not use `--near_dedupe`, those packages are not strictly required.

### Quick start
```bash
python3 slideshow.py --images_dir /path/to/your/images --out slideshow.mp4
```

### Common examples
- Crossfade (default) with 5s per image at 1080p:
```bash
python3 slideshow.py --images_dir ./photos --out vacation.mp4 --seconds 5 --transition cross --tsec 0.7 --size 1920x1080
```

- Fade to black between images:
```bash
python3 slideshow.py --images_dir ./photos --transition black --tsec 0.5
```

- Hard cuts (no transition) and crop to fill the frame:
```bash
python3 slideshow.py --images_dir ./photos --transition none --fit cover
```

- Reproducible shuffle order:
```bash
python3 slideshow.py --images_dir ./photos --shuffle_seed 42
```

- macOS hardware encoding (fast) with quality around CRF 20–22:
```bash
python3 slideshow.py --images_dir ./photos --codec h264_videotoolbox --crf 21
```

- Remove near-duplicate images (perceptual hash), dry run with report TSV:
```bash
python3 slideshow.py --images_dir ./photos --near_dedupe --dry_run --report near_dupes.tsv
```

### CLI options
Note: Use underscore flag names (e.g., `--near_dedupe`, `--dry_run`). Dashed aliases are not supported.
- `--images_dir` (required): Directory containing images (`.jpg`, `.jpeg`, `.png`, `.bmp`, `.tif`, `.tiff`, `.webp`).
- `--out`: Output MP4 filename. Default: `slideshow.mp4`.
- `--seconds`: Per-image duration in seconds. Default: `5.0`.
- `--transition`: `cross` (dissolve), `black` (fade to black), `none` (hard cut). Default: `cross`.
- `--tsec`: Transition length in seconds. Default: `0.7`.
- `--fps`: Frames per second. Default: `30`.
- `--size`: Video size `WxH`, e.g., `1920x1080`. Default: `1920x1080`.
- `--fit`: How to place images: `contain` (letterbox) or `cover` (crop to fill). Default: `contain`.
- `--shuffle_seed`: Seed for deterministic random order.
- `--codec`: Video codec, e.g., `libx264` (default) or `h264_videotoolbox` (macOS HW encode).
- `--crf`: Quality factor (lower = better). With `h264_videotoolbox`, start around 20–22. Default: `18`.
- `--preset`: x264 speed/quality preset (`ultrafast`..`veryslow`). Ignored by `h264_videotoolbox`. Default: `medium`.
- `--yes`: Proceed without interactive confirmation.
- `--est_samples`: Number of random images to include in bitrate sample (default 4).
- `--est_min_sample_seconds`: Minimum duration for bitrate sample timeline (default 6s).
- `--est_margin`: Safety margin multiplier applied to size estimate (default 1.25).
- `--near_dedupe`: Enable near-duplicate detection using perceptual hash (pHash).
- `--near_threshold`: Max Hamming distance to consider images near-duplicates. Typical 5–8. Default: `6`.
- `--dry_run`: With `--near_dedupe`, only analyze/report near-duplicates (and write `--report` if provided) then exit early — no MP4 is created. Without `--near_dedupe`, this flag has no effect.
- `--report`: Write TSV report of kept/skipped/replaced images.

### Notes and tips
- Exact duplicates (same MD5) are skipped automatically.
- Transition durations are clamped so they never exceed half of a clip’s duration.
- For very large batches, consider lowering `--fps` or using hardware encoding (`--codec h264_videotoolbox` on macOS) to speed up export.
- Before rendering, the script prints:
  - Estimated image processing time
  - Estimated encoding time (from a short representative sample)
  - Estimated total time
  - Estimated output size on disk (with safety margin; tune via `--est_*` flags)
  Then it asks for confirmation unless `--yes` is passed.
- Two progress bars are shown (requires `tqdm`; falls back gracefully otherwise):
  - Rendering images (per-image)
  - Encoding video (seconds encoded)
- Output is forced to `yuv420p` for broad compatibility.

### Add background audio to the slideshow (optional)
- Script location: `scripts/post_audio.sh` (make sure it’s executable)
- Requirements: `ffmpeg`, `ffprobe`, and `bc` (for the script’s float math)
  - macOS: `brew install ffmpeg bc`
  - Linux: install via your distro package manager
- Usage examples (run after your MP4 is rendered):

Add all audio files from a directory, crossfade between tracks, normalize loudness, and fade out the ending:
```bash
bash scripts/post_audio.sh \
  --video slideshow.mp4 \
  --audio_dir ./music \
  --out slideshow_with_audio.mp4 \
  --bitrate 192k \
  --codec aac \
  --fade 3 \
  --crossfade 1 \
  --loudnorm
```

Specify files explicitly (no crossfade):
```bash
bash scripts/post_audio.sh \
  --video slideshow.mp4 \
  --audio_files track1.mp3 track2.m4a \
  --out slideshow_with_audio.mp4 \
  --crossfade 0
```

Notes:
- If playlist duration >= video, the script trims the audio to video length and fades the last `--fade` seconds.
- If playlist duration < video, it loops the playlist and cuts at video length, applying the end fade.
- The video stream is copied (no re-encode). Only audio is encoded per `--codec`/`--bitrate`.

### Troubleshooting
- FFmpeg not found: Ensure `ffmpeg` is installed and available in your PATH (`ffmpeg -version`).
- Image orientation issues: EXIF orientation is respected; if a file fails to load, it will be kept but logged.
- If you hit Pillow or imagehash import errors, install deps: `pip install -r requirements.txt`.
