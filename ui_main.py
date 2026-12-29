from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

import keyring
from PIL import Image, ImageDraw
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from detector_cv import detect_slide_cv
from detector_vlm import VLMConfig, detect_slide_vlm
from pptx_builder import build_pptx_from_schemas
from pptx_reader import ExtractedSlide, extract_slides_from_pptx
from schema import SlideSchema

KEYRING_SERVICE = "PPTX_Reconstructor_App"


def pil_to_pixmap(img: Image.Image, max_w: int = 520, max_h: int = 380) -> QPixmap:
    rgb = img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    pix = QPixmap.fromImage(qimg)
    return pix.scaled(max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def render_schema_preview(schema: SlideSchema, w: int = 960, h: int = 540) -> Image.Image:
    """Quick wire-frame/color preview of reconstructed SlideSchema."""
    img = Image.new("RGB", (w, h), schema.background_color_hex)
    draw = ImageDraw.Draw(img)
    for sh in sorted(schema.shapes, key=lambda s: s.z_order):
        x0 = int(sh.bbox.x * w)
        y0 = int(sh.bbox.y * h)
        x1 = int((sh.bbox.x + sh.bbox.w) * w)
        y1 = int((sh.bbox.y + sh.bbox.h) * h)
        fill = sh.fill_color_hex if sh.fill_color_hex else None
        outline = sh.border_color_hex or "#4488FF"
        draw.rectangle([x0, y0, x1, y1], fill=fill, outline=outline, width=2)
        if sh.text:
            draw.text((x0 + 4, y0 + 4), sh.text[:30], fill=sh.text_style.color_hex)
    for c in schema.connectors:
        draw.line(
            [int(c.start_x * w), int(c.start_y * h), int(c.end_x * w), int(c.end_y * h)],
            fill=c.color_hex,
            width=2,
        )
    return img


class ConvertWorker(QThread):
    progress = Signal(int, int)
    log = Signal(str)
    slide_done = Signal(int, object, object)  # slide_index, SlideSchema | None, error_str | None
    finished_all = Signal(str)

    def __init__(
        self,
        slides: List[ExtractedSlide],
        slide_w: int,
        slide_h: int,
        output_path: Path,
        mode: str,
        vlm_cfg: VLMConfig,
        fallback_font: str,
        keep_crops: bool,
        only_indices: Optional[List[int]] = None,
        existing_schemas: Optional[Dict[int, SlideSchema]] = None,
    ):
        super().__init__()
        self.slides = slides
        self.slide_w = slide_w
        self.slide_h = slide_h
        self.output_path = output_path
        self.mode = mode
        self.vlm_cfg = vlm_cfg
        self.fallback_font = fallback_font
        self.keep_crops = keep_crops
        self.only_indices = set(only_indices) if only_indices else None
        self.schemas: Dict[int, SlideSchema] = dict(existing_schemas or {})

    def run(self) -> None:
        total = len(self.slides)
        for i, sl in enumerate(self.slides):
            if self.only_indices is not None and sl.slide_index not in self.only_indices:
                self.progress.emit(i + 1, total)
                continue

            if sl.is_empty or sl.image is None:
                self.log.emit(f"[슬라이드 {sl.slide_index + 1}] 빈 슬라이드 또는 이미지 없음 -> 건너뜀")
                empty_schema = SlideSchema(slide_index=sl.slide_index)
                self.schemas[sl.slide_index] = empty_schema
                self.slide_done.emit(sl.slide_index, empty_schema, sl.error)
                self.progress.emit(i + 1, total)
                continue

            try:
                use_vlm = self.mode == "정밀(VLM+OCR)"
                if self.mode == "하이브리드(복잡한 슬라이드만 VLM)":
                    cv_test = detect_slide_cv(sl.image, sl.slide_index, self.keep_crops)
                    if len(cv_test.shapes) > 12 or len(cv_test.connectors) > 3:
                        use_vlm = True
                    else:
                        schema = cv_test
                        self.schemas[sl.slide_index] = schema
                        self.slide_done.emit(sl.slide_index, schema, None)
                        self.progress.emit(i + 1, total)
                        continue

                if use_vlm:
                    self.log.emit(f"[슬라이드 {sl.slide_index + 1}] VLM 분석 중 ({self.vlm_cfg.provider})...")
                    schema = detect_slide_vlm(sl.image, sl.slide_index, self.vlm_cfg)
                else:
                    self.log.emit(f"[슬라이드 {sl.slide_index + 1}] 로컬 CV+OCR 분석 중...")
                    schema = detect_slide_cv(sl.image, sl.slide_index, self.keep_crops)

                self.schemas[sl.slide_index] = schema
                self.slide_done.emit(sl.slide_index, schema, None)
            except Exception as exc:
                self.log.emit(f"[슬라이드 {sl.slide_index + 1}] 실패: {exc}")
                self.slide_done.emit(sl.slide_index, None, str(exc))

            self.progress.emit(i + 1, total)

        # Build PPTX
        ordered_schemas = [
            self.schemas.get(sl.slide_index, SlideSchema(slide_index=sl.slide_index))
            for sl in self.slides
        ]
        src_imgs = [sl.image for sl in self.slides]
        out = build_pptx_from_schemas(
            ordered_schemas,
            src_imgs,
            self.slide_w,
            self.slide_h,
            self.output_path,
            fallback_font=self.fallback_font,
            keep_image_crops=self.keep_crops,
        )
        self.finished_all.emit(str(out))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PPTX 캡처 이미지 -> 네이티브 편집형 PPTX 변환기")
        self.resize(1200, 800)

        self.input_files: List[Path] = []
        self.current_slides: List[ExtractedSlide] = []
        self.slide_w: int = 12192000
        self.slide_h: int = 6858000
        self.schemas: Dict[int, SlideSchema] = {}
        self.failed_indices: List[int] = []
        self.worker: Optional[ConvertWorker] = None

        self._build_ui()
        self._load_saved_key()

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)

        # Top file bar
        top_bar = QHBoxLayout()
        self.btn_add_files = QPushButton("PPTX 파일 선택")
        self.btn_add_folder = QPushButton("폴더 추가")
        self.btn_convert = QPushButton("변환 시작")
        self.btn_retry = QPushButton("실패 슬라이드 재시도")
        self.btn_retry.setEnabled(False)
        self.lbl_file = QLabel("선택된 파일 없음")
        top_bar.addWidget(self.btn_add_files)
        top_bar.addWidget(self.btn_add_folder)
        top_bar.addWidget(self.lbl_file, 1)
        top_bar.addWidget(self.btn_convert)
        top_bar.addWidget(self.btn_retry)
        main_layout.addLayout(top_bar)

        # Settings group
        cfg_box = QGroupBox("변환 및 API 설정")
        cfg_layout = QHBoxLayout(cfg_box)

        form1 = QFormLayout()
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItems([
            "빠름(로컬 OCR+도형검출)",
            "정밀(VLM+OCR)",
            "하이브리드(복잡한 슬라이드만 VLM)",
        ])
        self.cmb_provider = QComboBox()
        self.cmb_provider.addItems(["ollama", "openai", "gemini", "anthropic", "local"])
        self.cmb_model = QComboBox()
        self.cmb_model.setEditable(True)
        self.cmb_model.addItems([
            "qwen2.5vl:7b",
            "llama3.2-vision",
            "gemma3:4b",
            "gpt-4o-mini",
            "gemini-2.0-flash",
            "claude-3-5-sonnet-latest",
        ])
        form1.addRow("변환 모드:", self.cmb_mode)
        form1.addRow("VLM 제공자:", self.cmb_provider)
        form1.addRow("모델명:", self.cmb_model)

        form2 = QFormLayout()
        self.txt_api_key = QLineEdit()
        self.txt_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.btn_save_key = QPushButton("키 안전 저장 (Credential Manager)")
        self.txt_base_url = QLineEdit()
        self.txt_base_url.setPlaceholderText("로컬/프록시 엔드포인트 (선택)")
        key_row = QHBoxLayout()
        key_row.addWidget(self.txt_api_key, 1)
        key_row.addWidget(self.btn_save_key)
        form2.addRow("API 키:", key_row)
        form2.addRow("Base URL:", self.txt_base_url)

        form3 = QFormLayout()
        self.txt_font = QLineEdit("Malgun Gothic")
        self.chk_norm_margins = QCheckBox("여백 자동 정규화(크롭)")
        self.chk_keep_crops = QCheckBox("복합 영역 원본 크롭 유지")
        self.chk_keep_crops.setChecked(True)
        form3.addRow("한글 폴백 폰트:", self.txt_font)
        form3.addRow(self.chk_norm_margins)
        form3.addRow(self.chk_keep_crops)

        cfg_layout.addLayout(form1, 1)
        cfg_layout.addLayout(form2, 1)
        cfg_layout.addLayout(form3, 1)
        main_layout.addWidget(cfg_box)

        # Progress
        self.progress = QProgressBar()
        main_layout.addWidget(self.progress)

        # Splitter: Slide list | Preview & JSON
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.list_slides = QListWidget()
        splitter.addWidget(self.list_slides)

        right_tabs = QTabWidget()
        # Tab 1: Before / After Preview
        preview_tab = QWidget()
        prev_layout = QHBoxLayout(preview_tab)
        self.lbl_before = QLabel("원본 슬라이드")
        self.lbl_before.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_after = QLabel("재구성 미리보기")
        self.lbl_after.setAlignment(Qt.AlignmentFlag.AlignCenter)
        prev_layout.addWidget(self.lbl_before, 1)
        prev_layout.addWidget(self.lbl_after, 1)
        right_tabs.addTab(preview_tab, "전/후 비교 미리보기")

        # Tab 2: JSON Editor
        json_tab = QWidget()
        json_layout = QVBoxLayout(json_tab)
        self.txt_json = QPlainTextEdit()
        self.btn_apply_json = QPushButton("수정된 JSON 적용 및 PPTX 재생성")
        json_layout.addWidget(self.txt_json, 1)
        json_layout.addWidget(self.btn_apply_json)
        right_tabs.addTab(json_tab, "JSON 중간 결과 확인/수정")

        splitter.addWidget(right_tabs)
        splitter.setSizes([240, 960])
        main_layout.addWidget(splitter, 1)

        # Log panel
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMaximumHeight(140)
        main_layout.addWidget(self.txt_log)

        # Signals
        self.btn_add_files.clicked.connect(self._on_add_files)
        self.btn_add_folder.clicked.connect(self._on_add_folder)
        self.btn_save_key.clicked.connect(self._save_key)
        self.cmb_provider.currentTextChanged.connect(self._on_provider_changed)
        self.btn_convert.clicked.connect(self._on_convert)
        self.btn_retry.clicked.connect(self._on_retry_failed)
        self.list_slides.currentRowChanged.connect(self._on_slide_selected)
        self.btn_apply_json.clicked.connect(self._on_apply_json)

    def _log(self, msg: str) -> None:
        self.txt_log.appendPlainText(msg)

    def _on_provider_changed(self, prov: str) -> None:
        if prov == "ollama":
            if not self.txt_base_url.text().strip():
                self.txt_base_url.setText("http://localhost:11434/v1")
            if self.cmb_model.currentText().strip() in ("", "gpt-4o-mini"):
                self.cmb_model.setCurrentText("qwen2.5vl:7b")
        self._load_saved_key()

    def _load_saved_key(self) -> None:
        prov = self.cmb_provider.currentText()
        try:
            saved = keyring.get_password(KEYRING_SERVICE, prov)
            self.txt_api_key.setText(saved or "")
        except Exception:
            pass

    def _save_key(self) -> None:
        prov = self.cmb_provider.currentText()
        key = self.txt_api_key.text().strip()
        try:
            keyring.set_password(KEYRING_SERVICE, prov, key)
            self._log(f"[{prov}] API 키가 Windows Credential Manager에 저장되었습니다.")
        except Exception as exc:
            QMessageBox.warning(self, "저장 실패", str(exc))

    def _on_add_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "PPTX 파일 선택", "", "PowerPoint (*.pptx)")
        if files:
            self.input_files = [Path(f) for f in files]
            self._load_first_pptx()

    def _on_add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "PPTX 폴더 선택")
        if folder:
            self.input_files = sorted(Path(folder).glob("*.pptx"))
            self._load_first_pptx()

    def _load_first_pptx(self) -> None:
        if not self.input_files:
            QMessageBox.information(self, "알림", "선택된 PPTX 파일이 없습니다.")
            return
        first = self.input_files[0]
        self.lbl_file.setText(f"{first.name} (총 {len(self.input_files)}개 파일)")
        self.slide_w, self.slide_h, self.current_slides = extract_slides_from_pptx(
            first, normalize_margins=self.chk_norm_margins.isChecked()
        )
        self.schemas.clear()
        self.failed_indices.clear()
        self.list_slides.clear()
        for sl in self.current_slides:
            status = "빈 슬라이드" if sl.is_empty else "대기"
            self.list_slides.addItem(QListWidgetItem(f"슬라이드 {sl.slide_index + 1} [{status}]"))
        self._log(f"로드 완료: {first} ({len(self.current_slides)}장)")

    def _on_convert(self) -> None:
        if not self.current_slides:
            QMessageBox.warning(self, "경고", "먼저 PPTX 파일을 선택하세요.")
            return
        first = self.input_files[0]
        out_path = first.with_name(f"{first.stem}_editable.pptx")
        self._start_worker(out_path, only_indices=None)

    def _on_retry_failed(self) -> None:
        if not self.failed_indices:
            return
        first = self.input_files[0]
        out_path = first.with_name(f"{first.stem}_editable.pptx")
        self._start_worker(out_path, only_indices=list(self.failed_indices))

    def _start_worker(self, out_path: Path, only_indices: Optional[List[int]]) -> None:
        vlm_cfg = VLMConfig(
            provider=self.cmb_provider.currentText(),
            model=self.cmb_model.currentText().strip(),
            api_key=self.txt_api_key.text().strip(),
            base_url=self.txt_base_url.text().strip(),
        )
        self.btn_convert.setEnabled(False)
        self.btn_retry.setEnabled(False)
        if only_indices is None:
            self.failed_indices.clear()

        self.worker = ConvertWorker(
            slides=self.current_slides,
            slide_w=self.slide_w,
            slide_h=self.slide_h,
            output_path=out_path,
            mode=self.cmb_mode.currentText(),
            vlm_cfg=vlm_cfg,
            fallback_font=self.txt_font.text().strip() or "Malgun Gothic",
            keep_crops=self.chk_keep_crops.isChecked(),
            only_indices=only_indices,
            existing_schemas=self.schemas,
        )
        self.worker.progress.connect(lambda c, t: self.progress.setValue(int(c * 100 / max(1, t))))
        self.worker.log.connect(self._log)
        self.worker.slide_done.connect(self._on_slide_done)
        self.worker.finished_all.connect(self._on_finished_all)
        self.worker.start()

    def _on_slide_done(self, idx: int, schema: Optional[SlideSchema], err: Optional[str]) -> None:
        item = self.list_slides.item(idx)
        if schema is not None:
            self.schemas[idx] = schema
            if idx in self.failed_indices:
                self.failed_indices.remove(idx)
            if item:
                item.setText(f"슬라이드 {idx + 1} [완료]")
        else:
            if idx not in self.failed_indices:
                self.failed_indices.append(idx)
            if item:
                item.setText(f"슬라이드 {idx + 1} [실패]")
        if self.list_slides.currentRow() == idx:
            self._on_slide_selected(idx)

    def _on_finished_all(self, out_path: str) -> None:
        self.btn_convert.setEnabled(True)
        self.btn_retry.setEnabled(len(self.failed_indices) > 0)
        self._log(f"변환 완료 -> {out_path}")
        QMessageBox.information(self, "완료", f"저장 완료:\n{out_path}")

    def _on_slide_selected(self, row: int) -> None:
        if row < 0 or row >= len(self.current_slides):
            return
        sl = self.current_slides[row]
        if sl.image is not None:
            self.lbl_before.setPixmap(pil_to_pixmap(sl.image))
        else:
            self.lbl_before.setText("이미지 없음")

        schema = self.schemas.get(sl.slide_index)
        if schema is not None:
            prev_img = render_schema_preview(schema)
            self.lbl_after.setPixmap(pil_to_pixmap(prev_img))
            self.txt_json.setPlainText(schema.model_dump_json(indent=2))
        else:
            self.lbl_after.setText("변환 전")
            self.txt_json.setPlainText("")

    def _on_apply_json(self) -> None:
        row = self.list_slides.currentRow()
        if row < 0 or row >= len(self.current_slides):
            return
        try:
            data = json.loads(self.txt_json.toPlainText())
            schema = SlideSchema.model_validate(data)
            self.schemas[row] = schema
            first = self.input_files[0]
            out_path = first.with_name(f"{first.stem}_editable.pptx")
            ordered = [self.schemas.get(s.slide_index, SlideSchema(slide_index=s.slide_index)) for s in self.current_slides]
            build_pptx_from_schemas(
                ordered,
                [s.image for s in self.current_slides],
                self.slide_w,
                self.slide_h,
                out_path,
                fallback_font=self.txt_font.text().strip() or "Malgun Gothic",
                keep_image_crops=self.chk_keep_crops.isChecked(),
            )
            self._on_slide_selected(row)
            self._log(f"슬라이드 {row + 1} JSON 수정 반영 및 PPTX 재생성 완료")
        except Exception as exc:
            QMessageBox.critical(self, "JSON 오류", str(exc))


def main() -> None:
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
