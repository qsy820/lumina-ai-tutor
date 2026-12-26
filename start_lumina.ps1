$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$Py = "C:\AnacondaPrompt\python.exe"
if (-not (Test-Path $Py)) { $Py = "python" }
& $Py "$Root\main.py"
