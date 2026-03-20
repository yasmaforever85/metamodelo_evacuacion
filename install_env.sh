#!/bin/bash
# ==============================================================
# install_env.sh
# Instalación del entorno para metamodelo_evacuacion
# Python 3.10.19 (Anaconda build) — Linux / macOS
#
# Autor: Yasmany Fernández-Fernández
# Universidad Politécnica Estatal del Carchi / U. de La Habana
# Correo: yfernandezf@upec.edu.ec
# ==============================================================

set -e

echo ""
echo " ==========================================================="
echo "  METAMODELO DE OPTIMIZACIÓN ROBUSTA - EVACUACIÓN HURACÁN"
echo "  Instalador de entorno Linux/macOS (Anaconda / Python 3.10.19)"
echo " ==========================================================="
echo ""

# --- PASO 1: Verificar conda ---
echo "[1/5] Verificando instalación de Anaconda/Miniconda..."
if ! command -v conda &> /dev/null; then
    echo ""
    echo " ERROR: No se encontró conda en el PATH del sistema."
    echo ""
    echo " Por favor instala Anaconda antes de continuar:"
    echo " https://www.anaconda.com/download"
    echo ""
    echo " Alternativamente instala Miniconda (versión liviana):"
    echo " https://docs.conda.io/en/latest/miniconda.html"
    echo ""
    exit 1
fi
echo " OK — conda encontrado: $(conda --version)"

# Inicializar conda para scripts bash
source "$(conda info --base)/etc/profile.d/conda.sh"

# --- PASO 2: Verificar si el entorno ya existe ---
echo ""
echo "[2/5] Verificando si el entorno ya existe..."
if conda env list | grep -q "metamodelo_evacuacion"; then
    echo " AVISO: El entorno 'metamodelo_evacuacion' ya existe."
    echo " Se reinstalarán las dependencias sobre el existente."
else
    # --- PASO 3: Crear entorno ---
    echo ""
    echo "[3/5] Creando entorno conda con Python 3.10.19..."
    echo " (esto puede tardar varios minutos)"
    conda create -n metamodelo_evacuacion python=3.10.19 -y
    echo " OK — Entorno creado correctamente."
fi

# --- PASO 4: Instalar dependencias ---
echo ""
echo "[4/5] Instalando dependencias desde requirements.txt..."
echo " (esto puede tardar 5-10 minutos según tu conexión)"
conda activate metamodelo_evacuacion
pip install --upgrade pip
pip install -r requirements.txt

# --- PASO 5: Verificación ---
echo ""
echo "[5/5] Verificando instalación..."
python -c "
import ortools
import wx
import PyQt6
import numpy
import matplotlib
print('  ✅ Todas las dependencias verificadas correctamente.')
print(f'  Python: {__import__(\"sys\").version}')
print(f'  NumPy:  {numpy.__version__}')
print(f'  OR-Tools instalado correctamente.')
"

echo ""
echo " ==========================================================="
echo "  ✅ Instalación completada exitosamente."
echo " ==========================================================="
echo ""
echo " Para usar el software en el futuro:"
echo ""
echo "   1. conda activate metamodelo_evacuacion"
echo "   2. cd /ruta/al/proyecto"
echo "   3. python interfaz/Interfaz.py"
echo ""
