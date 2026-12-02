"""Benchmark local del Avance 2. Un solo comando reproduce todo:

    .venv/bin/python -m bench.benchmark

Mide cuatro cosas, cada una en su tabla (docs/avance-2.md):

1. cpu:      evaluación en memoria (CPU pura). A secuencial, C hilos y P procesos.
2. carrera:  versión B (registro sin locks) en memoria: duplicadas y perdidas frente a A.
3. e2e:      punta a punta (evaluación + cola + despacho + PostgreSQL 16 real en Docker).
4. e2e_b:    la versión B de punta a punta: notificaciones duplicadas y alertas perdidas en BD.

Cada configuración: 1 corrida de calentamiento y N repeticiones; se reporta mediana y rango
intercuartílico. A y C se verifican contra el oráculo secuencial en TODAS las repeticiones.
Escribe CSV, resumen.md, entorno.json y gráficas PNG en bench/resultados/.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import multiprocessing
import os
import platform
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from statistics import median, quantiles

import psycopg

from app.concurrencia import RegistroPorFranjas
from app.evaluacion import EvaluadorParalelo, EvaluadorSecuencial
from app.procesamiento import Notificador, ProcesadorLotes
from app.repositorio import RepositorioPostgres
from bench.generador import generar
from bench.variantes import RegistroSinLocks, detectar_con_procesos

IMAGEN_PG = "postgres:16-alpine"
CAMPOS = ["seccion", "lecturas", "version", "workers", "latencia_ms", "pausa_ms", "repeticiones",
          "mediana_ms", "q1_ms", "q3_ms", "iqr_ms", "speedup", "eficiencia", "cpu_por_pared",
          "alertas_esperadas", "duplicadas", "perdidas", "ocurrencias_mal"]


# ------------------------------------ utilidades ------------------------------------
def clave(a) -> tuple[str, str, str]:
    return a.activoId, a.metrica, a.severidad


def sin_id(alertas) -> list[dict]:
    return sorted((a.model_dump(exclude={"id"}) for a in alertas), key=lambda d: (d["activoId"], d["metrica"], d["severidad"]))


def estadistica(tiempos: list[float]) -> dict:
    q1, q2, q3 = quantiles(tiempos, n=4, method="inclusive") if len(tiempos) > 1 else (tiempos[0],) * 3
    return {"mediana_ms": round(median(tiempos), 3), "q1_ms": round(q1, 3), "q3_ms": round(q3, 3),
            "iqr_ms": round(q3 - q1, 3), "repeticiones": len(tiempos)}


def cronometrar(fn, repeticiones: int, verificar=None) -> tuple[list[float], float]:
    """Calentamiento + repeticiones. Devuelve tiempos (ms) y tiempo de CPU del proceso / tiempo de pared."""
    verificar_si = verificar or (lambda r: None)
    verificar_si(fn())  # calentamiento (también se verifica)
    tiempos, cpu, pared = [], 0.0, 0.0
    for _ in range(repeticiones):
        c0, t0 = time.process_time(), time.perf_counter()
        resultado = fn()
        t1, c1 = time.perf_counter(), time.process_time()
        tiempos.append((t1 - t0) * 1000)
        cpu, pared = cpu + (c1 - c0), pared + (t1 - t0)
        verificar_si(resultado)
    return tiempos, cpu / pared


def entorno() -> dict:
    def leer(ruta, prefijo):
        with contextlib.suppress(OSError):
            for linea in Path(ruta).read_text().splitlines():
                if linea.startswith(prefijo):
                    return linea.split(":", 1)[1].strip() if ":" in linea else linea.split("=", 1)[1].strip('"')
        return None

    mem_kib = leer("/proc/meminfo", "MemTotal")
    docker = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"], capture_output=True, text=True)
    return {
        "fecha": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cpu": leer("/proc/cpuinfo", "model name") or platform.processor(),
        "cpus_logicas": os.cpu_count(),
        "ram_gib": round(int(mem_kib.split()[0]) / 1024 / 1024, 1) if mem_kib else None,
        "so": leer("/etc/os-release", "PRETTY_NAME") or platform.system(),
        "kernel": platform.release(),
        "python": f"{platform.python_implementation()} {platform.python_version()}",
        "gil_activo": getattr(sys, "_is_gil_enabled", lambda: True)(),
        "docker": docker.stdout.strip() or None,
    }


@contextlib.contextmanager
def postgres_docker(dsn: str | None):
    """PostgreSQL 16 con la misma configuración que el compose de EC2, en un contenedor desechable."""
    if dsn:
        yield dsn
        return
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    nombre = f"voltrix-bench-pg-{os.getpid()}"
    subprocess.run(["docker", "run", "-d", "--rm", "--name", nombre, "-e", "POSTGRES_USER=voltrix",
                    "-e", "POSTGRES_PASSWORD=bench", "-e", "POSTGRES_DB=alertas", "-p", f"127.0.0.1:{puerto}:5432",
                    IMAGEN_PG, "-c", "shared_buffers=32MB", "-c", "max_connections=20", "-c", "work_mem=2MB"],
                   check=True, capture_output=True)
    dsn = f"postgresql://voltrix:bench@127.0.0.1:{puerto}/alertas"
    try:
        limite = time.monotonic() + 90
        while True:
            try:
                psycopg.connect(dsn, connect_timeout=2).close()
                break
            except psycopg.OperationalError:
                if time.monotonic() > limite:
                    raise
                time.sleep(0.5)
        yield dsn
    finally:
        subprocess.run(["docker", "rm", "-f", nombre], capture_output=True)


# ------------------------------- 1. CPU en memoria -------------------------------
def seccion_cpu(args, filas: list[dict]) -> None:
    secuencial, paralelo = EvaluadorSecuencial(), EvaluadorParalelo()
    for cantidad in args.lotes:
        lecturas = generar(cantidad, args.plantas, args.semilla)
        esperado = sin_id(secuencial.evaluar(lecturas).alertas)

        def exacto(resultado, nombre):
            if sin_id(resultado.alertas) != esperado:
                raise RuntimeError(f"{nombre} difiere del oráculo secuencial ({cantidad} lecturas)")

        base_t, base_cpu = cronometrar(lambda: secuencial.evaluar(lecturas), args.repeticiones)
        base = median(base_t)
        filas.append(fila("cpu", cantidad, "A secuencial", 1, base_t, base, base_cpu, len(esperado)))
        print(f"  cpu {cantidad:>6} A secuencial        {base:9.1f} ms")
        for w in args.workers:
            t, c = cronometrar(lambda: paralelo.evaluar(lecturas, w), args.repeticiones,
                               lambda r: exacto(r, "C hilos"))
            filas.append(fila("cpu", cantidad, "C hilos", w, t, base, c, len(esperado)))
            print(f"  cpu {cantidad:>6} C hilos     w={w:<2}   {median(t):9.1f} ms  ×{base / median(t):.2f}")
        for w in args.workers:
            ctx = multiprocessing.get_context("forkserver")
            with ProcessPoolExecutor(max_workers=w, mp_context=ctx) as pool:
                t, c = cronometrar(lambda: detectar_con_procesos(pool, lecturas, w), args.repeticiones,
                                   lambda r: exacto(r, "P procesos"))
            filas.append(fila("cpu", cantidad, "P procesos", w, t, base, c, len(esperado)))
            print(f"  cpu {cantidad:>6} P procesos  w={w:<2}   {median(t):9.1f} ms  ×{base / median(t):.2f}")


def fila(seccion, lecturas, version, workers, tiempos, base, cpu, esperadas, **extra) -> dict:
    est = estadistica(tiempos)
    speedup = base / est["mediana_ms"] if base else None
    return {"seccion": seccion, "lecturas": lecturas, "version": version, "workers": workers,
            "latencia_ms": extra.pop("latencia_ms", ""), "pausa_ms": extra.pop("pausa_ms", ""), **est,
            "speedup": round(speedup, 3) if speedup else "", "eficiencia": round(speedup / workers, 3) if speedup else "",
            "cpu_por_pared": round(cpu, 2) if cpu is not None else "", "alertas_esperadas": esperadas,
            "duplicadas": extra.pop("duplicadas", 0), "perdidas": extra.pop("perdidas", 0),
            "ocurrencias_mal": extra.pop("ocurrencias_mal", 0)}


# ------------------------------ 2. Carrera en memoria ------------------------------
def comparar(esperado: dict, claves_y_ocurrencias: list[tuple[tuple, int]]) -> tuple[int, int, int]:
    """(duplicadas, perdidas, ocurrencias_mal) de un resultado frente al oráculo."""
    cuenta = Counter(k for k, _ in claves_y_ocurrencias)
    duplicadas = sum(n - 1 for n in cuenta.values())
    perdidas = len(esperado.keys() - cuenta.keys())
    ocurr_mal = sum(1 for k, oc in claves_y_ocurrencias if esperado.get(k) != oc)
    return duplicadas, perdidas, ocurr_mal


def seccion_carrera(args, filas: list[dict]) -> None:
    paralelo = EvaluadorParalelo()
    for cantidad in args.lotes_carrera:
        lecturas = generar(cantidad, args.plantas, args.semilla)
        esperado = {clave(a): a.ocurrencias for a in EvaluadorSecuencial().evaluar(lecturas).alertas}
        for pausa_ms in args.pausas_b:
            for w in args.workers_b:
                tiempos, totales = [], [0, 0, 0]
                for _ in range(args.repeticiones_b):
                    t0 = time.perf_counter()
                    r = paralelo.evaluar_con_registro(lecturas, w, RegistroSinLocks(pausa_ms / 1000))
                    tiempos.append((time.perf_counter() - t0) * 1000)
                    for i, v in enumerate(comparar(esperado, [(clave(a), a.ocurrencias) for a in r.alertas])):
                        totales[i] += v
                filas.append(fila("carrera", cantidad, "B sin locks", w, tiempos, None, None, len(esperado),
                                  pausa_ms=pausa_ms, duplicadas=totales[0], perdidas=totales[1],
                                  ocurrencias_mal=totales[2]))
                print(f"  carrera {cantidad:>6} B w={w} pausa={pausa_ms} ms: duplicadas={totales[0]} "
                      f"perdidas={totales[1]} ocurrencias_mal={totales[2]} en {args.repeticiones_b} corridas")


# ------------------------------- 3 y 4. Punta a punta -------------------------------
class Medidor:
    """Corre lotes por ProcesadorLotes contra PostgreSQL real y verifica el estado final en BD."""

    def __init__(self, dsn: str, max_workers: int) -> None:
        self.repo = RepositorioPostgres(dsn, max_conexiones=max_workers + 2)
        self.repo.abrir()
        self.admin = psycopg.connect(dsn, autocommit=True)
        self._lock = threading.Lock()
        self.notificaciones: list[tuple] = []

    def cerrar(self) -> None:
        self.admin.close()
        self.repo.cerrar()

    def _al_enviar(self, fila_bd, nueva) -> None:
        with self._lock:
            self.notificaciones.append((fila_bd["activo_id"], fila_bd["metrica"], fila_bd["severidad"]))

    def correr(self, lecturas, modo, w, latencia_ms, repeticiones, esperado, registro=None, estricto=True):
        procesador = ProcesadorLotes(self.repo, Notificador(latencia_ms, self._al_enviar),
                                     despachadores=w, capacidad_cola=100_000)
        procesador.iniciar()
        tiempos, totales = [], [0, 0, 0]
        try:
            for i in range(repeticiones + 1):  # la primera es calentamiento
                self.admin.execute("TRUNCATE alerta")
                self.notificaciones.clear()
                t0 = time.perf_counter()
                procesador.procesar(lecturas, modo, w, "bench", registro=registro() if registro else None)
                ms = (time.perf_counter() - t0) * 1000
                en_bd = {(r[0], r[1], r[2]): r[3] for r in self.admin.execute(
                    "SELECT activo_id, metrica, severidad, ocurrencias FROM alerta WHERE estado = 'activa'")}
                cuenta = Counter(self.notificaciones)
                dup = sum(n - 1 for n in cuenta.values())
                perd = len(esperado.keys() - en_bd.keys())
                mal = sum(1 for k, oc in en_bd.items() if esperado.get(k) != oc)
                if estricto and (dup or perd or mal or len(en_bd) != len(esperado)):
                    raise RuntimeError(f"{modo} w={w} difiere del oráculo: dup={dup} perd={perd} mal={mal}")
                if i:
                    tiempos.append(ms)
                    totales = [totales[0] + dup, totales[1] + perd, totales[2] + mal]
        finally:
            procesador.detener()
        return tiempos, totales


def seccion_e2e(args, filas: list[dict], dsn: str) -> None:
    lecturas = generar(args.lote_e2e, args.plantas, args.semilla)
    esperado = {clave(a): a.ocurrencias for a in EvaluadorSecuencial().evaluar(lecturas).alertas}
    medidor = Medidor(dsn, max(args.workers + args.workers_b))
    try:
        for lat in args.latencias:
            t, _ = medidor.correr(lecturas, "secuencial", 1, lat, args.repeticiones, esperado)
            base = median(t)
            filas.append(fila("e2e", args.lote_e2e, "A secuencial", 1, t, base, None, len(esperado), latencia_ms=lat))
            print(f"  e2e lat={lat:>3} ms A secuencial     {base:9.1f} ms")
            for w in args.workers:
                t, _ = medidor.correr(lecturas, "paralelo", w, lat, args.repeticiones, esperado)
                filas.append(fila("e2e", args.lote_e2e, "C hilos", w, t, base, None, len(esperado), latencia_ms=lat))
                print(f"  e2e lat={lat:>3} ms C hilos  w={w:<2}   {median(t):9.1f} ms  ×{base / median(t):.2f}")
        lat = args.latencias[0]
        for pausa_ms in args.pausas_b:
            for w in args.workers_b:
                t, tot = medidor.correr(lecturas, "paralelo", w, lat, args.repeticiones_b, esperado,
                                        registro=lambda: RegistroSinLocks(pausa_ms / 1000), estricto=False)
                filas.append(fila("e2e_b", args.lote_e2e, "B sin locks", w, t, None, None, len(esperado),
                                  latencia_ms=lat, pausa_ms=pausa_ms, duplicadas=tot[0], perdidas=tot[1],
                                  ocurrencias_mal=tot[2]))
                print(f"  e2e_b w={w} pausa={pausa_ms} ms: notificaciones duplicadas={tot[0]} perdidas={tot[1]} "
                      f"ocurrencias_mal={tot[2]} en {args.repeticiones_b} corridas")
    finally:
        medidor.cerrar()


# ---------------------------------- salidas ----------------------------------
def num(v, dec=1) -> str:
    return f"{v:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".") if v != "" else "—"


def resumen_md(filas: list[dict], env: dict, args) -> str:
    def tabla(seccion, extra):
        filtradas = [f for f in filas if f["seccion"] == seccion]
        cab = ["Lecturas", "Versión", "Workers", *[c for c, _ in extra]]
        lineas = ["| " + " | ".join(cab) + " |", "|" + " --- |" * len(cab)]
        for f in filtradas:
            lineas.append("| " + " | ".join([num(f["lecturas"], 0), f["version"], str(f["workers"]),
                                             *[fn(f) for _, fn in extra]]) + " |")
        return "\n".join(lineas)

    tiempo = [("Mediana (ms)", lambda f: num(f["mediana_ms"])), ("RIC (ms)", lambda f: num(f["iqr_ms"]))]
    speed = [("Speedup", lambda f: num(f["speedup"], 2)), ("Eficiencia", lambda f: num(f["eficiencia"], 2))]
    fallas = [("Duplicadas", lambda f: str(f["duplicadas"])), ("Perdidas", lambda f: str(f["perdidas"])),
              ("Ocurrencias mal", lambda f: str(f["ocurrencias_mal"])), ("Corridas", lambda f: str(f["repeticiones"]))]
    lat = [("Latencia (ms)", lambda f: str(f["latencia_ms"]))]
    pausa = [("Pausa (ms)", lambda f: str(f["pausa_ms"]))]
    return f"""# Resultados del benchmark ({env['fecha']})

