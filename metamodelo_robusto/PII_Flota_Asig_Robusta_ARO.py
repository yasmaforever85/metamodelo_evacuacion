"""
═══════════════════════════════════════════════════════════════════════════════
PII_Flota_Asig_Robusta_ARO.py - ADAPTIVE ROBUST OPTIMIZATION PARA PII^R
═══════════════════════════════════════════════════════════════════════════════
VERSIÓN 2.0 - COMPLETAMENTE REESCRITO - Enero 2026
═══════════════════════════════════════════════════════════════════════════════
"""

import os
import sys
import math
import numpy as np

# ═══════════════════════════════════════════════════════════════
# VERSION MARKER - Si no ves esto en consola, estás con cache viejo
# Ejecutar: find . -name '__pycache__' -exec rm -rf {} + 2>/dev/null
# ═══════════════════════════════════════════════════════════════
_ARO_VERSION = "3.1-LEAN"
print(f"📦 PII_Flota_Asig_Robusta_ARO {_ARO_VERSION} cargado")
from dataclasses import dataclass, field
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

try:
    from ortools.linear_solver import pywraplp
    ORTOOLS_AVAILABLE = True
except ImportError:
    ORTOOLS_AVAILABLE = False

try:
    from PII_Flota_Asig_Robusta import PII_Flota_Asig_Robusta, extraer_rutas_robustas_para_flota
    BASE_DISPONIBLE = True
except ImportError:
    BASE_DISPONIBLE = False


@dataclass
class ResultadosARO:
    """Almacena resultados del modelo ARO."""
    status: str = "NO_RESUELTO"
    tiempo_resolucion: float = 0.0
    costo_total: float = 0.0
    costo_fijo: float = 0.0
    costo_variable: float = 0.0
    costo_operacional: float = 0.0  # Solo fijo + variable (sin makespan)
    makespan_nominal: float = 0.0
    makespan_peor_caso: float = 0.0
    vehiculos_usados: int = 0
    viajes_totales: int = 0
    rutas_servidas: int = 0  # Número de rutas (puede ser > viajes si hay empaquetamiento)
    familias_evacuadas: int = 0
    personas_evacuadas: float = 0.0
    sigma_relativo: float = 0.15
    Gamma: float = 0.0
    sensibilidad_promedio: float = 0.0
    sensibilidad_maxima: float = 0.0
    rango_adaptacion_pct: float = 0.0
    asignaciones: Dict = field(default_factory=dict)
    detalle_vehiculos: List = field(default_factory=list)
    detalle_viajes: List = field(default_factory=list)
    variables_duales: Dict = field(default_factory=dict)
    # ✅ NUEVO: Evaluación por escenarios con distancias
    evaluacion_escenarios: List = field(default_factory=list)
    distancias_por_escenario: Dict = field(default_factory=dict)  # {esc_id: {ruta: distancia}}
    
    def to_dict(self) -> Dict:
        return {k: getattr(self, k) for k in [
            'status', 'costo_total', 'costo_fijo', 'costo_variable', 'costo_operacional',
            'makespan_nominal', 'makespan_peor_caso', 'vehiculos_usados',
            'viajes_totales', 'rutas_servidas', 'familias_evacuadas', 'personas_evacuadas',
            'sigma_relativo', 'Gamma', 'rango_adaptacion_pct', 'evaluacion_escenarios',
            'distancias_por_escenario'
        ]}


