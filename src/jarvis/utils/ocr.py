"""Text of a picture, read by the reader that comes with Windows (DXS edition).

Runs on this PC, offline. The picture lives in a temporary file only while it
is read.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Callable, Optional

_SCRIPT = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$tarefa=([System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function Esperar($op,$tipo){$t=$tarefa.MakeGenericMethod($tipo).Invoke($null,@($op));$null=$t.Wait(15000);$t.Result}
$arquivo=Esperar ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:DXS_IMAGEM)) ([Windows.Storage.StorageFile])
$fluxo=Esperar ($arquivo.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$leitor=Esperar ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($fluxo)) ([Windows.Graphics.Imaging.BitmapDecoder])
$imagem=Esperar ($leitor.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$motor=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$r=Esperar ($motor.RecognizeAsync($imagem)) ([Windows.Media.Ocr.OcrResult])
$fluxo.Dispose()
$r.Lines|ForEach-Object{$_.Text}
"""


def read_text(path: str, run: Optional[Callable] = None) -> Optional[str]:
    """The text in the picture, "" when there is none, None when Windows could not read it."""
    if run is None:
        if sys.platform != "win32":
            return None
        run = subprocess.run
    try:
        done = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT], capture_output=True, timeout=30,
                   env={**os.environ, "DXS_IMAGEM": str(path)}, creationflags=0x08000000 if sys.platform == "win32" else 0)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode:
        return None
    return "\n".join(line.rstrip() for line in done.stdout.decode("utf-8", errors="replace").splitlines()).strip()
