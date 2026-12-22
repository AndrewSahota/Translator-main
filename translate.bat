@echo off
REM ============================================================
REM  Translator — easy launcher (with example glossary)
REM  Usage:  translate.bat "C:\path\to\your\file.docx"
REM          translate.bat "C:\path\to\file.docx" "C:\output\translated.docx"
REM  Or just double-click and drag a .docx file onto this script.
REM ============================================================

setlocal

REM Force UTF-8 output so emoji in progress messages render correctly on Windows
set PYTHONIOENCODING=utf-8

REM Path to this script's directory (always the project root)
set ROOT=%~dp0

REM Activate the virtual environment
call "%ROOT%.venv\Scripts\activate.bat"

REM Glossary is applied from glossary.example.json in the project root (customize or replace as needed)
set GLOSSARY=%ROOT%glossary.example.json

REM Check an input file was supplied
if "%~1"=="" (
    echo.
    echo  ERROR: No input file supplied.
    echo.
    echo  How to use this script:
    echo    Option A: Drag a .docx file onto translate.bat in File Explorer
    echo    Option B: Run from command line:
    echo              translate.bat "C:\path\to\your\file.docx"
    echo              translate.bat "C:\path\to\file.docx" "C:\output\result.docx"
    echo.
    pause
    exit /b 1
)

set INPUT=%~1
set OUTPUT=%~2

echo.
echo  Translating: %INPUT%
echo  Glossary:    %GLOSSARY%
if not "%OUTPUT%"=="" echo  Output:      %OUTPUT%
echo.

if "%OUTPUT%"=="" (
    python -m src.cli --input "%INPUT%" --glossary "%GLOSSARY%"
) else (
    python -m src.cli --input "%INPUT%" --output "%OUTPUT%" --glossary "%GLOSSARY%"
)

echo.
echo  Done! The translated file is saved next to your original document.
echo.
pause
