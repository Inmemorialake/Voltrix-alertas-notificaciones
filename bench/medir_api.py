"""Mide POST /alertas en ambos modos contra un servicio levantado (compose local o EC2).

    .venv/bin/python -m bench.medir_api http://localhost:8080

Envía el mismo lote sintético (5 000 lecturas, el máximo del contrato) varias veces por modo y
reporta la mediana de `metricas.duracionMs`, que mide evaluación + cola + despacho + PostgreSQL
dentro del servicio (no incluye la red del cliente). La primera petición de cada modo es
calentamiento. Ojo: cada petición suma ocurrencias a las alertas activas del servicio.
"""

from __future__ import annotations

import argparse
from statistics import median

import httpx

from bench.generador import generar


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("base_url")
    p.add_argument("--lecturas", type=int, default=5000)
    p.add_argument("--plantas", type=int, default=40)
    p.add_argument("--semilla", type=int, default=750023)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--repeticiones", type=int, default=5)
    args = p.parse_args()

    lote = {"lecturas": [l.model_dump(mode="json", exclude_none=True)
                         for l in generar(args.lecturas, args.plantas, args.semilla)]}
    base = None
    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=120) as cliente:
        for modo, workers in (("secuencial", 1), ("paralelo", args.workers)):
            tiempos = []
            for i in range(args.repeticiones + 1):
                r = cliente.post(f"/alertas?modo={modo}&workers={workers}", json=lote,
                                 headers={"X-Equipo-Consumidor": "equipo-3"})
                r.raise_for_status()
                cuerpo = r.json()
                if i:
                    tiempos.append(cuerpo["metricas"]["duracionMs"])
            m = median(tiempos)
            base = base or m
            print(f"{modo:<10} workers={workers:<2} alertas={len(cuerpo['alertas']):<4} "
                  f"duracionMs={tiempos} mediana={m} speedup={base / m:.2f}")


if __name__ == "__main__":
    main()
