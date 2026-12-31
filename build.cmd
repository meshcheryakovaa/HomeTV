@echo off
cd /d "%~dp0"
py -3.12 -m venv .venv || exit /b 1
.venv\Scripts\python -m pip install -r requirements.txt || exit /b 1
.venv\Scripts\python -m PyInstaller --clean -y --onefile --windowed --name HomeTV --add-data "index.html;." --add-data "lite.html;." --collect-all imageio_ffmpeg server.py
