from __future__ import annotations

from enum import Enum
from typing import List, Optional, Tuple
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


class BBox(BaseModel):
    """Normalized bounding box in [0.0, 1.0] relative to slide width/height."""
    x: float = Field(..., ge=0.0, le=1.0, description="Left X ratio (0..1)")
    y: float = Field(..., ge=0.0, le=1.0, description="Top Y ratio (0..1)")
    w: float = Field(..., gt=0.0, le=1.0, description="Width ratio (0..1)")
    h: float = Field(..., gt=0.0, le=1.0, description="Height ratio (0..1)")

    @field_validator("w", "h", mode="before")
    @classmethod
    def clamp_min_size(cls, v: float) -> float:
        return max(0.002, min(1.0, float(v)))


class TextStyle(BaseModel):
    font_size_pt: float = Field(default=12.0, ge=6.0, le=144.0)
    bold: bool = False
    italic: bool = False
    color_hex: str = Field(default="#000000", pattern=r"^#[0-9A-Fa-f]{6}$")
    align: TextAlign = TextAlign.LEFT
    font_name: Optional[str] = None


class ShapeElement(BaseModel):
    id: str
    type: ShapeType = ShapeType.RECTANGLE
    bbox: BBox
    fill_color_hex: Optional[str] = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    border_color_hex: Optional[str] = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    border_width_pt: float = Field(default=1.0, ge=0.0, le=20.0)
    text: Optional[str] = None
    text_style: TextStyle = Field(default_factory=TextStyle)
    z_order: int = 0

    @field_validator("text_style", mode="before")
    @classmethod
    def default_text_style_if_none(cls, v):
        return TextStyle() if v is None else v


class ConnectorElement(BaseModel):
    id: str
    start_x: float = Field(..., ge=0.0, le=1.0)
    start_y: float = Field(..., ge=0.0, le=1.0)
    end_x: float = Field(..., ge=0.0, le=1.0)
    end_y: float = Field(..., ge=0.0, le=1.0)
    color_hex: str = Field(default="#333333", pattern=r"^#[0-9A-Fa-f]{6}$")
    width_pt: float = Field(default=1.5, ge=0.5, le=20.0)
    has_arrow_start: bool = False
    has_arrow_end: bool = True
    dashed: bool = False


class TableCell(BaseModel):
    row: int = Field(..., ge=0)
    col: int = Field(..., ge=0)
    text: str = ""
    fill_color_hex: Optional[str] = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    text_style: TextStyle = Field(default_factory=TextStyle)

    @field_validator("text_style", mode="before")
    @classmethod
    def default_cell_text_style_if_none(cls, v):
        return TextStyle() if v is None else v


class TableElement(BaseModel):
    id: str
    bbox: BBox
    rows: int = Field(..., ge=1)
    cols: int = Field(..., ge=1)
    cells: List[TableCell] = Field(default_factory=list)


class SlideSchema(BaseModel):
    slide_index: int
    background_color_hex: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    shapes: List[ShapeElement] = Field(default_factory=list)
    connectors: List[ConnectorElement] = Field(default_factory=list)
    tables: List[TableElement] = Field(default_factory=list)
    notes: Optional[str] = None
