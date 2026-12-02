"""Variantes que solo existen en el benchmark (no las expone la API).

- RegistroSinLocks (versión B): el mismo registro que la versión C sin el lock de franja.
  Reproduce las dos fallas del caso: alertas perdidas (actualización perdida al sumar
  bloques) y notificaciones duplicadas (carrera de comprobar-y-crear).
- detectar_con_procesos: la fase de detección (CPU pura) en un ProcessPoolExecutor, con un
  único agregador en el proceso principal. Sirve para comparar hilos contra procesos bajo el GIL.
"""

from __future__ import annotations

import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime

from app.concurrencia import NUM_FRANJAS, ClaveAlerta, EstadoClave, franja_de
from app.evaluacion import (
    ResultadoLote,
    agrupar,
    calcular_medianas,
    construir_alertas,
    detectar,
)
from app.modelos import LecturaEntrada


class RegistroSinLocks:
    """Versión B. `pausa_s` ensancha a propósito la ventana entre leer y escribir.

    Se declara en el informe: con pausa 0 la carrera también existe, pero bajo el GIL la
    ventana es de pocas instrucciones y aparece rara vez.
    """

    def __init__(self, pausa_s: float = 0.001) -> None:
        self.pausa_s = pausa_s
        self._franjas: list[dict[ClaveAlerta, EstadoClave]] = [{} for _ in range(NUM_FRANJAS)]

    def registrar(self, clave: ClaveAlerta, inicio: int, detecciones: list, minimo: int) -> bool:
        franja = self._franjas[franja_de(clave)]
        estado = franja.get(clave)
        if estado is None:  # comprobar-y-crear el estado de la clave, sin lock
            estado = EstadoClave()
            franja[clave] = estado
        bloques, total, creada = estado.bloques, estado.total, estado.alerta_creada  # leer
        if self.pausa_s:
            time.sleep(self.pausa_s)  # ventana ensanchada (declarada)
        estado.bloques = bloques + [(inicio, detecciones)]  # escribir: pisa lo que otro escribió
        estado.total = total + len(detecciones)
        if estado.total >= minimo and not creada:  # dos workers pueden ver "no creada"
            estado.alerta_creada = True
            return True
        return False

    def grupos(self) -> dict[ClaveAlerta, list]:
        return {
            clave: [d for _, bloque in sorted(estado.bloques, key=lambda b: b[0]) for d in bloque]
            for franja in self._franjas
            for clave, estado in franja.items()
        }


# --------------------------- Detección con procesos ---------------------------
Fila = tuple[str, str, str | None, datetime, str, float, str]


def _a_filas(lecturas: list[LecturaEntrada]) -> list[Fila]:
    return [(l.plantaId, l.activoId, l.tipoActivo, l.fechaHora, l.metrica, l.valor, l.unidad) for l in lecturas]


def _detectar_bloque(args: tuple[list[Fila], dict[str, float]]):
    filas, medianas = args
    lecturas = [LecturaEntrada.model_construct(plantaId=f[0], activoId=f[1], tipoActivo=f[2], fechaHora=f[3],
                                               metrica=f[4], valor=f[5], unidad=f[6]) for f in filas]
    return detectar(lecturas, medianas)


def detectar_con_procesos(pool: ProcessPoolExecutor, lecturas: list[LecturaEntrada], workers: int) -> ResultadoLote:
    """Detección en `workers` procesos; agrupación y alertas en el proceso principal.

    El tiempo medido incluye convertir y serializar las lecturas hacia los procesos y las
    detecciones de vuelta: es el costo real de salir del GIL con procesos.
    """
    if not lecturas:
        return ResultadoLote([], 0)
    medianas = calcular_medianas(lecturas)
    filas = _a_filas(lecturas)
    tamano = (len(filas) + workers - 1) // workers
    bloques = [(filas[i:i + tamano], medianas) for i in range(0, len(filas), tamano)]
    detecciones = [d for parte in pool.map(_detectar_bloque, bloques) for d in parte]
    # Un único agregador: sin estado compartido entre procesos, no hacen falta locks.
    return ResultadoLote(construir_alertas(agrupar(detecciones)), len(lecturas))
