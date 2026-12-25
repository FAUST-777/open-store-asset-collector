@echo off
chcp 65001 >nul
cd /d "%~dp0"
python main.py %*
if errorlevel 1 (
  echo.
  echo === 執行失敗，詳細訊息請看 logs 資料夾 ===
  pause
)
