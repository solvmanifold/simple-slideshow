from moviepy.editor import ColorClip, concatenate_videoclips, vfx


def build_crossfade(clips, crossfade, method="compose"):
    """
    Cross-dissolve between adjacent clips by k=crossfade seconds.
    Apply .crossfadein(k) to each clip (except the first) and overlap via padding=-k.
    """
    if crossfade <= 0:
        return concatenate_videoclips(clips, method=method)

    processed = [clips[0]]
    for c in clips[1:]:
        k = min(crossfade, c.duration / 2 - 0.01) if c.duration > 0.02 else 0
        processed.append(c.crossfadein(k) if k > 0 else c)

    return concatenate_videoclips(processed, method=method, padding=-crossfade)


def build_fade_to_black(clips, fade, size, bg_color=(0, 0, 0)):
    """
    Fade each clip in/out by 'fade' seconds and separate them with a black spacer of length 'fade'.
    """
    processed = []
    black = ColorClip(size, color=bg_color, duration=fade) if fade > 0 else None
    for i, c in enumerate(clips):
        cc = c
        if fade > 0:
            f = min(fade, c.duration / 2 - 0.01) if c.duration > 0.02 else 0
            if f > 0:
                cc = cc.fx(vfx.fadein, f).fx(vfx.fadeout, f)
        processed.append(cc)
        if black and i < len(clips) - 1:
            processed.append(black)
    return concatenate_videoclips(processed, method="compose")