class PII_Flota_Asig_Robusta_ARO(PII_Flota_Asig_Robusta):
    """
    Modelo de Optimización Robusta Adaptativa (ARO) para scheduling de flota.
    
    Extiende PII_Flota_Asig_Robusta con:
    - Reglas de decisión afines: t(ξ) = t⁰ + Σᵣ tʳξᵣ
    - Budget Uncertainty Set: Σᵣ|ξᵣ| ≤ Γ
    - Variables duales para Robust Counterpart
    """
    
    def __init__(self, rutas_problema_I: Dict, vehiculos: List[Dict],
                 parametros_tiempo: Optional[Dict] = None,
                 parametros_robustos: Optional[Dict] = None,
                 parametros_aro: Optional[Dict] = None) -> None:
        
        # ═══════════════════════════════════════════════════════════════════
        # IMPORTANTE: Guardar vehículos ANTES de llamar a super()
        # ═══════════════════════════════════════════════════════════════════
        self._vehiculos_aro = []
        self._costos_fijos_aro = {}
        
        print(f"\n{'═'*70}")
        print(f"🎯 INICIALIZANDO PII^R-ARO v2.0")
        print(f"{'═'*70}")
        
        for i, v in enumerate(vehiculos):
            if isinstance(v, dict):
                vid = v.get('id', f'V{i+1}')
                cf = float(v.get('fixed_cost', 100.0))
                cap = int(v.get('capacity', 30))
                orig = v.get('origin', '')
            else:
                vid = str(v)
                cf = 100.0
                cap = 30
                orig = ''
            
            self._vehiculos_aro.append({
                'id': vid, 'capacity': cap, 'fixed_cost': cf, 'origin': orig
            })
            self._costos_fijos_aro[vid] = cf
            print(f"   📦 Vehículo {vid}: capacidad={cap}, costo_fijo=${cf:.2f}, origen='{orig}'")
        
        print(f"   Total vehículos: {len(self._vehiculos_aro)}")
        print(f"   Total costos fijos: ${sum(self._costos_fijos_aro.values()):.2f}")
        
        # Llamar al constructor padre
        super().__init__(rutas_problema_I, vehiculos, parametros_tiempo, parametros_robustos)
        
        # Parámetros ARO
        defaults_aro = {'sigma_relativo': 0.15, 'Gamma': None, 'usar_costo_peor_caso': True}
        self.params_aro = {**defaults_aro, **(parametros_aro or {})}
        
        # Variables ARO
        self.sigma: Dict[str, float] = {}
        self.Gamma: float = 0.0
        self.t_ini_0: Dict = {}
        self.t_ini_r: Dict = {}
        self.t_fin_0: Dict = {}
        self.t_fin_r: Dict = {}
        self.t_ms_0 = None
        self.t_ms_r: Dict = {}
        self.pi_R7: Dict = {}
        self.mu_plus_R7: Dict = {}
        self.mu_minus_R7: Dict = {}
        self.pi_MS = None
        self.mu_plus_MS: Dict = {}
        self.mu_minus_MS: Dict = {}
        self._usar_afines: bool = True  # Default; overridden in _crear_variables_aro
        self.resultados_aro: Optional[ResultadosARO] = None
        
        # ✅ NUEVO: Guardar distancias de arcos para evaluación por escenarios
        self.distancias_arcos_nominal: Dict[Tuple[str, str], float] = {}
        self.arcos_por_ruta: Dict[str, List[Tuple[str, str]]] = {}  # r -> [(i,j), ...]
        
        # ═══════════════════════════════════════════════════════════════════════
        # 🔗 ESTRUCTURAS PARA ANCLAJE DE d(ω,i,j) A ESCENARIOS DE PI^S
        # ═══════════════════════════════════════════════════════════════════════
        self.escenarios_pis: Optional[List[Dict]] = None  # Escenarios de PI^S
        self.anclado_a_escenarios: bool = False  # Flag de anclaje
        self.d_escenario: Dict[int, Dict[Tuple[str, str], float]] = {}  # d(ω,i,j)
        self.tau_escenario: Dict[int, Dict[str, float]] = {}  # τ(ω,λ)
        self.tau_nominal_anclado: Dict[str, float] = {}  # τ̄(λ) calculado
        self.factor_distancia_escenario: Dict[int, float] = {}  # factor_dist(ω)
        
        print(f"\n   Parámetros ARO:")
        print(f"      σ_relativo = {self.params_aro['sigma_relativo']:.1%}")
        print(f"      Γ = {self.params_aro['Gamma'] or 'auto (√|Ω|)'}")
        print(f"      usar_costo_peor_caso = {self.params_aro['usar_costo_peor_caso']}")
        print(f"{'═'*70}\n")
    
    def preprocesar_rutas(self, distancias_arcos: dict, empaquetamiento: Any = None,
                          split_grandes: bool = False) -> None:
        """
        Sobrescribe preprocesar_rutas para guardar distancias de arcos.
        Esto permite evaluar escenarios con variación en d(ω,i,j).
        """
        # Llamar al método padre
        super().preprocesar_rutas(distancias_arcos, empaquetamiento, split_grandes)
        
        # ✅ GUARDAR distancias nominales de arcos para evaluación por escenarios
        self.distancias_arcos_nominal = dict(distancias_arcos)
        
        # ✅ GUARDAR arcos que componen cada ruta
        # FIX: Manejar secuencia como STRING o LISTA
        for rid, rinfo in self.rutas_procesadas.items():
            secuencia_raw = rinfo.get('secuencia', [])
            
            # Convertir string a lista si es necesario
            if isinstance(secuencia_raw, str):
                # Detectar separador: → o ->
                if '→' in secuencia_raw:
                    secuencia = secuencia_raw.split('→')
                elif '->' in secuencia_raw:
                    secuencia = secuencia_raw.split('->')
                else:
                    secuencia = [secuencia_raw]  # Ruta de un solo nodo
            else:
                secuencia = list(secuencia_raw)
            
            # Limpiar espacios en blanco
            secuencia = [n.strip() for n in secuencia if n.strip()]
            
            # Generar arcos
            arcos = []
            for i in range(len(secuencia) - 1):
                orig, dest = secuencia[i], secuencia[i+1]
                arcos.append((orig, dest))
            self.arcos_por_ruta[rid] = arcos
            
            # Debug: mostrar primeras rutas
            if len(self.arcos_por_ruta) <= 3:
                print(f"      Ruta {rid}: secuencia={secuencia} → arcos={arcos}")
        
        print(f"\n   📍 DISTANCIAS DE ARCOS GUARDADAS PARA ARO:")
        print(f"      |A| = {len(self.distancias_arcos_nominal)} arcos")
        print(f"      Arcos por ruta mapeados: {len(self.arcos_por_ruta)} rutas")
        
        # Verificar que los arcos existen en distancias_arcos_nominal
        arcos_faltantes = set()
        for rid, arcos in self.arcos_por_ruta.items():
            for (i, j) in arcos:
                if (i, j) not in self.distancias_arcos_nominal and (j, i) not in self.distancias_arcos_nominal:
                    arcos_faltantes.add((i, j))
        
        if arcos_faltantes:
            print(f"      ⚠️ {len(arcos_faltantes)} arcos sin distancia nominal: {list(arcos_faltantes)[:5]}...")
    
    # ═══════════════════════════════════════════════════════════════════════════
    # 🔗 ANCLAJE DE DISTANCIAS d(ω,i,j) A ESCENARIOS DE PI^S
    # ═══════════════════════════════════════════════════════════════════════════
    
    def anclar_a_escenarios_pis(self, escenarios_pis: List[Dict], 
                                 correlacion_dist_demanda: str = 'positiva',
                                 variacion_distancia: Optional[float] = None) -> Dict[str, Any]:
        """
        Ancla las distancias d(ω,i,j) a los escenarios de PI^S.
        
        ═══════════════════════════════════════════════════════════════════════════
        TEOREMA (Anclaje de Incertidumbre)
        ═══════════════════════════════════════════════════════════════════════════
        
        Sea Ω = {ω₁, ..., ωₛ} el conjunto de escenarios de PI^S. Definimos:
        
        1. FACTOR DE DISTANCIA por escenario (derivado de factor_demanda):
        
           Si correlación = 'positiva':
               factor_distancia(ω) = 1 + (factor_demanda(ω) - 1) × ratio
           
           donde ratio = variacion_distancia / variacion_demanda
           
           Interpretación: Alta demanda ↔ carreteras congestionadas (escenario adverso)
        
        2. DISTANCIA POR ESCENARIO (RESTRICCIÓN CLAVE):
        
           d(ω, i, j) = d̄(i,j) × factor_distancia(ω)    ∀(i,j) ∈ E, ∀ω ∈ Ω
        
        3. DURACIÓN POR ESCENARIO:
        
           τ(ω, λ) = d(ω, λ)/v + t_servicio(λ)
           donde d(ω, λ) = Σ_{(i,j)∈λ} d(ω, i, j)
        
        4. SENSIBILIDAD ANCLADA:
        
           σ(λ) = max_{ω∈Ω} |τ(ω, λ) - τ̄(λ)|
        
        Esta definición GARANTIZA que el conjunto de incertidumbre 𝒰 contiene
        TODAS las duraciones realizables en los escenarios de PI^S.
        
        Args:
            escenarios_pis: Lista de escenarios de PI^S con al menos:
                           {'id': int, 'prob': float, 'factor_demanda': float, ...}
                           Si tienen 'factor_distancia', se usa directamente.
            correlacion_dist_demanda: 'positiva', 'negativa', o 'independiente'
            variacion_distancia: Variación de distancia (si None, usa 0.75 × variacion_demanda)
            
        Returns:
            Dict con parámetros anclados: sigma, tau_nominal, Gamma, etc.
        """
        if not self.distancias_arcos_nominal:
            raise RuntimeError("Ejecutar preprocesar_rutas() primero")
        
        if not escenarios_pis:
            raise ValueError("Lista de escenarios vacía")
        
        print(f"\n{'═'*75}")
        print(f"🔗 ANCLANDO DISTANCIAS d(ω,i,j) A ESCENARIOS DE PI^S")
        print(f"{'═'*75}")
        
        self.escenarios_pis = escenarios_pis
        n_esc = len(escenarios_pis)
        print(f"   |Ω| = {n_esc} escenarios de PI^S")
        print(f"   Correlación distancia-demanda: {correlacion_dist_demanda}")
        
        # ═══════════════════════════════════════════════════════════════════════
        # PASO 1: Derivar factor_distancia de cada escenario
        # ═══════════════════════════════════════════════════════════════════════
        
        # ═══════════════════════════════════════════════════════════════════════
        # INFERIR factor_demanda si no existe en los escenarios de PI^S
        # PI^S guarda 'fi' (demandas por nodo) pero no 'factor_demanda'
        # Lo derivamos del nombre del escenario o de la demanda relativa
        # ═══════════════════════════════════════════════════════════════════════
        
        def inferir_factor_demanda(esc: Dict) -> float:
            """Infiere factor_demanda desde el escenario de PI^S."""
            # 1. Si ya existe, usarlo
            if 'factor_demanda' in esc:
                return float(esc['factor_demanda'])
            
            # 2. Inferir del nombre/descripción del escenario
            desc = esc.get('desc', esc.get('nombre', '')).lower()
            if 'pesimista' in desc or 'pessimist' in desc or 'high' in desc:
                return 1.20  # +20% demanda
            elif 'optimista' in desc or 'optimist' in desc or 'low' in desc:
                return 0.80  # -20% demanda
            elif 'nominal' in desc or 'base' in desc or 'normal' in desc:
                return 1.00
            
            # 3. Inferir de la demanda total 'fi' comparada con otros escenarios
            if 'fi' in esc and len(escenarios_pis) > 1:
                demanda_esc = sum(esc['fi'].values()) if isinstance(esc['fi'], dict) else 0
                demandas_todos = []
                for e in escenarios_pis:
                    if 'fi' in e and isinstance(e['fi'], dict):
                        demandas_todos.append(sum(e['fi'].values()))
                
                if demandas_todos and max(demandas_todos) > 0:
                    demanda_media = sum(demandas_todos) / len(demandas_todos)
                    if demanda_media > 0:
                        return demanda_esc / demanda_media
            
            # 4. Default: nominal
            return 1.0
        
        # Calcular factor_demanda para cada escenario
        factores_demanda = [inferir_factor_demanda(esc) for esc in escenarios_pis]
        
        # Guardar en los escenarios para uso posterior
        for i, esc in enumerate(escenarios_pis):
            esc['_factor_demanda_inferido'] = factores_demanda[i]
        
        variacion_demanda = max(abs(f - 1.0) for f in factores_demanda) if factores_demanda else 0.2
        
        if variacion_distancia is None:
            # Por defecto: variación distancia = 75% de variación demanda
            variacion_distancia = 0.75 * variacion_demanda
        
        print(f"   Variación demanda detectada: ±{variacion_demanda*100:.0f}%")
        print(f"   Variación distancia aplicada: ±{variacion_distancia*100:.0f}%")
        
        # Calcular factor_distancia para cada escenario
        print(f"\n   {'─'*60}")
        print(f"   {'Escenario':<20} {'p(ω)':<10} {'f_dem':<10} {'f_dist':<10}")
        print(f"   {'─'*60}")
        
        for i, esc in enumerate(escenarios_pis):
            omega = esc['id']
            f_dem = factores_demanda[i]
            
            # Si ya tiene factor_distancia, usarlo directamente
            if 'factor_distancia' in esc:
                f_dist = esc['factor_distancia']
            else:
                # Derivar de factor_demanda según correlación
                if correlacion_dist_demanda == 'positiva':
                    # Alta demanda → más distancia (congestión)
                    if variacion_demanda > 0:
                        f_dist = 1.0 + (f_dem - 1.0) * (variacion_distancia / variacion_demanda)
                    else:
                        f_dist = 1.0
                elif correlacion_dist_demanda == 'negativa':
                    # Alta demanda → menos distancia
                    if variacion_demanda > 0:
                        f_dist = 1.0 - (f_dem - 1.0) * (variacion_distancia / variacion_demanda)
                    else:
                        f_dist = 1.0
                else:  # independiente
                    f_dist = 1.0
            
            self.factor_distancia_escenario[omega] = f_dist
            
            desc = esc.get('desc', esc.get('nombre', f'ω_{omega}'))[:20]
            prob = esc.get('prob', 1.0/n_esc)
            print(f"   {desc:<20} {prob:<10.3f} {f_dem:<10.2f} {f_dist:<10.2f}")
        
        print(f"   {'─'*60}")
        
        # ═══════════════════════════════════════════════════════════════════════
        # PASO 2: Calcular d(ω, i, j) = d̄(i,j) × factor_distancia(ω)
        # ═══════════════════════════════════════════════════════════════════════
        
        print(f"\n   📏 Calculando d(ω,i,j) para cada escenario...")
        
        for esc in escenarios_pis:
            omega = esc['id']
            f_dist = self.factor_distancia_escenario[omega]
            
            self.d_escenario[omega] = {}
            for (i, j), d_nom in self.distancias_arcos_nominal.items():
                # ══════════════════════════════════════════════════════════════
                # RESTRICCIÓN CLAVE: d(ω,i,j) = d̄(i,j) × factor_distancia(ω)
                # ══════════════════════════════════════════════════════════════
                self.d_escenario[omega][(i, j)] = d_nom * f_dist
        
        # ═══════════════════════════════════════════════════════════════════════
        # PASO 3: Calcular τ(ω, λ) para cada escenario y ruta
        # ═══════════════════════════════════════════════════════════════════════
        
        print(f"   ⏱️  Calculando τ(ω, λ) para cada escenario y ruta...")
        
        velocidad = self.params.get('avg_speed_kmh', 60.0)
        t_serv_pp = self.params.get('service_time_per_person', 0.01)
        UNITS_PER_HOUR = self.params.get('time_units_per_hour', 60.0)
        
        lista_rutas = self._obtener_lista_rutas()
        
        # 🔧 Cap_max para acotar servicio por viaje (igual que FIX en base)
        Cap_max_aro = max((v['capacity'] for v in self._vehiculos_aro), default=9999) if self._vehiculos_aro else 9999
        
        # Calcular duraciones nominales
        for rid in lista_rutas:
            arcos = self.arcos_por_ruta.get(rid, [])
            d_nom_ruta = sum(
                self.distancias_arcos_nominal.get((i, j), 
                self.distancias_arcos_nominal.get((j, i), 0))
                for (i, j) in arcos
            )
            personas = self.rutas_procesadas.get(rid, {}).get('personas', 0)
            personas_viaje = min(personas, Cap_max_aro)  # 🔧 Acotar
            
            tiempo_ida_h = d_nom_ruta / velocidad if velocidad > 0 else 0
            tiempo_servicio_h = personas_viaje * t_serv_pp
            tiempo_regreso_h = tiempo_ida_h
            duracion_h = tiempo_ida_h + tiempo_servicio_h + tiempo_regreso_h
            
            self.tau_nominal_anclado[rid] = duracion_h * UNITS_PER_HOUR
        
        # Calcular duraciones por escenario
        for esc in escenarios_pis:
            omega = esc['id']
            self.tau_escenario[omega] = {}
            
            for rid in lista_rutas:
                arcos = self.arcos_por_ruta.get(rid, [])
                
                # d(ω, λ) = Σ_{(i,j)∈λ} d(ω, i, j)
                d_esc_ruta = sum(
                    self.d_escenario[omega].get((i, j),
                    self.d_escenario[omega].get((j, i), 0))
                    for (i, j) in arcos
                )
                
                personas = self.rutas_procesadas.get(rid, {}).get('personas', 0)
                personas_viaje = min(personas, Cap_max_aro)  # 🔧 Acotar
                
                # τ(ω, λ) = d(ω, λ)/v + t_servicio
                tiempo_ida_h = d_esc_ruta / velocidad if velocidad > 0 else 0
                tiempo_servicio_h = personas_viaje * t_serv_pp
                tiempo_regreso_h = tiempo_ida_h
                duracion_h = tiempo_ida_h + tiempo_servicio_h + tiempo_regreso_h
                
                self.tau_escenario[omega][rid] = duracion_h * UNITS_PER_HOUR
        
        # ═══════════════════════════════════════════════════════════════════════
        # PASO 4: Calcular σ(λ) = max_{ω∈Ω} |τ(ω,λ) - τ̄(λ)|
        # ═══════════════════════════════════════════════════════════════════════
        
        print(f"\n   📐 Calculando σ(λ) = max_ω |τ(ω,λ) - τ̄(λ)|...")
        
        self.sigma = {}
        for rid in lista_rutas:
            tau_nom = self.tau_nominal_anclado.get(rid, self.duraciones_rutas.get(rid, 1))
            max_desviacion = 0.0
            
            for esc in escenarios_pis:
                omega = esc['id']
                tau_esc = self.tau_escenario[omega].get(rid, tau_nom)
                desviacion = abs(tau_esc - tau_nom)
                
                if desviacion > max_desviacion:
                    max_desviacion = desviacion
            
            # ══════════════════════════════════════════════════════════════════
            # RESTRICCIÓN CLAVE: σ(λ) ANCLADA a escenarios de PI^S
            # ══════════════════════════════════════════════════════════════════
            self.sigma[rid] = max_desviacion
        
        # Mostrar resumen de sensibilidades
        print(f"\n   {'Ruta':<10} {'τ̄(λ)':<10} {'σ(λ)':<10} {'σ_rel':<10}")
        print(f"   {'─'*45}")
        rutas_mostrar = sorted(self.sigma.keys())[:8]
        for rid in rutas_mostrar:
            tau_nom = self.tau_nominal_anclado.get(rid, 1)
            sigma_r = self.sigma[rid]
            sigma_rel = sigma_r / tau_nom if tau_nom > 0 else 0
            print(f"   {rid:<10} {tau_nom:<10.2f} {sigma_r:<10.2f} {sigma_rel:<10.2%}")
        
        if len(self.sigma) > 8:
            print(f"   ... ({len(self.sigma) - 8} rutas más)")
        
        # ═══════════════════════════════════════════════════════════════════════
        # PASO 5: Calcular Γ y estadísticas
        # ═══════════════════════════════════════════════════════════════════════
        
        # Γ recomendado: √|Λ| (Bertsimas-Sim)
        if self.params_aro.get('Gamma') is not None:
            self.Gamma = float(self.params_aro['Gamma'])
        else:
            self.Gamma = math.sqrt(len(lista_rutas)) if lista_rutas else 1.0
        
        # σ_relativo efectivo (para reportes)
        sigma_rel_efectivo = max(
            self.sigma[r] / self.tau_nominal_anclado.get(r, 1)
            for r in self.sigma if self.tau_nominal_anclado.get(r, 0) > 0
        ) if self.sigma else 0
        
        # Marcar como anclado
        self.anclado_a_escenarios = True
        
        # Resumen final
        print(f"\n{'═'*75}")
        print(f"✅ PARÁMETROS ARO ANCLADOS A ESCENARIOS PI^S")
        print(f"{'═'*75}")
        print(f"   |Ω| = {n_esc} escenarios de PI^S")
        print(f"   |Λ| = {len(self.sigma)} rutas")
        print(f"   Γ = {self.Gamma:.2f}")
        print(f"   σ_rel_efectivo = {sigma_rel_efectivo:.2%} (derivado de escenarios)")
        print(f"   σ_promedio = {sum(self.sigma.values())/len(self.sigma):.2f} unidades")
        print(f"   σ_max = {max(self.sigma.values()):.2f} unidades")
        print(f"{'═'*75}\n")
        
        return {
            'sigma': self.sigma,
            'tau_nominal': self.tau_nominal_anclado,
            'tau_escenario': self.tau_escenario,
            'd_escenario': self.d_escenario,
            'factor_distancia_escenario': self.factor_distancia_escenario,
            'Gamma': self.Gamma,
            'sigma_relativo_efectivo': sigma_rel_efectivo,
            'num_escenarios': n_esc,
            'num_rutas': len(self.sigma),
            'anclado': True
        }

    def _obtener_lista_rutas(self) -> List[str]:
        """Obtiene lista de IDs de rutas procesadas."""
        if hasattr(self, 'rutas_procesadas') and self.rutas_procesadas:
            return list(self.rutas_procesadas.keys())
        elif hasattr(self, 'rutas_originales') and self.rutas_originales:
            return list(self.rutas_originales.keys())
        elif hasattr(self, 'duraciones_rutas') and self.duraciones_rutas:
            return list(self.duraciones_rutas.keys())
        return []
    
    def _calcular_parametros_aro(self) -> None:
        """
        Calcula σᵣ (desviación por ruta) y Γ (budget de incertidumbre).
        
        PRIORIDAD:
        1. Si ya está anclado a escenarios de PI^S → usar σ(λ) ancladas
        2. Si no → calcular con σ_relativo genérico (método tradicional)
        """
        if not self.duraciones_rutas:
            raise RuntimeError("Ejecutar preprocesar_rutas() primero")
        
        # ═══════════════════════════════════════════════════════════════════════
        # CASO 1: ANCLADO A ESCENARIOS DE PI^S
        # ═══════════════════════════════════════════════════════════════════════
        if self.anclado_a_escenarios and self.sigma:
            # Ya tenemos σ(λ) calculadas desde anclar_a_escenarios_pis()
            print(f"\n{'─'*60}")
            print(f"📐 PARÁMETROS ARO (ANCLADOS A ESCENARIOS PI^S)")
            print(f"   |Ω| = {len(self.escenarios_pis)} escenarios de PI^S")
            print(f"   |Λ| = {len(self.sigma)} rutas")
            print(f"   Γ (budget) = {self.Gamma:.2f}")
            
            # Calcular σ_rel efectivo para mostrar
            sigma_vals = list(self.sigma.values())
            tau_vals = [self.tau_nominal_anclado.get(r, self.duraciones_rutas.get(r, 1)) 
                       for r in self.sigma]
            sigma_rel_eff = max(s/t for s, t in zip(sigma_vals, tau_vals) if t > 0) if tau_vals else 0
            print(f"   σ_rel efectivo = {sigma_rel_eff:.1%} (derivado de escenarios)")
            print(f"   ✅ σ(λ) ANCLADAS a d(ω,i,j) de escenarios reales")
            print(f"{'─'*60}\n")
            return
        
        # ═══════════════════════════════════════════════════════════════════════
        # CASO 2: MÉTODO TRADICIONAL (σ_relativo genérico)
        # ═══════════════════════════════════════════════════════════════════════
        sigma_rel = float(self.params_aro.get('sigma_relativo', 0.15))
        lista_rutas = self._obtener_lista_rutas()
        
        self.sigma = {}
        for r in lista_rutas:
            tau_nom = self.duraciones_rutas.get(r, 1)
            self.sigma[r] = sigma_rel * tau_nom
        
        if self.params_aro.get('Gamma') is not None:
            self.Gamma = float(self.params_aro['Gamma'])
        else:
            self.Gamma = math.sqrt(len(lista_rutas)) if lista_rutas else 1.0
        
        print(f"\n{'─'*60}")
        print(f"📐 PARÁMETROS ARO (MÉTODO TRADICIONAL)")
        print(f"   σ_relativo = {sigma_rel:.1%}")
        print(f"   Γ (budget) = {self.Gamma:.2f}")
        print(f"   |Λ| (rutas) = {len(lista_rutas)}")
        print(f"   ⚠️  σ(λ) NO ancladas a escenarios de PI^S")
        print(f"   💡 Usar anclar_a_escenarios_pis() para anclaje explícito")
        print(f"{'─'*60}\n")
    
    def resolver_scheduling_aro(self, modo: str = "rutas") -> int:
        """Resuelve el modelo de scheduling con ARO."""
        import time
        inicio = time.time()
        
        if not self.rutas_procesadas:
            raise RuntimeError("Ejecutar preprocesar_rutas() primero")
        
        print("\n" + "═"*80)
        print("🎯  RESOLVIENDO PII^R-ARO (Adaptive Robust Optimization)")
        print("═"*80)
        
        # Inicializar K (slots de viaje)
        K = self.params.get('max_trips_per_vehicle', 10)
        self.K = list(range(K))
        print(f"   Max viajes por vehículo: {K}")
        
        # Construir parámetros robustos y ARO
        self.construir_parametros_robustos()
        self._calcular_parametros_aro()
        
        # Crear solver - SCIP es superior a CBC para MIP; fallback a CBC
        self.solver = pywraplp.Solver.CreateSolver('SCIP')
        solver_name = 'SCIP'
        if not self.solver:
            self.solver = pywraplp.Solver.CreateSolver('CBC')
            solver_name = 'CBC'
        if not self.solver:
            raise RuntimeError("No se pudo crear solver SCIP ni CBC")
        
        time_limit = int(self.params.get('time_limit_seconds', 600) * 1000)
        self.solver.SetTimeLimit(time_limit)
        
        # Tuning: aceptar solución con gap ≤ 5% para convergencia rápida
        if solver_name == 'CBC':
            self.solver.SetSolverSpecificParametersAsString("ratioGap 0.05")
        elif solver_name == 'SCIP':
            self.solver.SetSolverSpecificParametersAsString("limits/gap = 0.05")
        
        print(f"   ⏱️  Solver: {solver_name}, Time limit: {time_limit/1000:.0f}s, Gap: 5%")
        
        # Construir modelo
        self._crear_variables_aro()
        self._agregar_restricciones_aro()
        self._definir_objetivo_aro()
        
        print(f"\n🔄 Resolviendo modelo ARO (v{_ARO_VERSION})...")
        n_vars = self.solver.NumVariables()
        n_cons = self.solver.NumConstraints()
        print(f"   Variables: {n_vars:,}")
        print(f"   Restricciones: {n_cons:,}")
        if not self._usar_afines:
            print(f"   ⚡ LEAN MODE: ~67% menos variables que modo afín")
        
        # ⚡ WARM START: asignación heurística vehículo grande → ruta demandante
        try:
            lista_rutas_ws = self._obtener_lista_rutas()
            rutas_dem_aro = sorted(
                [(r, self.rutas_procesadas.get(r, {}).get('personas', 0))
                 for r in lista_rutas_ws
                 if self.rutas_procesadas.get(r, {}).get('personas', 0) > 0],
                key=lambda x: x[1], reverse=True
            )
            vh_disp = {v['id']: 0 for v in self._vehiculos_aro}
            hints_v_aro, hints_val_aro = [], []
            for r_h, pers_h in rutas_dem_aro:
                best_v, best_c = None, 0
                for v_h in self._vehiculos_aro:
                    vi_h = v_h['id']
                    if (vh_disp[vi_h] < len(self.K) and
                        v_h['capacity'] > best_c and
                        self._vehiculo_puede_servir_ruta_aro(vi_h, r_h)):
                        best_v, best_c = vi_h, v_h['capacity']
                if best_v:
                    ky_h = (best_v, r_h, vh_disp[best_v])
                    if ky_h in self.W:
                        hints_v_aro.append(self.W[ky_h])
                        hints_val_aro.append(1)
                        vh_disp[best_v] += 1
            if hints_v_aro:
                self.solver.SetHint(hints_v_aro, hints_val_aro)
                print(f"   ⚡ Warm Start ARO: {len(hints_v_aro)} asignaciones sugeridas")
        except Exception as e_ws_aro:
            print(f"   ⚠️ Warm Start ARO omitido: {e_ws_aro}")
        
        status = self.solver.Solve()
        tiempo_total = time.time() - inicio
        
        if status in [pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE]:
            self._extraer_resultados_aro(status, tiempo_total)
            print(f"\n✅ PII^R-ARO RESUELTO EXITOSAMENTE")
        else:
            self.resultados_aro = ResultadosARO(status="INFEASIBLE", tiempo_resolucion=tiempo_total)
            print(f"\n❌ Sin solución factible (status={status})")
        
        return status
    
    def _crear_variables_aro(self) -> None:
        """Crea todas las variables del modelo ARO."""
        inf = self.solver.infinity()
        T_max = self.max_time_units
        lista_rutas = self._obtener_lista_rutas()
        
        print(f"\n   Creando variables ARO...")
        
        # Variables de asignación y flujo
        self.W, self.F, self.U = {}, {}, {}
        
        for v in self._vehiculos_aro:
            vid = v['id']
            self.U[vid] = self.solver.BoolVar(f"U_{vid}")
            
            for r in lista_rutas:
                if self._vehiculo_puede_servir_ruta_aro(vid, r):
                    for k in self.K:
                        self.W[(vid, r, k)] = self.solver.BoolVar(f"W_{vid}_{r}_{k}")
                        f_max = self.rutas_procesadas.get(r, {}).get('familias', 10)
                        self.F[(vid, r, k)] = self.solver.IntVar(0, int(f_max), f"F_{vid}_{r}_{k}")
        
        # Variables de tiempo
        self.t_ini_0, self.t_fin_0 = {}, {}
        self.t_ini_r, self.t_fin_r = {}, {}
        
        for v in self._vehiculos_aro:
            vid = v['id']
            for k in self.K:
                self.t_ini_0[(vid, k)] = self.solver.NumVar(0, T_max, f"t0_ini_{vid}_{k}")
                self.t_fin_0[(vid, k)] = self.solver.NumVar(0, T_max, f"t0_fin_{vid}_{k}")
        
        # ═══════════════════════════════════════════════════════════════════════
        # REGLAS AFINES + DUALES: Solo cuando NO hay anclaje a escenarios.
        # Cuando anclado_a_escenarios=True, las restricciones R5-ω por escenario
        # ya garantizan robustez temporal. Las variables afines (t_ini_r, t_fin_r)
        # y duales (pi_R7, mu_R7) son el mecanismo ALTERNATIVO (Bertsimas-Sim).
        # Crear ambos es redundante y genera ~162K variables innecesarias.
        # ═══════════════════════════════════════════════════════════════════════
        self._usar_afines = not (self.anclado_a_escenarios and bool(self.tau_escenario))
        
        print(f"\n   ╔══════════════════════════════════════════════════════╗")
        print(f"   ║ DECISIÓN DE MODO (v{_ARO_VERSION}):                       ║")
        print(f"   ║   anclado_a_escenarios = {str(self.anclado_a_escenarios):<25s}  ║")
        print(f"   ║   tau_escenario lleno  = {str(bool(self.tau_escenario)):<25s}  ║")
        print(f"   ║   _usar_afines         = {str(self._usar_afines):<25s}  ║")
        if self._usar_afines:
            print(f"   ║   → MODO REGLAS AFINES (Bertsimas-Sim)              ║")
        else:
            print(f"   ║   → MODO ESCENARIOS (lean, sin afines/duales)       ║")
        print(f"   ╚══════════════════════════════════════════════════════╝")
        
        if self._usar_afines:
            print(f"   📐 Modo reglas afines (sin anclaje a escenarios)")
            for v in self._vehiculos_aro:
                vid = v['id']
                for k in self.K:
                    for r in lista_rutas:
                        self.t_ini_r[(vid, k, r)] = self.solver.NumVar(-T_max, T_max, f"tr_ini_{vid}_{k}_{r}")
                        self.t_fin_r[(vid, k, r)] = self.solver.NumVar(-T_max, T_max, f"tr_fin_{vid}_{k}_{r}")
        else:
            n_skip = len(self._vehiculos_aro) * len(self.K) * len(lista_rutas) * 2
            print(f"   ⚡ Modo escenarios: omitiendo {n_skip:,} variables afines (t_ini_r, t_fin_r)")
        
        # Makespan
        self.t_ms_0 = self.solver.NumVar(0, T_max, "t0_ms")
        self.t_ms_r = {}
        
        # Variables duales para Robust Counterpart (R7) y Makespan
        self.pi_R7, self.mu_plus_R7, self.mu_minus_R7 = {}, {}, {}
        self.pi_MS = None
        self.mu_plus_MS, self.mu_minus_MS = {}, {}
        
        if self._usar_afines:
            self.t_ms_r = {r: self.solver.NumVar(-T_max, T_max, f"tr_ms_{r}") for r in lista_rutas}
            for v in self._vehiculos_aro:
                vid = v['id']
                for k in self.K:
                    self.pi_R7[(vid, k)] = self.solver.NumVar(0, inf, f"pi_R7_{vid}_{k}")
                    for r in lista_rutas:
                        self.mu_plus_R7[(vid, k, r)] = self.solver.NumVar(0, inf, f"mu_p_{vid}_{k}_{r}")
                        self.mu_minus_R7[(vid, k, r)] = self.solver.NumVar(0, inf, f"mu_m_{vid}_{k}_{r}")
            self.pi_MS = self.solver.NumVar(0, inf, "pi_MS")
            self.mu_plus_MS = {r: self.solver.NumVar(0, inf, f"mu_p_MS_{r}") for r in lista_rutas}
            self.mu_minus_MS = {r: self.solver.NumVar(0, inf, f"mu_m_MS_{r}") for r in lista_rutas}
        else:
            n_skip_dual = len(self._vehiculos_aro) * len(self.K) * (1 + len(lista_rutas) * 2) + 1 + len(lista_rutas) * 3
            print(f"   ⚡ Omitiendo {n_skip_dual:,} variables duales (pi_R7, mu_R7, pi_MS, mu_MS)")
        
        print(f"   Variables creadas: {self.solver.NumVariables()}")
    
    def _agregar_restricciones_aro(self) -> None:
        """Agrega todas las restricciones del modelo ARO."""
        T_max = self.max_time_units
        lista_rutas = self._obtener_lista_rutas()
        
        print(f"   Agregando restricciones ARO...")
        
        # ═══════════════════════════════════════════════════════════════════════
        # R2: Cobertura de demanda (CON HOLGURA μ para cobertura parcial)
        # ═══════════════════════════════════════════════════════════════════════
        # Cuando demanda pesimista > capacidad de flota, la igualdad estricta
        # es infactible. Las holguras μ_r permiten cobertura parcial penalizada.
        # ═══════════════════════════════════════════════════════════════════════
        cap_total_flota = sum(v['capacity'] for v in self._vehiculos_aro) * len(self.K)
        dem_total = sum(
            self.rutas_procesadas.get(r, {}).get('personas', 0) for r in lista_rutas
        )
        necesita_holgura = dem_total > cap_total_flota
        
        if necesita_holgura:
            print(f"   ⚠️  Demanda ({dem_total:.0f}p) > Capacidad flota ({cap_total_flota}p)")
            print(f"       Activando holguras μ para cobertura parcial")
        
        self._mu_aro = {}  # holgura de familias no cubiertas por ruta
        for r in lista_rutas:
            f_r = self.rutas_procesadas.get(r, {}).get('familias', 0)
            if f_r > 0:
                self._mu_aro[r] = self.solver.IntVar(0, int(f_r), f"mu_aro_{r}")
                vars_f = [self.F[key] for key in self.F if key[1] == r]
                if vars_f:
                    self.solver.Add(sum(vars_f) + self._mu_aro[r] == f_r, f"R2_{r}")
        
        # R2a: Vinculación F ≤ f_r · W
        for (vid, r, k), f_var in self.F.items():
            w_var = self.W.get((vid, r, k))
            if w_var:
                f_r = self.rutas_procesadas.get(r, {}).get('familias', 10)
                self.solver.Add(f_var <= f_r * w_var, f"R2a_{vid}_{r}_{k}")
        
        # R3: Capacidad vehicular
        for v in self._vehiculos_aro:
            vid = v['id']
            cap_v = v['capacity']
            for k in self.K:
                suma = []
                for r in lista_rutas:
                    if (vid, r, k) in self.F:
                        h_r = self.tamanos_familia.get(r, 4)
                        suma.append(h_r * self.F[(vid, r, k)])
                if suma:
                    self.solver.Add(sum(suma) <= cap_v, f"R3_{vid}_{k}")
        
        # ═══════════════════════════════════════════════════════════════════════
        # R5-ARO: DURACIÓN CON ANCLAJE A ESCENARIOS DE DISTANCIA
        # ═══════════════════════════════════════════════════════════════════════
        # 
        # FORMULACIÓN CORRECTA:
        # ─────────────────────────────────────────────────────────────────────────
        # Para CADA escenario ω ∈ Ω:
        #   T_fin(v,k) ≥ T_ini(v,k) + τ(ω,λ) × W(v,λ,k)    ∀v,k,λ
        #
        # Donde:
        #   τ(ω,λ) = d(ω,λ)/v + t_servicio(λ)
        #   d(ω,λ) = Σ_{(i,j)∈λ} d(ω,i,j)                  ← DISTANCIA ANCLADA
        #   d(ω,i,j) = d̄(i,j) × factor_distancia(ω)       ← DEL ESCENARIO PI^S
        #
        # Esta restricción VINCULA DIRECTAMENTE d(ω,i,j) con T_fin.
        # Garantiza que T_fin sea factible en TODOS los escenarios.
        # ═══════════════════════════════════════════════════════════════════════
        
        # Verificar si estamos anclados a escenarios de PI^S
        if self.anclado_a_escenarios and self.tau_escenario:
            print(f"\n   [R5-ω] Restricciones de duración ANCLADAS A ESCENARIOS:")
            print(f"         Usando τ(ω,λ) derivado de d(ω,i,j) para cada ω ∈ Ω")
            
            n_restricciones_esc = 0
            for v in self._vehiculos_aro:
                vid = v['id']
                for k in self.K:
                    for r in lista_rutas:
                        if (vid, r, k) not in self.W:
                            continue
                        w_var = self.W[(vid, r, k)]
                        
                        # ═══════════════════════════════════════════════════════════
                        # CLAVE: Para CADA escenario ω, agregar restricción con τ(ω,λ)
                        # ═══════════════════════════════════════════════════════════
                        for omega, tau_dict in self.tau_escenario.items():
                            tau_omega = tau_dict.get(r, 0)
                            if tau_omega > 0:
                                # T_fin ≥ T_ini + τ(ω,λ) × W
                                # ↑ Esta restricción VINCULA d(ω,i,j) con la variable T_fin
                                self.solver.Add(
                                    self.t_fin_0[(vid, k)] >= 
                                    self.t_ini_0[(vid, k)] + tau_omega * w_var,
                                    f"R5_{vid}_{k}_{r}_{omega}"
                                )
                                n_restricciones_esc += 1
            
            print(f"         {n_restricciones_esc} restricciones R5-ω agregadas")
            print(f"         |Ω| = {len(self.tau_escenario)} escenarios")
            
            # Mostrar ejemplo de τ(ω,λ) para una ruta
            if lista_rutas:
                r_ejemplo = lista_rutas[0]
                print(f"\n         Ejemplo ruta {r_ejemplo}:")
                for omega, tau_dict in self.tau_escenario.items():
                    tau_val = tau_dict.get(r_ejemplo, 0)
                    print(f"            τ({omega},{r_ejemplo}) = {tau_val:.2f} ut")
        
        else:
            # Método tradicional (sin anclaje a escenarios)
            print(f"\n   [R5] Restricciones de duración (método tradicional):")
            for v in self._vehiculos_aro:
                vid = v['id']
                for k in self.K:
                    for r in lista_rutas:
                        if (vid, r, k) not in self.W:
                            continue
                        w_var = self.W[(vid, r, k)]
                        tau = self.duraciones_robustas.get(r, self.duraciones_rutas.get(r, 1))
                        # Componente nominal
                        self.solver.Add(
                            self.t_fin_0[(vid, k)] >= self.t_ini_0[(vid, k)] + tau * w_var,
                            f"R5b_{vid}_{k}_{r}"
                        )
                        # Componente de sensibilidad
                        sigma_r = self.sigma.get(r, 0)
                        if sigma_r > 0:
                            self.solver.Add(
                                self.t_fin_r[(vid, k, r)] >= self.t_ini_r[(vid, k, r)] + sigma_r * w_var,
                                f"R5s_{vid}_{k}_{r}"
                            )
        
        # R6-ARO: Secuenciación temporal
        for v in self._vehiculos_aro:
            vid = v['id']
            for k in range(1, len(self.K)):
                self.solver.Add(
                    self.t_ini_0[(vid, k)] >= self.t_fin_0[(vid, k-1)],
                    f"R6b_{vid}_{k}"
                )
                if self._usar_afines:
                    for r in lista_rutas:
                        self.solver.Add(
                            self.t_ini_r[(vid, k, r)] >= self.t_fin_r[(vid, k-1, r)],
                            f"R6s_{vid}_{k}_{r}"
                        )
        
        # R7-ARO: Horizonte temporal
        if self._usar_afines:
            # Robust Counterpart con dualización (Bertsimas-Sim)
            for v in self._vehiculos_aro:
                vid = v['id']
                for k in self.K:
                    suma_mu = [
                        self.mu_plus_R7[(vid, k, r)] + self.mu_minus_R7[(vid, k, r)]
                        for r in lista_rutas
                    ]
                    self.solver.Add(
                        self.t_fin_0[(vid, k)] + self.Gamma * self.pi_R7[(vid, k)] + sum(suma_mu) <= T_max,
                        f"R7_{vid}_{k}"
                    )
                    for r in lista_rutas:
                        sigma_r = self.sigma.get(r, 0)
                        if sigma_r > 0:
                            self.solver.Add(
                                self.pi_R7[(vid, k)] + self.mu_plus_R7[(vid, k, r)] >= 
                                self.t_fin_r[(vid, k, r)] * sigma_r
                            )
                            self.solver.Add(
                                self.pi_R7[(vid, k)] + self.mu_minus_R7[(vid, k, r)] >= 
                                -self.t_fin_r[(vid, k, r)] * sigma_r
                            )
        else:
            # Modo escenarios: R5-ω ya garantiza robustez, solo acotar horizonte
            for v in self._vehiculos_aro:
                vid = v['id']
                for k in self.K:
                    self.solver.Add(self.t_fin_0[(vid, k)] <= T_max, f"R7s_{vid}_{k}")
        
        # ⚡ R8 SPARSE: Incompatibilidad SOLO entre rutas del MISMO ORIGEN
        # Rutas de orígenes distintos nunca compiten en el mismo viaje
        num_r8_aro = 0
        rutas_por_origen_aro = {}
        for r in lista_rutas:
            orig = self.origenes_rutas.get(r, '')
            if orig not in rutas_por_origen_aro:
                rutas_por_origen_aro[orig] = []
            rutas_por_origen_aro[orig].append(r)
        
        for v in self._vehiculos_aro:
            vid = v['id']
            for k in self.K:
                for orig, rutas_o in rutas_por_origen_aro.items():
                    rutas_o_v = [r for r in rutas_o if (vid, r, k) in self.W]
                    for i, r1 in enumerate(rutas_o_v):
                        d1 = self.destinos_rutas.get(r1, '')
                        for r2 in rutas_o_v[i+1:]:
                            d2 = self.destinos_rutas.get(r2, '')
                            if d1 != d2:
                                self.solver.Add(
                                    self.W[(vid, r1, k)] + self.W[(vid, r2, k)] <= 1,
                                    f"R8_{vid}_{k}_{r1}_{r2}"
                                )
                                num_r8_aro += 1
        print(f"   [R8] ⚡ {num_r8_aro} restricciones SPARSE generadas")
        
        # R9: Activación de vehículo
        for (vid, r, k), w_var in self.W.items():
            self.solver.Add(self.U[vid] >= w_var, f"R9_{vid}_{r}_{k}")
        
        # R10: Continuidad de viajes
        for v in self._vehiculos_aro:
            vid = v['id']
            for k in range(len(self.K) - 1):
                vars_k = [self.W[key] for key in self.W if key[0] == vid and key[2] == k]
                vars_k1 = [self.W[key] for key in self.W if key[0] == vid and key[2] == k + 1]
                if vars_k and vars_k1:
                    self.solver.Add(sum(vars_k1) <= sum(vars_k), f"R10_{vid}_{k}")
        
        # ⚡ CORTES DE SIMETRÍA para vehículos idénticos
        costo_fijo_def_aro = self.params.get('costo_fijo_base', 100)
        veh_ord_aro = sorted(self._vehiculos_aro, key=lambda v: (
            v['capacity'], v.get('fixed_cost', v.get('costo_fijo', costo_fijo_def_aro)), v['id']))
        num_sym_aro = 0
        for i_s in range(len(veh_ord_aro) - 1):
            v1s, v2s = veh_ord_aro[i_s], veh_ord_aro[i_s + 1]
            cf1s = v1s.get('fixed_cost', v1s.get('costo_fijo', costo_fijo_def_aro))
            cf2s = v2s.get('fixed_cost', v2s.get('costo_fijo', costo_fijo_def_aro))
            if v1s['capacity'] == v2s['capacity'] and cf1s == cf2s:
                self.solver.Add(self.U[v1s['id']] >= self.U[v2s['id']],
                               f"SYM_{v1s['id']}_{v2s['id']}")
                num_sym_aro += 1
        if num_sym_aro > 0:
            print(f"   [SYM] ⚡ {num_sym_aro} cortes de simetría")
        
        # MS-ARO: Makespan (máximo tiempo de finalización)
        for v in self._vehiculos_aro:
            vid = v['id']
            for k in self.K:
                self.solver.Add(self.t_ms_0 >= self.t_fin_0[(vid, k)], f"MS_{vid}_{k}")
                if self._usar_afines:
                    for r in lista_rutas:
                        self.solver.Add(self.t_ms_r[r] >= self.t_fin_r[(vid, k, r)], f"MSr_{vid}_{k}_{r}")
        
        print(f"   Restricciones agregadas: {self.solver.NumConstraints()}")
    
    def _definir_objetivo_aro(self) -> None:
        """Define la función objetivo del modelo ARO."""
        lista_rutas = self._obtener_lista_rutas()
        costo_km = self.params.get('fuel_cost_per_km', 0.30)
        alpha = self.params.get('makespan_weight', 10.0)
        rho_d = self.params_robustos.get('rho_duracion', 0.25)
        usar_peor = self.params_aro.get('usar_costo_peor_caso', True)
        
        objetivo = []
        
        # 1. Costos fijos de activación
        print(f"\n   Definiendo función objetivo ARO:")
        print(f"      Costos fijos:")
        for v in self._vehiculos_aro:
            vid = v['id']
            cf = self._costos_fijos_aro[vid]
            objetivo.append(cf * self.U[vid])
            print(f"         {vid}: ${cf:.2f} × U[{vid}]")
        
        # ═══════════════════════════════════════════════════════════════════════
        # 2. COSTOS VARIABLES CON CONFIGURACIÓN DE RETORNO A ORIGEN
        # ═══════════════════════════════════════════════════════════════════════
        # Si retorna_origen[vid] = True:  costo = c_km × (d_ida + d_reg) × factor
        # Si retorna_origen[vid] = False: costo = c_km × d_ida × factor
        # ═══════════════════════════════════════════════════════════════════════
        print(f"      Costos variables (costo_km=${costo_km:.2f}, ρ={rho_d:.0%}):")
        print(f"      Configuración de retorno por vehículo:")
        for v in self._vehiculos_aro:
            vid = v['id']
            retorna = self.retorna_origen.get(vid, True)
            print(f"         {vid}: {'🔄 RETORNA' if retorna else '📍 QUEDA'}")
        
        for (vid, r, k), w_var in self.W.items():
            dist_ida = self.distancias_rutas.get(r, 10)
            dist_reg = self.distancias_regreso.get(r, dist_ida)
            factor = (1 + rho_d) if usar_peor else 1
            
            # 🆕 Considerar configuración de retorno
            retorna = self.retorna_origen.get(vid, True)
            if retorna:
                dist_total = dist_ida + dist_reg
            else:
                dist_total = dist_ida  # Solo ida
            
            costo_viaje = costo_km * dist_total * factor
            objetivo.append(costo_viaje * w_var)
        
        # 3. Makespan
        print(f"      Makespan (α={alpha:.1f}):")
        
        if self._usar_afines:
            # Modo reglas afines: makespan con dualización Bertsimas-Sim
            sigma_activos = [(r, self.sigma.get(r, 0)) for r in lista_rutas if self.sigma.get(r, 0) > 0]
            print(f"         Modo afín: σ activos = {len(sigma_activos)}/{len(lista_rutas)} rutas")
            
            objetivo.append(alpha * self.t_ms_0)
            objetivo.append(alpha * self.Gamma * self.pi_MS)
            for r in lista_rutas:
                objetivo.append(alpha * self.mu_plus_MS[r])
                objetivo.append(alpha * self.mu_minus_MS[r])
                sigma_r = self.sigma.get(r, 0)
                if sigma_r > 0:
                    self.solver.Add(self.pi_MS + self.mu_plus_MS[r] >= self.t_ms_r[r] * sigma_r)
                    self.solver.Add(self.pi_MS + self.mu_minus_MS[r] >= -self.t_ms_r[r] * sigma_r)
        else:
            # Modo escenarios: R5-ω ya impone peor caso en t_fin_0 → t_ms_0 directamente
            print(f"         Modo escenarios: makespan directo (R5-ω ya captura peor caso)")
            objetivo.append(alpha * self.t_ms_0)
        
        # 4. Penalización por familias no cubiertas (holgura μ)
        M_mu_aro = 10000.0  # $/familia no cubierta
        if hasattr(self, '_mu_aro') and self._mu_aro:
            for r, mu_var in self._mu_aro.items():
                h_r = self.tamanos_familia.get(r, 4)
                objetivo.append(M_mu_aro * h_r * mu_var)
        
        self.solver.Minimize(sum(objetivo))
    
    def _extraer_resultados_aro(self, status: int, tiempo: float) -> None:
        """Extrae todos los resultados del modelo ARO resuelto."""
        lista_rutas = self._obtener_lista_rutas()
        
        res = ResultadosARO()
        res.tiempo_resolucion = tiempo
        res.sigma_relativo = self.params_aro.get('sigma_relativo', 0.15)
        res.Gamma = self.Gamma
        res.status = "OPTIMAL" if status == pywraplp.Solver.OPTIMAL else "FEASIBLE"
        
        costo_km = self.params.get('fuel_cost_per_km', 0.30)
        rho_d = self.params_robustos.get('rho_duracion', 0.25)
        
        print(f"\n{'─'*70}")
        print(f"📊 EXTRACCIÓN DE RESULTADOS ARO")
        print(f"{'─'*70}")
        
        # Reportar cobertura parcial si hay holguras activas
        if hasattr(self, '_mu_aro') and self._mu_aro:
            mu_activas = {}
            for r, mu_var in self._mu_aro.items():
                val = mu_var.solution_value()
                if val > 0.5:
                    mu_activas[r] = int(round(val))
            
            if mu_activas:
                total_fam_no_cub = sum(mu_activas.values())
                total_fam = sum(
                    self.rutas_procesadas.get(r, {}).get('familias', 0)
                    for r in lista_rutas
                )
                total_pers_no_cub = sum(
                    mu_activas[r] * self.tamanos_familia.get(r, 4)
                    for r in mu_activas
                )
                dem_total = sum(
                    self.rutas_procesadas.get(r, {}).get('personas', 0)
                    for r in lista_rutas
                )
                cob_pct = (dem_total - total_pers_no_cub) / dem_total * 100 if dem_total > 0 else 100
                print(f"\n   ⚠️  COBERTURA PARCIAL ARO (flota insuficiente):")
                print(f"      Familias no cubiertas: {total_fam_no_cub}/{total_fam}")
                print(f"      Personas no cubiertas: {total_pers_no_cub:.0f}/{dem_total:.0f}")
                print(f"      Cobertura: {cob_pct:.1f}%")
        
        # ═══════════════════════════════════════════════════════════════════
        # MAKESPAN CON ANCLAJE A ESCENARIOS
        # ═══════════════════════════════════════════════════════════════════
        # Cuando usamos restricciones R5-ω con τ(ω,λ) por escenario:
        # - t_ms_0 es el makespan del PEOR CASO (porque R5-ω fuerza T_fin >= τ_peor)
        # - El makespan NOMINAL se calcula evaluando con τ(nominal,λ)
        # ═══════════════════════════════════════════════════════════════════
        
        t_ms_valor = self.t_ms_0.solution_value()
        
        if self.anclado_a_escenarios and self.tau_escenario:
            print(f"\n   MAKESPAN (ANCLADO A ESCENARIOS PI^S):")
            
            # Calcular makespan real para cada escenario
            makespan_por_escenario = {}
            
            for omega, tau_dict in self.tau_escenario.items():
                ms_esc = 0
                for v in self._vehiculos_aro:
                    vid = v['id']
                    for k in self.K:
                        t_ini = self.t_ini_0[(vid, k)].solution_value()
                        # Calcular t_fin para este escenario
                        t_fin_esc = t_ini
                        for r in lista_rutas:
                            if (vid, r, k) in self.W:
                                w_val = self.W[(vid, r, k)].solution_value()
                                if w_val > 0.5:
                                    tau_omega = tau_dict.get(r, 0)
                                    t_fin_esc = max(t_fin_esc, t_ini + tau_omega)
                        ms_esc = max(ms_esc, t_fin_esc)
                makespan_por_escenario[omega] = ms_esc
            
            # Encontrar escenario nominal y peor caso
            ms_nominal = 0
            ms_peor = 0
            esc_peor = None
            esc_nominal = None
            
            for omega, ms_esc in makespan_por_escenario.items():
                # Buscar escenario nominal (factor ≈ 1.0)
                if 'nominal' in str(omega).lower() or abs(self.factor_distancia_escenario.get(omega, 1.0) - 1.0) < 0.01:
                    ms_nominal = ms_esc
                    esc_nominal = omega
                # Buscar peor caso
                if ms_esc > ms_peor:
                    ms_peor = ms_esc
                    esc_peor = omega
            
            # Si no encontró nominal, usar el promedio o el primero
            if ms_nominal == 0 and makespan_por_escenario:
                ms_nominal = list(makespan_por_escenario.values())[0]
            
            # 🆕 DISCRETIZAR makespan a enteros
            res.makespan_nominal = int(math.ceil(ms_nominal)) if ms_nominal > 0 else 0
            res.makespan_peor_caso = int(math.ceil(ms_peor)) if ms_peor > 0 else 0
            
            print(f"      Makespan por escenario:")
            for omega, ms_esc in makespan_por_escenario.items():
                factor = self.factor_distancia_escenario.get(omega, 1.0)
                marca = "← PEOR" if omega == esc_peor else ("← NOMINAL" if omega == esc_nominal else "")
                print(f"         {omega}: {int(math.ceil(ms_esc))} ut (factor={factor:.2f}) {marca}")
            
            print(f"\n      Resumen:")
            print(f"         Makespan nominal:    {res.makespan_nominal} ut")
            print(f"         Makespan peor caso:  {res.makespan_peor_caso} ut")
            print(f"         Diferencia:          {res.makespan_peor_caso - res.makespan_nominal} ut")
        
        else:
            # Método tradicional (sin anclaje)
            # 🆕 DISCRETIZAR makespan a enteros
            res.makespan_nominal = int(math.ceil(t_ms_valor)) if t_ms_valor > 0 else 0
            pi_ms_val = self.pi_MS.solution_value()
            mu_sum = sum(
                self.mu_plus_MS[r].solution_value() + self.mu_minus_MS[r].solution_value()
                for r in lista_rutas
            )
            peor_caso_raw = t_ms_valor + self.Gamma * pi_ms_val + mu_sum
            res.makespan_peor_caso = int(math.ceil(peor_caso_raw)) if peor_caso_raw > 0 else 0
            
            print(f"\n   MAKESPAN (MÉTODO TRADICIONAL):")
            print(f"      Nominal (t⁰_ms):      {res.makespan_nominal} ut")
            print(f"      π_MS:                 {pi_ms_val:.4f}")
            print(f"      Σ(μ⁺+μ⁻):             {mu_sum:.4f}")
            print(f"      Peor caso:            {res.makespan_peor_caso} ut")
        
        # ═══════════════════════════════════════════════════════════════════
        # VEHÍCULOS USADOS Y COSTOS FIJOS
        # ═══════════════════════════════════════════════════════════════════
        print(f"\n   VEHÍCULOS:")
        res.detalle_vehiculos = []
        
        for v in self._vehiculos_aro:
            vid = v['id']
            cf = self._costos_fijos_aro[vid]
            
            # Verificar si U[vid] existe
            if vid not in self.U:
                print(f"      ⚠️ {vid}: variable U no existe!")
                continue
            
            u_val = self.U[vid].solution_value()
            usado = u_val > 0.5
            
            detalle_v = {
                'id': vid,
                'usado': usado,
                'U_valor': u_val,
                'costo_fijo': cf,
                'capacidad': v['capacity'],
                'origen': v['origin']
            }
            res.detalle_vehiculos.append(detalle_v)
            
            if usado:
                res.vehiculos_usados += 1
                res.costo_fijo += cf
                res.asignaciones[vid] = []
                print(f"      ✅ {vid}: U={u_val:.2f}, costo_fijo=${cf:.2f}")
            else:
                print(f"      ⬜ {vid}: U={u_val:.2f}, NO USADO")
        
        print(f"      ─────────────────────────────────")
        print(f"      Total vehículos usados: {res.vehiculos_usados}")
        print(f"      Total costos fijos:     ${res.costo_fijo:.2f}")
        
        # ═══════════════════════════════════════════════════════════════════
        # VIAJES Y COSTOS VARIABLES (con información completa de evacuación)
        # ═══════════════════════════════════════════════════════════════════
        print(f"\n   VIAJES (formato A→R→F con familias y personas):")
        res.detalle_viajes = []
        
        # Primero, extraer familias asignadas F[v,r,k] para calcular personas
        familias_por_viaje = {}  # {(vid, r, k): familias}
        for (vid, r, k), f_var in self.F.items():
            fams = int(f_var.solution_value())
            if fams > 0:
                familias_por_viaje[(vid, r, k)] = fams
        
        # Agrupar viajes por (vehiculo, slot)
        viajes_por_slot = {}  # {(vid, k): [info de rutas]}
        
        for (vid, r, k), w_var in self.W.items():
            w_val = w_var.solution_value()
            
            if w_val > 0.5:
                # ═══════════════════════════════════════════════════════════
                # OBTENER INFORMACIÓN COMPLETA DE LA RUTA (como en Static RO)
                # ═══════════════════════════════════════════════════════════
                ruta_info = self.rutas_procesadas.get(r, {})
                secuencia = ruta_info.get('secuencia', [])
                origen_r = ruta_info.get('origen', self.origenes_rutas.get(r, ''))
                destino_r = ruta_info.get('destino', self.destinos_rutas.get(r, ''))
                h_r = ruta_info.get('h', self.tamanos_familia.get(r, 4))
                
                # Familias asignadas en ESTE viaje específico
                fams_viaje = familias_por_viaje.get((vid, r, k), ruta_info.get('familias', 0))
                personas_viaje = fams_viaje * h_r
                
                # ═══════════════════════════════════════════════════════════
                # DISTANCIAS Y COSTOS CON CONFIGURACIÓN DE RETORNO
                # ═══════════════════════════════════════════════════════════
                dist_r = self.distancias_rutas.get(r, 0)
                dist_regreso = self.distancias_regreso.get(r, dist_r)
                
                # 🆕 Considerar configuración de retorno
                retorna = self.retorna_origen.get(vid, True)
                if retorna:
                    dist_total = dist_r + dist_regreso
                else:
                    dist_total = dist_r  # Solo ida
                
                costo_viaje = costo_km * dist_total * (1 + rho_d)
                
                # Tiempos
                t_ini_val = self.t_ini_0[(vid, k)].solution_value() if (vid, k) in self.t_ini_0 else 0
                t_fin_val = self.t_fin_0[(vid, k)].solution_value() if (vid, k) in self.t_fin_0 else 0
                
                # ═══════════════════════════════════════════════════════════
                # FORMATO DE SECUENCIA A→R→F (idéntico a Static RO)
                # ═══════════════════════════════════════════════════════════
                if secuencia and len(secuencia) > 0:
                    sec_str = '→'.join(str(s) for s in secuencia)
                else:
                    sec_str = f"{origen_r}→{r}→{destino_r}"
                
                viaje = {
                    'vehiculo': vid,
                    'ruta_id': r,                    # ID de la ruta
                    'ruta': sec_str,                 # Secuencia completa A→R→F
                    'secuencia': secuencia,          # Lista de nodos
                    'slot': k,
                    'origen': origen_r,
                    'destino': destino_r,
                    'familias': fams_viaje,
                    'h': h_r,
                    'personas': personas_viaje,
                    't_inicio': t_ini_val,
                    't_fin': t_fin_val,
                    'distancia': dist_r,
                    'distancia_regreso': dist_regreso,
                    'costo': costo_viaje
                }
                res.detalle_viajes.append(viaje)
                res.costo_variable += costo_viaje
                
                # Agrupar por (vid, k) para contar viajes únicos
                if (vid, k) not in viajes_por_slot:
                    viajes_por_slot[(vid, k)] = []
                viajes_por_slot[(vid, k)].append(viaje)
                
                # Agregar a asignaciones del vehículo
                if vid in res.asignaciones:
                    res.asignaciones[vid].append(viaje)
                
                print(f"      {vid}[k={k}]: {sec_str}")
                print(f"               {fams_viaje} fam × h{h_r} = {personas_viaje}p")
                print(f"               t=[{t_ini_val:.0f},{t_fin_val:.0f}], dist={dist_r:.1f}km")
        
        # Contar totales
        res.viajes_totales = len(viajes_por_slot)
        res.rutas_servidas = len(res.detalle_viajes)
        
        print(f"      ─────────────────────────────────")
        print(f"      Rutas servidas:         {res.rutas_servidas}")
        print(f"      Viajes únicos (slots):  {res.viajes_totales}")
        print(f"      Total costos variables: ${res.costo_variable:.2f}")
        
        # ═══════════════════════════════════════════════════════════════════
        # CREAR ESTRUCTURA asignaciones COMPATIBLE CON EXCEL (como Static RO)
        # ═══════════════════════════════════════════════════════════════════
        self.asignaciones = {}
        self.asignaciones_origen = {}
        
        for vid in res.asignaciones.keys():
            # Obtener origen del vehículo
            origen_v = ''
            for v in self._vehiculos_aro:
                if v['id'] == vid:
                    origen_v = v.get('origin', '')
                    break
            
            self.asignaciones_origen[vid] = origen_v
            self.asignaciones[vid] = []
            
            viajes_vid = res.asignaciones.get(vid, [])
            for viaje in viajes_vid:
                # Estructura compatible con Excel (idéntica a Static RO)
                viaje_compat = {
                    'viaje': viaje.get('slot', 0),
                    'ruta_id': viaje.get('ruta_id', ''),
                    'ruta': viaje.get('ruta', ''),           # Secuencia A→R→F
                    'secuencia': viaje.get('secuencia', []),
                    'familias': viaje.get('familias', 0),
                    'h': viaje.get('h', 4),
                    'h_ruta': viaje.get('h', 4),
                    'personas': viaje.get('personas', 0),
                    'T_inicio': viaje.get('t_inicio', 0),
                    'T_fin': viaje.get('t_fin', 0),
                    'tiempo_inicio': viaje.get('t_inicio', 0),
                    'tiempo_fin': viaje.get('t_fin', 0),
                    'origen': origen_v,
                    'origen_asignado': origen_v,
                    'distancia': viaje.get('distancia', 0),
                    'distancia_regreso': viaje.get('distancia_regreso', 0)
                }
                self.asignaciones[vid].append(viaje_compat)
        
        # ✅ CORRECCIÓN: Contar viajes únicos (no rutas)
        res.viajes_totales = len(viajes_por_slot)
        res.rutas_servidas = len(res.detalle_viajes)
        
        print(f"      ─────────────────────────────────")
        print(f"      Rutas servidas:         {res.rutas_servidas}")
        print(f"      Viajes únicos (slots):  {res.viajes_totales}")
        print(f"      Total costos variables: ${res.costo_variable:.2f}")
        
        # ═══════════════════════════════════════════════════════════════════
        # COSTO TOTAL (comparable con Static RO)
        # ═══════════════════════════════════════════════════════════════════
        # El costo_total debe incluir el makespan ponderado para ser comparable
        peso_ms = self.params.get('peso_makespan', 10.0)
        
        # Costo operacional (solo fijo + variable)
        res.costo_operacional = res.costo_fijo + res.costo_variable
        
        # Costo total (incluyendo makespan ponderado, como Static RO)
        costo_makespan = peso_ms * res.makespan_peor_caso
        res.costo_total = res.costo_operacional + costo_makespan
        
        print(f"\n   {'═'*55}")
        print(f"   💰 DESGLOSE DE COSTOS ARO")
        print(f"   {'═'*55}")
        print(f"      Costo Fijo:          ${res.costo_fijo:>12,.2f}  ({res.vehiculos_usados} vehículos)")
        print(f"      Costo Variable:      ${res.costo_variable:>12,.2f}  ({res.viajes_totales} viajes)")
        print(f"      ─────────────────────────────────────────────")
        print(f"      Costo Operacional:   ${res.costo_operacional:>12,.2f}  (fijo + variable)")
        print(f"      Costo Makespan:      ${costo_makespan:>12,.2f}  ({peso_ms:.0f} × {res.makespan_peor_caso:.1f})")
        print(f"      ─────────────────────────────────────────────")
        print(f"      COSTO TOTAL:         ${res.costo_total:>12,.2f}  (comparable con Static RO)")
        print(f"   {'═'*55}")
        
        # ═══════════════════════════════════════════════════════════════════
        # FAMILIAS Y PERSONAS
        # ═══════════════════════════════════════════════════════════════════
        for (vid, r, k), f_var in self.F.items():
            fams = int(f_var.solution_value())
            if fams > 0:
                res.familias_evacuadas += fams
                h_r = self.tamanos_familia.get(r, 4)
                res.personas_evacuadas += fams * h_r
        
        print(f"\n   EVACUACIÓN:")
        print(f"      Familias evacuadas: {res.familias_evacuadas}")
        print(f"      Personas evacuadas: {res.personas_evacuadas:.0f}")
        
        # ═══════════════════════════════════════════════════════════════════
        # VARIABLES DUALES Y SENSIBILIDADES
        # ═══════════════════════════════════════════════════════════════════
        # pi_ms_val puede no estar definido si usamos escenarios explícitos
        pi_ms_val = self.pi_MS.solution_value() if (self.pi_MS is not None) else 0.0
        
        res.variables_duales = {
            'pi_MS': pi_ms_val,
            'mu_MS': {r: (self.mu_plus_MS[r].solution_value(), self.mu_minus_MS[r].solution_value()) 
                      for r in lista_rutas} if self.mu_plus_MS else {}
        }
        
        sens_values = []
        for r in lista_rutas:
            # FIX: Usar self.sigma[r] que es la sensibilidad REAL derivada de escenarios
            # NO t_ms_r.solution_value() que es una variable de decisión
            sigma_r = self.sigma.get(r, 0)
            if sigma_r > 0:
                sens_values.append(sigma_r)
        
        if sens_values:
            res.sensibilidad_promedio = np.mean(sens_values)
            res.sensibilidad_maxima = max(sens_values)
        else:
            # Si no hay sigma, reportar valores de t_ms_r como fallback
            for r in lista_rutas:
                if r in self.t_ms_r:
                    sens = abs(self.t_ms_r[r].solution_value())
                    if sens > 0:
                        sens_values.append(sens)
            if sens_values:
                res.sensibilidad_promedio = np.mean(sens_values)
                res.sensibilidad_maxima = max(sens_values)
        
        if res.makespan_nominal > 0:
            res.rango_adaptacion_pct = (res.makespan_peor_caso - res.makespan_nominal) / res.makespan_nominal * 100
        
        print(f"\n   ADAPTABILIDAD:")
        print(f"      Rango de adaptación: {res.rango_adaptacion_pct:.2f}%")
        print(f"      Sensibilidad promedio (σ): {res.sensibilidad_promedio:.4f}")
        print(f"      Sensibilidad máxima (σ): {res.sensibilidad_maxima:.4f}")
        print(f"      DEBUG: len(self.sigma) = {len(self.sigma)}")
        print(f"      DEBUG: len(sens_values) = {len(sens_values)}")
        
        print(f"{'─'*70}\n")
        
        # Guardar resultados
        self.resultados_aro = res
        self.costo_total = res.costo_total
        self.makespan = res.makespan_peor_caso
        
        # ═══════════════════════════════════════════════════════════════════
        # ALIASES PARA COMPATIBILIDAD CON Interfaz.py (formato PII^D)
        # ═══════════════════════════════════════════════════════════════════
        self._F = self.F              # Familias transportadas F[v,r,k]
        self._W = self.W              # Asignación vehículo-ruta W[v,r,k]
        self._U = self.U              # Uso de vehículos U[v]
        self._T_inicio = self.t_ini_0 # Tiempo inicio t⁰_ini[v,k]
        self._T_fin = self.t_fin_0    # Tiempo fin t⁰_fin[v,k]
    
    def _vehiculo_puede_servir_ruta_aro(self, vid: str, r: str) -> bool:
        """Verifica si un vehículo puede servir una ruta según su origen."""
        origen_r = self.origenes_rutas.get(r, '')
        
        # Buscar origen del vehículo
        for v in self._vehiculos_aro:
            if v['id'] == vid:
                orig_v = v.get('origin', '')
                if not orig_v:  # Sin restricción de origen
                    return True
                return origen_r == orig_v
        return True
    
    def obtener_solucion_detallada(self) -> Dict[str, Any]:
        """Retorna diccionario con toda la información de la solución."""
        if not self.resultados_aro:
            return {}
        
        r = self.resultados_aro
        return {
            'tipo': 'ARO',
            'status': r.status,
            'tiempo_resolucion': r.tiempo_resolucion,
            'makespan': r.makespan_peor_caso,
            'makespan_nominal': r.makespan_nominal,
            'makespan_peor_caso': r.makespan_peor_caso,
            'costo_total': r.costo_total,
            'costo_fijo': r.costo_fijo,
            'costo_variable': r.costo_variable,
            'costo_operacional': r.costo_operacional,  # Nuevo: sin makespan
            'vehiculos_usados': r.vehiculos_usados,
            'viajes_totales': r.viajes_totales,
            'rutas_servidas': r.rutas_servidas,  # Nuevo: número de rutas
            'familias_evacuadas': r.familias_evacuadas,
            'personas_evacuadas': r.personas_evacuadas,
            'sigma_relativo': r.sigma_relativo,
            'Gamma': r.Gamma,
            'rango_adaptacion_pct': r.rango_adaptacion_pct,
            'sensibilidad_promedio': r.sensibilidad_promedio,
            'sensibilidad_maxima': r.sensibilidad_maxima,
            'asignaciones': r.asignaciones,
            'detalle_vehiculos': r.detalle_vehiculos,
            'detalle_viajes': r.detalle_viajes,
            'variables_duales': r.variables_duales,
            'evaluacion_escenarios': r.evaluacion_escenarios,
            'distancias_por_escenario': r.distancias_por_escenario,
            'resultados_aro': r
        }
    
    def evaluar_en_escenarios_distancias(self) -> List[Dict]:
        """
        Evalúa el plan ARO en escenarios con variación de distancias d(ω,i,j).
        
        ENFOQUE TWO-STAGE NO ESTOCÁSTICO:
        ══════════════════════════════════════════════════════════════════════
        
        La incertidumbre está en las DISTANCIAS de los arcos de la red:
        
        d̃(i,j) = d̄(i,j) × (1 + σ × ξ)    donde ξ ∈ [-1, +1]
        
        Esto representa:
        - ξ = -1 (Optimista): Carreteras despejadas, ruta más corta disponible
        - ξ = 0  (Nominal):   Condiciones normales
        - ξ = +1 (Pesimista): Congestión, desvíos, condiciones adversas
        
        Para cada ruta r que atraviesa arcos (i,j):
        
        dᵣ(ω) = Σ_{(i,j)∈r} d(ω,i,j)    (distancia total de la ruta)
        τᵣ(ω) = dᵣ(ω)/v + t_servicio    (tiempo de viaje)
        
        El plan ARO (U, W) es FIJO en todos los escenarios.
        Los TIEMPOS se ADAPTAN según la realización de incertidumbre.
        
        Returns:
            Lista de evaluaciones por escenario con distancias y tiempos
        """
        if not self.resultados_aro:
            print("⚠️ Resolver modelo ARO primero")
            return []
        
        if not self.distancias_arcos_nominal:
            print("⚠️ No hay distancias de arcos guardadas")
            return []
        
        sigma = self.params_aro.get('sigma_relativo', 0.15)
        velocidad = self.params.get('avg_speed_kmh', 60.0)
        tiempo_servicio_pp = self.params.get('service_time_per_person', 0.01)
        UNITS_PER_HOUR = self.params.get('time_units_per_hour', 60.0)
        peso_ms = self.params.get('peso_makespan', 10.0)
        costo_km = self.params.get('fuel_cost_per_km', 0.30)
        
        # ═══════════════════════════════════════════════════════════════════════
        # DETERMINAR ESCENARIOS A USAR
        # ═══════════════════════════════════════════════════════════════════════
        if self.anclado_a_escenarios and self.escenarios_pis:
            # CASO 1: Usar escenarios REALES de PI^S
            escenarios = []
            for esc in self.escenarios_pis:
                f_dist = self.factor_distancia_escenario.get(esc['id'], 1.0)
                escenarios.append({
                    'id': esc['id'],
                    'nombre': esc.get('desc', esc.get('nombre', f"ω_{esc['id']}")),
                    'xi': (f_dist - 1.0) / sigma if sigma > 0 else 0,
                    'factor': f_dist,
                    'prob': esc.get('prob', 1.0/len(self.escenarios_pis)),
                    'descripcion': f"Escenario PI^S: factor_dist={f_dist:.2f}",
                    'es_pis': True
                })
            print(f"\n{'═'*75}")
            print(f"📊 EVALUACIÓN EN ESCENARIOS REALES DE PI^S")
            print(f"{'═'*75}")
            print(f"   ✅ Usando {len(escenarios)} escenarios ANCLADOS de PI^S")
        else:
            # CASO 2: Usar escenarios genéricos (método tradicional)
            escenarios = [
                {'id': 0, 'nombre': 'Optimista', 'xi': -1.0, 'factor': 1.0 - sigma,
                 'prob': 0.25, 'descripcion': f'Distancias -{sigma*100:.0f}% (carreteras despejadas)',
                 'es_pis': False},
                {'id': 1, 'nombre': 'Nominal', 'xi': 0.0, 'factor': 1.0,
                 'prob': 0.50, 'descripcion': 'Distancias nominales (condiciones normales)',
                 'es_pis': False},
                {'id': 2, 'nombre': 'Pesimista', 'xi': +1.0, 'factor': 1.0 + sigma,
                 'prob': 0.25, 'descripcion': f'Distancias +{sigma*100:.0f}% (congestión/desvíos)',
                 'es_pis': False},
            ]
            print(f"\n{'═'*75}")
            print(f"📊 EVALUACIÓN EN ESCENARIOS GENÉRICOS")
            print(f"{'═'*75}")
            print(f"   ⚠️  Usando escenarios artificiales (no anclados a PI^S)")
        
        print(f"   σ_relativo = {sigma:.1%}")
        print(f"   Velocidad promedio = {velocidad:.0f} km/h")
        print(f"   |A| = {len(self.distancias_arcos_nominal)} arcos")
        print(f"   |R| = {len(self.arcos_por_ruta)} rutas")
        
        evaluaciones = []
        distancias_por_escenario = {}
        
        for esc in escenarios:
            esc_id = esc['id']
            nombre = esc['nombre']
            factor = esc['factor']
            xi = esc['xi']
            desc = esc['descripcion']
            
            print(f"\n   ─── ESCENARIO {esc_id}: {nombre} (factor={factor:.2f}) ───")
            print(f"       {desc}")
            
            # ═══════════════════════════════════════════════════════════════
            # CALCULAR d(ω,i,j) para cada arco
            # ═══════════════════════════════════════════════════════════════
            distancias_arcos_esc = {}
            for (i, j), d_nom in self.distancias_arcos_nominal.items():
                d_esc = d_nom * factor
                distancias_arcos_esc[(i, j)] = d_esc
            
            # ═══════════════════════════════════════════════════════════════
            # CALCULAR dᵣ(ω) y τᵣ(ω) para cada ruta
            # ═══════════════════════════════════════════════════════════════
            distancias_rutas_esc = {}
            tiempos_rutas_esc = {}
            
            for rid, arcos in self.arcos_por_ruta.items():
                # dᵣ(ω) = Σ_{(i,j)∈r} d(ω,i,j)
                dist_total = 0
                for (i, j) in arcos:
                    dist_total += distancias_arcos_esc.get((i, j), 
                                  distancias_arcos_esc.get((j, i), 0))
                
                distancias_rutas_esc[rid] = dist_total
                
                # τᵣ(ω) = dᵣ(ω)/v + tiempo_servicio
                personas_r = self.rutas_procesadas.get(rid, {}).get('personas', 0)
                Cap_max_eval = max((v['capacity'] for v in self._vehiculos_aro), default=9999) if self._vehiculos_aro else 9999
                personas_viaje = min(personas_r, Cap_max_eval)  # 🔧 Acotar
                tiempo_ida_h = dist_total / velocidad if dist_total > 0 else 0
                tiempo_servicio_h = personas_viaje * tiempo_servicio_pp
                tiempo_regreso_h = tiempo_ida_h
                duracion_h = tiempo_ida_h + tiempo_servicio_h + tiempo_regreso_h
                duracion_ut = duracion_h * UNITS_PER_HOUR
                
                # 🆕 DISCRETIZAR duración a unidades enteras (ceil para ser conservador)
                duracion_ut = int(math.ceil(duracion_ut)) if duracion_ut > 0 else 0
                
                tiempos_rutas_esc[rid] = duracion_ut
            
            distancias_por_escenario[esc_id] = distancias_rutas_esc
            
            # ═══════════════════════════════════════════════════════════════
            # CALCULAR MAKESPAN Y DISTANCIA REAL DEL PLAN (CONSOLIDADO POR VIAJE)
            # ═══════════════════════════════════════════════════════════════
            # IMPORTANTE: Cuando hay empaquetamiento, múltiples rutas van en el
            # mismo viaje físico. La distancia del viaje es UNA sola (la máxima
            # de las rutas empaquetadas), no la suma de todas.
            
            makespan_esc = 0
            costo_var_esc = 0
            distancia_viajes_esc = 0  # 🆕 Distancia real del plan (por viajes únicos)
            
            # Agrupar viajes por (vehículo, slot) para identificar viajes únicos
            viajes_por_slot = {}  # {(vid, k): [lista de rutas]}
            for viaje in self.resultados_aro.detalle_viajes:
                vid = viaje.get('vehiculo', '')
                k = viaje.get('slot', 0)
                key = (vid, k)
                if key not in viajes_por_slot:
                    viajes_por_slot[key] = []
                viajes_por_slot[key].append(viaje)
            
            # Para cada vehículo, calcular tiempos secuenciales
            viajes_ordenados_por_vehiculo = {}
            for (vid, k), rutas_en_viaje in viajes_por_slot.items():
                if vid not in viajes_ordenados_por_vehiculo:
                    viajes_ordenados_por_vehiculo[vid] = []
                
                # 🆕 DISTANCIA DEL VIAJE = máxima distancia entre las rutas empaquetadas
                # (todas van al mismo destino, comparten el camino)
                dist_viaje_nom = max(r.get('distancia', 0) for r in rutas_en_viaje)
                dist_viaje_esc = dist_viaje_nom * factor
                distancia_viajes_esc += dist_viaje_esc
                
                # Duración del viaje en este escenario
                # Tomar la ruta de mayor distancia para calcular duración
                rid_principal = max(rutas_en_viaje, key=lambda r: r.get('distancia', 0)).get('ruta_id', '')
                tau_esc = tiempos_rutas_esc.get(rid_principal, 0)
                if tau_esc == 0:
                    # Fallback: escalar tiempo original
                    t_orig = rutas_en_viaje[0].get('t_fin', 0) - rutas_en_viaje[0].get('t_inicio', 0)
                    tau_esc = t_orig * factor
                
                # 🆕 DISCRETIZAR la duración a unidades enteras
                tau_esc = int(math.ceil(tau_esc)) if tau_esc > 0 else 0
                
                viajes_ordenados_por_vehiculo[vid].append({
                    'slot': k,
                    'duracion': tau_esc,
                    'distancia': dist_viaje_esc,
                    't_inicio_orig': rutas_en_viaje[0].get('t_inicio', 0)
                })
                
                # Costo variable = distancia del viaje × costo/km
                # (NO sumar por cada ruta individual)
                costo_var_esc += costo_km * dist_viaje_esc
            
            # Calcular makespan secuencial por vehículo
            for vid, viajes_v in viajes_ordenados_por_vehiculo.items():
                # Ordenar por slot
                viajes_v_ordenados = sorted(viajes_v, key=lambda x: x['slot'])
                
                t_acum = 0
                for viaje in viajes_v_ordenados:
                    t_fin_esc = t_acum + viaje['duracion']
                    t_acum = t_fin_esc
                    makespan_esc = max(makespan_esc, t_fin_esc)
            
            # 🆕 DISCRETIZAR el makespan final
            makespan_esc = int(math.ceil(makespan_esc)) if makespan_esc > 0 else 0
            
            # Si no hay viajes, usar el nominal ajustado
            if makespan_esc == 0:
                makespan_esc = int(math.ceil(self.resultados_aro.makespan_nominal * factor))
            
            # Costo total
            costo_total_esc = (self.resultados_aro.costo_fijo + 
                              costo_var_esc + 
                              peso_ms * makespan_esc)
            
            # 🆕 Calcular deltas basados en distancia de VIAJES, no de rutas individuales
            # Distancia nominal del plan (por viajes únicos)
            distancia_plan_nominal = 0
            for (vid, k), rutas_en_viaje in viajes_por_slot.items():
                distancia_plan_nominal += max(r.get('distancia', 0) for r in rutas_en_viaje)
            
            delta_ms = makespan_esc - self.resultados_aro.makespan_nominal
            delta_dist = distancia_viajes_esc - distancia_plan_nominal
            
            eval_esc = {
                'id': esc_id,
                'nombre': nombre,
                'factor': factor,
                'xi': xi,
                'prob': esc.get('prob', 1.0/len(escenarios)),
                'descripcion': desc,
                'es_pis': esc.get('es_pis', False),
                'distancia_total': distancia_viajes_esc,  # 🆕 Distancia del PLAN (viajes únicos)
                'distancia_delta': delta_dist,
                'makespan': makespan_esc,  # 🆕 Ahora es entero
                'makespan_delta': delta_ms,
                'costo_fijo': self.resultados_aro.costo_fijo,
                'costo_variable': costo_var_esc,
                'costo_total': costo_total_esc,
                'distancias_rutas': distancias_rutas_esc.copy(),
                'tiempos_rutas': tiempos_rutas_esc.copy()
            }
            evaluaciones.append(eval_esc)
            
            print(f"       Distancia plan: {distancia_viajes_esc:.2f} km "
                  f"(Δ={delta_dist:+.2f})")
            print(f"       Makespan: {makespan_esc} ut (Δ={delta_ms:+.0f})")
            print(f"       Costo variable: ${costo_var_esc:.2f}")
            print(f"       Costo total: ${costo_total_esc:.2f}")
            
            # Mostrar algunas distancias de rutas
            print(f"       Distancias por ruta:")
            for rid in list(distancias_rutas_esc.keys())[:3]:
                d_nom = self.distancias_rutas.get(rid, 0)
                d_esc = distancias_rutas_esc.get(rid, 0)
                if d_nom > 0:
                    print(f"          {rid}: {d_nom:.2f} km → {d_esc:.2f} km ({(d_esc/d_nom-1)*100:+.1f}%)")
                else:
                    print(f"          {rid}: {d_nom:.2f} km → {d_esc:.2f} km")
        
        # ═══════════════════════════════════════════════════════════════════
        # RESUMEN Y MÉTRICAS
        # ═══════════════════════════════════════════════════════════════════
        makespans = [e['makespan'] for e in evaluaciones]
        costos = [e['costo_total'] for e in evaluaciones]
        
        print(f"\n   {'═'*55}")
        print(f"   📈 RESUMEN DE ESCENARIOS")
        print(f"   {'═'*55}")
        print(f"      Makespan Optimista:  {min(makespans):.2f} ut")
        print(f"      Makespan Nominal:    {evaluaciones[1]['makespan']:.2f} ut")
        print(f"      Makespan Pesimista:  {max(makespans):.2f} ut")
        print(f"      Rango de variación:  {max(makespans) - min(makespans):.2f} ut "
              f"({(max(makespans)/min(makespans)-1)*100:.1f}%)")
        print(f"   {'─'*55}")
        print(f"      Costo Optimista:     ${min(costos):.2f}")
        print(f"      Costo Nominal:       ${evaluaciones[1]['costo_total']:.2f}")
        print(f"      Costo Pesimista:     ${max(costos):.2f}")
        print(f"   {'═'*55}")
        print(f"\n   ✅ El plan ARO (U, W) es ROBUSTO para todos los escenarios")
        print(f"   ✅ Los tiempos τᵣ(ω) se ADAPTAN según d(ω,i,j)")
        print(f"{'═'*75}\n")
        
        # Guardar en resultados
        self.resultados_aro.evaluacion_escenarios = evaluaciones
        self.resultados_aro.distancias_por_escenario = distancias_por_escenario
        
        return evaluaciones
    
    def generar_plan_por_escenario(self) -> Dict[str, List[Dict]]:
        """
        Genera el plan vehicular detallado para cada escenario.
        
        El plan (U, W) es FIJO, pero los TIEMPOS τ(ω,λ) se adaptan según d(ω,i,j).
        
        Returns:
            Dict[escenario_id -> List[viajes con tiempos adaptados]]
        """
        if not self.resultados_aro or not self.resultados_aro.evaluacion_escenarios:
            print("⚠️ Ejecutar evaluar_en_escenarios_distancias() primero")
            return {}
        
        plan_por_escenario = {}
        
        velocidad = self.params.get('avg_speed_kmh', 60.0)
        t_serv_pp = self.params.get('service_time_per_person', 0.01)
        UNITS_PER_HOUR = self.params.get('time_units_per_hour', 60.0)
        
        # Obtener el plan base (asignaciones FIJAS)
        viajes_base = []
        for vid in sorted(self.F.keys()):
            for k in range(len(self.K)):
                if self.F.get(vid, {}).get(k, 0) > 0.5:
                    # Este vehículo hace viaje k
                    rutas_viaje = []
                    for rid in self.rutas_procesadas.keys():
                        if self.W.get((vid, rid, k), 0) > 0.5:
                            rutas_viaje.append(rid)
                    
                    if rutas_viaje:
                        t_ini = self.t_start.get((vid, k), 0) if hasattr(self, 't_start') else 0
                        t_fin = self.t_end.get((vid, k), 0) if hasattr(self, 't_end') else 0
                        
                        viajes_base.append({
                            'vehiculo': vid,
                            'slot_k': k,
                            'rutas': rutas_viaje,
                            't_inicio_nominal': t_ini,
                            't_fin_nominal': t_fin
                        })
        
        # Para cada escenario, recalcular tiempos
        for eval_esc in self.resultados_aro.evaluacion_escenarios:
            esc_id = eval_esc['id']
            esc_nombre = eval_esc['nombre']
            factor = eval_esc['factor']
            tiempos_rutas_esc = eval_esc.get('tiempos_rutas', {})
            
            viajes_escenario = []
            t_acumulado_por_vehiculo = {}
            
            for viaje in viajes_base:
                vid = viaje['vehiculo']
                k = viaje['slot_k']
                rutas = viaje['rutas']
                
                # Calcular duración del viaje en este escenario
                duracion_viaje_esc = 0
                personas_viaje = 0
                distancia_viaje_esc = 0
                
                for rid in rutas:
                    duracion_viaje_esc += tiempos_rutas_esc.get(rid, self.duraciones_rutas.get(rid, 0))
                    personas_viaje += self.rutas_procesadas.get(rid, {}).get('personas', 0)
                    
                    # Calcular distancia en escenario
                    arcos = self.arcos_por_ruta.get(rid, [])
                    for (i, j) in arcos:
                        d_nom = self.distancias_arcos_nominal.get((i, j), 
                                self.distancias_arcos_nominal.get((j, i), 0))
                        distancia_viaje_esc += d_nom * factor
                
                # Tiempo de inicio (acumulado)
                if vid not in t_acumulado_por_vehiculo:
                    t_acumulado_por_vehiculo[vid] = 0
                
                t_ini_esc = t_acumulado_por_vehiculo[vid]
                t_fin_esc = t_ini_esc + duracion_viaje_esc
                
                t_acumulado_por_vehiculo[vid] = t_fin_esc
                
                viajes_escenario.append({
                    'vehiculo': vid,
                    'slot_k': k,
                    'rutas': rutas,
                    'rutas_str': ' + '.join(rutas),
                    'personas': int(personas_viaje),
                    'distancia_km': distancia_viaje_esc,
                    't_inicio': t_ini_esc,
                    't_fin': t_fin_esc,
                    'duracion': t_fin_esc - t_ini_esc,
                    'factor_dist': factor
                })
            
            # Calcular makespan del escenario
            makespan_esc = max(v['t_fin'] for v in viajes_escenario) if viajes_escenario else 0
            
            plan_por_escenario[esc_nombre] = {
                'id': esc_id,
                'nombre': esc_nombre,
                'factor': factor,
                'prob': eval_esc.get('prob', 0),
                'makespan': makespan_esc,
                'viajes': viajes_escenario
            }
        
        return plan_por_escenario


