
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
