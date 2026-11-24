param([string]$Python = ".\.venv\Scripts\python.exe", [string]$OutputDirectory = "dist")

$ErrorActionPreference = "Stop"
Push-Location -LiteralPath $PSScriptRoot
try {
    $output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
    $release = Join-Path $output 'Shortownia'
    $internal = Join-Path $release '_internal'
    $webAssets = Join-Path $PSScriptRoot 'shortownia\web'
    $brollAssets = Join-Path $PSScriptRoot 'shortownia\broll'
    $cinema = Join-Path $PSScriptRoot 'cinema'
    $vendor = Join-Path $cinema 'vendor\higgsfield'
    if (!(Test-Path -LiteralPath (Join-Path $vendor 'node_modules\puppeteer-core'))) {
        & npm.cmd --prefix $vendor ci --ignore-scripts --no-fund --no-audit
        if ($LASTEXITCODE -ne 0) { throw 'Nie można zainstalować zależności renderera Higgsfield.' }
    }
    & $Python -m PyInstaller --noconfirm --onedir --windowed --name Shortownia `
        --distpath $output --specpath build --collect-data faster_whisper --collect-binaries ctranslate2 `
        --collect-binaries onnxruntime --copy-metadata PySide6_Essentials `
        --copy-metadata PySide6_Addons --copy-metadata shiboken6 `
        --collect-data manim --copy-metadata manim --collect-binaries manimpango `
        --add-data "${webAssets};shortownia/web" main.py
    if ($LASTEXITCODE -ne 0) { throw "Budowanie Shortowni nie powiodło się." }
    $qtDirectory = & $Python -c "import importlib.util, pathlib; print(pathlib.Path(importlib.util.find_spec('PySide6').origin).parent)"
    if ($LASTEXITCODE -ne 0) { throw "Nie można znaleźć bibliotek PySide6." }
    # PyInstaller can pick up an older Visual C++ runtime from the build machine's PATH.
    Get-ChildItem -LiteralPath $qtDirectory -File | Where-Object Name -Match '^(msvcp|vcruntime)140.*\.dll$' |
        Copy-Item -Destination $internal -Force
    # The TLS libraries must come from the same Python build as its _ssl extension.
    $sslDirectory = & $Python -c "from pathlib import Path; import _ssl; print(Path(_ssl.__file__).parent)"
    if ($LASTEXITCODE -ne 0) { throw "Nie można znaleźć bibliotek TLS Pythona." }
    foreach ($name in @('libssl-3-x64.dll', 'libcrypto-3-x64.dll')) {
        Copy-Item -LiteralPath (Join-Path $sslDirectory $name) -Destination $internal -Force
    }
    # QtCore imports Windows' unversioned ICU API. Ignore foreign ICU builds found on PATH.
    foreach ($name in @("icu.dll", "icuuc.dll", "icuin.dll")) {
        $path = Join-Path $internal $name
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path }
    }
    # SciPy and ManimPango import some modules dynamically from their compiled extensions.
    $pythonModules = & $Python -c "import sysconfig; print(sysconfig.get_path('platlib'))"
    if ($LASTEXITCODE -ne 0) { throw 'Nie można znaleźć bibliotek renderera Manim.' }
    foreach ($module in @('scipy\_external\array_api_compat', 'manimpango')) {
        $source = Join-Path $pythonModules $module
        $destination = Join-Path $internal $module
        Get-ChildItem -LiteralPath $source -Recurse -File |
            Where-Object Extension -In @('.py', '.pyd') |
            ForEach-Object {
                $relative = $_.FullName.Substring($source.Length + 1)
                $target = Join-Path $destination $relative
                New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
                Copy-Item -LiteralPath $_.FullName -Destination $target -Force
            }
    }
    Copy-Item -LiteralPath $brollAssets -Destination (Join-Path $internal 'shortownia') -Recurse -Force
    $cinemaTarget = Join-Path $internal 'shortownia\cinema'
    $vendorTarget = Join-Path $cinemaTarget 'vendor\higgsfield'
    New-Item -ItemType Directory -Path $vendorTarget -Force | Out-Null
    foreach ($script in @('render-generated.mjs', 'workstation-scene.mjs')) {
        Copy-Item -LiteralPath (Join-Path $cinema $script) -Destination $cinemaTarget
    }
    foreach ($item in @('src', 'web', 'node_modules', 'LICENSE', 'NOTICE.md', 'package.json', 'package-lock.json')) {
        Copy-Item -LiteralPath (Join-Path $vendor $item) -Destination $vendorTarget -Recurse
    }
    Copy-Item -LiteralPath README.md -Destination (Join-Path $release 'README.md')
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    & $compiler /nologo /target:winexe /r:System.Web.Extensions.dll /r:System.Windows.Forms.dll `
        "/out:$(Join-Path $release 'Shortownia-Browser.exe')" BrowserLauncher.cs
    if ($LASTEXITCODE -ne 0) { throw 'Nie udało się zbudować programu uruchamiającego przeglądarkę.' }
    $package = Join-Path $output 'Shortownia-Windows-x64.zip'
    $temporaryPackage = Join-Path $output 'Shortownia-Windows-x64.tmp.zip'
    if (Test-Path -LiteralPath $temporaryPackage) { Remove-Item -LiteralPath $temporaryPackage }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($release, $temporaryPackage, "Optimal", $true)
    Move-Item -LiteralPath $temporaryPackage -Destination $package -Force
    Write-Output $package
} finally {
    Pop-Location
}