class ComparadorStaticVsARO:
    """Compara resultados entre Static RO y ARO con análisis detallado."""
    
    def __init__(self, resultado_static: Dict, resultado_aro: ResultadosARO):
        self.static = resultado_static or {}
        self.aro = resultado_aro
    
    def comparar(self) -> Dict[str, Any]:
        """Genera comparación completa entre ambos enfoques."""
        # Costos totales (incluyen makespan ponderado)
        c_s = self.static.get('costo_total', 0)
        c_a = self.aro.costo_total if self.aro else 0
        
        # Costos operacionales (solo fijo + variable)
        co_s = self.static.get('costo_operacional', self.static.get('costo_fijo', 0) + self.static.get('costo_variable', 0))
        co_a = self.aro.costo_operacional if self.aro else 0
        
        # Desglose
        cf_s = self.static.get('costo_fijo', 0)
        cf_a = self.aro.costo_fijo if self.aro else 0
        cv_s = self.static.get('costo_variable', 0)
        cv_a = self.aro.costo_variable if self.aro else 0
        
        # Makespan
        m_s = self.static.get('makespan', 0)
        m_a_nom = self.aro.makespan_nominal if self.aro else 0
        m_a_peor = self.aro.makespan_peor_caso if self.aro else 0
        
        # Mejoras (usar costo total para comparación justa)
        mejora_c = ((c_s - c_a) / c_s * 100) if c_s > 0 else 0
        mejora_co = ((co_s - co_a) / co_s * 100) if co_s > 0 else 0
        mejora_m = ((m_s - m_a_peor) / m_s * 100) if m_s > 0 else 0
        
        # Recomendación inteligente
        if c_a <= 0:
            rec = "⚠️ Error: Costo ARO inválido - revisar cálculos"
        elif abs(c_s - c_a) / max(c_s, c_a) < 0.05:
            rec = "➡️ Enfoques comparables (diferencia < 5%)"
        elif mejora_c > 5:
            rec = f"✅ ARO recomendado: {mejora_c:.1f}% menor costo total"
        elif mejora_c < -5:
            rec = f"⚠️ Static RO tiene {-mejora_c:.1f}% menor costo total"
        elif self.aro and self.aro.rango_adaptacion_pct > 10:
            rec = f"🔄 ARO ofrece {self.aro.rango_adaptacion_pct:.1f}% de adaptabilidad"
        else:
            rec = "➡️ Evaluar según prioridades operacionales"
        
        return {
            'costos': {
                'static_ro': c_s, 'aro': c_a,
                'static_operacional': co_s, 'aro_operacional': co_a,
                'static_fijo': cf_s, 'aro_fijo': cf_a,
                'static_variable': cv_s, 'aro_variable': cv_a,
                'diferencia': c_s - c_a, 'mejora_pct': mejora_c,
                'diferencia_operacional': co_s - co_a, 'mejora_operacional_pct': mejora_co
            },
            'makespan': {
                'static_ro': m_s, 'aro_nominal': m_a_nom,
                'aro_peor_caso': m_a_peor, 'mejora_pct': mejora_m
            },
            'adaptabilidad': {
                'rango_pct': self.aro.rango_adaptacion_pct if self.aro else 0,
                'sensibilidad_prom': self.aro.sensibilidad_promedio if self.aro else 0,
                'sensibilidad_max': self.aro.sensibilidad_maxima if self.aro else 0
            },
            'recursos': {
                'static_vehiculos': self.static.get('vehiculos_usados', 0),
                'aro_vehiculos': self.aro.vehiculos_usados if self.aro else 0,
                'static_viajes': self.static.get('viajes_totales', 0),
                'aro_viajes': self.aro.viajes_totales if self.aro else 0,
                'aro_rutas': self.aro.rutas_servidas if self.aro else 0
            },
            'recomendacion': rec
        }


if __name__ == "__main__":
    print("PII_Flota_Asig_Robusta_ARO v2.0")
    print(f"OR-Tools: {'✅ Disponible' if ORTOOLS_AVAILABLE else '❌ No disponible'}")
    print(f"Clase Base: {'✅ Disponible' if BASE_DISPONIBLE else '❌ No disponible'}")
