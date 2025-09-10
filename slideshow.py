#!/usr/bin/env python3
import argparse
import random
import os
import sys
import hashlib
import json
from pathlib import Path

from moviepy.editor import concatenate_videoclips
from slideshow.imaging import make_image_clip
from slideshow.transitions import build_crossfade, build_fade_to_black
from slideshow.dedupe import exact_dedupe, near_dedupe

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

    # Build clips
    clips = [make_image_clip(f, args.seconds, (W, H), fit=args.fit) for f in files]

    # Build transitions
    if args.transition == "cross":
        final = build_crossfade(clips, args.tsec, method="compose")
    elif args.transition == "black":
        final = build_fade_to_black(clips, args.tsec, (W, H))
    else:
        final = concatenate_videoclips(clips, method="compose")

    # Export
    final = final.set_fps(args.fps)
    final.write_videofile(
        args.out,
        codec=args.codec,
        audio=False,
        fps=args.fps,
        preset=args.preset,
        bitrate=None,
        threads=os.cpu_count(),
        ffmpeg_params=["-crf", str(args.crf), "-pix_fmt", "yuv420p"]
    )

if __name__ == "__main__":
    main()
