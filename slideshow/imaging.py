from moviepy.editor import ImageClip


def make_image_clip(path, duration, size, fit="contain", bg_color=(0, 0, 0)):
    """
    Returns an ImageClip scaled to fit the target 'size' (W,H) with letterbox/pillarbox as needed.
    fit='contain' keeps full image with bars; fit='cover' fills frame (may crop).
    """
    W, H = size
    clip = ImageClip(str(path)).set_duration(duration)

    if fit == "cover":
        iw, ih = clip.size
        scale = max(W / iw, H / ih)
        clip = clip.resize(scale).crop(width=W, height=H, x_center=clip.w / 2, y_center=clip.h / 2)
    else:
        iw, ih = clip.size
        scale = min(W / iw, H / ih)
        clip = clip.resize(scale)
        clip = clip.on_color(size=size, color=bg_color, pos=("center", "center"))

    return clip


