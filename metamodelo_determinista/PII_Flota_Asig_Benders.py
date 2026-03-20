"""
===============================================================================
PII_Flota_Asig_Benders.py - DJO: DESCOMPOSICIÓN JERÁRQUICA POR ORÍGENES
===============================================================================

VERSIÓN 2.0 - FEBRERO 2026

NOMENCLATURA:
    Archivo llamado "Benders" por razones históricas, pero el algoritmo
    implementado es DJO (Descomposición Jerárquica por Orígenes), NO
    descomposición de Benders clásica.

IDEA CENTRAL (DJO):
    Explotar la estructura block-diagonal inducida por R1' (unicidad
    de origen: cada vehículo sirve exactamente UN origen).

    Esto permite descomponer PII^D en:
    * FASE 1 (GAP):  Asignar vehículos a orígenes Y[v,o] ∈ {0,1}
                      MIP pequeño: ~|V|×|O| variables (~40 en Matthew)
                      Resuelve en milisegundos

    * FASE 2 (|O| MIPs independientes):
              Para cada origen o, resolver scheduling con V_o, Ω_o, K_o
              Subproblemas DESACOPLADOS (V_{o1} ∩ V_{o2} = ∅)
              K_o ajustado por origen → reducción dimensional ~10×

DIFERENCIA CON BENDERS CLÁSICO:
    Benders: descomposición ALGORÍTMICA (master + cortes iterativos)
    DJO:     descomposición ESTRUCTURAL (block-diagonal por R1')

    Benders mantiene TODAS las W[v,r,k] en el master.
    DJO distribuye W[v,r,k] entre |O| subproblemas independientes.

RESULTADO MATTHEW (6830 personas, 20 vehículos, 46 rutas):
    Monolítico: TIMEOUT (>600s)
    DJO:        182s (Fase 1: 0.03s, Fase 2: 182s distribuido)

COMPATIBILIDAD:
    Hereda de PII_Flota_Asig → misma interfaz, mismos Gantt, mismos Excel.
    Se usa como solver base de PII^R y PII^ARO vía herencia.

RELACIÓN EN EL METAMODELO:
    PI^D → PII^D(DJO) → PI^S → PII^R(DJO) → PII^ARO

@author: Yasmany Fernández Fernández
@date: Febrero 2026
===============================================================================
"""

from ortools.linear_solver import pywraplp
from collections import defaultdict
from math import ceil
import numpy as np
import time
from typing import Dict, List, Tuple, Optional, Any

from PII_Flota_Asig import PII_Flota_Asig


class _ValorFijo:
    """Wrapper que emula un solver Variable con .solution_value() fijo.

    Permite que los reportes Excel de Interfaz.py (que llaman
    var.solution_value()) funcionen identicamente tanto con el
    solver monolítico (variables reales OR-Tools) como con DJO
    (solución reconstruida analíticamente).
    """
    __slots__ = ('_v',)

    def __init__(self, valor):
        self._v = valor

    def solution_value(self):
        return self._v

    def __repr__(self):
        return f"_ValorFijo({self._v})"


