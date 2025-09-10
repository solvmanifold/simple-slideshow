import argparse, random, os, sys
import hashlib
from pathlib import Path
from moviepy.editor import ImageClip, ColorClip, concatenate_videoclips, vfx

def make_image_clip(path, duration, size, fit="contain", bg_color=(0,0,0)):
    """
    Returns an ImageClip scaled to fit the target 'size' (W,H) with letterbox/pillarbox as needed.
    fit='contain' keeps full image with bars; fit='cover' fills frame (may crop vertically).
    """
    W, H = size
    clip = ImageClip(str(path)).set_duration(duration)

    if fit == "cover":
        # scale to cover, then center-crop
        iw, ih = clip.size
        scale = max(W/iw, H/ih)
        clip = clip.resize(scale).crop(width=W, height=H, x_center=clip.w/2, y_center=clip.h/2)
    else:
        # contain: scale to fit, then pad
        iw, ih = clip.size
        scale = min(W/iw, H/ih)
        clip = clip.resize(scale)
        # pad to exact size
        clip = clip.on_color(size=size, color=bg_color, pos=('center','center'))

    return clip

def build_crossfade(clips, crossfade, method="compose"):
    """
    Cross-dissolve between adjacent clips by k=crossfade seconds.
    We explicitly apply .crossfadein(k) to each clip (except the first)
    and overlap them via padding=-k.
    """
    if crossfade <= 0:
        return concatenate_videoclips(clips, method=method)

    processed = [clips[0]]
    for c in clips[1:]:
        k = min(crossfade, c.duration / 2 - 0.01) if c.duration > 0.02 else 0
        processed.append(c.crossfadein(k) if k > 0 else c)

    return concatenate_videoclips(processed, method=method, padding=-crossfade)

def build_fade_to_black(clips, fade, size, bg_color=(0,0,0)):
    """
    Applies fade in/out to each clip and inserts short black frames if desired.
    """
    processed = []
    black = ColorClip(size, color=bg_color, duration=fade) if fade > 0 else None
    for i, c in enumerate(clips):
        cc = c
        if fade > 0:
            # ensure fade doesn't exceed half the clip duration
            f = min(fade, c.duration/2 - 0.01) if c.duration > 0.02 else 0
            if f > 0:
                cc = cc.fx(vfx.fadein, f).fx(vfx.fadeout, f)
        processed.append(cc)
        if black and i < len(clips)-1:
            processed.append(black)
    return concatenate_videoclips(processed, method="compose")

def main():
    p = argparse.ArgumentParser(description="Simple randomized slideshow -> MP4")
    p.add_argument("--images_dir", required=True, help="Directory with images")
    p.add_argument("--out", default="slideshow.mp4", help="Output MP4 filename")
    p.add_argument("--seconds", type=float, default=5.0, help="Per-image duration (n)")
    p.add_argument("--transition", choices=["cross", "black", "none"], default="cross",
                   help="Transition type: cross = dissolve, black = fade to black, none = hard cut")
    p.add_argument("--tsec", type=float, default=0.7, help="Transition length (k)")
    p.add_argument("--fps", type=int, default=30, help="Frames per second")
    p.add_argument("--size", default="1920x1080", help="Video size WxH (e.g., 1920x1080)")
    p.add_argument("--fit", choices=["contain", "cover"], default="contain",
                   help="contain keeps whole image with bars; cover fills frame (may crop)")
    p.add_argument("--shuffle_seed", type=int, default=None, help="Random seed for reproducible order")
    p.add_argument("--codec", default="libx264", help="Video codec")
    p.add_argument("--crf", type=int, default=18, help="x264 quality (lower = higher quality)")
    p.add_argument("--preset", default="medium", help="x264 preset: ultrafast .. veryslow")
    args = p.parse_args()

    try:
        W, H = map(int, args.size.lower().split("x"))
    except:
        print("Invalid --size. Use WxH, e.g., 1920x1080", file=sys.stderr)
        sys.exit(2)

    img_exts = {".jpg",".jpeg",".png",".bmp",".tif",".tiff",".webp"}
    files = [p for p in sorted(Path(args.images_dir).iterdir())
             if p.suffix.lower() in img_exts and p.is_file()]

    def md5sum(path):
        h = hashlib.md5()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()

    # Deduplicate by file content (hash)
    unique_files = []
    seen = set()
    for f in files:
        h = md5sum(f)
        if h not in seen:
            seen.add(h)
            unique_files.append(f)
        else:
            print(f"Skipping duplicate: {f}", file=sys.stderr)

    files = unique_files

    if not files:
        print("No images found.", file=sys.stderr)
        sys.exit(1)

    if args.shuffle_seed is not None:
        random.seed(args.shuffle_seed)
    random.shuffle(files)

    # Build clips
    clips = [make_image_clip(f, args.seconds, (W,H), fit=args.fit) for f in files]

    # Build transitions
    if args.transition == "cross":
        final = build_crossfade(clips, args.tsec, method="compose")
    elif args.transition == "black":
        final = build_fade_to_black(clips, args.tsec, (W,H))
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
