from __future__ import annotations

import base64
import io
import json
import re
from dataclasses import dataclass
from typing import Optional

import httpx
from PIL import Image

from schema import SlideSchema


SYSTEM_PROMPT = """You are a slide layout & vector reconstruction expert.
Analyze the provided slide screenshot and output ONLY valid JSON matching this schema:
{
  "slide_index": <int>,
  "background_color_hex": "#RRGGBB",
  "shapes": [
    {
      "id": "s1",
      "type": "rectangle|rounded_rectangle|oval|diamond|arrow_right|arrow_left|arrow_up|arrow_down|textbox|image_crop",
      "bbox": {"x": 0.0..1.0, "y": 0.0..1.0, "w": 0.0..1.0, "h": 0.0..1.0},
      "fill_color_hex": "#RRGGBB or null",
      "border_color_hex": "#RRGGBB or null",
      "border_width_pt": 1.0,
      "text": "string or null",
      "text_style": {
        "font_size_pt": 14.0,
        "bold": false,
        "italic": false,
        "color_hex": "#RRGGBB",
        "align": "left|center|right"
      },
      "z_order": 0
    }
  ],
  "connectors": [
    {
      "id": "c1",
      "start_x": 0.0..1.0,
      "start_y": 0.0..1.0,
      "end_x": 0.0..1.0,
      "end_y": 0.0..1.0,
      "color_hex": "#RRGGBB",
      "width_pt": 1.5,
      "has_arrow_start": false,
      "has_arrow_end": true,
      "dashed": false
    }
  ],
  "tables": []
}
Rules:
1. Preserve Korean/English/numeric text accurately.
2. Use "image_crop" ONLY for complex photos/illustrations/logos that cannot be represented as native shapes.
3. All coordinates must be normalized floats in [0.0, 1.0].
4. Return raw JSON only (no markdown fences).
"""


@dataclass
class VLMConfig:
    provider: str = "openai"  # openai | gemini | anthropic | local
    model: str = "gpt-4o-mini"
    api_key: str = ""
    base_url: str = ""
    timeout_sec: float = 300.0
    max_retries: int = 2


def _encode_image_b64(image: Image.Image) -> str:
    img = image.convert("RGB")
    img.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("utf-8")


def _extract_json_text(raw: str) -> str:
    raw = raw.strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
    if m:
        return m.group(1).strip()
    return raw


def _call_openai_compatible(cfg: VLMConfig, b64_img: str, slide_index: int) -> str:
    url = cfg.base_url.rstrip("/") if cfg.base_url else "https://api.openai.com/v1"
    endpoint = f"{url}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"

    payload = {
        "model": cfg.model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": f"Reconstruct slide_index={slide_index} into JSON."},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_img}"}},
                ],
            },
        ],
        "temperature": 0.1,
    }
    with httpx.Client(timeout=cfg.timeout_sec) as client:
        resp = client.post(endpoint, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]


def _call_ollama_native(cfg: VLMConfig, b64_img: str, slide_index: int) -> str:
    base = cfg.base_url.rstrip("/") if cfg.base_url else "http://localhost:11434"
    if base.endswith("/v1"):
        base = base[:-3]
    endpoint = f"{base}/api/chat"
    payload = {
        "model": cfg.model,
        "stream": False,
        "format": "json",
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"Reconstruct slide_index={slide_index} into JSON.",
                "images": [b64_img],
            },
        ],
        "options": {"temperature": 0.1},
    }
    with httpx.Client(timeout=cfg.timeout_sec) as client:
        resp = client.post(endpoint, json=payload)
        if resp.status_code == 404:
            raise RuntimeError(
                f"Ollama 404 Not Found ({endpoint}): 모델 '{cfg.model}'이 설치되어 있는지 확인하세요 (예: ollama pull {cfg.model})."
            )
        resp.raise_for_status()
        data = resp.json()
        return data["message"]["content"]


def _call_gemini(cfg: VLMConfig, b64_img: str, slide_index: int) -> str:
    model = cfg.model or "gemini-2.0-flash"
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={cfg.api_key}"
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": f"{SYSTEM_PROMPT}\n\nReconstruct slide_index={slide_index} into JSON."},
                    {"inline_data": {"mime_type": "image/png", "data": b64_img}},
                ]
            }
        ],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
    }
    with httpx.Client(timeout=cfg.timeout_sec) as client:
        resp = client.post(endpoint, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]


def _call_anthropic(cfg: VLMConfig, b64_img: str, slide_index: int) -> str:
    endpoint = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": cfg.api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    payload = {
        "model": cfg.model or "claude-3-5-sonnet-latest",
        "max_tokens": 4096,
        "system": SYSTEM_PROMPT,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64_img}},
                    {"type": "text", "text": f"Reconstruct slide_index={slide_index} into JSON."},
                ],
            }
        ],
    }
    with httpx.Client(timeout=cfg.timeout_sec) as client:
        resp = client.post(endpoint, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["content"][0]["text"]


def detect_slide_vlm(
    image: Image.Image,
    slide_index: int,
    config: VLMConfig,
) -> SlideSchema:
    """
    Call Vision LLM to parse a slide image into SlideSchema with retry & Pydantic validation.
    """
    b64_img = _encode_image_b64(image)
    last_err: Optional[Exception] = None

    for _attempt in range(config.max_retries + 1):
        try:
            if config.provider == "ollama":
                raw = _call_ollama_native(config, b64_img, slide_index)
            elif config.provider in ("openai", "local"):
                raw = _call_openai_compatible(config, b64_img, slide_index)
            elif config.provider == "gemini":
                raw = _call_gemini(config, b64_img, slide_index)
            elif config.provider == "anthropic":
                raw = _call_anthropic(config, b64_img, slide_index)
            else:
                raise ValueError(f"Unsupported VLM provider: {config.provider}")

            json_str = _extract_json_text(raw)
            parsed = json.loads(json_str)
            parsed["slide_index"] = slide_index
            return SlideSchema.model_validate(parsed)
        except Exception as exc:
            last_err = exc

    raise RuntimeError(f"VLM parsing failed after retries: {last_err}")
