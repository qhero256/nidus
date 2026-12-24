@echo off
rem Nidus - lanzador para Windows. Doble clic. Para quitarlo del todo: Desinstalar.bat
rem --instalar CARPETA y --cerrar los usa install.ps1. Esas ordenes no se hacen desde esta carpeta: Windows no deja borrar la que esta en uso.
set "ORDEN="
for %%A in (--desinstalar --uninstall --cerrar --instalar) do if /i "%~1"=="%%A" set "ORDEN=%%A"
if defined ORDEN (cd /d "%TEMP%") else (cd /d "%~dp0")
set "QUITAR="
if "%ORDEN%"=="--desinstalar" set "QUITAR=1"
if "%ORDEN%"=="--uninstall" set "QUITAR=1"
set "PY="
set "INSTALADO="
set "MIRADO="
call :buscar
if not defined PY where pythonw >nul 2>nul && set "PY=pythonw"
if not defined PY goto instalar
:preparar
set "PYC=%PY:pythonw=python%"
if defined ORDEN goto orden
"%PYC%" nidus.py --preparar
if %errorlevel% equ 3 goto instalar
start "" "%PY%" nidus.py %*
exit /b 0

:orden
"%PYC%" -c "import sys; sys.exit(3 * (sys.version_info < (3, 10)))"
if %errorlevel% equ 3 goto instalar
if defined QUITAR goto quitar
"%PYC%" -B "%~dp0nidus.py" %*
exit /b %errorlevel%

:quitar
rem En una sola linea: cuando acaba, este archivo ya no existe
"%PYC%" -B "%~dp0nidus.py" %* & (if "%~2"=="" pause) & exit

:instalar
rem Sin Python, o con uno anterior al 3.10. Primero, el que Windows tenga apuntado aunque este en otra carpeta y fuera del PATH:
rem el instalador de python.org de la misma version se lo llevaria de donde esta
if defined INSTALADO goto fallo
if not defined MIRADO (
  set "MIRADO=1"
  set "PY="
  call :registro
  if defined PY goto preparar
)
if defined QUITAR goto sin_python
set "INSTALADO=1"
echo Nidus necesita Python 3.10 o mas nuevo. Instalandolo solo esta vez, unos 32 MB...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas_windows\instalar_python.ps1"
set "PY="
call :buscar
if defined PY goto preparar
:fallo
echo No se pudo instalar Python. Descargalo de python.org y vuelve a abrir Nidus.
if defined ORDEN exit /b 1
start https://www.python.org/downloads/windows/
pause
exit /b 1

:sin_python
echo Para quitarse solo, Nidus necesita Python 3.10 o mas nuevo, y ya no esta en este PC. / Python 3.10+ is needed and it is gone.
pause
exit /b 1

:buscar
rem El mas nuevo primero, y el que instala Nidus (3.14) antes que ninguno
for %%V in (314 314-arm64 314-32 315 315-arm64 313 312 312-32 311 310) do (
  if not defined PY if exist "%LocalAppData%\Programs\Python\Python%%V\pythonw.exe" set "PY=%LocalAppData%\Programs\Python\Python%%V\pythonw.exe"
)
exit /b 0

:registro
for %%V in (3.14 3.14-arm64 3.14-32 3.15 3.15-arm64 3.13 3.12 3.12-32 3.11 3.10) do for %%R in (HKCU\Software HKLM\Software HKLM\Software\WOW6432Node) do (
  if not defined PY for /f "tokens=2,*" %%A in ('reg query "%%R\Python\PythonCore\%%V\InstallPath" /v WindowedExecutablePath 2^>nul') do if exist "%%B" set "PY=%%B"
)
exit /b 0
