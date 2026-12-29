from __future__ import annotations

import io
from pathlib import Path
from typing import Dict, List, Optional

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Pt

from schema import (
    ShapeElement,
    ShapeType,
    SlideSchema,
    TextAlign,
    TextStyle,
)

_SHAPE_MAP: Dict[ShapeType, MSO_SHAPE] = {
    ShapeType.RECTANGLE: MSO_SHAPE.RECTANGLE,
    ShapeType.ROUNDED_RECTANGLE: MSO_SHAPE.ROUNDED_RECTANGLE,
    ShapeType.OVAL: MSO_SHAPE.OVAL,
    ShapeType.DIAMOND: MSO_SHAPE.DIAMOND,
    ShapeType.ARROW_RIGHT: MSO_SHAPE.RIGHT_ARROW,
    ShapeType.ARROW_LEFT: MSO_SHAPE.LEFT_ARROW,
    ShapeType.ARROW_UP: MSO_SHAPE.UP_ARROW,
    ShapeType.ARROW_DOWN: MSO_SHAPE.DOWN_ARROW,
}

_ALIGN_MAP: Dict[TextAlign, PP_ALIGN] = {
    TextAlign.LEFT: PP_ALIGN.LEFT,
    TextAlign.CENTER: PP_ALIGN.CENTER,
    TextAlign.RIGHT: PP_ALIGN.RIGHT,
}


def _hex_to_rgb(hex_str: str) -> RGBColor:
    h = hex_str.lstrip("#")
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _apply_text_style(tf, text: str, style: TextStyle, fallback_font: str) -> None:
    tf.word_wrap = True
    lines = text.splitlines() or [text]
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = _ALIGN_MAP.get(style.align, PP_ALIGN.LEFT)
        run = p.add_run()
        run.text = line
        run.font.name = style.font_name or fallback_font
        run.font.size = Pt(style.font_size_pt)
        run.font.bold = style.bold
        run.font.italic = style.italic
        run.font.color.rgb = _hex_to_rgb(style.color_hex)


def build_pptx_from_schemas(
    schemas: List[SlideSchema],
    source_images: List[Optional[Image.Image]],
    slide_width_emu: int,
    slide_height_emu: int,
    output_path: str | Path,
    fallback_font: str = "Malgun Gothic",
    keep_image_crops: bool = True,
) -> Path:
    prs = Presentation()
    prs.slide_width = slide_width_emu
    prs.slide_height = slide_height_emu
    blank_layout = prs.slide_layouts[6]

    for idx, schema in enumerate(schemas):
        slide = prs.slides.add_slide(blank_layout)

        # Background color
        bg_fill = slide.background.fill
        bg_fill.solid()
        bg_fill.fore_color.rgb = _hex_to_rgb(schema.background_color_hex)

        src_img = source_images[idx] if idx < len(source_images) else None

        # Sort shapes by z_order
        for sh in sorted(schema.shapes, key=lambda s: s.z_order):
            left = int(sh.bbox.x * slide_width_emu)
            top = int(sh.bbox.y * slide_height_emu)
            width = max(10000, int(sh.bbox.w * slide_width_emu))
            height = max(10000, int(sh.bbox.h * slide_height_emu))

            if sh.type == ShapeType.IMAGE_CROP:
                if keep_image_crops and src_img is not None:
                    iw, ih = src_img.size
                    x0 = max(0, int(sh.bbox.x * iw))
                    y0 = max(0, int(sh.bbox.y * ih))
                    x1 = min(iw, int((sh.bbox.x + sh.bbox.w) * iw))
                    y1 = min(ih, int((sh.bbox.y + sh.bbox.h) * ih))
                    if x1 > x0 and y1 > y0:
                        crop = src_img.crop((x0, y0, x1, y1))
                        buf = io.BytesIO()
                        crop.save(buf, format="PNG")
                        buf.seek(0)
                        slide.shapes.add_picture(buf, left, top, width=width, height=height)
                continue

            if sh.type == ShapeType.TEXTBOX:
                tb = slide.shapes.add_textbox(left, top, width, height)
                if sh.text:
                    _apply_text_style(tb.text_frame, sh.text, sh.text_style, fallback_font)
                continue

            mso_type = _SHAPE_MAP.get(sh.type, MSO_SHAPE.RECTANGLE)
            shape = slide.shapes.add_shape(mso_type, left, top, width, height)
            if sh.fill_color_hex:
                shape.fill.solid()
                shape.fill.fore_color.rgb = _hex_to_rgb(sh.fill_color_hex)
            else:
                shape.fill.background()

            if sh.border_color_hex and sh.border_width_pt > 0:
                shape.line.color.rgb = _hex_to_rgb(sh.border_color_hex)
                shape.line.width = Pt(sh.border_width_pt)
            else:
                shape.line.fill.background()

            if sh.text:
                _apply_text_style(shape.text_frame, sh.text, sh.text_style, fallback_font)

        # Connectors / Lines
        for conn in schema.connectors:
            sx = int(conn.start_x * slide_width_emu)
            sy = int(conn.start_y * slide_height_emu)
            ex = int(conn.end_x * slide_width_emu)
            ey = int(conn.end_y * slide_height_emu)
            c_shape = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, sx, sy, ex, ey)
            c_shape.line.color.rgb = _hex_to_rgb(conn.color_hex)
            c_shape.line.width = Pt(conn.width_pt)

        # Tables
        for tbl in schema.tables:
            left = int(tbl.bbox.x * slide_width_emu)
            top = int(tbl.bbox.y * slide_height_emu)
            width = max(20000, int(tbl.bbox.w * slide_width_emu))
            height = max(20000, int(tbl.bbox.h * slide_height_emu))
            t_shape = slide.shapes.add_table(tbl.rows, tbl.cols, left, top, width, height).table
            for cell_data in tbl.cells:
                if 0 <= cell_data.row < tbl.rows and 0 <= cell_data.col < tbl.cols:
                    cell = t_shape.cell(cell_data.row, cell_data.col)
                    if cell_data.fill_color_hex:
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = _hex_to_rgb(cell_data.fill_color_hex)
                    _apply_text_style(cell.text_frame, cell_data.text, cell_data.text_style, fallback_font)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out))
    return out