class PII_Flota_Asig_Benders(PII_Flota_Asig):
    """
    PII^D con Descomposición Jerárquica por Orígenes (DJO).

    Explota la estructura block-diagonal de R1' (unicidad de origen):
    - Fase 1 (GAP): Asignar vehículos a orígenes
    - Fase 2: |O| scheduling independientes por origen

    Hereda toda la funcionalidad de PII_Flota_Asig (Gantt, Excel, etc.)
    """

    def __init__(self, rutas_problema_I=None, vehiculos=None,
                 parametros_tiempo=None, rutas=None,
                 asignacion_vo=None, params=None):
        super().__init__(
            rutas_problema_I=rutas_problema_I,
            vehiculos=vehiculos,
            parametros_tiempo=parametros_tiempo,
            rutas=rutas,
            asignacion_vo=asignacion_vo,
            params=params
        )
        self.benders_max_iter = self.params.get('benders_max_iter', 50)
        self.benders_gap_tol = self.params.get('benders_gap_tol', 0.01)  # 1% relativo
        self.benders_abs_tol = self.params.get('benders_abs_tol', 1.0)   # $1 absoluto
        self.benders_verbose = self.params.get('benders_verbose', True)
        self.benders_stats = {
            'iteraciones': 0,
            'cortes_optimalidad': 0,
            'cortes_factibilidad': 0,
            'tiempo_master': 0.0,
            'tiempo_subproblemas': 0.0,
            'tiempo_total': 0.0,
            'gap_history': [],
            'lb_history': [],
            'ub_history': [],
        }

    # ==================================================================
    # MÉTODO PRINCIPAL: Descomposición Jerárquica por Orígenes
    # ==================================================================
    # Explota la estructura block-diagonal de R1' (unicidad origen):
    #   Fase 1: Asignación vehículo→origen  (MIP pequeño: |V|×|O| vars)
    #   Fase 2: Scheduling por origen       (|O| MIPs independientes)
    # ==================================================================
    def resolver(self) -> int:
        self._vehiculos_por_origen_preAsignados = None
        self._sigma_fase1 = {}  # holguras de Fase 1 (personas no cubiertas)

        print("\n" + "=" * 80)
        print("  RESOLVIENDO PII^D - DESCOMPOSICIÓN JERÁRQUICA POR ORÍGENES")
        print("   Fase 1: Asignación vehículo→origen (MIP ~160 vars)")
        print("   Fase 2: Scheduling independiente por origen")
        print("=" * 80)

        t_total_start = time.time()

        if not self.rutas_procesadas:
            print("  No hay rutas procesadas")
            return pywraplp.Solver.INFEASIBLE

        # ─── Preparación de datos ───────────────────────────────────
        rutas_por_origen = defaultdict(list)
        for rid, rinfo in self.rutas_procesadas.items():
            origen = self.origenes_rutas.get(rid)
            if origen:
                rutas_por_origen[origen].append(rid)

        O = list(rutas_por_origen.keys())

        demanda_fam = {}  # familias por origen
        demanda_per = {}  # personas por origen
        print(f"\n  Distribución por origen:")
        for origen, rutas in sorted(rutas_por_origen.items()):
            total_fam = sum(self.rutas_procesadas[r].get('familias', 0) for r in rutas)
            total_pers = sum(self.rutas_procesadas[r].get('personas', 0) for r in rutas)
            demanda_fam[origen] = total_fam
            demanda_per[origen] = total_pers
            print(f"   {origen}: {len(rutas)} rutas, {total_fam} fam, {total_pers} pers")

        V = self._prefiltrar_vehiculos(rutas_por_origen, O)
        K_global = self._calcular_K_dinamico(V)

        def puede_usar_vehiculo(vid, origen):
            return self.matriz_vo.puede_asignar(vid, origen)

        # ─── FASE 1: ASIGNACIÓN VEHÍCULO → ORIGEN ──────────────────
        print(f"\n{'─'*60}")
        print(f"  FASE 1: Asignación vehículo → origen")
        print(f"{'─'*60}")

        t1 = time.time()
        Y_sol = self._fase1_asignacion(V, O, K_global, demanda_per,
                                        puede_usar_vehiculo)
        t1 = time.time() - t1

        if Y_sol is None:
            print("   ❌ Fase 1 INFACTIBLE: no se puede cubrir demanda")
            return pywraplp.Solver.INFEASIBLE

        # Organizar vehículos por origen
        vehiculos_por_origen = defaultdict(list)
        for v in V:
            for o in O:
                if Y_sol.get((v['id'], o), 0) > 0.5:
                    vehiculos_por_origen[o].append(v)

        print(f"\n   Asignación ({t1:.2f}s):")
        for o in sorted(O):
            vehs = vehiculos_por_origen.get(o, [])
            cap = sum(v['capacity'] for v in vehs)
            ids = ', '.join(v['id'] for v in vehs)
            print(f"   {o}: [{ids}] cap/viaje={cap}, "
                  f"demanda={demanda_per[o]}p")

        # ─── FASE 2: SCHEDULING POR ORIGEN ──────────────────────────
        print(f"\n{'─'*60}")
        print(f"  FASE 2: Scheduling independiente por origen")
        print(f"{'─'*60}")

        W_sol_total = {}
        F_sol_total = {}
        U_sol = {v['id']: 0.0 for v in V}
        schedules_total = {v['id']: {'makespan': 0, 'viajes': []} for v in V}
        ms_global = 0
        fase2_ok = True

        for o in sorted(O):
            V_o = vehiculos_por_origen.get(o, [])
            if not V_o:
                print(f"\n   {o}: SIN VEHÍCULOS → INFACTIBLE")
                fase2_ok = False
                continue

            R_o = rutas_por_origen[o]
            cap_o = sum(v['capacity'] for v in V_o)

            # K por origen: más ajustado que K global
            K_o = min(K_global, ceil(demanda_per[o] / cap_o) + 3) if cap_o > 0 else K_global

            t2 = time.time()
            W_o, F_o, status_o = self._fase2_scheduling_origen(V_o, R_o, K_o, o)
            t2 = time.time() - t2

            if W_o is None:
                print(f"   {o}: INFACTIBLE (status={status_o}). "
                      f"Reintentando con K={K_global}...")
                # Reintentar con K global
                W_o, F_o, status_o = self._fase2_scheduling_origen(
                    V_o, R_o, K_global, o)
                t2 = time.time() - t2
                if W_o is None:
                    print(f"   {o}: INFACTIBLE incluso con K={K_global}")
                    fase2_ok = False
                    continue

            # Merge resultados
            W_sol_total.update(W_o)
            F_sol_total.update(F_o)

            # Scheduling analítico por vehículo
            n_trips = 0
            for v in V_o:
                vid = v['id']
                U_sol[vid] = 1.0
                sched = self._scheduling_analitico_vehiculo(
                    vid, W_o, F_o, K_o)
                schedules_total[vid] = sched
                ms_global = max(ms_global, sched['makespan'])
                n_trips += len(sched['viajes'])

            # Cobertura de este origen
            fam_cubiertas = sum(
                F_o.get((v['id'], r, k), 0)
                for v in V_o for r in R_o for k in range(K_o)
            )
            per_cubiertas = sum(
                F_o.get((v['id'], r, k), 0) * self.tamanos_familia.get(r, 4)
                for v in V_o for r in R_o for k in range(K_o)
            )

            print(f"   {o}: {len(V_o)} vehs, K={K_o}, "
                  f"{n_trips} viajes, "
                  f"{fam_cubiertas}/{demanda_fam[o]} fam, "
                  f"{per_cubiertas}/{demanda_per[o]} pers "
                  f"({t2:.2f}s) ✅")

        if not fase2_ok:
            print("\n   ⚠️  Algunos orígenes infactibles")

        # ═══════════════════════════════════════════════════════════════
        # 🔧 VALIDACIÓN R7: Verificar horizonte temporal post-scheduling
        # ═══════════════════════════════════════════════════════════════
        total_truncados = sum(
            schedules_total[vid].get('truncados', 0)
            for vid in schedules_total
        )
        if total_truncados > 0:
            print(f"\n   ⚠️  R7 ENFORCEMENT: {total_truncados} viaje(s) total(es) "
                  f"truncados por horizonte ({self.max_time_units} UT = "
                  f"{self.max_time_units * self.MINUTES_PER_UNIT / 60:.1f}h)")
            print(f"      Algunas personas pueden quedar sin evacuar por falta de tiempo.")
        
        if ms_global > self.max_time_units:
            print(f"\n   🔴 ADVERTENCIA: Makespan={ms_global} UT > Horizonte={self.max_time_units} UT")
            print(f"      Truncando makespan reportado al horizonte.")
            ms_global = self.max_time_units

        # ─── RECONSTRUCCIÓN DE SOLUCIÓN ─────────────────────────────
        K_por_vehiculo = {v['id']: K_global for v in V}

        self._reconstruir_solucion(
            V, O, K_global, K_por_vehiculo, rutas_por_origen,
            puede_usar_vehiculo, W_sol_total, F_sol_total, U_sol,
            schedules_total, ms_global
        )

        t_total = time.time() - t_total_start
        print(f"\n  ⏱️  Tiempo total: {t_total:.2f}s")
        print(f"      Fase 1 (asignación): {t1:.2f}s")
        print(f"      Fase 2 (scheduling): {t_total - t1:.2f}s")

        self.benders_stats['tiempo_total'] = t_total
        self.benders_stats['iteraciones'] = 1
        
        # Resumen de cobertura parcial si aplica
        if hasattr(self, '_sigma_fase1') and self._sigma_fase1:
            total_sigma = sum(self._sigma_fase1.values())
            total_dem = sum(demanda_per.values())
            cob_pct = (total_dem - total_sigma) / total_dem * 100 if total_dem > 0 else 100
            print(f"\n  ⚠️  COBERTURA PARCIAL: {total_dem - total_sigma:.0f}/{total_dem:.0f} "
                  f"personas ({cob_pct:.1f}%)")
            print(f"      Déficit inevitable: {total_sigma:.0f} personas "
                  f"(flota insuficiente)")

        return pywraplp.Solver.OPTIMAL if fase2_ok else pywraplp.Solver.FEASIBLE

    # ==================================================================
    # FASE 1: Asignación vehículo → origen (MIP pequeño)
    # ==================================================================
    def _fase1_asignacion(self, V, O, K, demanda_per, puede):
        """
        FASE 1: Asignación vehículo → origen (GAP enriquecido).
        
        min  Σ C_f · Y[v,o]  +  Σ ĉ(v,o) · Y[v,o]
        s.t. Σ_o Y[v,o] = 1                         ∀v  (unicidad R1')
             Σ_v cap_v · Y[v,o] ≥ ceil(D_o / K)     ∀o  (capacidad/viaje)
             Σ_v cap_v · K · Y[v,o] ≥ D_o            ∀o  (capacidad total)
             Y[v,o] = 0 si ¬puede(v,o)               (compatibilidad VehOrig)
        
        donde ĉ(v,o) = C_km · d̄_o · ⌈D_o / cap_v⌉  es el costo estimado
        de transporte si v opera en o (distancia media × viajes estimados).
        
        Esto garantiza que Phase 1 asigne vehículos minimizando costo real,
        no solo balanceando capacidad. Crítico cuando VehOrig no restringe.
        
        Tamaño: |V|×|O| = ~40-400 vars → milisegundos con CBC.
        """

        solver = pywraplp.Solver.CreateSolver('CBC')
        if not solver:
            return None

        solver.SetTimeLimit(10000)  # 10s más que suficiente

        # Variables Y[v,o] ∈ {0,1}
        Y = {}
        for v in V:
            vid = v['id']
            for o in O:
                if puede(vid, o):
                    Y[(vid, o)] = solver.BoolVar(f"Y_{vid}_{o}")

        n_vars = len(Y)
        n_max = len(V) * len(O)
        ratio_vo = n_vars / max(1, n_max) * 100
        print(f"   Variables Y[v,o]: {n_vars} de {n_max} posibles ({ratio_vo:.0f}% activas)")

        # R_A1: Cada vehículo a EXACTAMENTE un origen (usar toda la flota)
        for v in V:
            vid = v['id']
            vars_v = [Y[(vid, o)] for o in O if (vid, o) in Y]
            if vars_v:
                solver.Add(sum(vars_v) == 1, f"Assign_{vid}")

        # R_A2: Capacidad por viaje suficiente (CON HOLGURA σ)
        # ═══════════════════════════════════════════════════════════════
        # Si la flota total (Σ Cap_v × K) < Σ D_o, es IMPOSIBLE cubrir
        # toda la demanda. Las holguras σ permiten cobertura parcial
        # penalizada, evitando infactibilidad matemática.
        # ═══════════════════════════════════════════════════════════════
        cap_total_flota = sum(v['capacity'] for v in V) * K
        demanda_total = sum(demanda_per.get(o, 0) for o in O)
        necesita_holgura = demanda_total > cap_total_flota
        
        if necesita_holgura:
            print(f"   ⚠️  Demanda ({demanda_total}p) > Capacidad flota ({cap_total_flota}p)")
            print(f"       Activando holguras σ para cobertura parcial")
        
        sigma = {}  # holgura por origen (personas no cubiertas)
        for o in O:
            dem_o = demanda_per.get(o, 0)
            if dem_o > 0:
                sigma[o] = solver.NumVar(0, dem_o, f"sigma_{o}")
        
        for o in O:
            dem_o = demanda_per.get(o, 0)
            if dem_o <= 0:
                continue
            cap_expr = sum(
                v['capacity'] * Y[(v['id'], o)]
                for v in V if (v['id'], o) in Y
            )
            cap_min = ceil(dem_o / K)
            # σ_o / K absorbe el déficit por viaje
            solver.Add(cap_expr + sigma[o] / K >= cap_min, f"CapViaje_{o}")

        # R_A3: Capacidad total suficiente (CON HOLGURA σ)
        for o in O:
            dem_o = demanda_per.get(o, 0)
            if dem_o <= 0:
                continue
            cap_total = sum(
                v['capacity'] * K * Y[(v['id'], o)]
                for v in V if (v['id'], o) in Y
            )
            solver.Add(cap_total + sigma[o] >= dem_o, f"CapTotal_{o}")

        # R_A4: Todos los orígenes deben tener al menos 1 vehículo
        for o in O:
            vars_o = [Y[(v['id'], o)] for v in V if (v['id'], o) in Y]
            if vars_o:
                solver.Add(sum(vars_o) >= 1, f"MinVeh_{o}")

        # ═══════════════════════════════════════════════════════════════
        # FUNCIÓN OBJETIVO ENRIQUECIDA
        # Refleja los 3 componentes del costo real de PII^D:
        #   1. Costo fijo:      Σ C_f_v · Y[v,o]  (constante si todos se usan,
        #                        pero diferencia vehículos caros vs baratos)
        #   2. Costo transporte: ĉ(v,o) = C_km · d̄_o · ⌈D_o / cap_v⌉
        #                        Envía vehículos grandes a orígenes lejanos
        #                        (menos viajes × distancia larga = menos costo)
        #   3. Makespan proxy:   α · max_o {D_o / Σ_{v∈V_o} cap_v}
        #                        (no linealizable directamente, se aproxima
        #                         penalizando desbalance de carga)
        # ═══════════════════════════════════════════════════════════════
        costo_km = self.params.get('costo_km', 0.5)
        peso_ms = self.params.get('peso_makespan', 10.0)

        # Calcular distancia media por origen (ida + regreso si aplica)
        dist_media_origen = {}
        for o in O:
            dists = []
            for rid, rinfo in self.rutas_procesadas.items():
                if self.origenes_rutas.get(rid) == o:
                    d_ida = self.distancias_rutas.get(rid, 0)
                    d_reg = self.distancias_regreso.get(rid, d_ida)
                    dists.append(d_ida + d_reg)  # round-trip
            dist_media_origen[o] = sum(dists) / max(1, len(dists))

        obj = solver.Sum([])
        print(f"   Función objetivo enriquecida:")

        for v in V:
            vid = v['id']
            cap_v = max(1, v['capacity'])
            cf_v = v.get('fixed_cost', 0)
            for o in O:
                if (vid, o) not in Y:
                    continue

                dem_o = demanda_per.get(o, 0)
                d_media = dist_media_origen.get(o, 0)

                # Componente 1: Costo fijo (diferencia vehículos caros/baratos)
                c_fijo = cf_v

                # Componente 2: Costo transporte estimado
                # ⌈D_o / cap_v⌉ = viajes estimados si v es el ÚNICO vehículo
                # En realidad habrá varios, pero el ratio es correcto para ordenar
                viajes_est = ceil(dem_o / cap_v)
                c_transp = costo_km * d_media * viajes_est

                # Componente 3: Penalización makespan (proxy lineal)
                # Vehículos grandes en orígenes con mucha demanda → menos viajes → menos makespan
                # Usar duración estimada: viajes_est × (d_media / velocidad)
                dur_media = self.params.get('duracion_media_viaje', 0)
                if dur_media == 0:
                    # Estimar desde duraciones de rutas del origen
                    durs = [self.duraciones_rutas.get(rid, 1)
                            for rid in self.rutas_procesadas
                            if self.origenes_rutas.get(rid) == o]
                    dur_media = sum(durs) / max(1, len(durs))
                c_makespan = peso_ms * viajes_est * dur_media / max(1, len(V))

                coef_total = c_fijo + c_transp + c_makespan
                obj += coef_total * Y[(vid, o)]

        # Logging de coeficientes
        for o in sorted(O):
            d_m = dist_media_origen.get(o, 0)
            dem = demanda_per.get(o, 0)
            print(f"     {o}: d̄={d_m:.1f}km, D={dem}p, "
                  f"n_rutas={sum(1 for r in self.rutas_procesadas if self.origenes_rutas.get(r)==o)}")

        # Penalización por personas no cubiertas (holgura σ)
        M_sigma = 1000.0  # $/persona no cubierta
        penalizacion_sigma = M_sigma * sum(sigma.values())
        solver.Minimize(obj + penalizacion_sigma)

        print(f"   Restricciones: {solver.NumConstraints()}")
        print(f"   Resolviendo Fase 1...")

        status = solver.Solve()

        if status not in [pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE]:
            print(f"   ❌ Fase 1 status: {status}")
            return None

        # Reportar holguras activas
        sigma_sol = {}
        for o, var in sigma.items():
            val = var.solution_value()
            if val > 0.5:
                sigma_sol[o] = val
        
        if sigma_sol:
            total_no_cubierto = sum(sigma_sol.values())
            print(f"\n   ⚠️  COBERTURA PARCIAL (flota insuficiente):")
            for o, val in sorted(sigma_sol.items()):
                dem_o = demanda_per.get(o, 0)
                cob = (dem_o - val) / dem_o * 100 if dem_o > 0 else 100
                print(f"      {o}: {val:.0f}p sin cubrir de {dem_o:.0f}p ({cob:.1f}% cobertura)")
            print(f"      Total sin cubrir: {total_no_cubierto:.0f} de {demanda_total} personas")
        
        # Guardar para que Fase 2 sepa del déficit
        self._sigma_fase1 = sigma_sol

        Y_sol = {}
        for key, var in Y.items():
            val = var.solution_value()
            if val > 0.5:
                Y_sol[key] = 1

        # Mostrar asignación resultante con costo estimado
        status_name = 'OPTIMAL' if status == 0 else 'FEASIBLE'
        print(f"   ✅ Fase 1: {status_name}, "
              f"Z_GAP={solver.Objective().Value():.2f}, "
              f"{len(Y_sol)} asignaciones")

        # Desglose por origen
        for o in sorted(O):
            vehs_o = [vid for (vid, oo) in Y_sol if oo == o]
            cap_o = sum(v['capacity'] for v in V if v['id'] in vehs_o)
            dem_o = demanda_per.get(o, 0)
            print(f"     {o}: {vehs_o} → cap_total={cap_o}, demanda={dem_o}p")

        return Y_sol

    # ==================================================================
    # FASE 2: Scheduling por origen (MIP independiente)
    # ==================================================================
    def _fase2_scheduling_origen(self, V_o, R_o, K_o, origen):
        """
        Para un origen dado con vehículos V_o y rutas R_o:
        min  Σ cost_km × dist_r × W[v,r,k]  +  ε × Σ W (minimizar viajes)
        s.t. R2:    Σ_{v,k} F[v,r,k] ≥ dem_r              ∀r  (demanda)
             R2a':  F[v,r,k] ≤ f_r·(W[v,r,k]+Σ_Cont W)   ∀v,r,k (consolidación)
             R3cap: Σ_r h_r·F[v,r,k] ≤ Cap_v              ∀v,k (capacidad)
             R5:    Σ_r W[v,r,k] ≤ 1                       ∀v,k (1 ruta/viaje)
             R10:   Σ_r W[v,r,k+1] ≤ Σ_r W[v,r,k]         ∀v,k (continuidad)
        
        R2a' permite consolidación: ruta r se sirve con su propio viaje
        O montándose en una contenedora r' (familias viajan "de paso").
        
        Tamaño típico: ~100-700 vars → segundos con CBC.
        """
        solver = pywraplp.Solver.CreateSolver('CBC')
        if not solver:
            return None, None, 'NO_SOLVER'

        solver.SetTimeLimit(60000)  # 60s por origen

        # Variables
        W = {}
        F = {}
        for v in V_o:
            vid = v['id']
            cap = v['capacity']
            for r in R_o:
                for k in range(K_o):
                    W[(vid, r, k)] = solver.BoolVar(f"W_{vid}_{r}_{k}")
                    F[(vid, r, k)] = solver.IntVar(0, cap, f"F_{vid}_{r}_{k}")

        n_vars = len(W) * 2
        # print(f"      {origen}: {len(V_o)} vehs × {len(R_o)} rutas × K={K_o} → {n_vars} vars")

        # R3: Demanda por ruta (CON HOLGURA cuando flota insuficiente)
        # ═══════════════════════════════════════════════════════════════
        # Si la capacidad asignada a este origen < demanda del origen,
        # es imposible cubrir todas las rutas. Las holguras μ_r permiten
        # cobertura parcial penalizada, priorizando rutas grandes.
        # ═══════════════════════════════════════════════════════════════
        cap_asignada = sum(v['capacity'] for v in V_o) * K_o
        dem_origen = sum(
            self.rutas_procesadas[r].get('personas', 0) for r in R_o
        )
        necesita_holgura_f2 = dem_origen > cap_asignada
        
        mu = {}  # holgura de familias no cubiertas por ruta
        for r in R_o:
            dem_r = self.rutas_procesadas[r].get('familias', 0)
            if dem_r > 0:
                mu[r] = solver.IntVar(0, dem_r, f"mu_{r}")
        
        for r in R_o:
            dem_r = self.rutas_procesadas[r].get('familias', 0)
            if dem_r <= 0:
                continue
            expr = sum(F[(v['id'], r, k)] for v in V_o for k in range(K_o))
            if r in mu:
                solver.Add(expr + mu[r] >= dem_r, f"R3_{r}")
            else:
                solver.Add(expr >= dem_r, f"R3_{r}")

        # ═══════════════════════════════════════════════════════════════
        # R2a': VINCULACIÓN CON CONSOLIDACIÓN (idéntica al monolítico)
        # F[v,r,k] ≤ f_r · (W[v,r,k] + Σ_{r'∈Cont(r)} W[v,r',k])
        #
        # Permite que ruta r se sirva:
        #   a) Con su propio viaje (W[v,r,k]=1), O
        #   b) Montándose en una ruta contenedora r' (W[v,r',k]=1)
        #      (las familias de r viajan "de paso" hacia r')
        # ═══════════════════════════════════════════════════════════════
        for v in V_o:
            vid = v['id']
            for r in R_o:
                f_r = self.rutas_procesadas[r].get('familias', 0)
                if f_r <= 0:
                    f_r = 1  # safety

                # Rutas que CONTIENEN a r (r puede consolidarse en ellas)
                rutas_contenedoras = [rc for rc in self.contenedoras.get(r, [])
                                      if rc in R_o]

                for k in range(K_o):
                    # W directa + W de contenedoras
                    w_total = W[(vid, r, k)]
                    for r_cont in rutas_contenedoras:
                        w_total = w_total + W[(vid, r_cont, k)]

                    solver.Add(
                        F[(vid, r, k)] <= f_r * w_total,
                        f"R2a_{vid}_{r}_k{k}"
                    )

        # R3_cap: Capacidad vehicular por viaje (en personas)
        # Σ_r h_r · F[v,r,k] ≤ Cap_v
        for v in V_o:
            vid = v['id']
            cap = v['capacity']
            for k in range(K_o):
                personas_viaje = []
                for r in R_o:
                    h_r = self.tamanos_familia.get(r, 4)
                    personas_viaje.append(h_r * F[(vid, r, k)])
                if personas_viaje:
                    solver.Add(sum(personas_viaje) <= cap,
                              f"R3cap_{vid}_k{k}")

        # R5: Una ruta por viaje por vehículo
        for v in V_o:
            vid = v['id']
            for k in range(K_o):
                solver.Add(
                    sum(W[(vid, r, k)] for r in R_o) <= 1,
                    f"R5_{vid}_{k}"
                )

        # R10: Continuidad (sin huecos en viajes)
        for v in V_o:
            vid = v['id']
            for k in range(K_o - 1):
                w_k = sum(W[(vid, r, k)] for r in R_o)
                w_k1 = sum(W[(vid, r, k + 1)] for r in R_o)
                solver.Add(w_k1 <= w_k, f"R10_{vid}_{k}")

        # Objetivo: costo variable + minimizar viajes
        costo_km = self.params.get('costo_km', 0.5)
        obj = solver.Sum([])

        for v in V_o:
            vid = v['id']
            ret = self.retorna_origen.get(vid, True)
            for r in R_o:
                d_ida = self.distancias_rutas.get(r, 0)
                d_reg = self.distancias_regreso.get(r, d_ida)
                d_total = (d_ida + d_reg) if ret else d_ida
                for k in range(K_o):
                    obj += costo_km * d_total * W[(vid, r, k)]

        # Penalización por número de viajes (promueve compactación)
        eps_trip = 0.1
        obj += eps_trip * sum(W.values())
        
        # Penalización por familias no cubiertas (holgura μ)
        M_mu = 10000.0  # $/familia no cubierta (prioriza maximizar cobertura)
        if mu:
            obj += M_mu * sum(mu.values())

        solver.Minimize(obj)

        status = solver.Solve()

        if status not in [pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE]:
            return None, None, status

        W_sol = {}
        F_sol = {}
        for key, var in W.items():
            if var.solution_value() > 0.5:
                W_sol[key] = 1
        for key, var in F.items():
            val = int(round(var.solution_value()))
            if val > 0:
                F_sol[key] = val

        return W_sol, F_sol, status

    # ==================================================================
    # SCHEDULING ANALÍTICO POR VEHÍCULO
    # ==================================================================
    def _scheduling_analitico_vehiculo(self, vid, W_sol, F_sol, K_o):
        """
        Secuencia greedy los viajes asignados a un vehículo.
        
        🔧 CORRECCIÓN: Duración por viaje = transporte + servicio REAL
           transport = max(d_r/v [+ d_r/v]) para ruta más larga del trip
           servicio  = Σ_r F[v,r,k]·h_r · τ_serv  (personas REALES cargadas)
        
        🔧 CORRECCIÓN: Enforcement de R7 (horizonte temporal)
           Si T_fin > T_max, el viaje NO se programa (truncamiento)
        """
        ret = self.retorna_origen.get(vid, True)
        speed = self.params.get('avg_speed_kmh', 40)
        serv_rate = self.params.get('service_time_per_person', 0.02)
        viajes = []

        for k in range(K_o):
            rutas_k = [r for (v, r, kk) in W_sol if v == vid and kk == k]
            if not rutas_k:
                continue

            # ═══════════════════════════════════════════════════════════
            # Duración = transporte (ruta más larga) + servicio (personas reales)
            # ═══════════════════════════════════════════════════════════
            # Transporte: máx distancia entre rutas empaquetadas en este trip
            max_dist = max(self.distancias_rutas.get(r, 0) for r in rutas_k)
            t_transport_h = max_dist / speed if speed > 0 else 0
            if ret:
                t_transport_h *= 2  # ida + regreso
            
            # Servicio: personas REALMENTE cargadas en este viaje
            personas_trip = 0
            for r in rutas_k:
                f_val = F_sol.get((vid, r, k), 0)
                h_r = self.tamanos_familia.get(r, 4)
                personas_trip += f_val * h_r
            # También contar consolidaciones (F sin W correspondiente)
            for (v2, r2, k2), f_val in F_sol.items():
                if v2 == vid and k2 == k and r2 not in rutas_k and f_val > 0:
                    h_r2 = self.tamanos_familia.get(r2, 4)
                    personas_trip += f_val * h_r2
            
            t_servicio_h = personas_trip * serv_rate
            dur_total_h = t_transport_h + t_servicio_h
            dur_k = max(1, int(np.ceil(dur_total_h * self.UNITS_PER_HOUR)))

            viajes.append({'k': k, 'rutas': rutas_k, 'duracion': dur_k,
                           'personas': personas_trip})

        # Secuenciar con enforcement de R7
        t_actual = 0
        progs = []
        truncados = 0
        for vj in viajes:
            ti = t_actual
            tf = ti + vj['duracion']
            
            # ═══════════════════════════════════════════════════════════
            # 🔧 R7 ENFORCEMENT: No programar viajes más allá del horizonte
            # ═══════════════════════════════════════════════════════════
            if tf > self.max_time_units:
                truncados += 1
                continue  # Saltar este viaje - no cabe en horizonte
            
            progs.append({
                'k': vj['k'], 'rutas': vj['rutas'],
                'duracion': vj['duracion'],
                'T_inicio': ti, 'T_fin': tf,
                'personas': vj.get('personas', 0)
            })
            t_actual = tf

        if truncados > 0:
            print(f"      ⚠️ {vid}: {truncados} viaje(s) truncado(s) por R7 "
                  f"(horizonte={self.max_time_units} UT)")

        ms = progs[-1]['T_fin'] if progs else 0
        return {'makespan': ms, 'viajes': progs, 'truncados': truncados}

    # ==================================================================
    # PRE-FILTRADO Y K DINÁMICO
    # ==================================================================
    def _prefiltrar_vehiculos(self, rutas_por_origen, O):
        if self.rutas_procesadas:
            h_min = min(r.get('tamano_familia', 4) for r in self.rutas_procesadas.values())
            V = [v for v in self.vehiculos if v['capacity'] >= h_min]
            if len(V) < len(self.vehiculos):
                print(f"   Pre-filtrado: {len(self.vehiculos)} -> {len(V)} vehículos")
            return V if V else self.vehiculos
        return self.vehiculos

    def _calcular_K_dinamico(self, V):
        K_max = self.params.get('max_trips_per_vehicle', 10)
        dem = sum(r.get('personas', 0) for r in self.rutas_procesadas.values())
        # ✅ FIX: Capacidad de UN viaje (sin × K_max)
        cap = sum(v['capacity'] for v in V)
        if cap > 0:
            K_base = int(np.ceil(dem / cap))
            
            # ✅ Margen robusto: compensa partición vehículos/orígenes,
            #    R8 (1 destino/viaje), y empaquetamiento entero de familias.
            #    Heurística: +30% sobre K_base, mínimo +3
            margen = max(3, int(np.ceil(K_base * 0.30)))
            K = max(1, min(K_max, K_base + margen))
        else:
            K = K_max
        
        # ✅ Chequeo cluster-aware: detectar bottleneck por pares de orígenes
        #    R1' fuerza partición → pares con pocos vehículos compartidos
        #    pueden necesitar más K que el global
        origenes = list({self.origenes_rutas.get(rid) for rid in self.rutas_procesadas 
                        if self.origenes_rutas.get(rid)})
        
        if len(origenes) >= 2 and hasattr(self, 'matriz_vo'):
            from itertools import combinations
            dem_por_origen = {}
            for rid, rinfo in self.rutas_procesadas.items():
                o = self.origenes_rutas.get(rid)
                if o:
                    dem_por_origen[o] = dem_por_origen.get(o, 0) + rinfo.get('personas', 0)
            
            K_cluster = K
            for o1, o2 in combinations(origenes, 2):
                vehs_par = [v for v in V 
                           if self.matriz_vo.puede_asignar(v['id'], o1) or 
                              self.matriz_vo.puede_asignar(v['id'], o2)]
                cap_par = sum(v['capacity'] for v in vehs_par)
                dem_par = dem_por_origen.get(o1, 0) + dem_por_origen.get(o2, 0)
                
                if cap_par > 0:
                    K_par = int(np.ceil(dem_par / cap_par))
                    K_par_m = K_par + max(2, int(np.ceil(K_par * 0.15)))
                    if K_par_m > K_cluster:
                        K_cluster = K_par_m
                        print(f"   ⚠️  Bottleneck {o1}+{o2}: dem={dem_par}, "
                              f"cap={cap_par}/viaje -> K>={K_par_m}")
            
            if K_cluster > K:
                print(f"   K ajustado por cluster: {K} -> {K_cluster}")
                K = min(K_max, K_cluster)
                if K_cluster > K_max:
                    print(f"   ⚠️  K cluster={K_cluster} > K_max={K_max}. "
                          f"Considere aumentar K_max.")
        
        print(f"   K dinámico: K_max={K_max}, K_base={K_base if cap > 0 else '?'}, K={K}")
        return K

    def _calcular_K_por_vehiculo(self, V, rutas_por_origen, O, K_global):
        K_pv = {}
        for v in V:
            vid = v['id']
            cap_v = v['capacity']
            dem_max = 0
            for o in O:
                if self.matriz_vo.puede_asignar(vid, o):
                    dem_o = sum(self.rutas_procesadas[r].get('personas', 0)
                               for r in rutas_por_origen.get(o, []))
                    dem_max = max(dem_max, dem_o)
            if cap_v > 0 and dem_max > 0:
                K_v = min(K_global, int(np.ceil(dem_max / cap_v)) + 1)
            else:
                K_v = K_global
            K_pv[vid] = max(1, K_v)

        total_orig = sum(K_global for _ in V)
        total_nuevo = sum(K_pv[v['id']] for v in V)
        if total_nuevo < total_orig:
            print(f"   K por vehículo: {total_orig} -> {total_nuevo} slots (↓{(1-total_nuevo/total_orig)*100:.0f}%)")
        return K_pv

    # ==================================================================
    # MASTER PROBLEM
    # ==================================================================
    def _resolver_master(self, V, O, K, K_pv, rpo, puede, cortes, iteracion):
        # ✅ FIX: Usar CBC en lugar de SCIP
        #    SCIP vía pywraplp puede dar NOT_SOLVED/MODEL_INVALID por problemas de enlace.
        #    CBC viene integrado con OR-Tools y resuelve MIPs de este tamaño sin problema.
        solver = pywraplp.Solver.CreateSolver('CBC')
        if not solver:
            solver = pywraplp.Solver.CreateSolver('SCIP')
        if not solver:
            print("   ❌ No se encontró solver CBC ni SCIP")
            return None

        timeout_ms = self.params.get('solver_time_limit_sec', 600) * 1000
        # Sin cap para iter 1: el caso Matthew necesita ~10 min para branch-and-bound
        solver.SetTimeLimit(int(timeout_ms))

        try:
            import multiprocessing
            solver.SetNumThreads(min(4, multiprocessing.cpu_count()))
        except:
            pass

        # Detectar multi-origen
        veh_multi = []
        for v in V:
            if len([o for o in O if self.matriz_vo.puede_asignar(v['id'], o)]) > 1:
                veh_multi.append(v['id'])

        # Variables
        W = {}
        for v in V:
            vid = v['id']
            Kv = K_pv.get(vid, K)
            for o in O:
                if puede(vid, o):
                    for r in rpo[o]:
                        for k in range(Kv):
                            W[(vid, r, k)] = solver.BoolVar(f"W_{vid}_{r}_k{k}")

        F = {}
        for v in V:
            vid = v['id']
            Kv = K_pv.get(vid, K)
            for o in O:
                if puede(vid, o):
                    for r in rpo[o]:
                        f_r = self.rutas_procesadas[r].get('familias', 0)
                        for k in range(Kv):
                            F[(vid, r, k)] = solver.IntVar(0, f_r, f"F_{vid}_{r}_k{k}")

        U = {}
        for v in V:
            U[v['id']] = solver.BoolVar(f"U_{v['id']}")

        OA = {}
        if veh_multi:
            for v in V:
                if v['id'] in veh_multi:
                    for o in O:
                        if puede(v['id'], o):
                            OA[(v['id'], o)] = solver.BoolVar(f"OA_{v['id']}_{o}")

        eta = solver.NumVar(0, self.max_time_units, "eta")

        # --- Restricciones ---

        # OA vinculación + R1'
        if veh_multi:
            for v in V:
                vid = v['id']
                if vid in veh_multi:
                    for o in O:
                        if (vid, o) in OA:
                            ws = [W[(vid, r, k)] for r in rpo.get(o, [])
                                  for k in range(K_pv.get(vid, K))
                                  if (vid, r, k) in W]
                            if ws:
                                for w in ws:
                                    solver.Add(OA[(vid, o)] >= w)
                                solver.Add(OA[(vid, o)] <= sum(ws))
                    oas = [OA[(vid, o)] for o in O if (vid, o) in OA]
                    if len(oas) > 1:
                        solver.Add(sum(oas) <= 1, f"R1p_{vid}")

        # R2: Cobertura
        for o in O:
            for r in rpo[o]:
                f_r = self.rutas_procesadas[r].get('familias', 0)
                fvars = [F[(v['id'], r, k)]
                         for v in V for k in range(K_pv.get(v['id'], K))
                         if (v['id'], r, k) in F]
                if fvars:
                    solver.Add(sum(fvars) == f_r, f"R2_{r}")

        # R2a': Consolidación
        for v in V:
            vid = v['id']
            Kv = K_pv.get(vid, K)
            for o in O:
                if puede(vid, o):
                    for r in rpo[o]:
                        f_r = self.rutas_procesadas[r].get('familias', 0)
                        conts = self.contenedoras.get(r, [])
                        for k in range(Kv):
                            if (vid, r, k) in F and (vid, r, k) in W:
                                wt = W[(vid, r, k)]
                                for rc in conts:
                                    if (vid, rc, k) in W:
                                        wt = wt + W[(vid, rc, k)]
                                solver.Add(F[(vid, r, k)] <= f_r * wt, f"R2a_{vid}_{r}_k{k}")

        # R3: Capacidad
        for v in V:
            vid = v['id']
            Kv = K_pv.get(vid, K)
            for k in range(Kv):
                pv = []
                for o in O:
                    if puede(vid, o):
                        for r in rpo[o]:
                            if (vid, r, k) in F:
                                h_r = self.tamanos_familia.get(r, 4)
                                pv.append(h_r * F[(vid, r, k)])
                if pv:
                    solver.Add(sum(pv) <= v['capacity'], f"R3_{vid}_k{k}")

        # R4: Consistencia con OA
        if veh_multi:
            for v in V:
                vid = v['id']
                if vid in veh_multi:
                    Kv = K_pv.get(vid, K)
                    for o in O:
                        if puede(vid, o) and (vid, o) in OA:
                            for r in rpo[o]:
                                for k in range(Kv):
                                    if (vid, r, k) in W:
                                        solver.Add(W[(vid, r, k)] <= OA[(vid, o)],
                                                   f"R4_{vid}_{r}_k{k}")

        # R8 SPARSE: Incompatibilidad SOLO dentro del mismo origen
        num_r8 = 0
        for v in V:
            vid = v['id']
            Kv = K_pv.get(vid, K)
            for k in range(Kv):
                for o in O:
                    if not puede(vid, o):
                        continue
                    rutas_o = [r for r in rpo[o] if (vid, r, k) in W]
                    for i, r1 in enumerate(rutas_o):
                        d1 = self.destinos_rutas.get(r1, '')
                        for r2 in rutas_o[i+1:]:
                            d2 = self.destinos_rutas.get(r2, '')
                            if d1 != d2:
                                solver.Add(W[(vid, r1, k)] + W[(vid, r2, k)] <= 1,
                                           f"R8_{vid}_{r1}_{r2}_k{k}")
                                num_r8 += 1

        # R9: Activación
        for key, wvar in W.items():
            vid = key[0]
            solver.Add(U[vid] >= wvar, f"R9_{key[0]}_{key[1]}_k{key[2]}")

        # R10: Continuidad
        for v in V:
            vid = v['id']
            Kv = K_pv.get(vid, K)
            for k in range(Kv - 1):
                wk = [W[ky] for ky in W if ky[0] == vid and ky[2] == k]
                wk1 = [W[ky] for ky in W if ky[0] == vid and ky[2] == k + 1]
                if wk and wk1:
                    solver.Add(sum(wk1) <= sum(wk), f"R10_{vid}_k{k}")

        # Cortes de simetría
        num_sym = 0
        vord = sorted(V, key=lambda v: (v['capacity'],
                      v.get('fixed_cost', v.get('costo_fijo', 0)), v['id']))
        for i in range(len(vord) - 1):
            v1, v2 = vord[i], vord[i+1]
            cf1 = v1.get('fixed_cost', v1.get('costo_fijo', 0))
            cf2 = v2.get('fixed_cost', v2.get('costo_fijo', 0))
            if v1['capacity'] == v2['capacity'] and cf1 == cf2:
                solver.Add(U[v1['id']] >= U[v2['id']], f"SYM_{v1['id']}_{v2['id']}")
                num_sym += 1

        # Cortes de Benders acumulados
        for idx, (tipo, corte) in enumerate(cortes):
            if tipo == 'factibilidad':
                ws = [W[ky] for ky in corte['activas'] if ky in W]
                if ws:
                    solver.Add(sum(1 - w for w in ws) >= 1, f"BF_{idx}")
            elif tipo == 'optimalidad':
                ms_v = corte['makespan_v']
                at = corte['activas_tau']
                ajuste = [tau * (1 - W[ky]) for ky, tau in at if ky in W]
                if ajuste:
                    solver.Add(eta >= ms_v - sum(ajuste), f"BO_{idx}")
                else:
                    solver.Add(eta >= ms_v, f"BO_{idx}")

        # Cota inferior trivial de eta
        if self.duraciones_rutas:
            tau_min = max(
                (self.duraciones_rutas.get(r, 0)
                 for r in self.rutas_procesadas
                 if self.rutas_procesadas[r].get('familias', 0) > 0),
                default=0
            )
            if tau_min > 0:
                solver.Add(eta >= tau_min, "eta_LB")

        # Función objetivo
        cf_def = self.params.get('costo_fijo_base', 100)
        c_fijo = sum(v.get('fixed_cost', v.get('costo_fijo', cf_def)) * U[v['id']] for v in V)

        c_var = []
        for v in V:
            vid = v['id']
            ret = self.retorna_origen.get(vid, True)
            Kv = K_pv.get(vid, K)
            for o in O:
                if puede(vid, o):
                    for r in rpo[o]:
                        for k in range(Kv):
                            if (vid, r, k) in W:
                                di = self.distancias_rutas.get(r, 0)
                                dr = self.distancias_regreso.get(r, di)
                                dt = (di + dr) if ret else di
                                c_var.append(self.params['costo_km'] * dt * W[(vid, r, k)])

        # ✅ Penalización ligera: desalentar activaciones innecesarias
        #    Antes: 380 VA vars + ~18K constraints para indicador de viaje activo
        #    Ahora: penalización directa sobre W (0 vars/restricciones extra)
        eps = 0.001
        penal_w = eps * sum(W[ky] for ky in W)

        peso_ms = self.params.get('peso_makespan', 10.0)
        solver.Minimize(c_fijo + sum(c_var) + peso_ms * eta + penal_w)

        # Warm start (solo iter 1, puede no funcionar con todos los solvers)
        if iteracion == 1:
            try:
                self._warm_start(solver, W, V, O, K_pv, rpo, puede)
            except Exception as e:
                if self.benders_verbose:
                    print(f"   Warm start no soportado: {e}")

        if self.benders_verbose and iteracion == 1:
            print(f"   Master: |W|={len(W)}, |F|={len(F)}, |R8|={num_r8}, "
                  f"|SYM|={num_sym}, Vars={solver.NumVariables()}, "
                  f"Restr={solver.NumConstraints()}")

        # Solo activar log detallado en modo debug (el output de CBC es muy verboso)
        if self.params.get('debug_solver', False):
            try:
                solver.EnableOutput()
            except:
                pass
        
        print(f"   Resolviendo Master con CBC (timeout={timeout_ms/1000:.0f}s)...")
        status = solver.Solve()
        
        # Status codes OR-Tools
        sname = {0:'OPTIMAL', 1:'FEASIBLE', 2:'INFEASIBLE', 
                 3:'UNBOUNDED', 4:'ABNORMAL', 5:'MODEL_INVALID',
                 6:'NOT_SOLVED'}.get(status, f'UNKNOWN({status})')
        
        if status not in [pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE]:
            print(f"   ⚠️  Master status: {sname} (código={status})")
            if status == pywraplp.Solver.INFEASIBLE:
                print(f"      → INFACTIBLE. K={K} puede ser insuficiente.")
            else:
                print(f"      → Timeout o error del solver. "
                      f"Vars={solver.NumVariables()}, Restr={solver.NumConstraints()}")
            return None, sname

        W_sol = {ky: 1 for ky, var in W.items() if var.solution_value() > 0.5}
        F_sol = {ky: int(var.solution_value()) for ky, var in F.items()
                 if int(var.solution_value()) > 0}
        U_sol = {vid: var.solution_value() for vid, var in U.items()}

        return W_sol, F_sol, U_sol, eta.solution_value(), solver.Objective().Value()

    # ==================================================================
    # SUBPROBLEMAS (ANALÍTICOS)
    # ==================================================================
    def _resolver_subproblemas(self, V, O, K, K_pv, rpo, puede, W_sol, F_sol, U_sol):
        schedules = {}
        infeasibles = []
        ms_global = 0
        speed = self.params.get('avg_speed_kmh', 40)
        serv_rate = self.params.get('service_time_per_person', 0.02)

        for v in V:
            vid = v['id']
            if U_sol.get(vid, 0) < 0.5:
                schedules[vid] = {'makespan': 0, 'viajes': []}
                continue

            ret = self.retorna_origen.get(vid, True)
            Kv = K_pv.get(vid, K)

            viajes = []
            for k in range(Kv):
                rutas_k = []
                for o in O:
                    if puede(vid, o):
                        for r in rpo[o]:
                            if W_sol.get((vid, r, k), 0) > 0.5:
                                rutas_k.append(r)
                if not rutas_k:
                    continue

                # ═══════════════════════════════════════════════════════
                # 🔧 Duración = transporte (max dist) + servicio REAL (F×h)
                # ═══════════════════════════════════════════════════════
                max_dist = max(self.distancias_rutas.get(r, 0) for r in rutas_k)
                t_transport_h = max_dist / speed if speed > 0 else 0
                if ret:
                    t_transport_h *= 2

                personas_trip = 0
                for r in rutas_k:
                    f_val = F_sol.get((vid, r, k), 0)
                    h_r = self.tamanos_familia.get(r, 4)
                    personas_trip += f_val * h_r
                # Consolidaciones (F sin W)
                for (v2, r2, k2), f_val in F_sol.items():
                    if v2 == vid and k2 == k and r2 not in rutas_k and f_val > 0:
                        h_r2 = self.tamanos_familia.get(r2, 4)
                        personas_trip += f_val * h_r2

                t_servicio_h = personas_trip * serv_rate
                dur_total_h = t_transport_h + t_servicio_h
                dur_k = max(1, int(np.ceil(dur_total_h * self.UNITS_PER_HOUR)))

                viajes.append({'k': k, 'rutas': rutas_k, 'duracion': dur_k,
                               'personas': personas_trip})

            # Scheduling greedy secuencial con R7 enforcement
            t_actual = 0
            progs = []
            truncados = 0
            for vj in viajes:
                ti = t_actual
                tf = ti + vj['duracion']
                if tf > self.max_time_units:
                    truncados += 1
                    continue  # Truncar en vez de declarar infactible
                progs.append({
                    'k': vj['k'], 'rutas': vj['rutas'],
                    'duracion': vj['duracion'], 'T_inicio': ti, 'T_fin': tf,
                    'personas': vj.get('personas', 0)
                })
                t_actual = tf

            if truncados > 0:
                print(f"      ⚠️ {vid}: {truncados} viaje(s) truncado(s) por R7")

            ms_v = progs[-1]['T_fin'] if progs else 0
            schedules[vid] = {'makespan': ms_v, 'viajes': progs, 'truncados': truncados}
            ms_global = max(ms_global, ms_v)

        return ms_global, schedules, infeasibles

    # ==================================================================
    # GENERACIÓN DE CORTES
    # ==================================================================
    def _corte_factibilidad(self, vid, info, W_sol):
        activas = [(vid, r, vj['k']) for vj in info['viajes'] for r in vj['rutas']]
        return {'vid': vid, 'activas': activas}

    def _corte_optimalidad(self, vid, sched, W_sol):
        ms_v = sched['makespan']
        if ms_v <= 0:
            return None
        ret = self.retorna_origen.get(vid, True)
        at = []
        for vj in sched['viajes']:
            for r in vj['rutas']:
                if ret:
                    tau = self.duraciones_con_regreso.get(r, self.duraciones_rutas.get(r, 1))
                else:
                    tau = self.duraciones_sin_regreso.get(r, self.duraciones_rutas.get(r, 1))
                at.append(((vid, r, vj['k']), tau))
        return {'vid': vid, 'makespan_v': ms_v, 'activas_tau': at}

    # ==================================================================
    # WARM START JERÁRQUICO
    # ==================================================================
    def _warm_start(self, solver, W, V, O, K_pv, rpo, puede):
        rutas_dem = sorted(
            [(rid, ri.get('personas', 0), self.origenes_rutas.get(rid))
             for rid, ri in self.rutas_procesadas.items()
             if ri.get('personas', 0) > 0],
            key=lambda x: x[1], reverse=True
        )
        v_disp = {v['id']: {'cap': v['capacity'], 'k': 0,
                             'Kmax': K_pv.get(v['id'], 10)} for v in V}
        hints_v, hints_val = [], []
        for rid, pers, orig in rutas_dem:
            if not orig:
                continue
            best = None
            best_cap = 0
            for v in V:
                vi = v['id']
                inf = v_disp[vi]
                if (inf['k'] < inf['Kmax'] and
                    v['capacity'] >= self.tamanos_familia.get(rid, 4) and
                    puede(vi, orig) and v['capacity'] > best_cap):
                    best = vi
                    best_cap = v['capacity']
            if best:
                ky = (best, rid, v_disp[best]['k'])
                if ky in W:
                    hints_v.append(W[ky])
                    hints_val.append(1)
                    v_disp[best]['k'] += 1
        if hints_v:
            solver.SetHint(hints_v, hints_val)
            if self.benders_verbose:
                print(f"   Warm Start: {len(hints_v)} asignaciones sugeridas")

    # ==================================================================
    # RECONSTRUCCIÓN DE SOLUCIÓN
    # ==================================================================
    def _reconstruir_solucion(self, V, O, K, K_pv, rpo, puede,
                              W_sol, F_sol, U_sol, schedules, ms_real):
        self.makespan = int(ms_real)
        cf_def = self.params.get('costo_fijo_base', 100)
        peso_ms = self.params.get('peso_makespan', 10.0)

        cf_t = sum(v.get('fixed_cost', v.get('costo_fijo', cf_def))
                   for v in V if U_sol.get(v['id'], 0) > 0.5)
        cv_t = 0.0
        for ky in W_sol:
            vid, r, k = ky
            ret = self.retorna_origen.get(vid, True)
            di = self.distancias_rutas.get(r, 0)
            dr = self.distancias_regreso.get(r, di)
            cv_t += self.params['costo_km'] * ((di + dr) if ret else di)

        self.costo_total = cf_t + cv_t + peso_ms * ms_real
        self.solucion = {'vehiculos': {}, 'rutas_asignadas': set()}
        self.resultados = []
        self.U = {}

        print("\n" + "=" * 80)
        print("  SOLUCIÓN PII^D (DJO)")
        print("=" * 80)
        print(f"\n  Makespan: {self.makespan} ut = {self.makespan * self.MINUTES_PER_UNIT} min")
        print(f"  Costo total: ${self.costo_total:.2f}")
        print(f"\n  ASIGNACIONES:")
        print("-" * 70)

        for v in V:
            vid = v['id']
            self.U[vid] = U_sol.get(vid, 0)
            if U_sol.get(vid, 0) < 0.5:
                continue

            sched = schedules.get(vid, {'viajes': []})
            orig = None
            for ky in W_sol:
                if ky[0] == vid:
                    orig = self.origenes_rutas.get(ky[1])
                    if orig:
                        break

            print(f"\n   {vid} (Cap={v['capacity']}p) -> Origen: {orig}")
            self.solucion['vehiculos'][vid] = {
                'origen': orig, 'viajes': [], 'capacidad': v['capacity']
            }

            for vj in sched['viajes']:
                k = vj['k']
                ti, tf = vj['T_inicio'], vj['T_fin']
                rps = []
                rcs = {}
                t_fam, t_per = 0, 0

                for r in vj['rutas']:
                    fv = F_sol.get((vid, r, k), 0)
                    hr = self.tamanos_familia.get(r, 4)
                    sec = '->'.join(self.rutas_procesadas.get(r, {}).get('secuencia', []))
                    rps.append({'id': r, 'familias': fv, 'h': hr,
                                'personas': fv * hr, 'secuencia': sec})
                    t_fam += fv
                    t_per += fv * hr
                    self.solucion['rutas_asignadas'].add(r)

                # Buscar consolidaciones
                for o in O:
                    for r in rpo.get(o, []):
                        if (vid, r, k) not in W_sol and F_sol.get((vid, r, k), 0) > 0:
                            fc = F_sol[(vid, r, k)]
                            hc = self.tamanos_familia.get(r, 4)
                            rcs[r] = fc
                            t_fam += fc
                            t_per += fc * hc

                rp = max(rps, key=lambda x: len(x['secuencia'])) if rps else None
                if rp:
                    print(f"      Viaje {k}: {rp['secuencia']} | {t_fam}fam {t_per}p "
                          f"| T=[{ti}->{tf}]ut")

                    vi_info = {
                        'viaje': k, 'ruta_id': rp['id'], 'ruta': rp['secuencia'],
                        'familias': t_fam, 'h': rp['h'], 'personas': t_per,
                        'T_inicio': ti, 'T_fin': tf,
                        'rutas_principales': rps, 'consolidaciones': rcs
                    }
                    self.solucion['vehiculos'][vid]['viajes'].append(vi_info)
                    self.resultados.append({
                        'vehiculo_id': vid, 'origen': orig, 'viaje': k,
                        'ruta_id': rp['id'], 'ruta': rp['secuencia'],
                        'familias': t_fam, 'h': rp['h'], 'personas': t_per,
                        'T_inicio': ti, 'T_fin': tf,
                        'rutas_empaquetadas': [x['id'] for x in rps],
                        'consolidaciones': rcs
                    })

        tf_tot = sum(r['familias'] for r in self.resultados)
        tp_tot = sum(r['personas'] for r in self.resultados)
        tf_esp = sum(r.get('familias', 0) for r in self.rutas_procesadas.values())
        tp_esp = sum(r.get('personas', 0) for r in self.rutas_procesadas.values())
        vu = sum(1 for v in self.U if self.U[v] > 0.5)

        print("-" * 70)
        print(f"\n  RESUMEN:")
        print(f"   Vehículos usados: {vu}/{len(V)}")
        print(f"   Familias: {tf_tot}/{tf_esp}")
        print(f"   Personas: {tp_tot}/{tp_esp}")
        if tf_tot >= tf_esp:
            print(f"   Cobertura completa")
        else:
            print(f"   Cobertura parcial: {tf_tot}/{tf_esp}")

        # Compatibilidad Interfaz.py
        self.vehiculos_usados = {vid: (1 if self.U.get(vid, 0) > 0.5 else 0) for vid in self.U}
        self.asignaciones_origen = {}
        self.asignaciones = {}
        for vid, info in self.solucion.get('vehiculos', {}).items():
            self.asignaciones_origen[vid] = info.get('origen', '-')
            self.asignaciones[vid] = []
            for vj in info.get('viajes', []):
                self.asignaciones[vid].append({
                    'ruta_id': vj.get('ruta_id'), 'ruta': vj.get('ruta'),
                    'familias': vj.get('familias', 0), 'h': vj.get('h', 4),
                    'h_ruta': vj.get('h', 4), 'personas': vj.get('personas', 0),
                    'T_inicio': vj.get('T_inicio', 0), 'T_fin': vj.get('T_fin', 0),
                    'tiempo_inicio': vj.get('T_inicio', 0), 'tiempo_fin': vj.get('T_fin', 0),
                    'origen': self.asignaciones_origen[vid],
                    'origen_asignado': self.asignaciones_origen[vid],
                    'distancia': self.distancias_rutas.get(vj.get('ruta_id'), 0),
                    'distancia_regreso': self.distancias_regreso.get(vj.get('ruta_id'), 0),
                    'rutas_empaquetadas': vj.get('rutas_principales', []),
                    'consolidaciones': vj.get('consolidaciones', {})
                })
        for v in V:
            vid = v['id']
            if vid not in self.asignaciones:
                self.asignaciones[vid] = []
            if vid not in self.asignaciones_origen:
                self.asignaciones_origen[vid] = '-'

        # ══════════════════════════════════════════════════════════════
        # VARIABLES SINTÉTICAS PARA COMPATIBILIDAD CON REPORTES XLSX
        # ══════════════════════════════════════════════════════════════
        # Los reportes de Interfaz.py usan modelo._F, modelo._T_inicio,
        # modelo._T_fin, modelo._W, modelo._U llamando .solution_value().
        # DJO no tiene variables OR-Tools persistentes (los sub-solvers
        # ya fueron liberados), así que reconstruimos wrappers _ValorFijo.
        # ══════════════════════════════════════════════════════════════

        # _W[(vid, r, k)] = 1  para cada asignación activa
        self._W = {ky: _ValorFijo(1) for ky in W_sol}

        # _F[(vid, r, k)] = familias  para cada transporte
        self._F = {}
        for ky, val in F_sol.items():
            if val > 0:
                self._F[ky] = _ValorFijo(val)

        # _T_inicio[(vid, k)] y _T_fin[(vid, k)] desde schedules
        self._T_inicio = {}
        self._T_fin = {}
        for vid_s, info_s in self.solucion.get('vehiculos', {}).items():
            for vj in info_s.get('viajes', []):
                k_vj = vj.get('viaje', 0)
                self._T_inicio[(vid_s, k_vj)] = _ValorFijo(vj.get('T_inicio', 0))
                self._T_fin[(vid_s, k_vj)] = _ValorFijo(vj.get('T_fin', 0))

        # _U[vid] = 0/1  activación de vehículo
        self._U = {v['id']: _ValorFijo(U_sol.get(v['id'], 0))
                   for v in V}

        # _OA[(vid, o)] = 1 si vehículo asignado a ese origen (indicador derivado)
        self._OA = {}
        self._Z = {}  # Alias deprecado
        for vid_oa, origen_oa in self.asignaciones_origen.items():
            if origen_oa and origen_oa != '-':
                self._OA[(vid_oa, origen_oa)] = _ValorFijo(1)
                self._Z[(vid_oa, origen_oa)] = _ValorFijo(1)

        # Flag para reportes
        self._es_indicador_derivado = True

    # ==================================================================
    # UTILIDADES
    # ==================================================================
    def _calcular_gap(self, LB, UB):
        if UB == float('inf') or LB == -float('inf'):
            return 100.0
        if abs(UB) < 1e-10:
            return 0.0 if abs(LB) < 1e-10 else 100.0
        return abs(UB - LB) / abs(UB) * 100.0

    def _imprimir_resumen_benders(self):
        s = self.benders_stats
        print("\n" + "=" * 60)
        print("  RESUMEN DESCOMPOSICIÓN DJO")
        print("=" * 60)
        print(f"   Iteraciones:          {s['iteraciones']}")
        print(f"   Cortes optimalidad:   {s['cortes_optimalidad']}")
        print(f"   Cortes factibilidad:  {s['cortes_factibilidad']}")
        print(f"   Tiempo master total:  {s['tiempo_master']:.2f}s")
        print(f"   Tiempo subproblemas:  {s['tiempo_subproblemas']:.4f}s")
        print(f"   Tiempo total:         {s['tiempo_total']:.2f}s")
        if s['gap_history']:
            print(f"   Gap final:            {s['gap_history'][-1]:.6f}%")
        if s['lb_history'] and s['ub_history']:
            print(f"   LB final:             {s['lb_history'][-1]:.2f}")
            print(f"   UB final:             {s['ub_history'][-1]:.2f}")
        print("=" * 60)

    def resolver_scheduling_rutas(self, modo='rutas'):
        return self.resolver()

    def resolver_scheduling_origenes(self):
        return self.resolver()


