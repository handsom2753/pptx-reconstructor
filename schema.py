from __future__ import annotations

from enum import Enum
from typing import Any, List, Optional
from pydantic import BaseModel, Field, field_validator


class ShapeType(str, Enum):
    RECTANGLE = "rectangle"
    ROUNDED_RECTANGLE = "rounded_rectangle"
    OVAL = "oval"
    DIAMOND = "diamond"
    ARROW_RIGHT = "arrow_right"
    ARROW_LEFT = "arrow_left"
    ARROW_UP = "arrow_up"
    ARROW_DOWN = "arrow_down"
    TEXTBOX = "textbox"
    IMAGE_CROP = "image_crop"


class TextAlign(str, Enum):
    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"


def _normalize_hex(v: Any, allow_none: bool = True, default: Optional[str] = None) -> Optional[str]:
    if v is None:
        return None if allow_none else default
    s = str(v).strip()
    if not s or s.lower() in ("none", "null", "transparent", "n/a"):
        return None if allow_none else default
    if not s.startswith("#"):
        s = "#" + s
    if len(s) == 4 and all(c in "0123456789abcdefABCDEF" for c in s[1:]):
        s = "#" + "".join(c * 2 for c in s[1:])
    if len(s) == 7 and all(c in "0123456789abcdefABCDEF" for c in s[1:]):
        return s.upper()
    return None if allow_none else default


class BBox(BaseModel):
    """Normalized bounding box in [0.0, 1.0] relative to slide width/height."""
    x: float = Field(default=0.0, ge=0.0, le=1.0, description="Left X ratio (0..1)")
    y: float = Field(default=0.0, ge=0.0, le=1.0, description="Top Y ratio (0..1)")
    w: float = Field(default=0.1, gt=0.0, le=1.0, description="Width ratio (0..1)")
    h: float = Field(default=0.1, gt=0.0, le=1.0, description="Height ratio (0..1)")

    @field_validator("x", "y", mode="before")
    @classmethod
    def clamp_pos(cls, v: Any) -> float:
        try:
            return max(0.0, min(1.0, float(v)))
        except Exception:
            return 0.0

    @field_validator("w", "h", mode="before")
    @classmethod
    def clamp_min_size(cls, v: Any) -> float:
        try:
            return max(0.002, min(1.0, float(v)))
        except Exception:
            return 0.05


class TextStyle(BaseModel):
    font_size_pt: float = Field(default=12.0, ge=6.0, le=144.0)
    bold: bool = False
    italic: bool = False
    color_hex: str = Field(default="#000000")
    align: TextAlign = TextAlign.LEFT
    font_name: Optional[str] = None

    @field_validator("font_size_pt", mode="before")
    @classmethod
    def clamp_font_size(cls, v: Any) -> float:
        try:
            return max(6.0, min(144.0, float(v)))
        except Exception:
            return 12.0

    @field_validator("color_hex", mode="before")
    @classmethod
    def validate_color(cls, v: Any) -> str:
        return _normalize_hex(v, allow_none=False, default="#000000") or "#000000"

    @field_validator("align", mode="before")
    @classmethod
    def validate_align(cls, v: Any) -> str:
        if isinstance(v, str) and v.lower() in ("left", "center", "right"):
            return v.lower()
        return "left"


class ShapeElement(BaseModel):
    id: str = "shape"
    type: ShapeType = ShapeType.RECTANGLE
    bbox: BBox
    fill_color_hex: Optional[str] = None
    border_color_hex: Optional[str] = None
    border_width_pt: float = Field(default=1.0, ge=0.0, le=20.0)
    text: Optional[str] = None
    text_style: TextStyle = Field(default_factory=TextStyle)
    z_order: int = 0

    @field_validator("type", mode="before")
    @classmethod
    def normalize_shape_type(cls, v: Any) -> str:
        if not isinstance(v, str):
            return ShapeType.RECTANGLE.value
        s = v.strip().lower()
        mapping = {
            "circle": ShapeType.OVAL.value,
            "ellipse": ShapeType.OVAL.value,
            "text": ShapeType.TEXTBOX.value,
            "text_box": ShapeType.TEXTBOX.value,
            "label": ShapeType.TEXTBOX.value,
            "image": ShapeType.IMAGE_CROP.value,
            "photo": ShapeType.IMAGE_CROP.value,
            "picture": ShapeType.IMAGE_CROP.value,
            "card": ShapeType.ROUNDED_RECTANGLE.value,
            "box": ShapeType.RECTANGLE.value,
        }
        if s in mapping:
            return mapping[s]
        valid = {e.value for e in ShapeType}
        return s if s in valid else ShapeType.RECTANGLE.value

    @field_validator("fill_color_hex", "border_color_hex", mode="before")
    @classmethod
    def validate_opt_color(cls, v: Any) -> Optional[str]:
        return _normalize_hex(v, allow_none=True)

    @field_validator("text_style", mode="before")
    @classmethod
    def default_text_style_if_none(cls, v: Any) -> Any:
        return TextStyle() if v is None else v


class ConnectorElement(BaseModel):
    id: str = "conn"
    start_x: float = Field(default=0.0, ge=0.0, le=1.0)
    start_y: float = Field(default=0.0, ge=0.0, le=1.0)
    end_x: float = Field(default=0.1, ge=0.0, le=1.0)
    end_y: float = Field(default=0.1, ge=0.0, le=1.0)
    color_hex: str = Field(default="#333333")
    width_pt: float = Field(default=1.5, ge=0.5, le=20.0)
    has_arrow_start: bool = False
    has_arrow_end: bool = True
    dashed: bool = False

    @field_validator("start_x", "start_y", "end_x", "end_y", mode="before")
    @classmethod
    def clamp_coord(cls, v: Any) -> float:
        try:
            return max(0.0, min(1.0, float(v)))
        except Exception:
            return 0.0

    @field_validator("color_hex", mode="before")
    @classmethod
    def validate_conn_color(cls, v: Any) -> str:
        return _normalize_hex(v, allow_none=False, default="#333333") or "#333333"


class TableCell(BaseModel):
    row: int = Field(..., ge=0)
    col: int = Field(..., ge=0)
    text: str = ""
    fill_color_hex: Optional[str] = None
    text_style: TextStyle = Field(default_factory=TextStyle)

    @field_validator("fill_color_hex", mode="before")
    @classmethod
    def validate_cell_color(cls, v: Any) -> Optional[str]:
        return _normalize_hex(v, allow_none=True)

    @field_validator("text_style", mode="before")
    @classmethod
    def default_cell_text_style_if_none(cls, v: Any) -> Any:
        return TextStyle() if v is None else v


class TableElement(BaseModel):
    id: str = "table"
    bbox: BBox
    rows: int = Field(..., ge=1)
    cols: int = Field(..., ge=1)
    cells: List[TableCell] = Field(default_factory=list)


class SlideSchema(BaseModel):
    slide_index: int = 0
    background_color_hex: str = Field(default="#FFFFFF")
    shapes: List[ShapeElement] = Field(default_factory=list)
    connectors: List[ConnectorElement] = Field(default_factory=list)
    tables: List[TableElement] = Field(default_factory=list)
    notes: Optional[str] = None

    @field_validator("background_color_hex", mode="before")
    @classmethod
    def validate_bg_color(cls, v: Any) -> str:
        return _normalize_hex(v, allow_none=False, default="#FFFFFF") or "#FFFFFF"

    @field_validator("shapes", "connectors", "tables", mode="before")
    @classmethod
    def empty_list_if_none(cls, v: Any) -> list:
        return [] if v is None else v
