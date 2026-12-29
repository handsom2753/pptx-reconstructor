from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image, ImageOps
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE


@dataclass
class ExtractedSlide:
    slide_index: int
    slide_width_emu: int
    slide_height_emu: int
    image: Optional[Image.Image]
    is_empty: bool = False
    error: Optional[str] = None


def _trim_uniform_margins(img: Image.Image, tolerance: int = 12) -> Image.Image:
    """Trim uniform outer margins (e.g. white/blackletterbox) if present."""
    rgb = img.convert("RGB")
    arr = np.asarray(rgb)
    if arr.size == 0:
        return img
    bg = arr[0, 0].astype(np.int16)
    diff = np.abs(arr.astype(np.int16) - bg).max(axis=2)
    mask = diff > tolerance
    if not np.any(mask):
        return img
    ys, xs = np.where(mask)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    if (x1 - x0) < 20 or (y1 - y0) < 20:
        return img
    return img.crop((x0, y0, x1, y1))


def extract_slides_from_pptx(
    pptx_path: str | Path,
    normalize_margins: bool = False,
) -> Tuple[int, int, List[ExtractedSlide]]:
    """
    Extract the primary capture image from each slide in a PPTX file.
    Returns (slide_width_emu, slide_height_emu, list_of_ExtractedSlide).
    """
    prs = Presentation(str(pptx_path))
    slide_w = int(prs.slide_width)
    slide_h = int(prs.slide_height)
    results: List[ExtractedSlide] = []

    for idx, slide in enumerate(prs.slides):
        best_image: Optional[Image.Image] = None
        best_area = -1

        for shape in slide.shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                try:
                    blob = shape.image.blob
                    pil_img = Image.open(io.BytesIO(blob))
                    pil_img = ImageOps.exif_transpose(pil_img).convert("RGB")
                    area = int(shape.width) * int(shape.height)
                    if area > best_area:
                        best_area = area
                        best_image = pil_img
                except Exception as exc:
                    results.append(
                        ExtractedSlide(
                            slide_index=idx,
                            slide_width_emu=slide_w,
                            slide_height_emu=slide_h,
                            image=None,
                            is_empty=False,
                            error=f"이미지 디코딩 실패: {exc}",
                        )
                    )
                    best_image = None
                    break
        else:
            if best_image is None:
                results.append(
                    ExtractedSlide(
                        slide_index=idx,
                        slide_width_emu=slide_w,
                        slide_height_emu=slide_h,
                        image=None,
                        is_empty=True,
                    )
                )
            else:
                if normalize_margins:
                    best_image = _trim_uniform_margins(best_image)
                results.append(
                    ExtractedSlide(
                        slide_index=idx,
                        slide_width_emu=slide_w,
                        slide_height_emu=slide_h,
                        image=best_image,
                        is_empty=False,
                    )
                )

    return slide_w, slide_h, results