Equipo: {env['cpu']}, {env['cpus_logicas']} CPU lógicas, {env['ram_gib']} GiB de RAM, {env['so']}
(kernel {env['kernel']}), {env['python']} (GIL activo: {env['gil_activo']}), Docker {env['docker']}.
Semilla {args.semilla}, {args.plantas} plantas, calentamiento + {args.repeticiones} repeticiones (B: {args.repeticiones_b}).
RIC = rango intercuartílico (Q3 − Q1). CPU/pared = tiempo de CPU del proceso / tiempo de pared.

## 1. Evaluación en memoria (CPU pura)

{tabla("cpu", [*tiempo, *speed, ("CPU/pared", lambda f: num(f["cpu_por_pared"], 2))])}

## 2. Versión B en memoria (sin locks)

{tabla("carrera", [*pausa, *fallas, ("Mediana (ms)", lambda f: num(f["mediana_ms"]))])}

## 3. Punta a punta (evaluación + cola + despacho + PostgreSQL)

{tabla("e2e", [*lat, *tiempo, *speed])}

## 4. Versión B de punta a punta

{tabla("e2e_b", [*lat, *pausa, *fallas, ("Mediana (ms)", lambda f: num(f["mediana_ms"]))])}
"""


def graficas(filas: list[dict], salida: Path, lote_cpu: int, lote_e2e: int) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    azul, naranja, aqua, gris, texto = "#257de0", "#f47230", "#00b894", "#8a8a8a", "#191919"
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": "#c8c8c8", "axes.labelcolor": texto,
                         "xtick.color": "#666666", "ytick.color": "#666666", "axes.spines.top": False,
                         "axes.spines.right": False, "axes.grid": True, "grid.color": "#ececec", "grid.linewidth": 0.8})

    def serie(seccion, version, lecturas, **filtro):
        sel = [f for f in filas if f["seccion"] == seccion and f["version"] == version and f["lecturas"] == lecturas
               and all(f[k] == v for k, v in filtro.items())]
        return sorted(sel, key=lambda f: f["workers"])

    paneles = [
        (f"Evaluación en memoria (CPU), {lote_cpu:,} lecturas".replace(",", "."),
         [("Hilos (C)", azul, "o", serie("cpu", "C hilos", lote_cpu)),
          ("Procesos (P)", naranja, "s", serie("cpu", "P procesos", lote_cpu))],
         serie("cpu", "A secuencial", lote_cpu)),
        (f"Punta a punta con PostgreSQL, {lote_e2e:,} lecturas".replace(",", "."),
         [(f"Hilos, despacho {lat} ms", c, m, serie("e2e", "C hilos", lote_e2e, latencia_ms=lat))
          for lat, c, m in ((20, azul, "o"), (0, aqua, "^"))],
         None),
    ]

    for nombre, metrica, etiqueta_y in (("tiempo_vs_workers.png", "mediana_ms", "Tiempo, mediana (ms)"),
                                         ("speedup_vs_workers.png", "speedup", "Speedup frente a la versión A")):
        fig, ejes = plt.subplots(1, 2, figsize=(11, 4.2), constrained_layout=True)
        for eje, (titulo, series, base) in zip(ejes, paneles):
            ws = sorted({f["workers"] for _, _, _, s in series for f in s})
            if metrica == "speedup":
                eje.plot(ws, ws, ls="--", lw=1, color=gris)
                eje.annotate("ideal", (ws[-1], ws[-1]), textcoords="offset points", xytext=(-4, -12),
                             ha="right", color="#666666", fontsize=9)
                eje.axhline(1, lw=1, color=gris)
            for etiqueta, color, marca, s in series:
                if not s:
                    continue
                x = [f["workers"] for f in s]
                y = [f[metrica] for f in s]
                kw = {}
                if metrica == "mediana_ms":
                    kw["yerr"] = [[f["mediana_ms"] - f["q1_ms"] for f in s], [f["q3_ms"] - f["mediana_ms"] for f in s]]
                eje.errorbar(x, y, color=color, marker=marca, ms=7, lw=2, capsize=3, label=etiqueta,
                             mec="white", mew=1.5, **kw)
                eje.annotate(f"{etiqueta}: {num(y[-1], 2 if metrica == 'speedup' else 0)}", (x[-1], y[-1]),
                             textcoords="offset points", xytext=(6, 0), va="center", color=texto, fontsize=9)
            if metrica == "mediana_ms":
                bases = [(base, "A secuencial")] if base else [
                    (serie("e2e", "A secuencial", lote_e2e, latencia_ms=lat), f"A, despacho {lat} ms") for lat in (20, 0)]
                for b, etiqueta in bases:
                    if b:
                        eje.axhline(b[0]["mediana_ms"], ls="--", lw=1, color=gris)
                        eje.annotate(etiqueta, (ws[-1], b[0]["mediana_ms"]), textcoords="offset points",
                                     xytext=(0, -4), ha="right", va="top", color="#666666", fontsize=9)
                eje.set_ylim(bottom=0)
            eje.set_xticks(ws)
            eje.set_xlim(ws[0] - 0.5, ws[-1] + 3)
            eje.set_xlabel("Workers")
            eje.set_ylabel(etiqueta_y)
            eje.set_title(titulo, loc="left", fontsize=11, color=texto)
            eje.legend(frameon=False, loc="upper left" if metrica == "speedup" else "center right")
        fig.savefig(salida / nombre, dpi=150)
        plt.close(fig)


def leer_csv(ruta: Path) -> list[dict]:
    def valor(v: str):
        for tipo in (int, float):
            with contextlib.suppress(ValueError):
                return tipo(v)
        return v

    with ruta.open(encoding="utf-8") as archivo:
        return [{k: valor(v) for k, v in f.items()} for f in csv.DictReader(archivo)]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lotes", nargs="+", type=int, default=[5000, 20000, 50000], help="tamaños para la sección cpu")
    p.add_argument("--plantas", type=int, default=40)
    p.add_argument("--workers", nargs="+", type=int, default=[1, 2, 4, 8])
    p.add_argument("--repeticiones", type=int, default=5)
    p.add_argument("--semilla", type=int, default=750023)
    p.add_argument("--lotes-carrera", nargs="+", type=int, default=[5000, 20000])
    p.add_argument("--workers-b", nargs="+", type=int, default=[2, 4, 8])
    p.add_argument("--pausas-b", nargs="+", type=float, default=[0, 1], help="pausa declarada de B, en ms")
    p.add_argument("--repeticiones-b", type=int, default=10)
    p.add_argument("--lote-e2e", type=int, default=5000, help="máximo del contrato para un lote")
    p.add_argument("--latencias", nargs="+", type=int, default=[20, 0], help="LATENCIA_DESPACHO_MS simulada")
    p.add_argument("--database-url", help="usar este PostgreSQL en vez de levantar uno en Docker")
    p.add_argument("--sin-e2e", action="store_true", help="omitir las secciones con PostgreSQL")
    p.add_argument("--salida", type=Path, default=Path("bench/resultados"))
    p.add_argument("--solo-graficas", action="store_true", help="regenerar las PNG desde resultados.csv")
    args = p.parse_args()
    args.salida.mkdir(parents=True, exist_ok=True)
    if args.solo_graficas:
        graficas(leer_csv(args.salida / "resultados.csv"), args.salida, max(args.lotes), args.lote_e2e)
        return

    env = entorno()
    print(json.dumps(env, ensure_ascii=False))
    filas: list[dict] = []
    t0 = time.perf_counter()
    print("1. Evaluación en memoria"); seccion_cpu(args, filas)
    print("2. Versión B en memoria"); seccion_carrera(args, filas)
    if not args.sin_e2e:
        print("3-4. Punta a punta con PostgreSQL en Docker")
        with postgres_docker(args.database_url) as dsn:
            seccion_e2e(args, filas, dsn)
    env["duracion_total_s"] = round(time.perf_counter() - t0, 1)

    with (args.salida / "resultados.csv").open("w", encoding="utf-8", newline="") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=CAMPOS)
        escritor.writeheader()
        escritor.writerows(filas)
    (args.salida / "entorno.json").write_text(json.dumps(env, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.salida / "resumen.md").write_text(resumen_md(filas, env, args), encoding="utf-8")
    if not args.sin_e2e:
        graficas(filas, args.salida, max(args.lotes), args.lote_e2e)
    print(f"Listo en {env['duracion_total_s']} s: {args.salida}/ (resultados.csv, resumen.md, entorno.json, *.png)")


if __name__ == "__main__":
    main()
