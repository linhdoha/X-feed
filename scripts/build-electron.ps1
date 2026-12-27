param(
    [string]$Output = ("dist\electron-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$outputPath = if ([System.IO.Path]::IsPathRooted($Output)) {
    [System.IO.Path]::GetFullPath($Output)
} else {
    [System.IO.Path]::GetFullPath((Join-Path $root $Output))
}
if (Test-Path $outputPath) {
    throw "Output already exists: $outputPath"
}
$python = Join-Path $root ".venv\Scripts\python.exe"
$packager = Join-Path $root "node_modules\.bin\electron-packager.cmd"
if (!(Test-Path $python) -or !(Test-Path $packager)) {
    throw "Install the Python and npm dependencies first; see README.md."
}
$scratch = Join-Path $root ("build\electron-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $scratch, $outputPath | Out-Null
$env:TEMP = $scratch
$env:TMP = $scratch
$env:PYINSTALLER_CONFIG_DIR = Join-Path $scratch "pyinstaller"
$env:ELECTRON_CACHE = Join-Path $root "build\electron-cache"
$icon = Join-Path $root "assets\app.ico"
$backendOutput = Join-Path $outputPath "backend"
$binary = (Join-Path $root ".venv\Lib\site-packages\sentencepiece.libs\*.dll") + ";sentencepiece.libs"
$data = $icon + ";assets"
$ErrorActionPreference = "Continue"
& $python -m PyInstaller --noconfirm --clean --onedir --console --name ClipRelayBackend `
    --distpath $backendOutput --workpath (Join-Path $scratch "work") --specpath $scratch `
    --add-data $data --add-binary $binary --hidden-import pystray._win32 `
    --collect-data imageio_ffmpeg --collect-data langdetect --collect-all argostranslate `
    --collect-all minisbd (Join-Path $root "electron_backend.py")
if ($LASTEXITCODE -ne 0) { throw "Python backend build failed." }
$electronVersion = (Get-Content (Join-Path $root "package.json") -Raw | ConvertFrom-Json).devDependencies.electron
& $packager (Join-Path $root "electron") Veyra --platform=win32 --arch=x64 `
    "--electron-version=$electronVersion" --asar --no-prune "--icon=$icon" `
    "--extra-resource=$(Join-Path $backendOutput 'ClipRelayBackend')" `
    "--extra-resource=$icon" "--out=$(Join-Path $outputPath 'app')"
if ($LASTEXITCODE -ne 0) { throw "Electron packaging failed." }
$extensionOutput = Join-Path $outputPath "edge-extension"
Copy-Item -Recurse -LiteralPath (Join-Path $root "edge-extension") -Destination $extensionOutput
Write-Host "Built: $(Join-Path $outputPath 'app\Veyra-win32-x64\Veyra.exe')"
Write-Host "Edge extension: $extensionOutput"