# ==================================================================
# TEST COMPARATIVO
# ==================================================================
def test_benders():
    print("=" * 80)
    print("  PRUEBA COMPARATIVA: BENDERS vs MONOLÍTICO")
    print("=" * 80)

    rutas = {
        1: {'ruta': 'A1->F1', 'familias': 3, 'tamano_familia': 2, 'personas': 6,
            'origen': 'A1', 'destino': 'F1'},
        2: {'ruta': 'A1->F1->R1->F2', 'familias': 1, 'tamano_familia': 4, 'personas': 4,
            'origen': 'A1', 'destino': 'F2'},
        3: {'ruta': 'A1->F1', 'familias': 1, 'tamano_familia': 3, 'personas': 3,
            'origen': 'A1', 'destino': 'F1'},
        4: {'ruta': 'A1->F1->R1->F2', 'familias': 1, 'tamano_familia': 3, 'personas': 3,
            'origen': 'A1', 'destino': 'F2'},
        5: {'ruta': 'A1->F1->R1->F2', 'familias': 2, 'tamano_familia': 5, 'personas': 10,
            'origen': 'A1', 'destino': 'F2'},
    }

    vehiculos = [
        {'id': 'v1', 'capacity': 25, 'costo_fijo': 100},
        {'id': 'v2', 'capacity': 30, 'costo_fijo': 120},
    ]

    arcos = {
        ('A1', 'F1'): 1.0, ('F1', 'R1'): 1.0, ('R1', 'F2'): 1.0,
        ('F1', 'A1'): 1.0, ('F2', 'A1'): 3.0,
    }

    params = {
        'avg_speed_kmh': 40, 'service_time_per_person': 0.02,
        'minutes_per_unit': 1, 'horizon_hours': 8,
        'costo_km': 0.5, 'costo_fijo_base': 100,
        'max_trips_per_vehicle': 10, 'peso_makespan': 10.0,
        'benders_max_iter': 20, 'benders_verbose': True,
    }

    print("\n" + "-" * 40)
    print("  MONOLÍTICO")
    print("-" * 40)
    t0 = time.time()
    m1 = PII_Flota_Asig(rutas_problema_I=rutas, vehiculos=vehiculos, parametros_tiempo=params)
    m1.preprocesar_rutas(arcos)
    s1 = m1.resolver()
    t1 = time.time() - t0

    print("\n" + "-" * 40)
    print("  BENDERS")
    print("-" * 40)
    t0 = time.time()
    m2 = PII_Flota_Asig_Benders(rutas_problema_I=rutas, vehiculos=vehiculos, parametros_tiempo=params)
    m2.preprocesar_rutas(arcos)
    s2 = m2.resolver()
    t2 = time.time() - t0

    print("\n" + "=" * 60)
    print("  COMPARACIÓN")
    print("=" * 60)
    ms1 = m1.makespan if s1 in [0, 1] else "INFEAS"
    ms2 = m2.makespan if s2 in [0, 1] else "INFEAS"
    c1 = f"{m1.costo_total:.2f}" if s1 in [0, 1] else "INFEAS"
    c2 = f"{m2.costo_total:.2f}" if s2 in [0, 1] else "INFEAS"

    print(f"   {'Métrica':<25} {'Monolítico':>12} {'Benders':>12}")
    print(f"   {'-'*25} {'-'*12} {'-'*12}")
    print(f"   {'Makespan (ut)':<25} {str(ms1):>12} {str(ms2):>12}")
    print(f"   {'Costo total':<25} {str(c1):>12} {str(c2):>12}")
    print(f"   {'Tiempo (s)':<25} {t1:>12.3f} {t2:>12.3f}")
    if t1 > 0 and t2 > 0:
        print(f"   {'Speedup':<25} {'':>12} {t1/t2:>12.2f}x")

    if s2 in [0, 1]:
        m2.generar_gantt('gantt_benders_test.png')

    return m1, m2


