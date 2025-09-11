#!/usr/bin/env python3
import argparse
import random
import os
import sys
import time
import tempfile
import hashlib
import json
import math
from pathlib import Path

from moviepy.editor import concatenate_videoclips
from slideshow.imaging import make_image_clip
from slideshow.transitions import build_crossfade, build_fade_to_black
from slideshow.dedupe import exact_dedupe, near_dedupe
try:
    from proglog import ProgressBarLogger  # moviepy dependency
except Exception:
    ProgressBarLogger = None

# Removed in favor of package modules

# ------------- Main ------------- #

def main():
    p = argparse.ArgumentParser(description="Simple randomized slideshow -> MP4")
    p.add_argument("--images_dir", required=True, help="Directory with images")
    p.add_argument("--out", default="slideshow.mp4", help="Output MP4 filename")
    p.add_argument("--seconds", type=float, default=5.0, help="Per-image duration (n)")
    p.add_argument("--transition", choices=["cross", "black", "none"], default="cross",
                   help="Transition type: cross=dissolve, black=fade to black, none=hard cut")
    p.add_argument("--tsec", type=float, default=0.7, help="Transition length (k)")
    p.add_argument("--fps", type=int, default=30, help="Frames per second")
    p.add_argument("--size", default="1920x1080", help="Video size WxH (e.g., 1920x1080)")
    p.add_argument("--fit", choices=["contain", "cover"], default="contain",
                   help="contain keeps whole image with bars; cover fills frame (may crop)")
    p.add_argument("--shuffle_seed", type=int, default=None, help="Random seed for reproducible order")
    p.add_argument("--codec", default="libx264", help="Video codec (e.g., libx264 or h264_videotoolbox)")
    p.add_argument("--crf", type=int, default=18, help="Quality (lower=better). For h264_videotoolbox, start at 20–22.")
    p.add_argument("--preset", default="medium", help="x264 preset: ultrafast..veryslow (ignored by videotoolbox)")
    p.add_argument("--yes", action="store_true", help="Proceed without interactive confirmation")
    # Estimation controls
    p.add_argument("--est_samples", type=int, default=4,
                   help="Number of random images to include in bitrate sample (default 4)")
    p.add_argument("--est_min_sample_seconds", type=float, default=6.0,
                   help="Minimum duration for the bitrate sample timeline (default 6s)")
    p.add_argument("--est_margin", type=float, default=1.25,
                   help="Safety margin multiplier for size estimate (default 1.25x)")

    # Near-duplicate controls
    p.add_argument("--near_dedupe", action="store_true",
                   help="Skip near-duplicate images using perceptual hash (phash)")
    p.add_argument("--near_threshold", type=int, default=6,
                   help="Max Hamming distance to consider images near-duplicates (phash). Typical 5–8.")
    p.add_argument("--dry_run", action="store_true",
                   help="Report near-duplicates but do not remove them")
    p.add_argument("--report", default=None,
                   help="Write TSV report of kept/skipped/replaced images")

    args = p.parse_args()

    # Parse size
    try:
        W, H = map(int, args.size.lower().split("x"))
    except Exception:
        print("Invalid --size. Use WxH, e.g., 1920x1080", file=sys.stderr)
        sys.exit(2)

    # Collect files
    img_exts = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
    try:
        all_entries = sorted(Path(args.images_dir).iterdir())
    except FileNotFoundError:
        print(f"Directory not found: {args.images_dir}", file=sys.stderr)
        sys.exit(2)

    files = [p for p in all_entries if p.suffix.lower() in img_exts and p.is_file()]

    # Exact dedupe (always on)
    files = exact_dedupe(files)

    if not files:
        print("No images found.", file=sys.stderr)
        sys.exit(1)

    # Optional near-duplicate dedupe
    if args.near_dedupe:
        files = near_dedupe(files, threshold=args.near_threshold,
                            dry_run=args.dry_run, report_path=args.report)
        # In dry-run mode, stop after reporting; do not render MP4
        if args.dry_run:
            print("Dry-run: near-duplicate analysis completed; not creating MP4. Use --report to write a TSV.", file=sys.stderr)
            sys.exit(0)

    # Randomize
    if args.shuffle_seed is not None:
        random.seed(args.shuffle_seed)
    random.shuffle(files)

    # ---- Estimate total time & confirm ----
    num_images = len(files)
    if args.transition == "cross":
        est_duration = num_images * args.seconds - max(0, (num_images - 1)) * args.tsec
    elif args.transition == "black":
        est_duration = num_images * args.seconds + max(0, (num_images - 1)) * args.tsec
    else:
        est_duration = num_images * args.seconds

    # Estimate render (image processing) time by sampling a few images
    render_time_per_image = None
    try:
        if num_images > 0:
            sample_k = min(5, num_images)
            start_t = time.time()
            for i in range(sample_k):
                make_image_clip(files[i], args.seconds, (W, H), fit=args.fit)
            elapsed = time.time() - start_t
            if elapsed > 0:
                render_time_per_image = elapsed / sample_k
    except Exception:
        render_time_per_image = None

    if render_time_per_image is not None:
        est_render_seconds = int(render_time_per_image * num_images)
    else:
        # Fallback heuristic for render stage
        est_render_seconds = int(0.03 * num_images)

    encode_sample_seconds = 1.0
    encode_time_per_second = None
    bytes_per_second_est = None
    try:
        if num_images > 0:
            # Build a short representative sample timeline using random images (no O(n) shuffles)
            rng = random.Random(42 if args.shuffle_seed is None else args.shuffle_seed)
            initial_k = max(2, min(args.est_samples, num_images))
            chosen = set(rng.sample(range(num_images), initial_k))
            sample_files = [files[i] for i in chosen]
            sample_clips = [make_image_clip(f, args.seconds, (W, H), fit=args.fit) for f in sample_files]
            if args.transition == "cross":
                sample_final = build_crossfade(sample_clips, args.tsec, method="compose")
            elif args.transition == "black":
                sample_final = build_fade_to_black(sample_clips, args.tsec, (W, H))
            else:
                sample_final = concatenate_videoclips(sample_clips, method="compose")

            # Ensure the sample timeline is at least est_min_sample_seconds by appending more random clips
            sample_duration = float(sample_final.duration)
            tries = 0
            while sample_duration < args.est_min_sample_seconds and len(chosen) < num_images:
                # Randomly pick a new index not yet chosen
                idx = rng.randrange(num_images)
                tries += 1
                if idx in chosen:
                    if tries < 5:
                        continue
                    # fallback to guaranteed unique pick if too many collisions
                    remaining = [i for i in range(num_images) if i not in chosen]
                    if not remaining:
                        break
                    idx = rng.choice(remaining)
                chosen.add(idx)
                sample_files.append(files[idx])
                sample_clips.append(make_image_clip(files[idx], args.seconds, (W, H), fit=args.fit))
                if args.transition == "cross":
                    sample_final = build_crossfade(sample_clips, args.tsec, method="compose")
                elif args.transition == "black":
                    sample_final = build_fade_to_black(sample_clips, args.tsec, (W, H))
                else:
                    sample_final = concatenate_videoclips(sample_clips, method="compose")
                sample_duration = float(sample_final.duration)

            sample_duration = max(0.25, float(sample_final.duration))
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
                tmp_path = tmp.name
            start_t = time.time()
            sample_final.set_fps(args.fps).write_videofile(
                tmp_path,
                codec=args.codec,
                audio=False,
                fps=args.fps,
                preset=args.preset,
                bitrate=None,
                threads=os.cpu_count(),
                ffmpeg_params=["-crf", str(args.crf), "-pix_fmt", "yuv420p"],
                verbose=False,
                logger=None,
            )
            elapsed = time.time() - start_t
            try:
                sample_size_bytes = os.path.getsize(tmp_path)
            except Exception:
                sample_size_bytes = None
            try:
                os.remove(tmp_path)
            except Exception:
                pass
            if elapsed > 0.05:
                encode_time_per_second = elapsed / sample_duration
            if sample_size_bytes and sample_duration > 0:
                bytes_per_second_est = sample_size_bytes / sample_duration
    except Exception:
        encode_time_per_second = None

    if encode_time_per_second is not None:
        est_encode_seconds = max(1, int(est_duration * encode_time_per_second))
    else:
        heuristic_factor = 0.25 if args.codec == "h264_videotoolbox" else 0.5
        est_encode_seconds = max(1, int(est_duration / heuristic_factor))

    est_total_seconds = est_render_seconds + est_encode_seconds

    # Estimate output size (bytes)
    if bytes_per_second_est is None:
        # Heuristic bitrate (bits per second) -> bytes per second
        if args.codec == "h264_videotoolbox":
            # Hardware encoder tends to be a bit higher at same CRF
            if args.crf <= 18:
                fallback_bps = 10_000_000
            elif args.crf <= 22:
                fallback_bps = 7_000_000
            else:
                fallback_bps = 5_000_000
        else:
            # libx264 typical ranges for 1080p at these CRFs
            if args.crf <= 18:
                fallback_bps = 9_000_000
            elif args.crf <= 22:
                fallback_bps = 6_000_000
            else:
                fallback_bps = 4_000_000
        bytes_per_second_est = fallback_bps / 8.0
    # Apply safety margin
    est_size_bytes = int(math.ceil(max(1.0, est_duration) * bytes_per_second_est * max(1.0, args.est_margin)))

    def _fmt_seconds(total_s: int) -> str:
        m, s = divmod(total_s, 60)
        h, m = divmod(m, 60)
        if h:
            return f"{h}h {m}m {s}s"
        if m:
            return f"{m}m {s}s"
        return f"{s}s"

    def _fmt_bytes(num_bytes: int) -> str:
        units = ["B", "KB", "MB", "GB", "TB"]
        v = float(num_bytes)
        i = 0
        while v >= 1024 and i < len(units) - 1:
            v /= 1024.0
            i += 1
        if i <= 1:
            return f"{int(v)} {units[i]}"
        return f"{v:.1f} {units[i]}"

    print(f"About to render {num_images} images -> ~{est_duration:.1f}s video at {args.fps}fps")
    print(f"Estimated image processing time: {_fmt_seconds(est_render_seconds)}")
    print(f"Estimated encoding time: {_fmt_seconds(est_encode_seconds)}")
    print(f"Estimated total time: {_fmt_seconds(est_total_seconds)}")
    print(f"Estimated output size: {_fmt_bytes(est_size_bytes)}")

    if not args.yes:
        try:
            resp = input("Proceed to create the MP4? [y/N]: ").strip().lower()
        except EOFError:
            resp = ""
        if resp not in ("y", "yes"):
            print("Aborting by user request.")
            sys.exit(0)

    # Build clips with per-image progress
    try:
        from tqdm import tqdm  # type: ignore
    except Exception:
        tqdm = None

    clips = []
    iterator = files
    if tqdm is not None:
        iterator = tqdm(files, desc="Rendering images", unit="img")
    for f in iterator:
        clips.append(make_image_clip(f, args.seconds, (W, H), fit=args.fit))

    # Build transitions
    if args.transition == "cross":
        final = build_crossfade(clips, args.tsec, method="compose")
    elif args.transition == "black":
        final = build_fade_to_black(clips, args.tsec, (W, H))
    else:
        final = concatenate_videoclips(clips, method="compose")

    # Export
    final = final.set_fps(args.fps)
    # Create encoding progress bar logger if available
    encoding_logger = None
    if ProgressBarLogger is not None:
        try:
            from tqdm import tqdm as _tqdm  # type: ignore

            class TqdmWriteVideoLogger(ProgressBarLogger):  # type: ignore
                def __init__(self):
                    super().__init__()
                    self._bar = None

                def bars_callback(self, bar, attr, value, old_value=None):
                    # MoviePy uses bar 't' for time (seconds) during write_videofile
                    if bar != "t":
                        return
                    if attr == "total":
                        try:
                            total = int(value) if value is not None else None
                            if total is not None and total > 0:
                                self._bar = _tqdm(total=total, desc="Encoding video", unit="s")
                        except Exception:
                            self._bar = None
                    elif attr == "index":
                        if self._bar is not None:
                            try:
                                self._bar.n = int(value) if value is not None else self._bar.n
                                self._bar.refresh()
                            except Exception:
                                pass
                    elif attr == "close":
                        if self._bar is not None:
                            try:
                                self._bar.close()
                            except Exception:
                                pass

            encoding_logger = TqdmWriteVideoLogger()
        except Exception:
            encoding_logger = None

    final.write_videofile(
        args.out,
        codec=args.codec,
        audio=False,
        fps=args.fps,
        preset=args.preset,
        bitrate=None,
        threads=os.cpu_count(),
        ffmpeg_params=["-crf", str(args.crf), "-pix_fmt", "yuv420p"],
        logger=encoding_logger,
    )

if __name__ == "__main__":
    main()
