import sys
import hashlib
from pathlib import Path


def md5sum(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def exact_dedupe(files):
    """
    Keep first file for each MD5; log skips.
    """
    unique_files = []
    seen = set()
    for f in files:
        try:
            h = md5sum(f)
        except Exception as e:
            print(f"MD5 failed for {f}: {e}", file=sys.stderr)
            unique_files.append(f)
            continue
        if h not in seen:
            seen.add(h)
            unique_files.append(f)
        else:
            print(f"Skipping exact duplicate: {f}", file=sys.stderr)
    return unique_files


def try_import_nearhash():
    try:
        from PIL import Image, ImageOps  # noqa: F401
        import imagehash  # noqa: F401
        return True, None
    except Exception as e:
        return False, e


def load_for_hash(path):
    from PIL import Image, ImageOps
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)  # respect orientation
    if img.mode not in ("L", "RGB"):
        img = img.convert("RGB")
    return img


def perceptual_hash(path):
    import imagehash
    img = load_for_hash(path)
    return imagehash.phash(img, hash_size=8)  # 64-bit hash


def pick_better(a: Path, b: Path) -> Path:
    """
    Prefer higher resolution; tie-breaker: larger file size.
    """
    from PIL import Image
    try:
        wa, ha = Image.open(a).size
        wb, hb = Image.open(b).size
        res_a, res_b = wa * ha, wb * hb
    except Exception:
        res_a = res_b = -1
    if res_a != -1 and res_b != -1 and res_a != res_b:
        return a if res_a > res_b else b
    sa, sb = a.stat().st_size, b.stat().st_size
    return a if sa >= sb else b


def near_dedupe(files, threshold=6, dry_run=False, report_path=None):
    """
    Group near-duplicates by perceptual similarity (pHash Hamming distance <= threshold).
    Keep the 'best' representative in each group.
    """
    ok, err = try_import_nearhash()
    if not ok:
        print(
            "Near-dedupe requested but missing dependencies. Install with:\n"
            "  pip install imagehash Pillow\n"
            f"Error: {err}",
            file=sys.stderr,
        )
        sys.exit(2)

    import csv
    kept = []
    reps = []           # list of (rep_path, rep_hash)
    report_rows = []

    for f in files:
        try:
            h = perceptual_hash(f)
        except Exception as e:
            print(f"pHash failed for {f}: {e}", file=sys.stderr)
            kept.append(f)
            if report_path:
                report_rows.append(["kept", str(f), "hash-failed"])
            continue

        matched_idx = None
        for i, (rp, rh) in enumerate(reps):
            if (h - rh) <= threshold:
                matched_idx = i
                break

        if matched_idx is None:
            reps.append((f, h))
            kept.append(f)
            if report_path:
                report_rows.append(["kept", str(f), "new-representative"])
        else:
            rp, rh = reps[matched_idx]
            better = pick_better(rp, f)
            if dry_run:
                action = "would-replace" if better == f else "would-skip"
                print(f"[dry-run] near-duplicate: {f} ~ {rp} (d<={threshold}) -> {action}", file=sys.stderr)
                if report_path:
                    rep_or_reason = f"~ {rp}"
                    status = "near-dup-would-replace" if better == f else "near-dup-would-skip"
                    report_rows.append([status, str(f), rep_or_reason])
            else:
                if better == f:
                    reps[matched_idx] = (f, h)
                    kpos = kept.index(rp)
                    kept[kpos] = f
                    print(f"Replacing near-duplicate with higher quality:\n  old: {rp}\n  new: {f}", file=sys.stderr)
                    if report_path:
                        report_rows.append(["replaced", str(rp), f"by {f}"])
                else:
                    print(f"Skipping near-duplicate: {f} (similar to {rp})", file=sys.stderr)
                    if report_path:
                        report_rows.append(["skipped", str(f), f"~ {rp}"])

    if report_path:
        with open(report_path, "w", newline="") as f:
            w = csv.writer(f, delimiter="\t")
            w.writerow(["status", "path", "rep_or_reason"])
            w.writerows(report_rows)

    return files if dry_run else kept


