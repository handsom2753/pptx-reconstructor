# PPTX 캡처 이미지 -> 네이티브 편집형 PPTX 변환기

캡처 이미지가 삽입된 `.pptx` 슬라이드를 분석하여 PowerPoint에서 직접 편집 가능한 네이티브 도형(`MSO_SHAPE`), 선/커넥터(`add_connector`), 텍스트박스(`add_textbox`)로 재구성하는 Windows 데스크톱 앱입니다.

## 설치 및 실행

```powershell
cd C:\Users\user\.gemini\antigravity\scratch\pptx-reconstructor
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python ui_main.py
```

## PyInstaller 단일 EXE 빌드

```powershell
pyinstaller build.spec
```
빌드 결과물은 `dist\PPTX_Reconstructor.exe`에 생성됩니다.
