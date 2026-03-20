@echo off
chcp 65001 >nul
:: ==============================================================
:: install_env.bat
:: Instalación del entorno para metamodelo_evacuacion
:: Python 3.10.19 (Anaconda build) — Windows
::
:: Autor: Yasmany Fernández-Fernández
:: Universidad Politécnica Estatal del Carchi / U. de La Habana
:: Correo: yfernandezf@upec.edu.ec
:: ==============================================================

echo.
echo  =========================================================
echo   METAMODELO DE OPTIMIZACION ROBUSTA - EVACUACION HURCAN
echo   Instalador de entorno Windows (Anaconda / Python 3.10.19)
echo  =========================================================
echo.

:: --- PASO 1: Verificar que conda está disponible ---
echo [1/5] Verificando instalacion de Anaconda/Miniconda...
conda --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo  ERROR: No se encontro conda en el PATH del sistema.
    echo.
    echo  Por favor instala Anaconda antes de continuar:
    echo  https://www.anaconda.com/download
    echo.
    echo  Alternativamente instala Miniconda (version liviana):
    echo  https://docs.conda.io/en/latest/miniconda.html
    echo.
    pause
    exit /b 1
)
echo  OK — conda encontrado.

:: --- PASO 2: Verificar si el entorno ya existe ---
echo.
echo [2/5] Verificando si el entorno ya existe...
conda env list | find "metamodelo_evacuacion" >nul 2>&1
if not errorlevel 1 (
    echo  AVISO: El entorno "metamodelo_evacuacion" ya existe.
    echo  Se procederá a reinstalar las dependencias sobre el existente.
    goto :instalar_deps
)

:: --- PASO 3: Crear entorno con Python 3.10.19 ---
echo.
echo [3/5] Creando entorno conda con Python 3.10.19...
echo  (esto puede tardar varios minutos)
conda create -n metamodelo_evacuacion python=3.10.19 -y
if errorlevel 1 (
    echo.
    echo  ERROR al crear el entorno conda.
    echo  Verifica tu conexion a internet e intenta de nuevo.
    pause
    exit /b 1
)
echo  OK — Entorno creado correctamente.

:instalar_deps
:: --- PASO 4: Instalar dependencias ---
echo.
echo [4/5] Instalando dependencias desde requirements.txt...
echo  (esto puede tardar 5-10 minutos segun tu conexion)
call conda activate metamodelo_evacuacion
pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo  ADVERTENCIA: Algunas dependencias no se instalaron correctamente.
    echo  Revisa los mensajes anteriores e intenta instalarlas manualmente.
    pause
    exit /b 1
)

:: --- PASO 5: Verificación ---
echo.
echo [5/5] Verificando instalacion...
python -c "import ortools; import wx; import PyQt6; import numpy; print('  Todas las dependencias verificadas correctamente.')"
if errorlevel 1 (
    echo  ADVERTENCIA: Algunas dependencias pueden tener problemas.
    echo  Intenta activar el entorno manualmente y verificar.
)

echo.
echo  =========================================================
echo   Instalacion completada exitosamente.
echo  =========================================================
echo.
echo  Para usar el software en el futuro:
echo.
echo    1. Abre Anaconda Prompt (o cmd con conda inicializado)
echo    2. Ejecuta: conda activate metamodelo_evacuacion
echo    3. Navega a la carpeta del proyecto
echo    4. Ejecuta: python interfaz/Interfaz.py
echo.
pause
