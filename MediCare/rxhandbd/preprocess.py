import base64
import io
from collections import deque
from pathlib import Path
from typing import Dict, Sequence, Tuple, Union

import numpy as np
from PIL import Image, ImageFilter

ImageInput = Union[Image.Image, str, Path, bytes, bytearray, io.BytesIO]


def _remove_border_stray_components(ink_mask: np.ndarray) -> np.ndarray:
    """
    Remove small stray ink fragments from adjacent prescription lines that only
    touch the very top or bottom border and never enter the central word band.
    """
    h, w = ink_mask.shape
    cleaned = ink_mask.copy()
    total_ink = int(ink_mask.sum())
    max_area = int(0.08 * total_ink)
    if max_area <= 0:
        return cleaned

    top_limit = int(0.22 * h)
    bot_limit = int(0.82 * h)
    ink_flat = ink_mask.ravel()
    visited = bytearray(h * w)
    deltas = (-w - 1, -w, -w + 1, -1, 1, w - 1, w, w + 1)

    for start_y in (0, h - 1):
        xs = np.where(ink_mask[start_y])[0]
        if xs.size == 0:
            continue
        row_off = start_y * w
        is_top = start_y == 0
        for start_x in xs.tolist():
            start_idx = row_off + start_x
            if visited[start_idx]:
                continue
            queue = deque([start_idx])
            visited[start_idx] = 1
            comp = []
            aborted = False
            while queue:
                cidx = queue.popleft()
                cy = cidx // w
                if (is_top and cy >= top_limit) or (not is_top and cy <= bot_limit):
                    aborted = True
                    break
                comp.append(cidx)
                if len(comp) >= max_area:
                    aborted = True
                    break
                cx = cidx - cy * w
                for d in deltas:
                    nidx = cidx + d
                    if 0 <= nidx < h * w and not visited[nidx] and ink_flat[nidx]:
                        nx = nidx % w
                        if abs(nx - cx) <= 1:
                            visited[nidx] = 1
                            queue.append(nidx)

            if not aborted and comp:
                cleaned_flat = cleaned.ravel()
                for idx in comp:
                    cleaned_flat[idx] = False
    return cleaned


def _extract_ink_crop(img: Image.Image, pad_frac: float = 0.04) -> np.ndarray:
    """Invert grayscale crop, filter border stray ink, and tightly crop ink region."""
    gray_img = img if img.mode == "L" else img.convert("L")
    gray = np.asarray(gray_img, dtype=np.uint8)
    inv = 255 - gray
    ink_mask = inv > 55

    if ink_mask.any():
        cleaned = _remove_border_stray_components(ink_mask)
        if cleaned.any():
            inv = np.where(cleaned | (~ink_mask), inv, 0).astype(np.uint8)
            ys, xs = np.where(cleaned)
        else:
            ys, xs = np.where(ink_mask)

        h, w = inv.shape
        y0, y1 = int(ys.min()), int(ys.max())
        x0, x1 = int(xs.min()), int(xs.max())
        pad_y = max(4, int((y1 - y0 + 1) * pad_frac))
        pad_x = max(6, int((x1 - x0 + 1) * pad_frac))
        y0 = max(0, y0 - pad_y)
        y1 = min(h, y1 + 1 + pad_y)
        x0 = max(0, x0 - pad_x)
        x1 = min(w, x1 + 1 + pad_x)
        return np.array(inv[y0:y1, x0:x1], copy=True)
    return np.array(inv, copy=True)


def _resize_and_normalize_crop(
    crop: np.ndarray, out_height: int, out_width: int
) -> np.ndarray:
    pil_crop = Image.fromarray(crop, mode="L")
    resized = pil_crop.resize((out_width, out_height), resample=Image.Resampling.BILINEAR)
    arr = np.asarray(resized, dtype=np.uint8)
    mx = int(arr.max())
    if mx > 30:
        arr = np.clip((arr.astype(np.float32) * (255.0 / mx)), 0, 255).astype(np.uint8)
    return arr


def preprocess_multi_sizes(
    img: Image.Image,
    sizes: Sequence[Tuple[int, int]],
    pad_frac: float = 0.04,
) -> Dict[Tuple[int, int], np.ndarray]:
    """Preprocess an image once and resize the extracted ink crop to multiple target sizes."""
    crop = _extract_ink_crop(img, pad_frac=pad_frac)
    out: Dict[Tuple[int, int], np.ndarray] = {}
    for sz in sizes:
        key = (int(sz[0]), int(sz[1]))
        if key not in out:
            out[key] = _resize_and_normalize_crop(crop, key[0], key[1])
    return out


