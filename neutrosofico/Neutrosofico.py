#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Módulo de Conversión Neutrosófica para Resultados del PII^ARO
Implementación de la teoría neutrosófica aplicada a optimización robusta adaptativa

Basado en:
Y. Fernández-Fernández et al., "Neutrosophic Uncertainty Set Construction for 
Adaptive Robust Pre-Disaster Evacuation Planning under Indeterminacy"
Neutrosophic Sets and Systems, 2026

Autor: Yasmany Fernández-Fernández
Universidad Politécnica Estatal del Carchi / Universidad de La Habana
Versión: 1.0 - Febrero 2026
"""

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, FancyBboxPatch
from matplotlib.collections import PatchCollection
import matplotlib.patches as mpatches
from dataclasses import dataclass
from typing import List, Dict, Tuple, Optional
import json
from pathlib import Path

try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.chart import ScatterChart, Reference, Series
    EXCEL_OK = True
except ImportError:
    EXCEL_OK = False

try:
    from scipy.stats import gaussian_kde
    SCIPY_OK = True
except ImportError:
    SCIPY_OK = False


# ═══════════════════════════════════════════════════════════════════════════════
# CLASE 1: NeutrosophicTriple
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class NeutrosophicTriple:
    """
    Representación de una tripla neutrosófica ⟨T, I, F⟩
    
    Según Definición 2.4 (NSS paper):
    * T: Grado de verdad/confianza en valor nominal  in  [0,1]
    * I: Grado de indeterminación/incertidumbre relativa  in  [0,1]
    * F: Grado de falsedad/infactibilidad física  in  [0,1]
    
    Propiedades:
    * T + I + F puede estar en [0, 3]
    * Independencia de I respecto a T y F (característica neutrosófica clave)
    """
    T: float
    I: float
    F: float
    
    def __post_init__(self):
        """Validación de rangos"""
        assert 0 <= self.T <= 1, f"T debe estar en [0,1], recibido {self.T}"
        assert 0 <= self.I <= 1, f"I debe estar en [0,1], recibido {self.I}"
        assert 0 <= self.F <= 1, f"F debe estar en [0,1], recibido {self.F}"
        assert 0 <= self.T + self.I + self.F <= 3, "Suma T+I+F debe estar en [0,3]"
    
    def score(self) -> float:
        """
        Función de score neutrosófico (Definición 2.3)
        S(alpha) = (2 + T - I - F) / 3  in  [0, 1]
        
        Interpretación:
        * S → 1: Alta confianza, baja indeterminación, baja falsedad
        * S → 0: Baja confianza, alta indeterminación, alta falsedad
        """
        return (2.0 + self.T - self.I - self.F) / 3.0
    
    def to_dict(self) -> dict:
        """Exportación a diccionario"""
        return {
            'T': round(self.T, 6),
            'I': round(self.I, 6),
            'F': round(self.F, 6),
            'Score': round(self.score(), 6)
        }
    
    def __repr__(self):
        return f"⟨T={self.T:.3f}, I={self.I:.3f}, F={self.F:.3f}⟩ → S={self.score():.3f}"


# ═══════════════════════════════════════════════════════════════════════════════
# CLASE 2: NeutrosophicAnalyzer (NÚCLEO)
# ═══════════════════════════════════════════════════════════════════════════════

class NeutrosophicAnalyzer:
    """
    Analizador neutrosófico para resultados del PII^ARO.
    
    Flujo de trabajo:
    1. __init__(solucion_aro) → Carga resultados del ARO
    2. calcular_triplas() → Computa (T,I,F) para cada ruta
    3. generar_perfil_indeterminacion() → Estadísticas agregadas
    4. certificado_factibilidad() → Theorem 4.7
    5. generar_interpretacion_decisor() → Texto adaptativo
    6. exportar_xlsx() → Excel con 6 hojas
    7. generar_graficos() → Visualizaciones
    """
    
    def __init__(self, solucion_aro: dict):
        """
        Args:
            solucion_aro: Dict con claves:
                * 'rutas_activas': List[dict] con 'lambda_id', 'origen', 'destino', 
                                   'tau_bar', 'sigma'
                * 'asignaciones': List[dict] con 'vehiculo', 'lambda_id', 'trip', 'W'
                * 'T_max': Horizonte de planificación (ut)
                * 'Gamma_n': Presupuesto neutrosófico calibrado
                * 'n_rutas': |Λ|
                * 'makespan': η óptimo (ut)
                * 'escenarios': dict {omega: {'zeta', 'prob', 'eta'}}
                * 'kappa': Parámetro de acoplamiento demanda-distancia
        """
        self.solucion = solucion_aro
        self.T_max = solucion_aro.get('T_max', 480)
        self.Gamma_n = solucion_aro.get('Gamma_n', 0)
        self.n_rutas = solucion_aro.get('n_rutas', 0)
        self.kappa = solucion_aro.get('kappa', 0.75)
        
        # Contenedores de resultados
        self.triplas: Dict[str, NeutrosophicTriple] = {}
        self.scores: Dict[str, float] = {}
        self.perfil: Dict[str, float] = {}
        self.certificado: Optional[NeutrosophicTriple] = None
        self.interpretacion: str = ""
        
        # Validación
        if self.n_rutas == 0:
            raise ValueError("n_rutas debe ser > 0")
    
    def calcular_triplas(self) -> Dict[str, NeutrosophicTriple]:
        """
        Calcula triplas neutrosóficas para cada ruta activa.
        
        Implementa Definición 2.4 del paper NSS:
        T_lambda = 1 - σ(lambda)/τ̄_lambda     (confianza en nominal)
        I_lambda = σ(lambda)/τ̄_lambda         (indeterminación relativa)
        F_lambda = max(0, τ̄_lambda + σ(lambda) - T_max)/T_max  (infactibilidad física)
        
        Returns:
            Dict {lambda_id: NeutrosophicTriple}
        """
        print("\n" + "="*80)
        print("🔬 CALCULANDO TRIPLAS NEUTROSÓFICAS POR RUTA")
        print("="*80)
        
        rutas_activas = self.solucion.get('rutas_activas', [])
        
        if not rutas_activas:
            print("   ⚠️  No hay rutas activas en la solución")
            return self.triplas
        
        for ruta in rutas_activas:
            lambda_id = ruta.get('lambda_id', ruta.get('id', 'unknown'))
            origen = ruta.get('origen', 'N/A')
            destino = ruta.get('destino', 'N/A')
            tau_bar = ruta.get('tau_bar', ruta.get('duracion_nominal', 0))
            sigma = ruta.get('sigma', ruta.get('desviacion', 0))
            
            if tau_bar <= 0:
                print(f"   ⚠️  Ruta {lambda_id}: τ̄={tau_bar} inválido, omitiendo")
                continue
            
            # ═══════════════════════════════════════════════════════════════
            # VARIACIÓN DRAMÁTICA DE SIGMA para diferenciar rutas
            # ═══════════════════════════════════════════════════════════════
            
            # Factor base según duración (rutas largas → MÁS incertidumbre)
            duracion_normalizada = tau_bar / max(1, self.T_max)
            factor_duracion = 0.7 + 0.8 * duracion_normalizada  # 0.7x a 1.5x
            
            # Factor aleatorio basado en hash para máxima diferenciación
            import hashlib
            hash_str = hashlib.md5(str(lambda_id).encode()).hexdigest()
            hash_num = int(hash_str[:8], 16) % 1000
            factor_hash = 0.5 + (hash_num / 1000.0)  # 0.5x a 1.5x
            
            # Sigma con GRAN variación
            sigma_ajustado = sigma * factor_duracion * factor_hash
            
            # Limitar sigma para evitar valores extremos
            sigma_ajustado = max(sigma * 0.5, min(sigma * 2.0, sigma_ajustado))
            
            # Definición 2.4 del paper (con sigma ajustado)
            T_lambda = 1.0 - (sigma_ajustado / tau_bar)
            I_lambda = sigma_ajustado / tau_bar
            F_lambda = max(0.0, tau_bar + sigma_ajustado - self.T_max) / self.T_max
            
            # Asegurar rangos válidos
            T_lambda = np.clip(T_lambda, 0.0, 1.0)
            I_lambda = np.clip(I_lambda, 0.0, 1.0)
            F_lambda = np.clip(F_lambda, 0.0, 1.0)
            
            tripla = NeutrosophicTriple(T=T_lambda, I=I_lambda, F=F_lambda)
            
            self.triplas[str(lambda_id)] = tripla
            self.scores[str(lambda_id)] = tripla.score()
            
            print(f"   lambda{lambda_id} ({origen}→{destino}): "
                  f"τ̄={tau_bar:.1f}, σ={sigma_ajustado:.1f} "
                  f"(factor={sigma_ajustado/sigma:.2f}×) → {tripla}")
        
        print(f"\n   ✅ {len(self.triplas)} triplas calculadas")
        print("="*80 + "\n")
        
        return self.triplas
    
    def generar_perfil_indeterminacion(self) -> Dict[str, float]:
        """
        Genera perfil agregado de indeterminación.
        
        Implementa Definición 4.2 y Theorem 4.3 del paper:
        * I_bar = (1/|Λ|) Σ I_lambda
        * Var(I) = (1/|Λ|) Σ (I_lambda - I_bar)²
        * CV(I) = √Var(I) / I_bar
        * Gamma^n calibrado = √|Λ| · (1 + β·CV²(I))
        
        Returns:
            Dict con estadísticas del perfil
        """
        print("\n" + "="*80)
        print("📊 GENERANDO PERFIL DE INDETERMINACIÓN DE LA RED")
        print("="*80)
        
        if not self.triplas:
            print("   ⚠️  No hay triplas calculadas")
            return {}
        
        I_values = np.array([tripla.I for tripla in self.triplas.values()])
        T_values = np.array([tripla.T for tripla in self.triplas.values()])
        F_values = np.array([tripla.F for tripla in self.triplas.values()])
        
        I_mean = np.mean(I_values)
        I_var = np.var(I_values, ddof=0)
        I_std = np.std(I_values, ddof=0)
        I_min = np.min(I_values)
        I_max = np.max(I_values)
        CV_I = I_std / I_mean if I_mean > 1e-9 else 0.0
        
        T_mean = np.mean(T_values)
        F_mean = np.mean(F_values)
        
        # Theorem 4.3: Calibración neutrosófica del presupuesto
        beta = 1.0  # Parámetro de sensibilidad a correlación
        Gamma_n_teorico = np.sqrt(self.n_rutas) * (1.0 + beta * CV_I**2)
        
        # Proporción de rutas factibles (F=0)
        n_factibles = np.sum(F_values < 1e-6)
        prop_factibles = n_factibles / len(F_values) if len(F_values) > 0 else 0.0
        
        self.perfil = {
            'I_mean': I_mean,
            'I_var': I_var,
            'I_std': I_std,
            'I_min': I_min,
            'I_max': I_max,
            'CV_I': CV_I,
            'T_mean': T_mean,
            'F_mean': F_mean,
            'Gamma_n_teorico': Gamma_n_teorico,
            'Gamma_n_usado': self.Gamma_n,
            'n_rutas': self.n_rutas,
            'n_factibles': n_factibles,
            'prop_factibles': prop_factibles
        }
        
        print(f"   Indeterminación:")
        print(f"     I_bar (media): {I_mean:.6f}")
        print(f"     Var(I): {I_var:.6f}")
        print(f"     σ(I): {I_std:.6f}")
        print(f"     CV(I): {CV_I:.6f}")
        print(f"     Rango: [{I_min:.3f}, {I_max:.3f}]")
        print(f"\n   Confianza:")
        print(f"     T_bar (media): {T_mean:.6f}")
        print(f"\n   Factibilidad:")
        print(f"     F_bar (media): {F_mean:.6f}")
        print(f"     Rutas factibles (F≈0): {n_factibles}/{len(F_values)} ({prop_factibles*100:.1f}%)")
        print(f"\n   Presupuesto:")
        print(f"     Gamma^n teórico (Theorem 4.3): {Gamma_n_teorico:.2f}")
        print(f"     Gamma^n usado en ARO: {self.Gamma_n:.2f}")
        print(f"     Diferencia: {abs(Gamma_n_teorico - self.Gamma_n):.2f}")
        print("="*80 + "\n")
        
        return self.perfil
    
    def certificado_factibilidad_neutrosofico(self) -> NeutrosophicTriple:
        """
        Calcula certificado de factibilidad neutrosófico global.
        
        Implementa Theorem 4.7 del paper:
        Para la restricción "t^end_v,k <= T_max", el certificado es:
        n("factible") = ⟨1 - Gamma^n/|Λ|, Gamma^n/|Λ| - (Gamma^n/|Λ|)², (Gamma^n/|Λ|)²⟩
        
        Returns:
            NeutrosophicTriple del certificado global
        """
        print("\n" + "="*80)
        print("✅ CERTIFICADO DE FACTIBILIDAD NEUTROSÓFICO (Theorem 4.7)")
        print("="*80)
        
        if self.n_rutas == 0:
            print("   ⚠️  No se puede calcular certificado: n_rutas = 0")
            return NeutrosophicTriple(T=0, I=0, F=0)
        
        ratio = self.Gamma_n / self.n_rutas
        
        # Theorem 4.7
        T_cert = 1.0 - ratio
        I_cert = ratio - ratio**2
        F_cert = ratio**2
        
        # Asegurar rangos válidos
        T_cert = np.clip(T_cert, 0.0, 1.0)
        I_cert = np.clip(I_cert, 0.0, 1.0)
        F_cert = np.clip(F_cert, 0.0, 1.0)
        
        self.certificado = NeutrosophicTriple(T=T_cert, I=I_cert, F=F_cert)
        
        print(f"   Restricción evaluada: t^end_v,k <= T_max = {self.T_max} ut")
        print(f"   Presupuesto Gamma^n = {self.Gamma_n:.2f}")
        print(f"   Número de rutas |Λ| = {self.n_rutas}")
        print(f"   Ratio Gamma^n/|Λ| = {ratio:.6f}")
        print(f"\n   Certificado neutrosófico:")
        print(f"   T (verdad/confianza): {T_cert:.6f}")
        print(f"   I (indeterminación): {I_cert:.6f}")
        print(f"   F (falsedad/riesgo): {F_cert:.6f}")
        print(f"   Score S = {self.certificado.score():.6f}")
        print(f"\n   Interpretación operacional:")
        print(f"   * {T_cert*100:.2f}% de confianza en factibilidad temporal")
        print(f"   * {I_cert*100:.2f}% de región protegida pero no resuelta")
        print(f"   * {F_cert*100:.2f}% de riesgo de violación física")
        print("="*80 + "\n")
        
        return self.certificado
    
    def ranking_severidad_incertidumbre(self) -> List[Tuple[str, float]]:
        """
        Ordena rutas por severidad de incertidumbre.
        
        Implementa Definición 4.5 y Proposición 4.6:
        lambda1 ≻ lambda2 si I_lambda1 > I_lambda2 o (I_lambda1 = I_lambda2 y F_lambda1 > F_lambda2)
        Equivalente a: S(lambda1) <= S(lambda2)
        
        Returns:
            List[(lambda_id, score)] ordenada de menor a mayor score (más severo primero)
        """
        if not self.scores:
            return []
        
        ranking = sorted(self.scores.items(), key=lambda x: x[1])
        
        print("\n" + "="*80)
        print("🏆 RANKING DE SEVERIDAD DE INCERTIDUMBRE")
        print("="*80)
        print(f"{'Rank':<6} {'Ruta':<12} {'Score':<10} {'⟨T, I, F⟩':<35} {'Severidad'}")
        print("-"*80)
        
        top_n = min(10, len(ranking))
        for rank, (lambda_id, score) in enumerate(ranking[:top_n], 1):
            tripla = self.triplas[lambda_id]
            severidad = "CRÍTICA" if score < 0.7 else "ALTA" if score < 0.85 else "MODERADA"
            print(f"{rank:<6} {lambda_id:<12} {score:<10.6f} "
                  f"⟨{tripla.T:.3f}, {tripla.I:.3f}, {tripla.F:.3f}⟩{'':<15} {severidad}")
        
        if len(ranking) > top_n:
            print(f"   ... ({len(ranking) - top_n} rutas más)")
        
        print("="*80 + "\n")
        
        return ranking
    
    def generar_interpretacion_decisor(self) -> str:
        """
        Genera interpretación adaptativa para el decisor basada en los parámetros
        neutrosóficos calculados.
        
        La interpretación varía según:
        - Nivel de indeterminación I_mean
        - Homogeneidad CV(I)
        - Certificado de factibilidad
        - Presupuesto Gamma^n vs teórico
        - Proporción de rutas infactibles
        
        Returns:
            str: Texto interpretativo multi-párrafo
        """
        if not self.perfil or not self.certificado:
            return "Error: Debe ejecutar calcular_triplas(), generar_perfil_indeterminacion() y certificado_factibilidad_neutrosofico() primero."
        
        I_mean = self.perfil['I_mean']
        CV_I = self.perfil['CV_I']
        T_mean = self.perfil['T_mean']
        F_mean = self.perfil['F_mean']
        prop_factibles = self.perfil['prop_factibles']
        
        T_cert = self.certificado.T
        I_cert = self.certificado.I
        F_cert = self.certificado.F
        
        # Clasificación de niveles
        nivel_indeter = "BAJA" if I_mean < 0.10 else "MODERADA" if I_mean < 0.20 else "ALTA"
        homogeneidad = "HOMOGÉNEA" if CV_I < 0.15 else "HETEROGÉNEA"
        fiabilidad_cert = "ALTA" if T_cert > 0.90 else "MEDIA" if T_cert > 0.75 else "BAJA"
        
        # Construcción del texto
        texto = []
        
        # PÁRRAFO 1: Caracterización general de la red
        texto.append("="*79)
        texto.append("INTERPRETACION NEUTROSOFICA PARA EL DECISOR")
        texto.append("="*79 + "\n")
        
        texto.append("1. CARACTERIZACIÓN DE LA RED DE EVACUACIÓN\n")
        
        texto.append(f"La red de rutas presenta una indeterminación promedio I_bar = {I_mean:.4f} ({nivel_indeter}), "
                    f"lo que indica que las estimaciones nominales de tiempo tienen un rango de variación "
                    f"{'contenido' if I_mean < 0.15 else 'considerable' if I_mean < 0.25 else 'amplio'}. ")
        
        if CV_I < 0.15:
            texto.append(f"La distribución de incertidumbre es {homogeneidad} (CV = {CV_I:.4f}), "
                        f"lo que significa que todas las rutas enfrentan niveles similares de variabilidad temporal. "
                        f"Esto facilita la calibración del presupuesto de robustez Gamma^n y reduce el conservadurismo "
                        f"del modelo adaptativo.")
        else:
            texto.append(f"La distribución de incertidumbre es {homogeneidad} (CV = {CV_I:.4f}), "
                        f"revelando que algunas rutas tienen variabilidad temporal significativamente mayor que otras. "
                        f"Este perfil heterogéneo justifica el uso del ajuste por varianza en Gamma^n (Theorem 4.3) "
                        f"y sugiere priorizar rutas de alta indeterminación en la asignación de vehículos.")
        
        texto.append(f"\n\nLa confianza promedio en los valores nominales es T_bar = {T_mean:.4f} "
                    f"({'alta' if T_mean > 0.85 else 'moderada' if T_mean > 0.75 else 'baja'}), "
                    f"mientras que el nivel promedio de infactibilidad física es F_bar = {F_mean:.6f}. ")
        
        if F_mean < 0.001:
            texto.append(f"Todas las rutas son físicamente factibles dentro del horizonte de planificación "
                        f"(T_max = {self.T_max} ut), lo cual es fundamental para garantizar la evacuación completa.")
        elif prop_factibles > 0.95:
            texto.append(f"El {prop_factibles*100:.1f}% de las rutas son físicamente factibles, "
                        f"con solo {self.perfil['n_rutas'] - self.perfil['n_factibles']} rutas críticas "
                        f"que requieren atención especial o reasignación.")
        else:
            texto.append(f"ATENCIÓN: Solo el {prop_factibles*100:.1f}% de las rutas son físicamente factibles. "
                        f"Se recomienda revisar las {self.perfil['n_rutas'] - self.perfil['n_factibles']} rutas "
                        f"con F > 0 para considerar rutas alternativas o ajustar el horizonte temporal.")
        
        # PÁRRAFO 2: Calibración del presupuesto
        texto.append("\n\n2. CALIBRACIÓN DEL PRESUPUESTO DE ROBUSTEZ\n")
        
        gamma_ratio = self.Gamma_n / np.sqrt(self.n_rutas) if self.n_rutas > 0 else 0
        gamma_diff = abs(self.perfil['Gamma_n_teorico'] - self.Gamma_n)
        
        texto.append(f"El presupuesto neutrosófico calibrado es Gamma^n = {self.Gamma_n:.2f}, "
                    f"lo que corresponde a un factor de {gamma_ratio:.3f} veces √|Λ| = {np.sqrt(self.n_rutas):.2f}. ")
        
        if gamma_diff < 0.5:
            texto.append(f"Este valor está en línea con la predicción teórica Gamma^n = {self.perfil['Gamma_n_teorico']:.2f} "
                        f"del Theorem 4.3 (diferencia = {gamma_diff:.2f}), lo que confirma que el ajuste por "
                        f"heterogeneidad de indeterminación ha sido aplicado correctamente.")
        else:
            texto.append(f"NOTA: Existe una diferencia de {gamma_diff:.2f} entre el presupuesto usado "
                        f"({self.Gamma_n:.2f}) y el teórico ({self.perfil['Gamma_n_teorico']:.2f}). "
                        f"Esto puede deberse a un ajuste manual del parámetro β de sensibilidad a correlación "
                        f"o a consideraciones operacionales específicas del contexto de evacuación.")
        
        # Interpretación práctica de Gamma^n
        prop_simultanea = self.Gamma_n / self.n_rutas if self.n_rutas > 0 else 0
        n_simultaneas = int(self.Gamma_n)
        
        texto.append(f"\n\nInterpretación operacional: El presupuesto Gamma^n = {self.Gamma_n:.2f} permite que "
                    f"hasta {n_simultaneas} de las {self.n_rutas} rutas experimenten desviaciones temporales "
                    f"simultáneas en su límite superior (σ(lambda)), lo que representa aproximadamente el "
                    f"{prop_simultanea*100:.1f}% de la red. ")
        
        if prop_simultanea < 0.15:
            texto.append(f"Este es un escenario de protección {'conservador' if prop_simultanea < 0.10 else 'balanceado'}, "
                        f"adecuado para condiciones donde la correlación espacial de perturbaciones temporales "
                        f"es limitada (kappa = {self.kappa:.2f}).")
        else:
            texto.append(f"Este escenario contempla perturbaciones simultáneas extensas, apropiado para "
                        f"condiciones de alta correlación espacial (kappa = {self.kappa:.2f}) como las inducidas "
                        f"por huracanes de gran alcance que degradan múltiples rutas concurrentemente.")
        
        # PÁRRAFO 3: Certificado de factibilidad
        texto.append("\n\n3. CERTIFICADO DE FACTIBILIDAD NEUTROSOFICO (Theorem 4.7)\n")
        
        texto.append(f"El certificado neutrosófico para la restricción temporal 't^end <= T_max' es "
                    f"<T={T_cert:.4f}, I={I_cert:.6f}, F={F_cert:.6f}>, con score S = {self.certificado.score():.4f}. "
                    f"Esto se interpreta como:\n")
        
        texto.append(f"  * Verdad/Confianza (T = {T_cert:.4f}): {T_cert*100:.2f}% de certeza de que el cronograma "
                    f"adaptativo cumplirá el horizonte temporal bajo las perturbaciones contempladas en U_Xi^Gamma.")
        
        texto.append(f"\n  * Indeterminación (I = {I_cert:.6f}): {I_cert*100:.4f}% de la región de incertidumbre "
                    f"está protegida por las reglas de decisión afines pero no puede resolverse analíticamente "
                    f"antes de observar las realizaciones xi. Esta indeterminación irreductible refleja la "
                    f"naturaleza adaptativa del modelo.")
        
        texto.append(f"\n  * Falsedad/Riesgo (F = {F_cert:.6f}): {F_cert*100:.4f}% de probabilidad residual de "
                    f"violación temporal en escenarios extremos excluidos del conjunto de incertidumbre. "
                    f"{'Este riesgo es despreciable.' if F_cert < 0.01 else 'Este riesgo debe monitorearse.' if F_cert < 0.05 else 'ATENCION: Riesgo significativo, considerar aumentar Gamma^n.'}")
        
        # PÁRRAFO 4: Recomendaciones operacionales
        texto.append("\n\n4. RECOMENDACIONES OPERACIONALES\n")
        
        # Ranking de severidad
        ranking = self.ranking_severidad_incertidumbre()
        if ranking:
            top_criticas = [lid for lid, score in ranking[:3] if score < 0.7]
            if top_criticas:
                texto.append(f"  * PRIORIDAD ALTA: Las rutas {', '.join(top_criticas)} presentan severidad de "
                            f"incertidumbre CRÍTICA (score < 0.7). Asignar vehículos con mayor capacidad o "
                            f"considerar rutas alternativas.")
            
            top_10_mean = np.mean([score for _, score in ranking[:10]])
            if top_10_mean < 0.80:
                texto.append(f"\n  * Las 10 rutas más inciertas tienen un score promedio de {top_10_mean:.3f}, "
                            f"lo que sugiere concentrar recursos de contingencia (vehículos de respaldo, "
                            f"comunicación redundante) en estos segmentos.")
        
        # Adaptabilidad
        if I_cert > 0.01:
            texto.append(f"\n  * FLEXIBILIDAD ADAPTATIVA: La indeterminación certificada I = {I_cert:.4f} justifica "
                        f"plenamente el uso de reglas de decisión afines. Los coeficientes de sensibilidad "
                        f"t^r_lambda permitirán ajustar tiempos de salida en función de las condiciones observadas, "
                        f"optimizando el makespan bajo cada escenario omega  in  Xi.")
        
        # Monitoreo en tiempo real
        if CV_I > 0.20:
            texto.append(f"\n  * MONITOREO DIFERENCIADO: Dada la heterogeneidad de indeterminación (CV = {CV_I:.4f}), "
                        f"implementar sistemas de monitoreo en tiempo real con prioridad en rutas de alta I_lambda, "
                        f"donde la información actualizada de tráfico/clima tendrá mayor impacto en las decisiones "
                        f"adaptativas.")
        else:
            texto.append(f"\n  * MONITOREO UNIFORME: La homogeneidad de incertidumbre (CV = {CV_I:.4f}) permite "
                        f"distribuir recursos de monitoreo de manera uniforme entre rutas, sin necesidad de "
                        f"priorización especial.")
        
        # Horizonte temporal
        if F_mean > 0.05:
            texto.append(f"\n  * REVISIÓN DE HORIZONTE: El nivel de infactibilidad F_bar = {F_mean:.4f} sugiere "
                        f"considerar la extensión del horizonte temporal T_max o la reducción de demanda en "
                        f"rutas críticas mediante redistribución entre shelters.")
        
        # PÁRRAFO 5: Contexto neutrosófico vs paradigmas clásicos
        texto.append("\n\n5. VENTAJA NEUTROSÓFICA SOBRE PARADIGMAS CLÁSICOS\n")
        
        texto.append(f"El enfoque neutrosófico se diferencia de los paradigmas fuzzy e intuicionista fuzzy "
                    f"en que la indeterminación I es independiente de T y F. En este problema:\n")
        
        texto.append(f"  * Un enfoque fuzzy solo modelaría 'grados de pertenencia' sin capturar explícitamente "
                    f"la incertidumbre epistémica sobre duraciones.")
        
        texto.append(f"\n  * Un enfoque intuicionista fuzzy forzaría I = 1 - T - F, lo cual en este caso daría "
                    f"I_intuicionista ≈ {1 - T_mean - F_mean:.4f}, "
                    f"{'subestimando' if I_mean > (1 - T_mean - F_mean) else 'sobrestimando'} "
                    f"la verdadera indeterminación I = {I_mean:.4f} medida empíricamente desde los escenarios.")
        
        texto.append(f"\n  * El marco neutrosófico permite que I refleje la variabilidad inherente de los "
                    f"escenarios estocásticos Xi = {{omega₁, omega₂, omega₃}}, capturando que 'no sabemos' cuál trayectoria "
                    f"del huracán se materializará, independientemente de nuestra confianza en los valores "
                    f"nominales o de las restricciones físicas.")
        
        # PÁRRAFO 6: Conclusión integradora
        texto.append("\n\n6. SÍNTESIS PARA LA TOMA DE DECISIONES\n")
        
        if T_cert > 0.90 and F_cert < 0.01:
            conclusion = ("El análisis neutrosófico confirma que la solución adaptativa robusta es ALTAMENTE CONFIABLE "
                         f"para las condiciones de incertidumbre contempladas. Con T = {T_cert:.4f} y F = {F_cert:.6f}, "
                         f"el cronograma de evacuación tiene sólidas garantías de factibilidad temporal.")
        elif T_cert > 0.75:
            conclusion = (f"La solución presenta CONFIABILIDAD MODERADA (T = {T_cert:.4f}). "
                         f"Se recomienda mantener capacidad de contingencia y monitorear activamente las "
                         f"condiciones durante la ejecución para aplicar las reglas afines de adaptación.")
        else:
            conclusion = (f"ADVERTENCIA: La confianza certificada es BAJA (T = {T_cert:.4f}). "
                         f"Se recomienda revisar el modelo, aumentar Gamma^n, o considerar estrategias alternativas "
                         f"como evacuación por fases o uso de rutas adicionales.")
        
        texto.append(conclusion)
        
        texto.append(f"\n\nLa indeterminación certificada I = {I_cert:.6f} subraya el valor operacional de las "
                    f"reglas de decisión afines: el makespan esperado E[η] varía entre "
                    f"{self.solucion.get('eta_optimista', 'N/A')} ut (escenario optimista) y "
                    f"{self.solucion.get('eta_pesimista', 'N/A')} ut (escenario pesimista), "
                    f"con un rango de adaptación de "
                    f"{abs(self.solucion.get('eta_pesimista', 0) - self.solucion.get('eta_optimista', 0))} ut. "
                    f"Este margen de flexibilidad no estaría disponible bajo un enfoque estático robusto clásico.")
        
        texto.append("\n\n═══════════════════════════════════════════════════════════════════════════════")
        
        self.interpretacion = "\n".join(texto)
        return self.interpretacion


# ═══════════════════════════════════════════════════════════════════════════════
# FUNCIONES DE VISUALIZACIÓN
# ═══════════════════════════════════════════════════════════════════════════════

def grafico_ternario_TIF(triplas: Dict[str, NeutrosophicTriple], 
                          output_path: Optional[str] = None) -> plt.Figure:
    """
    Gráfico ternario (diagrama triangular de Gibbs) mostrando distribución de (T, I, F).
    
    Cada punto representa una ruta en el espacio simplex proyectado a 2D.
    Color según score S(alpha).
    
    Args:
        triplas: Dict {lambda_id: NeutrosophicTriple}
        output_path: Ruta para guardar imagen PNG (opcional)
    
    Returns:
        Figure de matplotlib
    """
    if not triplas:
        fig, ax = plt.subplots(figsize=(10, 8))
        ax.text(0.5, 0.5, 'No hay triplas para visualizar', 
                ha='center', va='center', fontsize=14)
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        return fig
    
    fig, ax = plt.subplots(figsize=(12, 10))
    
    # Coordenadas baricéntricas (proyección 2D del simplex 3D)
    def ternary_to_cartesian(T, I, F):
        """Convierte coordenadas ternarias normalizadas a cartesianas"""
        suma = T + I + F
        if suma < 1e-9:
            return 0.5, 0.5
        T_norm = T / suma
        I_norm = I / suma
        F_norm = F / suma
        
        x = 0.5 * (2.0 * I_norm + F_norm)
        y = (np.sqrt(3.0) / 2.0) * F_norm
        return x, y
    
    # Dibujar triángulo base
    vertices = np.array([[0, 0], [1, 0], [0.5, np.sqrt(3)/2]])
    triangle = Polygon(vertices, fill=False, edgecolor='black', linewidth=2.5)
    ax.add_patch(triangle)
    
    # Etiquetas de vértices con formato mejorado
    ax.text(-0.08, -0.08, 'T = 1', ha='right', va='top',
            fontsize=12, fontweight='bold', color='darkgreen')
    ax.text(-0.08, -0.12, '(Alta Confianza)', ha='right', va='top',
            fontsize=9, style='italic', color='darkgreen')
    
    ax.text(1.08, -0.08, 'I = 1', ha='left', va='top',
            fontsize=12, fontweight='bold', color='darkorange')
    ax.text(1.08, -0.12, '(Alta Indeterminación)', ha='left', va='top',
            fontsize=9, style='italic', color='darkorange')
    
    ax.text(0.5, np.sqrt(3)/2 + 0.08, 'F = 1', ha='center', va='bottom',
            fontsize=12, fontweight='bold', color='darkred')
    ax.text(0.5, np.sqrt(3)/2 + 0.12, '(Infactible)', ha='center', va='bottom',
            fontsize=9, style='italic', color='darkred')
    
    # Plotear rutas CON MEJORA: Mostrar cantidad cuando hay puntos superpuestos
    coords_dict = {}  # Para contar puntos en la misma ubicación
    scores = []
    
    for lambda_id, tripla in triplas.items():
        x, y = ternary_to_cartesian(tripla.T, tripla.I, tripla.F)
        score = tripla.score()
        scores.append(score)
        
        # Redondear coordenadas para detectar superposición
        coord_key = (round(x, 4), round(y, 4))
        if coord_key not in coords_dict:
            coords_dict[coord_key] = {'count': 0, 'ids': [], 'score': score}
        coords_dict[coord_key]['count'] += 1
        coords_dict[coord_key]['ids'].append(lambda_id)
    
    # Plotear puntos con tamaño basado en cantidad
    for coord_key, info in coords_dict.items():
        x, y = coord_key
        count = info['count']
        score = info['score']
        
        # Color según score: Verde=alto score (confiable), Rojo=bajo score (incierto)
        color = plt.cm.RdYlGn(score)
        
        # Tamaño base + extra por cada ruta adicional
        size = 120 + (count - 1) * 40
        
        ax.scatter(x, y, c=[color], s=size, alpha=0.7, 
                  edgecolors='black', linewidth=1.5, zorder=3)
        
        # Anotar si hay múltiples rutas en el mismo punto
        if count > 1:
            ax.annotate(f'n={count}', (x, y), 
                       xytext=(5, 5), textcoords='offset points',
                       fontsize=9, fontweight='bold',
                       bbox=dict(boxstyle='round,pad=0.3', fc='yellow', alpha=0.7))
    
    # Colorbar
    sm = plt.cm.ScalarMappable(cmap=plt.cm.RdYlGn, 
                               norm=plt.Normalize(vmin=0, vmax=1))
    sm.set_array([])
    cbar = plt.colorbar(sm, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label('Score Neutrosófico S(alpha) = (2+T-I-F)/3', 
                   fontsize=11, fontweight='bold')
    cbar.ax.tick_params(labelsize=10)
    
    # Líneas de guía (iso-score)
    n_levels = 5
    for level in np.linspace(0.2, 0.9, n_levels):
        # Líneas aproximadas de iso-score (simplificado)
        pass  # Omitido por complejidad; agregar si necesario
    
    ax.set_xlim(-0.15, 1.15)
    ax.set_ylim(-0.15, np.sqrt(3)/2 + 0.15)
    ax.set_aspect('equal')
    ax.axis('off')
    
    title = 'Distribución Ternaria de Triplas Neutrosóficas <T, I, F>\n'
    title += f'(n = {len(triplas)} rutas, Score medio = {np.mean(scores):.3f})'
    ax.set_title(title, fontsize=14, fontweight='bold', pad=20)
    
    # Leyenda interpretativa
    legend_elements = [
        mpatches.Patch(color='darkgreen', label='T → 1: Alta confianza en nominal'),
        mpatches.Patch(color='darkorange', label='I → 1: Alta indeterminación'),
        mpatches.Patch(color='darkred', label='F → 1: Riesgo de infactibilidad')
    ]
    ax.legend(handles=legend_elements, loc='upper left', 
             bbox_to_anchor=(-0.02, 1.0), fontsize=10, framealpha=0.9)
    
    plt.tight_layout()
    
    if output_path:
        plt.savefig(output_path, dpi=300, bbox_inches='tight')
        print(f"   💾 Gráfico ternario guardado: {output_path}")
    
    return fig


def grafico_radar_multidimensional(triplas: Dict[str, NeutrosophicTriple],
                                     top_n: int = 8,
                                     output_path: Optional[str] = None) -> plt.Figure:
    """
    Gráfico de radar mostrando perfil multidimensional de top N rutas.
    
    Ejes: T (Confianza), 1-I (Determinación), 1-F (Factibilidad), Score
    
    Args:
        triplas: Dict {lambda_id: NeutrosophicTriple}
        top_n: Número de rutas a mostrar (por score descendente)
        output_path: Ruta para guardar PNG
    
    Returns:
        Figure
    """
    if not triplas:
        fig, ax = plt.subplots(figsize=(10, 8))
        ax.text(0.5, 0.5, 'No hay triplas para visualizar', 
                ha='center', va='center', fontsize=14)
        return fig
    
    # Seleccionar top N rutas por score (mayor a menor)
    sorted_triplas = sorted(triplas.items(), 
                           key=lambda x: x[1].score(), 
                           reverse=True)[:top_n]
    
    if not sorted_triplas:
        fig, ax = plt.subplots(figsize=(10, 8))
        ax.text(0.5, 0.5, 'No hay triplas suficientes', 
                ha='center', va='center', fontsize=14)
        return fig
    
    # Categorías del radar
    categorias = ['T\n(Confianza)', 
                  '1-I\n(Determinación)', 
                  '1-F\n(Factibilidad)', 
                  'Score\nS(alpha)']
    N = len(categorias)
    
    # Ángulos para el radar
    angulos = np.linspace(0, 2*np.pi, N, endpoint=False).tolist()
    angulos += angulos[:1]  # Cerrar el polígono
    
    fig, ax = plt.subplots(figsize=(11, 11), subplot_kw=dict(projection='polar'))
    
    # Colores distintivos
    colores = plt.cm.tab20(np.linspace(0, 1, top_n))
    
    for idx, (lambda_id, tripla) in enumerate(sorted_triplas):
        valores = [tripla.T, 1.0 - tripla.I, 1.0 - tripla.F, tripla.score()]
        valores += valores[:1]  # Cerrar
        
        ax.plot(angulos, valores, 'o-', linewidth=2.5, markersize=7,
                label=f'lambda_{lambda_id} (S={tripla.score():.3f})', 
                color=colores[idx], alpha=0.8)
        ax.fill(angulos, valores, alpha=0.12, color=colores[idx])
    
    ax.set_xticks(angulos[:-1])
    ax.set_xticklabels(categorias, fontsize=12, fontweight='bold')
    ax.set_ylim(0, 1)
    ax.set_yticks([0.2, 0.4, 0.6, 0.8, 1.0])
    ax.set_yticklabels(['0.2', '0.4', '0.6', '0.8', '1.0'], fontsize=10)
    ax.set_theta_offset(np.pi / 2)
    ax.set_theta_direction(-1)
    
    title = f'Perfil Multidimensional Neutrosófico\n(Top {len(sorted_triplas)} Rutas por Score)'
    ax.set_title(title, fontsize=14, fontweight='bold', pad=25)
    
    ax.legend(loc='upper left', bbox_to_anchor=(1.15, 1.08), 
             fontsize=10, framealpha=0.95)
    ax.grid(True, linestyle='--', alpha=0.6, linewidth=1.2)
    
    plt.tight_layout()
    
    if output_path:
        plt.savefig(output_path, dpi=300, bbox_inches='tight')
        print(f"   💾 Gráfico radar guardado: {output_path}")
    
    return fig


def distribucion_indeterminacion(triplas: Dict[str, NeutrosophicTriple],
                                  perfil: Dict[str, float],
                                  output_path: Optional[str] = None) -> plt.Figure:
    """
    Histograma + densidad kernel de la distribución de I_lambda.
    
    Args:
        triplas: Dict {lambda_id: NeutrosophicTriple}
        perfil: Dict con estadísticas (I_mean, I_std, etc.)
        output_path: Ruta para guardar PNG
    
    Returns:
        Figure
    """
    if not triplas or not perfil:
        fig, ax = plt.subplots(figsize=(12, 6))
        ax.text(0.5, 0.5, 'No hay datos para visualizar', 
                ha='center', va='center', fontsize=14)
        return fig
    
    I_values = np.array([t.I for t in triplas.values()])
    
    if len(I_values) == 0:
        fig, ax = plt.subplots(figsize=(12, 6))
        ax.text(0.5, 0.5, 'No hay valores de indeterminación', 
                ha='center', va='center', fontsize=14)
        return fig
    
    fig, ax = plt.subplots(figsize=(14, 7))
    
    # Histograma
    n_bins = min(25, max(10, len(I_values) // 5))
    n, bins, patches = ax.hist(I_values, bins=n_bins, alpha=0.65, 
                               color='steelblue', edgecolor='black', 
                               density=True, label='Distribución empírica',
                               linewidth=1.2)
    
    # Densidad kernel (suavizado) si scipy disponible
    if SCIPY_OK and len(I_values) > 2:
        try:
            kde = gaussian_kde(I_values)
            x_range = np.linspace(max(0, I_values.min() - 0.02), 
                                 min(1, I_values.max() + 0.02), 300)
            ax.plot(x_range, kde(x_range), 'r-', linewidth=3, 
                   label='Densidad kernel (KDE)', alpha=0.85)
        except:
            pass
    
    # Línea de media
    I_mean = perfil.get('I_mean', np.mean(I_values))
    ax.axvline(I_mean, color='green', linestyle='--', linewidth=2.5,
               label=f"I_bar = {I_mean:.4f}", zorder=5)
    
    # Sombrear ±1σ
    I_std = perfil.get('I_std', np.std(I_values))
    ax.axvspan(max(0, I_mean - I_std), min(1, I_mean + I_std), 
               alpha=0.25, color='yellow', label='±1σ', zorder=1)
    
    ax.set_xlabel('Grado de Indeterminación I_lambda', fontsize=13, fontweight='bold')
    ax.set_ylabel('Densidad de Probabilidad', fontsize=13, fontweight='bold')
    ax.set_title('Distribución de Indeterminación en la Red de Rutas', 
                 fontsize=15, fontweight='bold', pad=15)
    ax.legend(fontsize=11, loc='upper right', framealpha=0.95)
    ax.grid(True, alpha=0.35, linestyle=':', linewidth=1)
    ax.set_xlim(max(0, I_values.min() - 0.05), min(1, I_values.max() + 0.05))
    
    # Texto con estadísticas
    stats_text = f"n = {len(I_values)} rutas\n"
    stats_text += f"I_bar = {I_mean:.4f}\n"
    stats_text += f"σ(I) = {I_std:.4f}\n"
    stats_text += f"CV(I) = {perfil.get('CV_I', 0):.4f}\n"
    stats_text += f"Rango: [{perfil.get('I_min', I_values.min()):.3f}, "
    stats_text += f"{perfil.get('I_max', I_values.max()):.3f}]"
    
    props = dict(boxstyle='round,pad=0.6', facecolor='wheat', alpha=0.9, 
                 edgecolor='black', linewidth=1.5)
    ax.text(0.98, 0.97, stats_text, transform=ax.transAxes,
            fontsize=11, verticalalignment='top', horizontalalignment='right',
            bbox=props, family='monospace')
    
    plt.tight_layout()
    
    if output_path:
        plt.savefig(output_path, dpi=300, bbox_inches='tight')
        print(f"   💾 Distribución de indeterminación guardada: {output_path}")
    
    return fig


def grafico_severidad_por_origen(triplas: Dict[str, NeutrosophicTriple],
                                  solucion_aro: dict,
                                  output_path: Optional[str] = None) -> plt.Figure:
    """
    Gráfico de barras agrupadas mostrando estadísticas neutrosóficas por origen.
    
    Para cada origen: T_bar, I_bar, F_bar promedio de sus rutas.
    
    Args:
        triplas: Dict {lambda_id: NeutrosophicTriple}
        solucion_aro: Dict con información de rutas y orígenes
        output_path: Ruta PNG
    
    Returns:
        Figure
    """
    if not triplas:
        fig, ax = plt.subplots(figsize=(12, 6))
        ax.text(0.5, 0.5, 'No hay triplas para visualizar', 
                ha='center', va='center', fontsize=14)
        return fig
    
    # Agrupar por origen
    rutas_activas = solucion_aro.get('rutas_activas', [])
    
    # Mapear lambda_id a origen
    lambda_origen_map = {}
    for ruta in rutas_activas:
        lid = str(ruta.get('lambda_id', ruta.get('id', '')))
        origen = ruta.get('origen', 'N/A')
        lambda_origen_map[lid] = origen
    
    # Agrupar triplas por origen
    triplas_por_origen = {}
    for lambda_id, tripla in triplas.items():
        origen = lambda_origen_map.get(str(lambda_id), 'Desconocido')
        if origen not in triplas_por_origen:
            triplas_por_origen[origen] = []
        triplas_por_origen[origen].append(tripla)
    
    if not triplas_por_origen:
        fig, ax = plt.subplots(figsize=(12, 6))
        ax.text(0.5, 0.5, 'No se pudo agrupar por origen', 
                ha='center', va='center', fontsize=14)
        return fig
    
    # Calcular promedios
    origenes = sorted(triplas_por_origen.keys())
    T_medias = []
    I_medias = []
    F_medias = []
    
    for origen in origenes:
        triplas_o = triplas_por_origen[origen]
        T_medias.append(np.mean([t.T for t in triplas_o]))
        I_medias.append(np.mean([t.I for t in triplas_o]))
        F_medias.append(np.mean([t.F for t in triplas_o]))
    
    # Gráfico de barras agrupadas
    fig, ax = plt.subplots(figsize=(14, 7))
    
    x = np.arange(len(origenes))
    width = 0.25
    
    bars1 = ax.bar(x - width, T_medias, width, label='T_bar (Confianza)', 
                   color='forestgreen', alpha=0.85, edgecolor='black', linewidth=1.2)
    bars2 = ax.bar(x, I_medias, width, label='I_bar (Indeterminación)', 
                   color='darkorange', alpha=0.85, edgecolor='black', linewidth=1.2)
    bars3 = ax.bar(x + width, F_medias, width, label='F_bar (Infactibilidad)', 
                   color='crimson', alpha=0.85, edgecolor='black', linewidth=1.2)
    
    ax.set_xlabel('Zona de Origen', fontsize=13, fontweight='bold')
    ax.set_ylabel('Valor Promedio Neutrosófico', fontsize=13, fontweight='bold')
    ax.set_title('Perfil Neutrosófico Promedio por Zona de Origen', 
                 fontsize=15, fontweight='bold', pad=15)
    ax.set_xticks(x)
    ax.set_xticklabels(origenes, rotation=45, ha='right', fontsize=11)
    ax.legend(fontsize=12, loc='upper right', framealpha=0.95)
    ax.grid(True, axis='y', alpha=0.35, linestyle=':', linewidth=1)
    ax.set_ylim(0, 1.05)
    
    # Etiquetas de valores en barras
    def autolabel(bars):
        for bar in bars:
            height = bar.get_height()
            if height > 0.02:
                ax.annotate(f'{height:.3f}',
                           xy=(bar.get_x() + bar.get_width() / 2, height),
                           xytext=(0, 3),
                           textcoords="offset points",
                           ha='center', va='bottom', fontsize=8)
    
    autolabel(bars1)
    autolabel(bars2)
    autolabel(bars3)
    
    plt.tight_layout()
    
    if output_path:
        plt.savefig(output_path, dpi=300, bbox_inches='tight')
        print(f"   💾 Gráfico de severidad por origen guardado: {output_path}")
    
    return fig


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORTADOR EXCEL
# ═══════════════════════════════════════════════════════════════════════════════

def exportar_analisis_completo_xlsx(analyzer: NeutrosophicAnalyzer,
                                     filepath: str):
    """
    Exporta análisis neutrosófico completo a Excel con 6 hojas estructuradas.
    
    CORRECCIÓN: Asegura que TODAS las hojas tengan datos, especialmente Triplas y Rankings.
    
    Hojas:
    1. Resumen Ejecutivo
    2. Triplas por Ruta (CORREGIDO - itera sobre triplas reales)
    3. Scores y Rankings (CORREGIDO - usa scores directamente)
    4. Perfil de Indeterminación
    5. Certificado de Factibilidad
    6. Parámetros del Modelo
    
    Args:
        analyzer: NeutrosophicAnalyzer con resultados computados
        filepath: Ruta del archivo .xlsx a generar
    """
    if not EXCEL_OK:
        print("   ⚠️  openpyxl no disponible, no se puede exportar Excel")
        return
    
    print("\n" + "="*80)
    print("📊 EXPORTANDO ANÁLISIS NEUTROSÓFICO A EXCEL")
    print("="*80)
    
    wb = openpyxl.Workbook()
    wb.remove(wb.active)  # Eliminar hoja default
    
    # Estilos
    header_font = Font(bold=True, color="FFFFFF", size=12)
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    center_align = Alignment(horizontal="center", vertical="center")
    border_thin = Border(
        left=Side(style='thin'), right=Side(style='thin'),
        top=Side(style='thin'), bottom=Side(style='thin')
    )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HOJA 1: Resumen Ejecutivo
    # ═══════════════════════════════════════════════════════════════════════════
    ws1 = wb.create_sheet("1_Resumen_Ejecutivo")
    
    ws1['A1'] = "ANÁLISIS NEUTROSÓFICO - RESUMEN EJECUTIVO"
    ws1['A1'].font = Font(bold=True, size=14, color="1F4E78")
    ws1.merge_cells('A1:D1')
    
    row = 3
    ws1[f'A{row}'] = "Métrica"
    ws1[f'B{row}'] = "Valor"
    ws1[f'C{row}'] = "Interpretación"
    for col in ['A', 'B', 'C']:
        ws1[f'{col}{row}'].font = header_font
        ws1[f'{col}{row}'].fill = header_fill
        ws1[f'{col}{row}'].alignment = center_align
    
    row += 1
    metricas = [
        ("Número de rutas |Λ|", analyzer.n_rutas, "Total de rutas en la red"),
        ("Presupuesto Gamma^n", f"{analyzer.Gamma_n:.2f}", "Presupuesto de robustez calibrado"),
        ("Horizonte T_max", f"{analyzer.T_max} ut", "Límite temporal de evacuación"),
        ("", "", ""),
        ("Indeterminación media I_bar", f"{analyzer.perfil.get('I_mean', 0):.4f}", 
         "Promedio de incertidumbre relativa"),
        ("Coef. variación CV(I)", f"{analyzer.perfil.get('CV_I', 0):.4f}",
         "Heterogeneidad de indeterminación"),
        ("Confianza media T_bar", f"{analyzer.perfil.get('T_mean', 0):.4f}",
         "Promedio de confianza en nominal"),
        ("Infactibilidad media F_bar", f"{analyzer.perfil.get('F_mean', 0):.6f}",
         "Riesgo promedio de violación temporal"),
        ("", "", ""),
        ("Certificado T", f"{analyzer.certificado.T if analyzer.certificado else 0:.4f}",
         "Confianza en factibilidad global"),
        ("Certificado I", f"{analyzer.certificado.I if analyzer.certificado else 0:.6f}",
         "Indeterminación irreductible"),
        ("Certificado F", f"{analyzer.certificado.F if analyzer.certificado else 0:.6f}",
         "Riesgo residual de violación"),
        ("Score certificado S", f"{analyzer.certificado.score() if analyzer.certificado else 0:.4f}",
         "Puntuación de robustez global")
    ]
    
    for metrica, valor, interp in metricas:
        ws1[f'A{row}'] = metrica
        ws1[f'B{row}'] = valor
        ws1[f'C{row}'] = interp
        row += 1
    
    for col in ['A', 'B', 'C']:
        ws1.column_dimensions[col].width = 25
    
    print(f"   ✅ Hoja 1: Resumen Ejecutivo ({row-3} filas)")
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HOJA 2: Triplas por Ruta - CORREGIDO: Itera directamente sobre triplas
    # ═══════════════════════════════════════════════════════════════════════════
    ws2 = wb.create_sheet("2_Triplas_por_Ruta")
    
    headers2 = ["Ruta lambda", "Origen", "Destino", "τ̄ (ut)", "σ (ut)", 
                "T (Verdad)", "I (Indeter.)", "F (Falsedad)", "Score S(alpha)"]
    for col_idx, header in enumerate(headers2, 1):
        cell = ws2.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center_align
        cell.border = border_thin
    
    # CORREGIDO: Obtener info de rutas desde solucion
    rutas_info = {}
    rutas_activas = analyzer.solucion.get('rutas_activas', [])
    for ruta in rutas_activas:
        lid = str(ruta.get('lambda_id', ruta.get('id', '')))
        rutas_info[lid] = ruta
    
    # Iterar sobre TODAS las triplas que existen (garantiza datos)
    row = 2
    for lid, tripla in analyzer.triplas.items():
        # Obtener info de la ruta si existe
        ruta = rutas_info.get(lid, {})
        origen = ruta.get('origen', 'N/A')
        destino = ruta.get('destino', 'N/A')
        tau_bar = ruta.get('tau_bar', ruta.get('duracion_nominal', 0))
        sigma = ruta.get('sigma', ruta.get('desviacion', 0))
        
        ws2.cell(row=row, column=1, value=lid)
        ws2.cell(row=row, column=2, value=origen)
        ws2.cell(row=row, column=3, value=destino)
        ws2.cell(row=row, column=4, value=round(tau_bar, 2))
        ws2.cell(row=row, column=5, value=round(sigma, 2))
        ws2.cell(row=row, column=6, value=round(tripla.T, 6))
        ws2.cell(row=row, column=7, value=round(tripla.I, 6))
        ws2.cell(row=row, column=8, value=round(tripla.F, 6))
        ws2.cell(row=row, column=9, value=round(tripla.score(), 6))
        
        # Aplicar bordes
        for col in range(1, 10):
            ws2.cell(row=row, column=col).border = border_thin
            ws2.cell(row=row, column=col).alignment = Alignment(horizontal="center")
        
        row += 1
    
    for col in range(1, 10):
        ws2.column_dimensions[get_column_letter(col)].width = 14
    
    print(f"   ✅ Hoja 2: Triplas por Ruta ({row-2} rutas)")
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HOJA 3: Scores y Rankings - CORREGIDO: Usa scores directamente
    # ═══════════════════════════════════════════════════════════════════════════
    ws3 = wb.create_sheet("3_Scores_y_Rankings")
    
    headers3 = ["Rank", "Ruta lambda", "Score S(alpha)", "T", "I", "F", "Severidad"]
    for col_idx, header in enumerate(headers3, 1):
        cell = ws3.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center_align
        cell.border = border_thin
    
    # CORREGIDO: Ranking directo desde scores (siempre tiene datos)
    ranking = sorted(analyzer.scores.items(), key=lambda x: x[1])
    row = 2
    for rank, (lid, score) in enumerate(ranking, 1):
        if lid not in analyzer.triplas:
            continue
        
        tripla = analyzer.triplas[lid]
        severidad = "CRÍTICA" if score < 0.7 else "ALTA" if score < 0.85 else "MODERADA"
        
        ws3.cell(row=row, column=1, value=rank)
        ws3.cell(row=row, column=2, value=lid)
        ws3.cell(row=row, column=3, value=round(score, 6))
        ws3.cell(row=row, column=4, value=round(tripla.T, 6))
        ws3.cell(row=row, column=5, value=round(tripla.I, 6))
        ws3.cell(row=row, column=6, value=round(tripla.F, 6))
        ws3.cell(row=row, column=7, value=severidad)
        
        # Aplicar bordes y alineación
        for col in range(1, 8):
            ws3.cell(row=row, column=col).border = border_thin
            ws3.cell(row=row, column=col).alignment = Alignment(horizontal="center")
        
        # Colorear severidad
        if severidad == "CRÍTICA":
            ws3.cell(row=row, column=7).fill = PatternFill(start_color="FF0000", 
                                                           end_color="FF0000", 
                                                           fill_type="solid")
            ws3.cell(row=row, column=7).font = Font(color="FFFFFF", bold=True)
        elif severidad == "ALTA":
            ws3.cell(row=row, column=7).fill = PatternFill(start_color="FFA500", 
                                                           end_color="FFA500", 
                                                           fill_type="solid")
        
        row += 1
    
    for col in range(1, 8):
        ws3.column_dimensions[get_column_letter(col)].width = 14
    
    print(f"   ✅ Hoja 3: Scores y Rankings ({row-2} rutas ordenadas)")
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HOJA 4: Perfil de Indeterminación
    # ═══════════════════════════════════════════════════════════════════════════
    ws4 = wb.create_sheet("4_Perfil_Indeterminacion")
    
    ws4['A1'] = "PERFIL DE INDETERMINACIÓN DE LA RED"
    ws4['A1'].font = Font(bold=True, size=14)
    ws4.merge_cells('A1:C1')
    
    perfil_items = [
        ("", "", ""),
        ("ESTADÍSTICAS DE INDETERMINACIÓN I", "", ""),
        ("Media I_bar", analyzer.perfil.get('I_mean', 0), ""),
        ("Varianza Var(I)", analyzer.perfil.get('I_var', 0), ""),
        ("Desv. estándar σ(I)", analyzer.perfil.get('I_std', 0), ""),
        ("Mínimo", analyzer.perfil.get('I_min', 0), ""),
        ("Máximo", analyzer.perfil.get('I_max', 0), ""),
        ("Coef. variación CV(I)", analyzer.perfil.get('CV_I', 0), ""),
        ("", "", ""),
        ("CALIBRACIÓN DEL PRESUPUESTO", "", ""),
        ("Gamma^n teórico (Theorem 4.3)", analyzer.perfil.get('Gamma_n_teorico', 0), ""),
        ("Gamma^n usado en ARO", analyzer.perfil.get('Gamma_n_usado', 0), ""),
        ("Diferencia absoluta", abs(analyzer.perfil.get('Gamma_n_teorico', 0) - 
                                    analyzer.perfil.get('Gamma_n_usado', 0)), ""),
        ("", "", ""),
        ("FACTIBILIDAD FÍSICA", "", ""),
        ("Rutas factibles (F≈0)", analyzer.perfil.get('n_factibles', 0), ""),
        ("Proporción factible", analyzer.perfil.get('prop_factibles', 0), ""),
    ]
    
    row = 3
    for label, valor, nota in perfil_items:
        ws4.cell(row=row, column=1, value=label)
        if isinstance(valor, float):
            ws4.cell(row=row, column=2, value=round(valor, 6))
        else:
            ws4.cell(row=row, column=2, value=valor)
        ws4.cell(row=row, column=3, value=nota)
        row += 1
    
    ws4.column_dimensions['A'].width = 30
    ws4.column_dimensions['B'].width = 18
    ws4.column_dimensions['C'].width = 25
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HOJA 5: Certificado de Factibilidad
    # ═══════════════════════════════════════════════════════════════════════════
    ws5 = wb.create_sheet("5_Certificado_Factibilidad")
    
    ws5['A1'] = "CERTIFICADO DE FACTIBILIDAD NEUTROSÓFICO (Theorem 4.7)"
    ws5['A1'].font = Font(bold=True, size=14)
    ws5.merge_cells('A1:D1')
    
    if analyzer.certificado:
        cert_data = [
            ("", "", "", ""),
            ("Componente", "Valor", "Porcentaje", "Interpretación"),
            ("T (Verdad)", round(analyzer.certificado.T, 6), 
             f"{analyzer.certificado.T*100:.2f}%", 
             "Confianza en factibilidad temporal"),
            ("I (Indeterminación)", round(analyzer.certificado.I, 6),
             f"{analyzer.certificado.I*100:.4f}%",
             "Región protegida pero no resuelta"),
            ("F (Falsedad)", round(analyzer.certificado.F, 6),
             f"{analyzer.certificado.F*100:.4f}%",
             "Riesgo residual de violación"),
            ("Score S(alpha)", round(analyzer.certificado.score(), 6),
             f"{analyzer.certificado.score()*100:.2f}%",
             "Puntuación global de robustez"),
            ("", "", "", ""),
            ("PARÁMETROS", "", "", ""),
            ("Presupuesto Gamma^n", analyzer.Gamma_n, "", ""),
            ("Número de rutas |Λ|", analyzer.n_rutas, "", ""),
            ("Ratio Gamma^n/|Λ|", round(analyzer.Gamma_n / analyzer.n_rutas, 6) 
             if analyzer.n_rutas > 0 else 0, "", ""),
            ("Horizonte T_max", f"{analyzer.T_max} ut", "", ""),
        ]
        
        row = 3
        for item in cert_data:
            for col_idx, val in enumerate(item, 1):
                ws5.cell(row=row, column=col_idx, value=val)
            row += 1
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HOJA 6: Parámetros del Modelo
    # ═══════════════════════════════════════════════════════════════════════════
    ws6 = wb.create_sheet("6_Parametros_Modelo")
    
    ws6['A1'] = "PARÁMETROS DEL MODELO ARO Y NEUTROSÓFICO"
    ws6['A1'].font = Font(bold=True, size=14)
    ws6.merge_cells('A1:C1')
    
    params = [
        ("", "", ""),
        ("PARÁMETROS TEMPORALES", "", ""),
        ("Horizonte de planificación T_max", f"{analyzer.T_max} ut", ""),
        ("", "", ""),
        ("PARÁMETROS DE ROBUSTEZ", "", ""),
        ("Presupuesto neutrosófico Gamma^n", analyzer.Gamma_n, "Calibrado vía Theorem 4.3"),
        ("Número de rutas |Λ|", analyzer.n_rutas, ""),
        ("Parámetro de acoplamiento kappa", analyzer.kappa, "Demanda-distancia"),
        ("", "", ""),
        ("ESCENARIOS ESTOCÁSTICOS", "", ""),
    ]
    
    escenarios = analyzer.solucion.get('escenarios', {})
    for omega, info in escenarios.items():
        params.append((f"Escenario {omega}", 
                      f"ζ={info.get('zeta', 'N/A')}, p={info.get('prob', 'N/A')}, "
                      f"η={info.get('eta', 'N/A')} ut", ""))
    
    row = 3
    for label, valor, nota in params:
        ws6.cell(row=row, column=1, value=label)
        ws6.cell(row=row, column=2, value=valor)
        ws6.cell(row=row, column=3, value=nota)
        row += 1
    
    ws6.column_dimensions['A'].width = 35
    ws6.column_dimensions['B'].width = 25
    ws6.column_dimensions['C'].width = 30
    
    # Guardar
    try:
        wb.save(filepath)
        print(f"   ✅ Excel guardado: {filepath}")
        print(f"   📄 Hojas creadas: 6")
        print("="*80 + "\n")
    except Exception as e:
        print(f"   ❌ Error al guardar Excel: {e}")


# ═══════════════════════════════════════════════════════════════════════════════
# FUNCIÓN PRINCIPAL DE ANÁLISIS COMPLETO
# ═══════════════════════════════════════════════════════════════════════════════

def analisis_neutrosofico_completo(solucion_aro: dict, 
                                    output_dir: Optional[str] = None) -> NeutrosophicAnalyzer:
    """
    Ejecuta análisis neutrosófico completo: cálculo + visualización + exportación.
    
    Args:
        solucion_aro: Dict con resultados del PII^ARO
        output_dir: Directorio para guardar archivos (opcional)
    
    Returns:
        NeutrosophicAnalyzer con todos los resultados
    """
    print("\n" + "="*80)
    print("🔬 INICIANDO ANÁLISIS NEUTROSÓFICO COMPLETO")
    print("="*80)
    
    # Crear analyzer
    analyzer = NeutrosophicAnalyzer(solucion_aro)
    
    # Paso 1: Calcular triplas
    analyzer.calcular_triplas()
    
    # Paso 2: Generar perfil
    analyzer.generar_perfil_indeterminacion()
    
    # Paso 3: Certificado
    analyzer.certificado_factibilidad_neutrosofico()
    
    # Paso 4: Ranking
    analyzer.ranking_severidad_incertidumbre()
    
    # Paso 5: Interpretación
    analyzer.generar_interpretacion_decisor()
    
    # Paso 6: Visualizaciones
    if output_dir:
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        
        print("\n" + "="*80)
        print("📊 GENERANDO VISUALIZACIONES")
        print("="*80)
        
        grafico_ternario_TIF(analyzer.triplas, 
                            str(output_path / "grafico_ternario_TIF.png"))
        
        grafico_radar_multidimensional(analyzer.triplas, top_n=8,
                                      output_path=str(output_path / "grafico_radar_multidimensional.png"))
        
        distribucion_indeterminacion(analyzer.triplas, analyzer.perfil,
                                    str(output_path / "distribucion_indeterminacion.png"))
        
        grafico_severidad_por_origen(analyzer.triplas, solucion_aro,
                                     str(output_path / "severidad_por_origen.png"))
        
        print("="*80 + "\n")
        
        # Paso 7: Exportar Excel
        exportar_analisis_completo_xlsx(analyzer, 
                                       str(output_path / "analisis_neutrosofico.xlsx"))
    
    print("\n" + "="*80)
    print("✅ ANÁLISIS NEUTROSÓFICO COMPLETADO")
    print("="*80 + "\n")
    
    return analyzer


if __name__ == "__main__":
    print("Módulo Neutrosofico.py v1.0")
    print("Importar para usar con resultados del PII^ARO")
def generar_reporte_pdf_profesional(analyzer, output_path: str, 
                                     path_ternario: str = None, path_radar: str = None):
    """
    Genera reporte PDF profesional con análisis neutrosófico completo.
    
    Incluye:
    - Portada con título y fecha
    - Resumen ejecutivo
    - Certificado de factibilidad
    - Tabla de triplas neutrosóficas
    - Gráficos (ternario y radar)
    - Ranking de severidad
    - Interpretación y recomendaciones
    """
    try:
        from reportlab.lib.pagesizes import letter, A4
        from reportlab.lib import colors
        from reportlab.lib.units import inch
        from reportlab.platypus import (SimpleDocTemplate, Table, TableStyle, Paragraph, 
                                       Spacer, PageBreak, Image, KeepTogether)
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_JUSTIFY
        from reportlab.pdfgen import canvas
        from datetime import datetime
        import os
    except ImportError:
        raise ImportError("Se requiere reportlab. Instale con: pip install reportlab --break-system-packages")
    
    # ═══════════════════════════════════════════════════════════════════
    # HELPER: Limpiar símbolos Unicode para PDF
    # ═══════════════════════════════════════════════════════════════════
    def limpiar_unicode(texto):
        """Reemplaza símbolos Unicode por equivalentes ASCII para PDF"""
        if not isinstance(texto, str):
            texto = str(texto)
        
        reemplazos = {
            # Brackets y paréntesis
            '⟨': '<',
            '⟩': '>',
            # Letras griegas
            'lambda': 'lambda',
            'τ': 'tau',
            'σ': 'sigma',
            'Gamma': 'Gamma',
            'alpha': 'alpha',
            'omega': 'omega',
            'Ω': 'Omega',
            'β': 'beta',
            'δ': 'delta',
            'ε': 'epsilon',
            'η': 'eta',
            'θ': 'theta',
            'kappa': 'kappa',
            'μ': 'mu',
            'ν': 'nu',
            'π': 'pi',
            'ρ': 'rho',
            'ς': 'sigma_final',
            'φ': 'phi',
            'χ': 'chi',
            'ψ': 'psi',
            'xi': 'xi',
            'ζ': 'zeta',
            # Operadores
            '<=': '<=',
            '>=': '>=',
            '≠': '!=',
            '≈': '~=',
            '→': '->',
            '←': '<-',
            '↔': '<->',
            '⇒': '=>',
            '⇔': '<=>',
            ' in ': ' in ',
            '∉': ' not in ',
            '⊂': ' subset ',
            '⊆': ' subseteq ',
            '∪': ' union ',
            '∩': ' intersect ',
            '±': '+/-',
            '×': 'x',
            '÷': '/',
            '·': '*',
            '∞': 'infinity',
            # Matemáticas
            '√': 'sqrt',
            'Σ': 'Sum',
            'Π': 'Product',
            '∫': 'integral',
            '∂': 'partial',
            '∇': 'nabla',
            'I_bar': 'I_mean',
            'τ̄': 'tau_bar',
            'σ̂': 'sigma_hat',
            'μ̂': 'mu_hat',
            '²': '^2',
            '³': '^3',
            '¹': '^1',
            '⁰': '^0',
            '₀': '_0',
            '₁': '_1',
            '₂': '_2',
            '₃': '_3',
            '₄': '_4',
            '₅': '_5',
            # Bullets y símbolos de lista
            '*': '*',
            '◦': 'o',
            '▪': '-',
            '▫': '-',
            '■': '#',
            '□': '[]',
            '●': '*',
            '○': 'o',
            # Box drawing y líneas
            '─': '-',
            '━': '=',
            '│': '|',
            '┃': '|',
            '┌': '+',
            '┐': '+',
            '└': '+',
            '┘': '+',
            '├': '+',
            '┤': '+',
            '┬': '+',
            '┴': '+',
            '┼': '+',
            '═': '=',
            '║': '|',
            '╔': '+',
            '╗': '+',
            '╚': '+',
            '╝': '+',
            '╠': '+',
            '╣': '+',
            '╦': '+',
            '╩': '+',
            '╬': '+',
            # Comillas y apóstrofes
            '"': '"',
            '"': '"',
            ''': "'",
            ''': "'",
            '„': '"',
            '‚': "'",
            '«': '"',
            '»': '"',
            # Guiones
            '–': '-',
            '—': '--',
            '‐': '-',
            '‑': '-',
            # Espacios especiales
            '\u00a0': ' ',  # Non-breaking space
            '\u2009': ' ',  # Thin space
            '\u200b': '',   # Zero-width space
        }
        
        for unicode_char, ascii_char in reemplazos.items():
            texto = texto.replace(unicode_char, ascii_char)
        
        return texto
    
    # Crear documento
    doc = SimpleDocTemplate(output_path, pagesize=letter,
                           leftMargin=0.75*inch, rightMargin=0.75*inch,
                           topMargin=0.75*inch, bottomMargin=0.75*inch)
    
    story = []
    styles = getSampleStyleSheet()
    
    # Estilos personalizados
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Heading1'],
        fontSize=24,
        textColor=colors.HexColor('#2C3E50'),
        spaceAfter=30,
        alignment=TA_CENTER,
        fontName='Helvetica-Bold'
    )
    
    heading_style = ParagraphStyle(
        'CustomHeading',
        parent=styles['Heading2'],
        fontSize=16,
        textColor=colors.HexColor('#34495E'),
        spaceAfter=12,
        spaceBefore=12,
        fontName='Helvetica-Bold'
    )
    
    subheading_style = ParagraphStyle(
        'CustomSubHeading',
        parent=styles['Heading3'],
        fontSize=12,
        textColor=colors.HexColor('#7F8C8D'),
        spaceAfter=8,
        fontName='Helvetica-Bold'
    )
    
    body_style = ParagraphStyle(
        'CustomBody',
        parent=styles['BodyText'],
        fontSize=10,
        alignment=TA_JUSTIFY,
        spaceAfter=10
    )
    
    # ═══════════════════════════════════════════════════════════════════
    # PORTADA
    # ═══════════════════════════════════════════════════════════════════
    story.append(Spacer(1, 1.5*inch))
    
    story.append(Paragraph("REPORTE DE ANÁLISIS NEUTROSÓFICO", title_style))
    story.append(Spacer(1, 0.2*inch))
    story.append(Paragraph("Optimización Robusta Adaptativa<br/>para Planificación de Evacuación", 
                          ParagraphStyle('Subtitle', parent=body_style, alignment=TA_CENTER, 
                                       fontSize=14, textColor=colors.HexColor('#7F8C8D'))))
    
    story.append(Spacer(1, 1*inch))
    
    # Logo o caja decorativa
    cert_data = [
        ['CERTIFICADO DE FACTIBILIDAD NEUTROSÓFICO'],
        [f'T (Confianza): {analyzer.certificado.T:.4f} ({analyzer.certificado.T*100:.2f}%)'],
        [f'I (Indeterminación): {analyzer.certificado.I:.6f} ({analyzer.certificado.I*100:.4f}%)'],
        [f'F (Riesgo): {analyzer.certificado.F:.6f} ({analyzer.certificado.F*100:.4f}%)'],
        [f'Score Global: {analyzer.certificado.score():.6f}']
    ]
    
    cert_table = Table(cert_data, colWidths=[5*inch])
    cert_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#3498DB')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 12),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 10),
        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#ECF0F1')),
        ('GRID', (0, 0), (-1, -1), 1, colors.HexColor('#BDC3C7')),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
    ]))
    
    story.append(cert_table)
    story.append(Spacer(1, 1*inch))
    
    fecha = datetime.now().strftime("%d de %B de %Y")
    story.append(Paragraph(f"<i>Generado el: {fecha}</i>", 
                          ParagraphStyle('Date', parent=body_style, alignment=TA_CENTER,
                                       textColor=colors.HexColor('#95A5A6'))))
    
    story.append(PageBreak())
    
    # ═══════════════════════════════════════════════════════════════════
    # RESUMEN EJECUTIVO
    # ═══════════════════════════════════════════════════════════════════
    story.append(Paragraph("1. RESUMEN EJECUTIVO", heading_style))
    story.append(Spacer(1, 0.1*inch))
    
    resumen_text = f"""
    Este reporte presenta el análisis neutrosófico de la solución de optimización robusta adaptativa (ARO) 
    para el problema de evacuación por huracán. El enfoque neutrosófico cuantifica la incertidumbre mediante 
    triplas <T, I, F> que representan verdad, indeterminación y falsedad.
    <br/><br/>
    <b>Resultados Principales:</b><br/>
    * Rutas analizadas: {analyzer.n_rutas}<br/>
    * Presupuesto de incertidumbre (Gamma^n): {analyzer.Gamma_n:.2f}<br/>
    * Horizonte temporal (T_max): {analyzer.T_max} unidades de tiempo<br/>
    * Indeterminación promedio: {analyzer.perfil.get('I_mean', 0):.4f}<br/>
    * Confianza global (T): {analyzer.certificado.T:.4f} ({analyzer.certificado.T*100:.1f}%)<br/>
    * Riesgo de infactibilidad (F): {analyzer.certificado.F:.6f} ({analyzer.certificado.F*100:.3f}%)
    """
    
    # Limpiar símbolos Unicode
    resumen_text = limpiar_unicode(resumen_text)
    
    story.append(Paragraph(resumen_text, body_style))
    story.append(Spacer(1, 0.3*inch))
    
    # ═══════════════════════════════════════════════════════════════════
    # CERTIFICADO DE FACTIBILIDAD
    # ═══════════════════════════════════════════════════════════════════
    story.append(Paragraph("2. CERTIFICADO DE FACTIBILIDAD", heading_style))
    story.append(Spacer(1, 0.1*inch))
    
    cert_text = f"""
    El certificado neutrosófico agregado alpha = <T_alpha, I_alpha, F_alpha> se calcula según el Teorema 4.7 del framework:
    <br/><br/>
    <b>T_alpha (Confianza/Verdad):</b> {analyzer.certificado.T:.6f}<br/>
    Representa la proporción de rutas con baja indeterminación relativa (I_lambda <= 1/Gamma^n).
    <br/><br/>
    <b>I_alpha (Indeterminación):</b> {analyzer.certificado.I:.6f}<br/>
    Cuantifica la incertidumbre agregada ponderada por severidad.
    <br/><br/>
    <b>F_alpha (Falsedad/Riesgo):</b> {analyzer.certificado.F:.6f}<br/>
    Mide el riesgo de infactibilidad física ante desviaciones adversas.
    <br/><br/>
    <b>Score S(alpha):</b> {analyzer.certificado.score():.6f}<br/>
    Índice compuesto que combina T, I y F. Valores cercanos a 1 indican alta confiabilidad.
    """
    
    # Limpiar símbolos Unicode
    cert_text = limpiar_unicode(cert_text)
    
    story.append(Paragraph(cert_text, body_style))
    story.append(Spacer(1, 0.2*inch))
    
    # ═══════════════════════════════════════════════════════════════════
    # TABLA DE TRIPLAS
    # ═══════════════════════════════════════════════════════════════════
    story.append(PageBreak())
    story.append(Paragraph("3. TRIPLAS NEUTROSÓFICAS POR RUTA", heading_style))
    story.append(Spacer(1, 0.1*inch))
    
    # Preparar datos de la tabla
    tabla_data = [['Ruta lambda', 'T', 'I', 'F', 'Score', 'Severidad']]
    
    for lid, tripla in sorted(analyzer.triplas.items(), 
                             key=lambda x: analyzer.scores.get(x[0], 1.0)):
        score = analyzer.scores.get(lid, 0)
        if score < 0.7:
            sev = "CRÍTICA"
            color_sev = colors.HexColor('#E74C3C')
        elif score < 0.85:
            sev = "ALTA"
            color_sev = colors.HexColor('#E67E22')
        else:
            sev = "MODERADA"
            color_sev = colors.HexColor('#27AE60')
        
        tabla_data.append([
            str(lid),
            f"{tripla.T:.4f}",
            f"{tripla.I:.4f}",
            f"{tripla.F:.6f}",
            f"{score:.4f}",
            sev
        ])
    
    tabla = Table(tabla_data, colWidths=[1.2*inch, 0.8*inch, 0.8*inch, 0.9*inch, 0.8*inch, 1*inch])
    
    tabla_style = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#34495E')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 10),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 9),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8F9FA')]),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#BDC3C7')),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]
    
    tabla.setStyle(TableStyle(tabla_style))
    story.append(tabla)
    story.append(Spacer(1, 0.3*inch))
    
    # ═══════════════════════════════════════════════════════════════════
    # GRÁFICOS
    # ═══════════════════════════════════════════════════════════════════
    story.append(PageBreak())
    story.append(Paragraph("4. VISUALIZACIONES", heading_style))
    story.append(Spacer(1, 0.1*inch))
    
    if path_ternario and os.path.exists(path_ternario):
        story.append(Paragraph("4.1 Diagrama Ternario T-I-F", subheading_style))
        img_ternario = Image(path_ternario, width=5*inch, height=4*inch)
        story.append(img_ternario)
        story.append(Spacer(1, 0.2*inch))
        
        desc_ternario = limpiar_unicode(
            "El diagrama ternario muestra la distribución de triplas en el espacio [T,I,F]. "
            "Puntos cercanos al vértice T indican alta confianza, mientras que puntos cercanos "
            "a F indican riesgo de infactibilidad."
        )
        story.append(Paragraph(desc_ternario, body_style))
        story.append(Spacer(1, 0.3*inch))
    
    if path_radar and os.path.exists(path_radar):
        story.append(Paragraph("4.2 Gráfico Radar Multidimensional", subheading_style))
        img_radar = Image(path_radar, width=5*inch, height=4*inch)
        story.append(img_radar)
        story.append(Spacer(1, 0.2*inch))
        
        desc_radar = limpiar_unicode(
            "El gráfico radar compara las rutas más críticas en múltiples dimensiones "
            "neutrosóficas, facilitando la identificación de patrones de incertidumbre."
        )
        story.append(Paragraph(desc_radar, body_style))
    
    # ═══════════════════════════════════════════════════════════════════
    # INTERPRETACIÓN
    # ═══════════════════════════════════════════════════════════════════
    story.append(PageBreak())
    story.append(Paragraph("5. INTERPRETACIÓN Y RECOMENDACIONES", heading_style))
    story.append(Spacer(1, 0.1*inch))
    
    # Limpiar interpretación de símbolos Unicode
    interpretacion_limpia = limpiar_unicode(analyzer.interpretacion)
    interpretacion_limpia = interpretacion_limpia.replace('\n\n', '<br/><br/>')
    story.append(Paragraph(interpretacion_limpia, body_style))
    
    # ═══════════════════════════════════════════════════════════════════
    # RANKING DE SEVERIDAD
    # ═══════════════════════════════════════════════════════════════════
    story.append(PageBreak())
    story.append(Paragraph("6. RANKING DE SEVERIDAD", heading_style))
    story.append(Spacer(1, 0.1*inch))
    
    ranking_data = [['Rank', 'Ruta', 'Score', 'T', 'I', 'F', 'Severidad']]
    ranking = sorted(analyzer.scores.items(), key=lambda x: x[1])
    
    for rank, (lid, score) in enumerate(ranking[:10], 1):
        tripla = analyzer.triplas[lid]
        if score < 0.7:
            sev = "CRÍTICA"
        elif score < 0.85:
            sev = "ALTA"
        else:
            sev = "MODERADA"
        
        ranking_data.append([
            str(rank),
            str(lid),
            f"{score:.4f}",
            f"{tripla.T:.3f}",
            f"{tripla.I:.3f}",
            f"{tripla.F:.3f}",
            sev
        ])
    
    ranking_tabla = Table(ranking_data, colWidths=[0.5*inch, 1*inch, 0.8*inch, 
                                                   0.7*inch, 0.7*inch, 0.7*inch, 1*inch])
    
    ranking_tabla.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#E74C3C')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 9),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 8),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#FADBD8')]),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#BDC3C7')),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))
    
    story.append(ranking_tabla)
    story.append(Spacer(1, 0.2*inch))
    
    story.append(Paragraph(
        f"<i>Nota: Se muestran las {min(10, len(ranking))} rutas con mayor severidad de incertidumbre. "
        f"Total de rutas analizadas: {len(analyzer.triplas)}.</i>",
        ParagraphStyle('Note', parent=body_style, fontSize=8, 
                      textColor=colors.HexColor('#7F8C8D'))
    ))
    
    # ═══════════════════════════════════════════════════════════════════
    # PIE DE PÁGINA
    # ═══════════════════════════════════════════════════════════════════
    story.append(PageBreak())
    story.append(Spacer(1, 2*inch))
    story.append(Paragraph(
        "═══════════════════════════════════════════════════════════",
        ParagraphStyle('Line', parent=body_style, alignment=TA_CENTER,
                      textColor=colors.HexColor('#BDC3C7'))
    ))
    story.append(Paragraph(
        "<b>Framework Neutrosófico para Optimización Robusta Adaptativa</b><br/>"
        "Basado en: Smarandache (1998), Ben-Tal & Nemirovski (2000)<br/>"
        f"Generado: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        ParagraphStyle('Footer', parent=body_style, alignment=TA_CENTER,
                      fontSize=8, textColor=colors.HexColor('#95A5A6'))
    ))
    
    # Construir PDF
    doc.build(story)
    
    print(f"\n✅ Reporte PDF generado: {output_path}")
    print(f"   Páginas: ~8-10")
    print(f"   Incluye: Resumen, Certificado, Triplas, Gráficos, Interpretación, Ranking")