# Metamodelo de Optimización Robusta para Planificación de Evacuaciones ante Huracanes

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10.19%20Anaconda-blue.svg)](https://www.anaconda.com/download)
[![Status](https://img.shields.io/badge/estado-investigación%20doctoral-green.svg)]()
[![ORCID](https://img.shields.io/badge/ORCID-0000--0002--9530--4028-a6ce39.svg)](https://orcid.org/0000-0002-9530-4028)

---

## Descripción

Este repositorio contiene la implementación computacional del **metamodelo jerárquico
de optimización robusta para la planificación pre-desastre de evacuaciones ante
huracanes**, desarrollado en el marco de la tesis doctoral en Ciencias Matemáticas
de la Universidad de La Habana (Cuba).

El metamodelo integra cuatro niveles de optimización en una arquitectura anidada que
combina programación lineal entera mixta (PLEM), programación estocástica de dos
etapas (PE2E), optimización robusta con conjuntos de incertidumbre caja y
optimización robusta adaptativa con reglas de decisión afines (ARO):

```
Evacuac^Robusta  ≡  PII^R( PI^S( PII^D( PI^D ) ) )
```

La jerarquía funciona de adentro hacia afuera:

1. **PI^D** resuelve el plan de flujo multicommodity determinista
2. **PII^D** programa la flota vehicular usando las rutas de PI^D
3. **PI^S** extiende PI^D a un entorno estocástico con escenarios de huracán
4. **PII^R** dimensiona y programa la flota de forma robusta usando las rutas de PI^S

---

## Arquitectura del Metamodelo

### Grupo I — Metamodelo Determinista (`PI^D → PII^D`)

| Módulo | Problema | Tipo | Descripción |
|--------|----------|------|-------------|
| `PI_Plan_Flujo.py` | **PI^D** | PLEM | Plan de flujo evacuación multicommodity con 8 restricciones (R1–R8). Incluye submódulo SIG para georeferenciación de redes y algoritmo de construcción de rutas con familias indivisibles. |
| `PII_Flota_Asig.py` | **PII^D** | PLEM | Scheduling vehicular con consolidación de rutas. Reformulación sin variables Z/Y: el modelo decide óptimamente entre rutas contenedoras o vehículos separados. Versión 3.0 — enero 2026. |
| `PII_Flota_Asig_Benders.py` | **PII^D + DJO** | PLEM | Descomposición Jerárquica por Orígenes (DJO). Explota la estructura block-diagonal de R1' para descomponer PII^D en una fase GAP (asignación vehículo-origen) y subproblemas paralelos por origen. Versión 2.0 — febrero 2026. |

### Grupo II — Metamodelo Robusto (`PI^S → PII^R`)

| Módulo | Problema | Tipo | Descripción |
|--------|----------|------|-------------|
| `ModuloGeneradorEscenarios.py` | — | GMM + Bayesiano | Generador de escenarios de huracán. Análisis histórico, cascada temporal bayesiana (72–12 h), catálogo NHC y base de datos. 14 gráficos + exportación Excel. |
| `PI_Estoc_Esc.py` | **PI^S** | PE2E | Plan de evacuación estocástico de dos etapas. Primera etapa: decisiones X (here-and-now). Segunda etapa: variables de ajuste δ+, δ- (wait-and-see). Minimiza E[Z] sobre todos los escenarios. |
| `PII_Flota_Asig_Robusta.py` | **PII^R** | OR-Box | Flota vehicular robusta con conjuntos de incertidumbre caja (Ben-Tal & Nemirovski). Incertidumbre ±20% tiempos de viaje, ±15% distancias, parámetro de presupuesto Γ. |
| `PII_Flota_Asig_Robusta_ARO.py` | **PII^R-ARO** | ARO | Optimización robusta adaptativa. Reglas de decisión afines sobre la incertidumbre. Versión 3.1-LEAN — enero 2026. |

### Capa de Análisis Neutrosófico

| Módulo | Descripción |
|--------|-------------|
| `Neutrosofico.py` | Conversión de resultados del PII^R-ARO a triplas neutrosóficas (T, I, F). Basado en: Fernández-Fernández et al., *Neutrosophic Sets and Systems*, 2026. |
| `VentanasNeutrosoficas.py` | Diálogos wxPython para visualización interactiva de triplas neutrosóficas por ruta. |

### Interfaz Integrada

| Módulo | Descripción |
|--------|-------------|
| `Interfaz.py` | GUI principal PyQt6. Integra los cuatro módulos de optimización con mapas Folium, gráficos Gantt, exportación Excel/PDF y geocodificación vía Nominatim. |

---

## Instancia de Validación — "Instancia Mateo"

**Huracán Matthew — Santiago de Cuba, octubre 2016**

| Parámetro | Valor |
|-----------|-------|
| Nodos de la red \|V\| | 20 zonas de evacuación |
| Escenarios \|Ω\| | 46 escenarios calibrados |
| Períodos K | 10 intervalos de planificación |
| Albergues \|A\| | 8 refugios habilitados |
| Reducción variables binarias (DJO) | **94 %** |
| Tiempo de cómputo DJO | **182 s** |
| Tiempo modelo monolítico | > 600 s |

---

## Requisitos del Sistema

> ⚠️ **Este software requiere estrictamente Python 3.10.19 (build Anaconda).**
> No es compatible con Python 3.11+ ni con el instalador oficial de python.org,
> debido a restricciones de compatibilidad de wxPython 4.2 y OR-Tools 9.7.
>
> **Prerrequisito:** tener instalado [Anaconda](https://www.anaconda.com/download)
> o [Miniconda](https://docs.conda.io/en/latest/miniconda.html).

---

## Instalación

### Windows
```bat
install_env.bat
```

### Linux / macOS
```bash
chmod +x install_env.sh
./install_env.sh
```

Ambos scripts crean el entorno conda `metamodelo_evacuacion` con Python 3.10.19
e instalan todas las dependencias automáticamente.

---

## Uso

```bash
# Activar el entorno (Windows)
conda activate metamodelo_evacuacion

# Activar el entorno (Linux/macOS)
conda activate metamodelo_evacuacion

# Lanzar la interfaz integrada
python interfaz/Interfaz.py
```

---

## Estructura del Repositorio

```
metamodelo_evacuacion/
│
├── README.md
├── LICENSE
├── CITATION.cff
├── requirements.txt
├── install_env.bat              ← Instalación Windows (Anaconda)
├── install_env.sh               ← Instalación Linux/macOS (Anaconda)
│
├── interfaz/
│   ├── __init__.py
│   ├── Interfaz.py              ← GUI principal integrada (PyQt6)
│   └── VentanasNeutrosoficas.py ← Diálogos neutrosóficos (wxPython)
│
├── metamodelo_determinista/     ← PI^D → PII^D
│   ├── __init__.py
│   ├── PI_Plan_Flujo.py
│   ├── PII_Flota_Asig.py
│   └── PII_Flota_Asig_Benders.py
│
├── metamodelo_robusto/          ← PI^S → PII^R
│   ├── __init__.py
│   ├── ModuloGeneradorEscenarios.py
│   ├── PI_Estoc_Esc.py
│   ├── PII_Flota_Asig_Robusta.py
│   └── PII_Flota_Asig_Robusta_ARO.py
│
└── neutrosofico/
    ├── __init__.py
    └── Neutrosofico.py
```

---

## Citación

Si utilizas este software en tu investigación, por favor cita:

```bibtex
@software{fernandez_fernandez_2026_metamodelo,
  author       = {Fern{\'a}ndez-Fern{\'a}ndez, Yasmany},
  title        = {Metamodelo de Optimizaci{\'o}n Robusta para Planificaci{\'o}n
                  de Evacuaciones ante Huracanes},
  year         = {2026},
  publisher    = {GitHub},
  url          = {https://github.com/yasmaforever85/metamodelo_evacuacion},
  note         = {Tesis Doctoral en Ciencias Matem{\'a}ticas,
                  Universidad de La Habana, Cuba}
}
```

---

## Autoría

**Autor principal:**
Yasmany Fernández-Fernández
ORCID: [0000-0002-9530-4028](https://orcid.org/0000-0002-9530-4028)
Correo: yfernandezf@upec.edu.ec
Universidad Politécnica Estatal del Carchi (UPEC), Ecuador /
Universidad de La Habana, Cuba

**Directores de tesis:**
- Dra. C. Sira María Allende Alonso — Universidad de La Habana, Cuba
- Dr. C. Ridelio Miranda Pérez — Universidad de La Habana, Cuba

---

## Licencia

Distribuido bajo licencia [MIT](LICENSE).
Copyright © 2026 Yasmany Fernández-Fernández.
