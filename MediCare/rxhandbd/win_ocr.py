import atexit
import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from PIL import Image

_WIN_OCR_PS = r"""
param([string]$ImagePath)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapPixelFormat, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($WinRtTask, $ResultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait() | Out-Null
    return $netTask.Result
}

$fs = [System.IO.File]::OpenRead($ImagePath)
try {
    $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($fs)
    $decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    if ($bitmap.BitmapPixelFormat -ne [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8) {
        $bitmap = [Windows.Graphics.Imaging.SoftwareBitmap]::Convert($bitmap, [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8)
    }
} finally {
    $fs.Dispose()
}

$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $ocr) {
    Write-Output '{"lines":[]}'
    exit 0
}
$result = Await-WinRT ($ocr.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$outLines = @()
foreach ($ln in $result.Lines) {
    $words = @()
    foreach ($w in $ln.Words) {
        $r = $w.BoundingRect
        $words += [PSCustomObject]@{
            text = $w.Text
            x = [int][Math]::Round($r.X)
            y = [int][Math]::Round($r.Y)
            w = [int][Math]::Round($r.Width)
            h = [int][Math]::Round($r.Height)
        }
    }
    $outLines += [PSCustomObject]@{
        text = $ln.Text
        words = $words
    }
}
[PSCustomObject]@{ lines = $outLines } | ConvertTo-Json -Depth 5 -Compress
"""

_WIN_OCR_WORKER_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapPixelFormat, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($WinRtTask, $ResultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait() | Out-Null
    return $netTask.Result
}

$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
while ($null -ne ($imgPath = [Console]::In.ReadLine())) {
    if ([string]::IsNullOrWhiteSpace($imgPath)) { continue }
    try {
        if ($null -eq $ocr) {
            [Console]::Out.WriteLine('{"lines":[]}')
            [Console]::Out.Flush()
            continue
        }
        $fs = [System.IO.File]::OpenRead($imgPath)
        $bitmap = $null
        try {
            $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($fs)
            $decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            if ($bitmap.BitmapPixelFormat -ne [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8) {
                $conv = [Windows.Graphics.Imaging.SoftwareBitmap]::Convert($bitmap, [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8)
                $bitmap.Dispose()
                $bitmap = $conv
            }
        } finally {
            $fs.Dispose()
        }
        try {
            $result = Await-WinRT ($ocr.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        } finally {
            if ($null -ne $bitmap) { $bitmap.Dispose() }
        }
        $outLines = @()
        foreach ($ln in $result.Lines) {
            $words = @()
            foreach ($w in $ln.Words) {
                $r = $w.BoundingRect
                $words += [PSCustomObject]@{
                    text = $w.Text
                    x = [int][Math]::Round($r.X)
                    y = [int][Math]::Round($r.Y)
                    w = [int][Math]::Round($r.Width)
                    h = [int][Math]::Round($r.Height)
                }
            }
            $outLines += [PSCustomObject]@{
                text = $ln.Text
                words = $words
            }
        }
        $json = ([PSCustomObject]@{ lines = $outLines } | ConvertTo-Json -Depth 5 -Compress)
        [Console]::Out.WriteLine($json)
    } catch {
        [Console]::Out.WriteLine('{"lines":[]}')
    }
    [Console]::Out.Flush()
}
"""

_SCRIPT_PATH: Path = Path(__file__).resolve().parent / "_win_ocr.ps1"
_WORKER_SCRIPT_PATH: Path = Path(__file__).resolve().parent / "_win_ocr_worker.ps1"
_WORKER_LOCK = threading.Lock()
_WORKER_PROC: Optional[subprocess.Popen] = None


def _ensure_script(path: Path, content: str) -> None:
    if not path.is_file() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")


def _stop_worker() -> None:
    global _WORKER_PROC
    proc = _WORKER_PROC
    _WORKER_PROC = None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass


atexit.register(_stop_worker)


def _get_worker() -> subprocess.Popen:
    global _WORKER_PROC
    if _WORKER_PROC is not None and _WORKER_PROC.poll() is None:
        return _WORKER_PROC
    _ensure_script(_WORKER_SCRIPT_PATH, _WIN_OCR_WORKER_PS)
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    _WORKER_PROC = subprocess.Popen(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(_WORKER_SCRIPT_PATH),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creation_flags,
    )
    return _WORKER_PROC


def _read_line_with_timeout(proc: subprocess.Popen, timeout: float) -> str:
    holder: Dict[str, Any] = {"line": "", "err": None}

    def _reader() -> None:
        try:
            holder["line"] = proc.stdout.readline() if proc.stdout else ""
        except Exception as exc:
            holder["err"] = exc

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    t.join(timeout=timeout)
    if t.is_alive():
        _stop_worker()
        raise TimeoutError("Windows OCR worker timed out")
    if holder["err"] is not None:
        raise holder["err"]
    return str(holder["line"] or "")


def run_windows_ocr(pil_img: Image.Image, timeout: float = 12.0) -> Dict[str, Any]:
    """Run Windows 10/11 built-in WinRT OCR on a PIL Image, returning structured lines and word boxes."""
    if os.name != "nt":
        return {"lines": [], "available": False}

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".bmp", delete=False) as tf:
            tmp_path = tf.name
        pil_img.convert("RGB").save(tmp_path, format="BMP")

        raw_out = ""
        with _WORKER_LOCK:
            for attempt in range(2):
                proc = _get_worker()
                try:
                    assert proc.stdin is not None
                    proc.stdin.write(tmp_path + "\n")
                    proc.stdin.flush()
                    raw_out = _read_line_with_timeout(proc, timeout=timeout).strip()
                    if raw_out:
                        break
                    _stop_worker()
                except Exception:
                    _stop_worker()
                    if attempt == 1:
                        raw_out = ""

        if not raw_out:
            _ensure_script(_SCRIPT_PATH, _WIN_OCR_PS)
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(_SCRIPT_PATH),
                    tmp_path,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return {"lines": [], "available": False, "error": proc.stderr.strip()}
            raw_out = proc.stdout.strip()

        data = json.loads(raw_out)
        lines = data.get("lines") or []
        if isinstance(lines, dict):
            lines = [lines]
        return {"lines": lines, "available": True}
    except Exception as exc:
        return {"lines": [], "available": False, "error": str(exc)}
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
