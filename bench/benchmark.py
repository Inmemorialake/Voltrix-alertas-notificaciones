"""Benchmark local del evaluador, sin red ni base de datos."""

import argparse
import csv
import os
import platform
import random
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

from app.concurrencia import NUM_FRANJAS, RegistroPorFranjas
from app.evaluacion import EvaluadorParalelo, EvaluadorSecuencial
from app.modelos import LecturaEntrada


class RegistroSinLocks(RegistroPorFranjas):
    def agregar(self, clave, inicio, detecciones):
        franja = hash(clave[0]) % NUM_FRANJAS
        grupos = self._franjas[franja]
        anteriores = grupos.get(clave, [])
        # Amplia intencionalmente la ventana de lectura-modificacion-escritura.
        time.sleep(0.001)
        grupos[clave] = anteriores + [(inicio, detecciones)]


def generar(cantidad, plantas, semilla):
    azar = random.Random(semilla)
    inicio = datetime(2026, 11, 26, tzinfo=timezone.utc)
    lecturas = []
    for i in range(cantidad):
        planta = f"PL-{azar.randint(1, plantas):03d}"
        violacion = azar.random() < 0.05
        if violacion:
            planta = f"PL-{azar.randint(1, min(4, plantas)):03d}"
        lecturas.append(LecturaEntrada(
            plantaId=planta, activoId=f"{planta}-BB-01",
            fechaHora=inicio + timedelta(seconds=i), metrica="temperatura",
            valor=46 if violacion else 39, unidad="C",
        ))
    return lecturas


def clave(alerta):
    return alerta.activoId, alerta.metrica, alerta.severidad


def diferencias(esperadas, obtenidas):
    cuentas = Counter(map(clave, obtenidas))
    esperadas_por_clave = {clave(a): a.ocurrencias for a in esperadas}
    obtenidas_por_clave = Counter()
    for alerta in obtenidas:
        obtenidas_por_clave[clave(alerta)] += alerta.ocurrencias
    return {
        "duplicadas": sum(max(n - 1, 0) for n in cuentas.values()),
        "perdidas": len(esperadas_por_clave.keys() - cuentas.keys()),
        "ocurrencias_perdidas": sum(
            max(n - obtenidas_por_clave[k], 0) for k, n in esperadas_por_clave.items()
        ),
    }


def cuerpos(alertas):
    return [a.model_dump(exclude={"id"}) for a in alertas]


def medir(nombre, workers, evaluar, esperadas, repeticiones):
    evaluar()  # calentamiento
    tiempos = []
    peores = {"duplicadas": 0, "perdidas": 0, "ocurrencias_perdidas": 0}
    for _ in range(repeticiones):
        inicio = time.perf_counter_ns()
        resultado = evaluar()
        tiempos.append((time.perf_counter_ns() - inicio) / 1_000_000)
        if nombre != "sin_locks" and cuerpos(esperadas) != cuerpos(resultado.alertas):
            raise RuntimeError(f"{nombre} difiere de la referencia secuencial")
        for metrica, valor in diferencias(esperadas, resultado.alertas).items():
            peores[metrica] = max(peores[metrica], valor)
    return {"version": nombre, "workers": workers, "mediana_ms": median(tiempos), **peores}


def entero_positivo(valor):
    numero = int(valor)
    if numero < 1:
        raise argparse.ArgumentTypeError("debe ser mayor que cero")
    return numero


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lotes", nargs="+", type=entero_positivo, default=[1000, 10000, 50000])
    parser.add_argument("--plantas", nargs="+", type=entero_positivo, default=[40, 80])
    parser.add_argument("--workers", nargs="+", type=entero_positivo, default=[1, 2, 4, 8])
    parser.add_argument("--repeticiones", type=entero_positivo, default=5)
    parser.add_argument("--semilla", type=int, default=750023)
    parser.add_argument("--csv", type=Path, default=Path("bench/resultados.csv"))
    args = parser.parse_args()

    print(f"{platform.platform()} | Python {platform.python_version()} | {os.cpu_count()} CPU logicas")
    secuencial = EvaluadorSecuencial()
    paralelo = EvaluadorParalelo()
    filas = []
    for plantas in args.plantas:
        for cantidad in args.lotes:
            lecturas = generar(cantidad, plantas, args.semilla)
            esperadas = secuencial.evaluar(lecturas).alertas
            base = medir("secuencial", 1, lambda: secuencial.evaluar(lecturas),
                         esperadas, args.repeticiones)
            mediciones = [base]
            for workers in args.workers:
                mediciones.append(medir(
                    "sin_locks", workers,
                    lambda: paralelo.evaluar_con_registro(lecturas, workers, RegistroSinLocks()),
                    esperadas, args.repeticiones,
                ))
                mediciones.append(medir(
                    "con_locks", workers, lambda: paralelo.evaluar(lecturas, workers),
                    esperadas, args.repeticiones,
                ))
            for medicion in mediciones:
                speedup = base["mediana_ms"] / medicion["mediana_ms"]
                filas.append({
                    "plantas": plantas, "lecturas": cantidad, **medicion,
                    "speedup": round(speedup, 4), "eficiencia": round(speedup / medicion["workers"], 4),
                })

    with args.csv.open("w", encoding="utf-8", newline="") as archivo:
        writer = csv.DictWriter(archivo, fieldnames=list(filas[0]))
        writer.writeheader()
        writer.writerows(filas)
    print(f"{len(filas)} mediciones agregadas en {args.csv}")


if __name__ == "__main__":
    main()
