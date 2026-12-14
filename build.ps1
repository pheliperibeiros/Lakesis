#requires -Version 5.1
# Gera dist\Lakesis\ (PyInstaller) e installer_output\Lakesis_Setup_x.y.z.exe (Inno Setup).
# Uso (PowerShell, na pasta deste arquivo):  .\build.ps1
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

# Compilacao GPL do FFmpeg (inclui libx264, exigido pelo "Corte Preciso").
# Para fixar uma versao (recomendado p/ rastrear o codigo-fonte), baixe o .zip manualmente
# e salve como vendor\ffmpeg-gpl-win64.zip antes de rodar.
$FFmpegUrl = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "Falha em: $what" } }

foreach ($f in "cortador_videos.py", "icone.ico", "lakesis.spec", "installer.iss", "version_info.txt",
               "licenses\LICENSE_LAKESIS.txt", "licenses\THIRD_PARTY_NOTICES.txt") {
    if (-not (Test-Path $f)) { throw "Arquivo ausente: $f" }
}

Step "Ambiente virtual e dependencias"
$Py = Join-Path $PSScriptRoot ".venv-build\Scripts\python.exe"
# Valida o venv: um venv copiado de outra máquina pode apontar para um Python inexistente.
$venvOk = $false
if (Test-Path $Py) { & $Py -c "import sys" 2>$null; $venvOk = ($LASTEXITCODE -eq 0) }
if (-not $venvOk) {
    if (Test-Path ".venv-build") { Remove-Item ".venv-build" -Recurse -Force }
    python -m venv .venv-build; Check "criar venv"
}
& $Py -m pip install --upgrade pip pyinstaller customtkinter; Check "pip install"

Step "FFmpeg (GPL)"
$VendorBin = Join-Path $PSScriptRoot "vendor\bin"
$Zip = Join-Path $PSScriptRoot "vendor\ffmpeg-gpl-win64.zip"
if (-not ((Test-Path "$VendorBin\ffmpeg.exe") -and (Test-Path "$VendorBin\ffprobe.exe"))) {
    New-Item -ItemType Directory -Force -Path $VendorBin | Out-Null
    if (-not (Test-Path $Zip)) {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Write-Host "Baixando $FFmpegUrl"
        Invoke-WebRequest -Uri $FFmpegUrl -OutFile $Zip
    }
    $Tmp = Join-Path $env:TEMP "lakesis_ffmpeg"
    if (Test-Path $Tmp) { Remove-Item $Tmp -Recurse -Force }
    Expand-Archive -Path $Zip -DestinationPath $Tmp -Force
    $ff = Get-ChildItem $Tmp -Recurse -Filter "ffmpeg.exe"  | Select-Object -First 1
    $fp = Get-ChildItem $Tmp -Recurse -Filter "ffprobe.exe" | Select-Object -First 1
    if (-not $ff -or -not $fp) { throw "ffmpeg.exe/ffprobe.exe nao encontrados no .zip" }
    Copy-Item $ff.FullName $VendorBin -Force
    Copy-Item $fp.FullName $VendorBin -Force
    $lic = Get-ChildItem $Tmp -Recurse -File | Where-Object { $_.Name -like "LICENSE*" } | Select-Object -First 1
    if ($lic) { Copy-Item $lic.FullName "licenses\FFMPEG_LICENSE_GPLv3.txt" -Force }
    Remove-Item $Tmp -Recurse -Force
}
if (-not (Test-Path "licenses\FFMPEG_LICENSE_GPLv3.txt")) {
    throw "Falta licenses\FFMPEG_LICENSE_GPLv3.txt (texto da GPL do FFmpeg). Copie o LICENSE.txt que acompanha o build."
}

# Registra versao/configuracao exata do build distribuido (necessario para atender a oferta de codigo-fonte)
& "$VendorBin\ffmpeg.exe" -hide_banner -version | Out-File "licenses\FFMPEG_BUILD_INFO.txt" -Encoding utf8
$info = Get-Content "licenses\FFMPEG_BUILD_INFO.txt" -Raw
if (($info -notmatch "enable-gpl") -or ($info -notmatch "libx264")) {
    throw "Este FFmpeg nao e GPL com libx264; o 'Corte Preciso' nao funcionaria. Use um build 'gpl'."
}

Step "PyInstaller"
& $Py -m PyInstaller --noconfirm --clean lakesis.spec; Check "PyInstaller"
if (-not (Test-Path "dist\Lakesis\Lakesis.exe")) { throw "dist\Lakesis\Lakesis.exe nao foi gerado" }

Step "Teste rapido do FFmpeg embutido"
$bundled = Get-ChildItem "dist\Lakesis" -Recurse -Filter "ffmpeg.exe" | Select-Object -First 1
& $bundled.FullName -version | Select-Object -First 1; Check "ffmpeg embutido"

Step "Instalador (Inno Setup)"
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
          "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 nao encontrado. Instale em https://jrsoftware.org/isinfo.php" }
& $iscc "installer.iss"; Check "ISCC"

Write-Host "`nPRONTO: installer_output\" -ForegroundColor Green
Get-ChildItem installer_output\*.exe | ForEach-Object { "{0}  ({1:N1} MB)" -f $_.Name, ($_.Length / 1MB) }