def preprocess_image(
    img: Image.Image,
    out_height: int = 48,
    out_width: int = 224,
    pad_frac: float = 0.04,
) -> np.ndarray:
    """
    Convert a black-on-white prescription crop into an inverted uint8
    array of shape (out_height, out_width) where ink=255 and background=0.
    """
    crop = _extract_ink_crop(img, pad_frac=pad_frac)
    return _resize_and_normalize_crop(crop, out_height, out_width)


def load_and_preprocess(path: str, out_size: Tuple[int, int] = (48, 224)) -> np.ndarray:
    with Image.open(path) as im:
        return preprocess_image(im, out_height=out_size[0], out_width=out_size[1])


def to_rgb(pil_img: Image.Image) -> Image.Image:
    """Flatten transparency onto white and convert to RGB."""
    if pil_img.mode in ("RGBA", "LA") or (
        pil_img.mode == "P" and "transparency" in pil_img.info
    ):
        rgba = pil_img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(bg, rgba).convert("RGB")
    return pil_img.convert("RGB")


def normalize_camera_lighting(pil_img: Image.Image) -> Tuple[Image.Image, bool]:
    """
    Normalize uneven camera/phone shadows onto clean white paper so
    preprocess_image's ink threshold separates pen strokes cleanly.
    Skips already-clean white-background dataset crops.
    """
    gray = pil_img if pil_img.mode == "L" else pil_img.convert("L")
    arr = np.asarray(gray, dtype=np.float32)
    step = 4 if min(gray.size) >= 128 else (2 if min(gray.size) >= 32 else 1)
    sample = arr[::step, ::step]
    bg_median = float(np.percentile(sample, 75))
    if bg_median >= 230.0 and float(np.percentile(sample, 25)) >= 210.0:
        return pil_img, False

    radius = max(12, min(gray.size) // 6)
    bg = gray.filter(ImageFilter.BoxBlur(radius=radius))
    bg_arr = np.maximum(np.asarray(bg, dtype=np.float32), 1.0)
    norm = np.clip((arr / bg_arr) * 245.0, 0.0, 255.0)
    hi = float(np.percentile(norm, 85))
    lo = float(np.percentile(norm, 5))
    if hi > lo + 12.0:
        norm = np.clip((norm - lo) / (hi - lo) * 255.0, 0.0, 255.0)
    return Image.fromarray(norm.astype(np.uint8), mode="L").convert("RGB"), True


def looks_like_multiline_page(pil_img: Image.Image) -> bool:
    """Detect tall/large multi-line document photos that need cropping to a single word."""
    w, h = pil_img.size
    return h >= 420 and w >= 360 and (h / max(1, w)) >= 0.75


def _find_contiguous_runs(mask: np.ndarray, min_len: int = 1, max_gap: int = 0):
    """Find (start, end) index runs where mask is True, bridging gaps <= max_gap."""
    n = len(mask)
    if n == 0 or not mask.any():
        return []
    runs = []
    i = 0
    while i < n:
        if not mask[i]:
            i += 1
            continue
        start = i
        while i < n and mask[i]:
            i += 1
        end = i
        if runs and start - runs[-1][1] <= max_gap:
            runs[-1] = (runs[-1][0], end)
        else:
            runs.append((start, end))
    return [(s, e) for s, e in runs if (e - s) >= min_len]


def segment_prescription_lines(
    pil_img: Image.Image,
    *,
    max_lines: int = 40,
    max_words: int = 110,
    already_normalized: bool = False,
):
    """
    Segment a prescription photo into horizontal text lines and word crops.
    Returns a list of lines, where each line is a list of cropped RGB PIL Images.
    """
    rgb = pil_img if pil_img.mode == "RGB" else to_rgb(pil_img)
    w, h = rgb.size
    max_dim = 1400
    if max(w, h) > max_dim:
        scale = max_dim / max(w, h)
        rgb = rgb.resize(
            (max(1, int(w * scale)), max(1, int(h * scale))),
            resample=Image.Resampling.LANCZOS,
        )

    if already_normalized:
        norm_img = rgb
    else:
        norm_img, _ = normalize_camera_lighting(rgb)
    gray = np.asarray(norm_img.convert("L"), dtype=np.float32)
    nh, nw = gray.shape

    bg_level = float(np.percentile(gray, 82))
    inv = np.clip(bg_level - gray, 0.0, 255.0)
    fg_vals = inv[inv > 12.0]
    ink_thresh = max(28.0, float(np.percentile(fg_vals, 35)) if fg_vals.size > 0 else 35.0)
    ink = inv > ink_thresh

    if not ink.any():
        return [[norm_img]]

    # Remove horizontal/vertical ruled divider lines and table borders before line projection
    row_counts_raw = ink.sum(axis=1)
    ink[row_counts_raw > int(nw * 0.52), :] = False
    col_counts_raw = ink.sum(axis=0)
    ink[:, col_counts_raw > int(nh * 0.45)] = False

    if not ink.any():
        return [[norm_img]]

    # Horizontal projection for lines
    row_counts = ink.sum(axis=1)
    min_row_ink = max(3, int(nw * 0.003))
    line_runs = _find_contiguous_runs(
        row_counts >= min_row_ink,
        min_len=max(7, int(nh * 0.01)),
        max_gap=max(4, int(nh * 0.008)),
    )

    if not line_runs:
        return [[norm_img]]

    lines_out = []
    word_total = 0
    for y0, y1 in line_runs:
        line_h = y1 - y0
        if line_h > int(nh * 0.55) and len(line_runs) > 1:
            continue
        band = ink[y0:y1, :]
        col_counts = band.sum(axis=0)
        word_gap = max(10, min(36, int(line_h * 0.42)))
        word_runs = _find_contiguous_runs(
            col_counts > 0,
            min_len=max(8, int(line_h * 0.28)),
            max_gap=word_gap,
        )
        # If there's only 1 line and 1 word, return the clean normalized image directly
        if len(line_runs) == 1 and len(word_runs) <= 1 and not looks_like_multiline_page(rgb):
            return [[norm_img]]

        line_crops = []
        for x0, x1 in word_runs:
            sub_ink = band[:, x0:x1]
            if int(sub_ink.sum()) < 16:
                continue
            ys_local = np.where(sub_ink.any(axis=1))[0]
            if ys_local.size == 0:
                continue
            wy0 = max(0, y0 + int(ys_local.min()) - 4)
            wy1 = min(nh, y0 + int(ys_local.max()) + 5)
            wx0 = max(0, x0 - 6)
            wx1 = min(nw, x1 + 6)
            if (wx1 - wx0) < 10 or (wy1 - wy0) < 7:
                continue
            line_crops.append(norm_img.crop((wx0, wy0, wx1, wy1)))
            word_total += 1
            if word_total >= max_words:
                break
        if line_crops:
            lines_out.append(line_crops)
        if len(lines_out) >= max_lines or word_total >= max_words:
            break

    return lines_out if lines_out else [[norm_img]]


def decode_base64_image(raw_b64: str) -> Image.Image:
    """Decode raw base64 or data-URI string into a loaded PIL Image."""
    payload = raw_b64.strip()
    if payload.startswith("data:") and "," in payload:
        payload = payload.split(",", 1)[1]
    raw_bytes = base64.b64decode(payload, validate=True)
    im = Image.open(io.BytesIO(raw_bytes))
    im.load()
    return im


def load_pil_image(source: ImageInput, image_label: str = "") -> Tuple[Image.Image, str]:
    """Coerce PIL.Image, file path, raw bytes, BytesIO, or base64 string into (PIL.Image, label)."""
    if isinstance(source, Image.Image):
        im = source.copy()
        im.load()
        return im, image_label or "<memory>"

    if isinstance(source, (bytes, bytearray)):
        im = Image.open(io.BytesIO(bytes(source)))
        im.load()
        return im, image_label or "<bytes>"

    if isinstance(source, io.BytesIO):
        source.seek(0)
        im = Image.open(source)
        im.load()
        return im, image_label or "<stream>"

    if isinstance(source, Path):
        with Image.open(source) as im:
            im.load()
            return im.copy(), image_label or str(source)

    if isinstance(source, str):
        text = source.strip()
        if text.startswith("data:image/") or (
            len(text) > 128 and not Path(text).exists()
        ):
            im = decode_base64_image(text)
            return im, image_label or "<base64>"
        p = Path(text)
        with Image.open(p) as im:
            im.load()
            return im.copy(), image_label or str(p)

    raise TypeError(f"Unsupported image input type: {type(source).__name__}")
