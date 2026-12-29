from __future__ import annotations

from typing import List, Optional, Tuple
import cv2
import numpy as np
from PIL import Image

from schema import (
    BBox,
    ConnectorElement,
    ShapeElement,
    ShapeType,
    SlideSchema,
    TextAlign,
    TextStyle,
)

try:
    from rapidocr_onnxruntime import RapidOCR
    _OCR_ENGINE = RapidOCR()
except Exception:
    _OCR_ENGINE = None


def _bgr_to_hex(bgr: Tuple[int, int, int]) -> str:
    b, g, r = [max(0, min(255, int(c))) for c in bgr]
    return f"#{r:02X}{g:02X}{b:02X}"


def _estimate_bg_hex(img_bgr: np.ndarray) -> str:
    h, w = img_bgr.shape[:2]
    border_pixels = np.vstack([
        img_bgr[0, :],
        img_bgr[h - 1, :],
        img_bgr[:, 0],
        img_bgr[:, w - 1],
    ])
    med = np.median(border_pixels, axis=0)
    return _bgr_to_hex((med[0], med[1], med[2]))


def _sample_fill_hex(img_bgr: np.ndarray, x: int, y: int, w: int, h: int) -> str:
    x0 = max(0, x + max(2, w // 6))
    y0 = max(0, y + max(2, h // 6))
    x1 = min(img_bgr.shape[1], x + w - max(2, w // 6))
    y1 = min(img_bgr.shape[0], y + h - max(2, h // 6))
    if x1 <= x0 or y1 <= y0:
        roi = img_bgr[y:y + h, x:x + w]
    else:
        roi = img_bgr[y0:y1, x0:x1]
    if roi.size == 0:
        return "#FFFFFF"
    med = np.median(roi.reshape(-1, 3), axis=0)
    return _bgr_to_hex((med[0], med[1], med[2]))


def detect_slide_cv(
    image: Image.Image,
    slide_index: int,
    keep_complex_crops: bool = True,
) -> SlideSchema:
    """
    Local OpenCV + RapidOCR fallback detector.
    Detects background color, rectangular shapes, lines/connectors, and OCR text blocks.
    """
    img_rgb = np.array(image.convert("RGB"))
    img_bgr = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)
    H, W = img_bgr.shape[:2]

    bg_hex = _estimate_bg_hex(img_bgr)
    shapes: List[ShapeElement] = []
    connectors: List[ConnectorElement] = []

    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    shape_idx = 0
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < (W * H * 0.002) or area > (W * H * 0.90):
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
        x, y, w, h = cv2.boundingRect(approx)
        if w < 16 or h < 12:
            continue

        shape_type = ShapeType.RECTANGLE if len(approx) == 4 else ShapeType.ROUNDED_RECTANGLE
        fill_hex = _sample_fill_hex(img_bgr, x, y, w, h)
        shapes.append(
            ShapeElement(
                id=f"cv_shape_{shape_idx}",
                type=shape_type,
                bbox=BBox(x=x / W, y=y / H, w=w / W, h=h / H),
                fill_color_hex=fill_hex,
                border_color_hex="#CCCCCC",
                border_width_pt=1.0,
                z_order=shape_idx,
            )
        )
        shape_idx += 1

    # Detect straight lines as connectors
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=80, minLineLength=max(30, W // 15), maxLineGap=10)
    if lines is not None:
        for i, line in enumerate(lines[:30]):
            coords = np.asarray(line).reshape(-1)
            if coords.size < 4:
                continue
            x1, y1, x2, y2 = int(coords[0]), int(coords[1]), int(coords[2]), int(coords[3])
            connectors.append(
                ConnectorElement(
                    id=f"cv_conn_{i}",
                    start_x=max(0.0, min(1.0, x1 / W)),
                    start_y=max(0.0, min(1.0, y1 / H)),
                    end_x=max(0.0, min(1.0, x2 / W)),
                    end_y=max(0.0, min(1.0, y2 / H)),
                    color_hex="#555555",
                    width_pt=1.5,
                    has_arrow_end=False,
                )
            )

    # OCR text detection
    if _OCR_ENGINE is not None:
        ocr_res, _ = _OCR_ENGINE(img_rgb)
        if ocr_res:
            for t_idx, item in enumerate(ocr_res):
                box, text, conf = item
                if not text or float(conf) < 0.45:
                    continue
                xs = [p[0] for p in box]
                ys = [p[1] for p in box]
                x0, x1 = max(0, min(xs)), min(W, max(xs))
                y0, y1 = max(0, min(ys)), min(H, max(ys))
                bw, bh = max(4.0, x1 - x0), max(4.0, y1 - y0)
                est_pt = max(8.0, min(48.0, (bh / H) * 540.0 * 0.72))

                shapes.append(
                    ShapeElement(
                        id=f"cv_text_{t_idx}",
                        type=ShapeType.TEXTBOX,
                        bbox=BBox(x=x0 / W, y=y0 / H, w=bw / W, h=bh / H),
                        text=text.strip(),
                        text_style=TextStyle(
                            font_size_pt=round(est_pt, 1),
                            bold=est_pt >= 18.0,
                            color_hex="#111111",
                            align=TextAlign.LEFT,
                        ),
                        z_order=100 + t_idx,
                    )
                )

    return SlideSchema(
        slide_index=slide_index,
        background_color_hex=bg_hex,
        shapes=shapes,
        connectors=connectors,
        tables=[],
        notes="Generated by local OpenCV + OCR fallback",
    )
