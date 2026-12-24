# Nidus - Windows: install, update or remove with one command / instalar, actualizar o quitar con una sola orden
#
#   irm https://raw.githubusercontent.com/qhero256/nidus/main/install.ps1 | iex
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/qhero256/nidus/main/install.ps1))) -Remove
#
# No administrator needed. It downloads the latest release, checks its SHA-256 and copies it to one folder of your account.
# If Python 3.10+ is missing, it installs the official one from python.org for your user only (its SHA-256 is checked too).
# ASCII only: Windows PowerShell 5.1 misreads anything else when this file is saved to disk.
param([switch]$Remove, [switch]$Yes)

& {
    param([bool]$Remove, [bool]$Yes)
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"     # with the progress bar, PowerShell 5.1 downloads many times slower
    $es = (Get-UICulture).TwoLetterISOLanguageName -eq "es"
    function Decir($a, $b) { if ($es) { Write-Host $a } else { Write-Host $b } }

    $destino = Join-Path $env:LOCALAPPDATA "Programs\Nidus"
    $bat = Join-Path $destino "Nidus.bat"

    if ($Remove) {
        if (-not (Test-Path -LiteralPath $bat)) {
            Decir "Nidus no se encuentra en $destino. Si usas la carpeta del ZIP, haz doble clic en Desinstalar.bat." "Nidus is not in $destino. If you use the ZIP folder, double-click Desinstalar.bat."
            return
        }
        $aqui = Get-Location
        Set-Location $env:TEMP                   # Windows cannot delete the folder you are in
        try { if ($Yes) { & $bat --desinstalar --si } else { & $bat --desinstalar } } finally {
            if (Test-Path -LiteralPath $aqui.Path) { Set-Location -LiteralPath $aqui.Path }
        }
        return
    }

    $base = "https://github.com/qhero256/nidus/releases/latest/download"
    if ($env:NIDUS_ORIGEN) { $base = $env:NIDUS_ORIGEN }      # for the tests
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072      # TLS 1.2
    $tmp = Join-Path $env:TEMP ("nidus-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory $tmp | Out-Null
    try {
        Decir "Descargando Nidus..." "Downloading Nidus..."
        $zip = Join-Path $tmp "Nidus-Windows.zip"
        $sumas = Join-Path $tmp "SHA256SUMS"
        Invoke-WebRequest -UseBasicParsing "$base/Nidus-Windows.zip" -OutFile $zip
        Invoke-WebRequest -UseBasicParsing "$base/SHA256SUMS" -OutFile $sumas
        $suma = (Get-Content $sumas | Where-Object { $_ -match "  Nidus-Windows\.zip$" }) -replace " .*$"
        if (-not $suma -or (Get-FileHash $zip -Algorithm SHA256).Hash -ne $suma) {
            Decir "La descarga no coincide con la que Qhero ha publicado. Nada ha cambiado." "The download is damaged or is not the published one. Nothing was changed."
            return
        }
        Expand-Archive -LiteralPath $zip -DestinationPath $tmp
        & (Join-Path $tmp "Nidus-Windows\Nidus.bat") --instalar $destino
        if ($LASTEXITCODE -ne 0) { return }
        & $bat
        Decir "Nidus se abre ahora. Las siguientes veces, desde el menu Inicio." "Nidus is opening. Next time, look for it in the Start menu."
        Decir "Para quitarlo del todo: Inicio > Aplicaciones instaladas > Nidus > Desinstalar." "To remove it completely: Start > Installed apps > Nidus > Uninstall."
    } finally {
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
} ([bool]$Remove) ([bool]$Yes)
