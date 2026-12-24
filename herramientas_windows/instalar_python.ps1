# Nidus: instala Python 3.14 oficial (python.org) solo para este usuario, sin preguntas. Lo usa Nidus.bat.
# La version y las sumas SHA-256 van fijadas: si lo descargado no es ese archivo exacto, no se ejecuta.
$ProgressPreference = "SilentlyContinue"
$ErrorActionPreference = "Stop"
$version = "3.14.11"
$sumas = @{
    "-amd64" = "6151191bc5710e215e92edd214056313415330105e563c8028b78054539dabae"
    "-arm64" = "8cdefcf24ce2315a4c36d39a635fa89662d361abcf8a4f9409b45643d5e2742e"
    ""       = "b25337568e107d111c8129b66fb1fb2f264e45149dc4979da00c3212eb670577"
}
$arq = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "-arm64" } elseif ([Environment]::Is64BitOperatingSystem) { "-amd64" } else { "" }
$nombre = "python-$version$arq.exe"
$destino = Join-Path $env:TEMP $nombre
$registro = Join-Path $env:TEMP "nidus-python-$PID"
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072
    Invoke-WebRequest -UseBasicParsing "https://www.python.org/ftp/python/$version/$nombre" -OutFile $destino
    if ((Get-FileHash $destino -Algorithm SHA256).Hash -ne $sumas[$arq]) { throw "lo descargado no es el instalador oficial (la suma no coincide)" }
    # Discreto: ni en el PATH, ni en el menu Inicio, ni como programa de los .py. Nidus.bat ya sabe donde esta
    # Su registro va a una carpeta que se borra: si no, deja unos veinte archivos en la carpeta temporal
    New-Item -ItemType Directory -Force $registro | Out-Null
    $p = Start-Process $destino -Wait -PassThru -ArgumentList "/quiet", "/log", "`"$registro\log.txt`"", "InstallAllUsers=0", "PrependPath=0", "Include_launcher=0", "AssociateFiles=0", "Shortcuts=0", "Include_test=0", "Include_doc=0"
    if ($p.ExitCode -notin 0, 1641, 3010) { throw "su instalador termino con el codigo $($p.ExitCode)" }
    # Para que al desinstalar Nidus se pueda quitar tambien (instalar.py)
    $lib = Join-Path (Split-Path $PSScriptRoot) "lib"
    New-Item -ItemType Directory -Force $lib | Out-Null
    Set-Content -Encoding ASCII (Join-Path $lib "python-de-nidus.txt") $version
} catch {
    Write-Host "No se pudo instalar Python: $($_.Exception.Message)"
} finally {
    Remove-Item $destino, $registro -Recurse -Force -ErrorAction SilentlyContinue
}
