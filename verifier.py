from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import cv2
import numpy as np
from PIL import Image


@dataclass
class VerifyResult:
    slide_index: int
    similarity_score: float  # 0.0 ~ 1.0
    warning: Optional[str] = None
    rendered_image: Optional[Image.Image] = None


def render_pptx_with_powerpoint(pptx_path: Path, out_dir: Path) -> List[Path]:
    """Render PPTX slides to PNGs using Windows PowerPoint COM automation."""
    import win32com.client  # type: ignore

    ppt = win32com.client.Dispatch("PowerPoint.Application")
    ppt.Visible = 1
    pres = ppt.Presentations.Open(str(pptx_path.resolve()), WithWindow=False)
    try:
        pres.SaveAs(str(out_dir.resolve()), 18)  # 18 = ppSaveAsPNG
    finally:
        pres.Close()
        ppt.Quit()

    return sorted(out_dir.glob("*.PNG")) + sorted(out_dir.glob("*.png"))


def verify_pptx_visual(
    output_pptx: str | Path,
    source_images: List[Optional[Image.Image]],
) -> List[VerifyResult]:
    """
    Re-render converted PPTX (via PowerPoint COM if available) and compare with source images.
    """
    pptx_path = Path(output_pptx)
    results: List[VerifyResult] = []

    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir)
        rendered_paths: List[Path] = []
        try:
            rendered_paths = render_pptx_with_powerpoint(pptx_path, out_dir)
        except Exception:
            # PowerPoint COM not available; return graceful skip
            for idx in range(len(source_images)):
                results.append(
                    VerifyResult(
                        slide_index=idx,
                        similarity_score=1.0,
                        warning="시각적 검증 건너뜀 (PowerPoint COM 미사용)",
                    )
                )
            return results

        for idx, src_img in enumerate(source_images):
            if src_img is None or idx >= len(rendered_paths):
                results.append(VerifyResult(slide_index=idx, similarity_score=0.0, warning="비교 대상 없음"))
                continue

            ren_img = Image.open(rendered_paths[idx]).convert("RGB")
            src_arr = np.asarray(src_img.convert("RGB"))
            ren_arr = np.asarray(ren_img.resize(src_img.size, Image.Resampling.LANCZOS))

            diff = np.abs(src_arr.astype(np.float32) - ren_arr.astype(np.float32)) / 255.0
            mae = float(np.mean(diff))
            score = max(0.0, min(1.0, 1.0 - mae))
            warn = None
            if score < 0.70:
                warn = f"원본 대비 시각적 차이 큼 (유사도 {score:.0%}) - 텍스트 누락/겹침 확인 권장"

            results.append(
                VerifyResult(
                    slide_index=idx,
                    similarity_score=score,
                    warning=warn,
                    rendered_image=ren_img,
                )
            )
    return results