if __name__ == "__main__":
    test_benders()


def test_benders_grande():
    """Test con instancia más grande: 3 orígenes, 15+ rutas, 10 vehículos."""
    print("=" * 80)
    print("  TEST GRANDE: 3 orígenes, 15 rutas, 10 vehículos")
    print("=" * 80)

    rutas = {}
    rid = 1
    # Origen A1: 6 rutas
    for i in range(3):
        rutas[rid] = {'ruta': 'A1->F1', 'familias': 2, 'tamano_familia': 3,
                       'personas': 6, 'origen': 'A1', 'destino': 'F1'}
        rid += 1
    for i in range(3):
        rutas[rid] = {'ruta': 'A1->F1->R1->F2', 'familias': 1, 'tamano_familia': 4,
                       'personas': 4, 'origen': 'A1', 'destino': 'F2'}
        rid += 1
    # Origen A2: 5 rutas
    for i in range(3):
        rutas[rid] = {'ruta': 'A2->F2', 'familias': 2, 'tamano_familia': 5,
                       'personas': 10, 'origen': 'A2', 'destino': 'F2'}
        rid += 1
    for i in range(2):
        rutas[rid] = {'ruta': 'A2->R2->F3', 'familias': 3, 'tamano_familia': 3,
                       'personas': 9, 'origen': 'A2', 'destino': 'F3'}
        rid += 1
    # Origen A3: 4 rutas
    for i in range(2):
        rutas[rid] = {'ruta': 'A3->F3', 'familias': 4, 'tamano_familia': 2,
                       'personas': 8, 'origen': 'A3', 'destino': 'F3'}
        rid += 1
    for i in range(2):
        rutas[rid] = {'ruta': 'A3->R3->F1', 'familias': 2, 'tamano_familia': 4,
                       'personas': 8, 'origen': 'A3', 'destino': 'F1'}
        rid += 1

    vehiculos = [{'id': f'V{i}', 'capacity': cap, 'costo_fijo': cf}
                  for i, (cap, cf) in enumerate([
                      (20, 80), (20, 80), (25, 100), (25, 100), (30, 120),
                      (30, 120), (35, 140), (35, 140), (40, 160), (40, 160)
                  ], 1)]

    arcos = {
        ('A1', 'F1'): 5.0, ('F1', 'R1'): 3.0, ('R1', 'F2'): 4.0,
        ('A2', 'F2'): 6.0, ('A2', 'R2'): 4.0, ('R2', 'F3'): 3.0,
        ('A3', 'F3'): 4.0, ('A3', 'R3'): 3.0, ('R3', 'F1'): 5.0,
        ('F1', 'A1'): 5.0, ('F2', 'A1'): 8.0, ('F2', 'A2'): 6.0,
        ('F3', 'A2'): 7.0, ('F3', 'A3'): 4.0, ('F1', 'A3'): 8.0,
    }

    params = {
        'avg_speed_kmh': 40, 'service_time_per_person': 0.02,
        'minutes_per_unit': 15, 'horizon_hours': 24,
        'costo_km': 0.5, 'costo_fijo_base': 100,
        'max_trips_per_vehicle': 6, 'peso_makespan': 10.0,
        'solver_time_limit_sec': 120,
        'benders_max_iter': 30, 'benders_verbose': True,
    }

    total_pers = sum(r['personas'] for r in rutas.values())
    print(f"   Total rutas: {len(rutas)}, Total personas: {total_pers}")
    print(f"   Vehículos: {len(vehiculos)}")

    # MONOLÍTICO
    print("\n" + "-" * 40)
    print("  MONOLÍTICO")
    print("-" * 40)
    t0 = time.time()
    m1 = PII_Flota_Asig(rutas_problema_I=rutas, vehiculos=vehiculos, parametros_tiempo=params)
    m1.preprocesar_rutas(arcos)
    s1 = m1.resolver()
    t1 = time.time() - t0

    # BENDERS
    print("\n" + "-" * 40)
    print("  BENDERS")
    print("-" * 40)
    t0 = time.time()
    m2 = PII_Flota_Asig_Benders(rutas_problema_I=rutas, vehiculos=vehiculos, parametros_tiempo=params)
    m2.preprocesar_rutas(arcos)
    s2 = m2.resolver()
    t2 = time.time() - t0

    print("\n" + "=" * 60)
    print("  COMPARACIÓN (instancia grande)")
    print("=" * 60)
    ms1 = m1.makespan if s1 in [0, 1] else "INFEAS"
    ms2 = m2.makespan if s2 in [0, 1] else "INFEAS"
    c1 = f"{m1.costo_total:.2f}" if s1 in [0, 1] else "INFEAS"
    c2 = f"{m2.costo_total:.2f}" if s2 in [0, 1] else "INFEAS"

    print(f"   {'Métrica':<25} {'Monolítico':>12} {'Benders':>12}")
    print(f"   {'-'*25} {'-'*12} {'-'*12}")
    print(f"   {'Makespan (ut)':<25} {str(ms1):>12} {str(ms2):>12}")
    print(f"   {'Costo total':<25} {str(c1):>12} {str(c2):>12}")
    print(f"   {'Tiempo (s)':<25} {t1:>12.3f} {t2:>12.3f}")
    if t1 > 0 and t2 > 0:
        print(f"   {'Speedup':<25} {'':>12} {t1/t2:>12.2f}x")

    return m1, m2


if __name__ == "__main__":
    test_benders()
    print("\n\n")
    test_benders_grande()
