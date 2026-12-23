@echo off
setlocal EnableExtensions
title DXS Jarvis
cd /d "%~dp0"

REM ==================================================================
REM  DXS Jarvis - abre o assistente.
REM  Na primeira vez instala tudo sozinho (Python 3.12 e dependencias)
REM  dentro desta pasta e cria o atalho "DXS Jarvis" na Area de Trabalho.
REM  Nas proximas vezes so abre.
REM ==================================================================

set "ROOT=%~dp0"
set "TOOLS=%ROOT%tools"
set "UV=%TOOLS%\uv.exe"
set "VENV=%ROOT%.venv"
set "PY=%VENV%\Scripts\python.exe"
set "PYW=%VENV%\Scripts\pythonw.exe"
set "LOCK=%ROOT%requirements-dxs.lock.txt"
set "STAMP=%VENV%\dxs-instalado.txt"
set "UV_PYTHON_INSTALL_DIR=%TOOLS%\python"
set "UV_LINK_MODE=copy"

if exist "%PYW%" if exist "%STAMP%" (
    fc /b "%STAMP%" "%LOCK%" >nul 2>&1 && goto :abrir
)

if exist "%STAMP%" (
    echo.
    echo    DXS JARVIS - atualizando as pecas
    echo.
    echo  Baixa so o que mudou. Nao feche esta janela.
    echo.
    goto :instalar
)

echo.
echo  ===============================================
echo    DXS JARVIS - instalacao (so na primeira vez)
echo  ===============================================
echo.
echo  Vai baixar uns 3 GB. Pode levar de 5 a 15 minutos.
echo  Nao feche esta janela.
echo.

:instalar

if not exist "%UV%" (
    echo  [1/4] Baixando o instalador uv...
    if not exist "%TOOLS%" mkdir "%TOOLS%"
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
      "$ErrorActionPreference='Stop'; [Net.ServicePointManager]::SecurityProtocol='Tls12';" ^
      "$zip = Join-Path $env:TEMP 'uv-dxs.zip';" ^
      "Invoke-WebRequest 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' -OutFile $zip;" ^
      "Expand-Archive $zip -DestinationPath $env:TOOLS -Force; Remove-Item $zip"
    if not exist "%UV%" goto :erro_uv
) else (
    echo  [1/4] Instalador uv ja esta aqui.
)

echo  [2/4] Preparando o Python 3.12...
"%UV%" venv --python 3.12 --allow-existing "%VENV%"
if errorlevel 1 goto :erro

echo  [3/4] Instalando as dependencias...
"%UV%" pip install --python "%PY%" --only-binary :all: -r "%LOCK%"
REM Uma atualizacao que nao baixou tudo nao impede de abrir: tenta de novo na proxima vez.
if errorlevel 1 if exist "%STAMP%" goto :abrir
if errorlevel 1 goto :erro
copy /y "%LOCK%" "%STAMP%" >nul

echo  [4/4] Criando o atalho na Area de Trabalho...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'DXS Jarvis.lnk'));" ^
  "$s.TargetPath = Join-Path $env:ROOT 'ABRIR_DXS_JARVIS.bat';" ^
  "$s.WorkingDirectory = $env:ROOT;" ^
  "$s.IconLocation = Join-Path $env:ROOT 'src\desktop_app\desktop_assets\icon_listening.ico';" ^
  "$s.WindowStyle = 7; $s.Save()"

echo.
echo  Pronto! Da proxima vez use o atalho "DXS Jarvis" da Area de Trabalho.
echo.

:abrir
echo  Abrindo o DXS Jarvis...
start "" "%PYW%" "%ROOT%scripts\dxs_launch.pyw"
exit /b 0

:erro_uv
echo.
echo  ERRO: nao consegui baixar o instalador uv.
echo  Confira a internet e rode este arquivo de novo.
echo.
pause
exit /b 1

:erro
echo.
echo  ERRO durante a instalacao. Rode este arquivo de novo;
echo  ele continua de onde parou. Se repetir, mande um print desta janela.
echo.
pause
exit /b 1
