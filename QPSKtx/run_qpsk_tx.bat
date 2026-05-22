@echo off
setlocal

cd /d "%~dp0"

set "CONDA_BAT=D:\ProgramData\anaconda3\condabin\conda.bat"
if exist "%CONDA_BAT%" (
    call "%CONDA_BAT%" activate qpsk-radio
) else (
    call conda activate qpsk-radio
)
if errorlevel 1 (
    echo Failed to activate conda environment 'qpsk-radio'.
    pause
    exit /b 1
)

echo Starting QPSK Transmitter...
echo B210 FPGA loading takes ~10 seconds. Please wait...
echo.

python qpsk_tx.py
pause
