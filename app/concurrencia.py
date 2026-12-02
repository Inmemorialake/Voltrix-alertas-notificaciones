"""Recursos compartidos del núcleo concurrente (docs/diseno.md, sección 5).

1. RegistroPorFranjas: contador de violaciones y registro de alertas activas de un lote,
   compartido por los workers de evaluación. 64 locks; la clave usa el de su franja.
2. ColaNotificaciones: `queue.Queue(maxsize)` entre la API (productora) y los despachadores
   (consumidores). Si no hay espacio para el lote completo, ColaLlena → 429 SOBRECARGA.
3. SeguimientoLote: la petición espera a que los despachadores terminen sus alertas.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field
from typing import Any, Generic, Protocol, TypeVar

T = TypeVar("T")
ClaveAlerta = tuple[str, str, str]  # (activoId, metrica, severidad)
NUM_FRANJAS = 64


def franja_de(clave: ClaveAlerta) -> int:
    return hash(clave[0]) % NUM_FRANJAS


@dataclass
class EstadoClave(Generic[T]):
    """Lo que el lote sabe de una clave: bloques de detecciones y si ya se creó su alerta."""

    bloques: list[tuple[int, list[T]]] = field(default_factory=list)
    total: int = 0
    alerta_creada: bool = False


class Registro(Protocol[T]):
    def registrar(self, clave: ClaveAlerta, inicio: int, detecciones: list[T], minimo: int) -> bool: ...
    def grupos(self) -> dict[ClaveAlerta, list[T]]: ...


class RegistroPorFranjas(Generic[T]):
    """Versión C: sumar al contador y comprobar-y-crear la alerta son atómicos bajo el lock de franja."""

    def __init__(self) -> None:
        self._locks = [threading.Lock() for _ in range(NUM_FRANJAS)]
        self._franjas: list[dict[ClaveAlerta, EstadoClave[T]]] = [{} for _ in range(NUM_FRANJAS)]

    def registrar(self, clave: ClaveAlerta, inicio: int, detecciones: list[T], minimo: int) -> bool:
        """Suma las detecciones del bloque. True si esta llamada creó la alerta (y debe notificarse)."""
        franja = franja_de(clave)
        with self._locks[franja]:
            estado = self._franjas[franja].setdefault(clave, EstadoClave())
            estado.bloques.append((inicio, detecciones))
            estado.total += len(detecciones)
            if estado.total >= minimo and not estado.alerta_creada:
                estado.alerta_creada = True
                return True
            return False

    def grupos(self) -> dict[ClaveAlerta, list[T]]:
        # Se llama después de reunir a los workers. El orden del bloque desempata fechas iguales.
        return {
            clave: [d for _, bloque in sorted(estado.bloques, key=lambda b: b[0]) for d in bloque]
            for franja in self._franjas
            for clave, estado in franja.items()
        }


# --------------------------------- Cola y despacho ---------------------------------
class ColaLlena(Exception):
    """No hay espacio para el lote completo: la API responde 429 SOBRECARGA con Retry-After."""

    def __init__(self, pendientes: int, capacidad: int) -> None:
        super().__init__(f"cola de notificaciones llena ({pendientes}/{capacidad})")
        self.pendientes = pendientes
        self.capacidad = capacidad


class SeguimientoLote:
    """Cuenta las alertas de un lote que faltan por despachar; la petición espera en `esperar`."""

    def __init__(self, total: int) -> None:
        self._lock = threading.Lock()
        self._faltan = total
        self._listo = threading.Event()
        self.resultados: list[Any] = [None] * total
        self.errores: list[BaseException] = []
        if total == 0:
            self._listo.set()

    def completar(self, indice: int, resultado: Any = None, error: BaseException | None = None) -> None:
        with self._lock:
            self.resultados[indice] = resultado
            if error is not None:
                self.errores.append(error)
            self._faltan -= 1
            if self._faltan == 0:
                self._listo.set()

    def esperar(self, timeout: float | None = None) -> bool:
        return self._listo.wait(timeout)


@dataclass(frozen=True)
class Tarea:
    seguimiento: SeguimientoLote
    indice: int
    carga: Any


class ColaNotificaciones:
    """`queue.Queue(maxsize)` con encolado todo-o-nada por lote.

    `queue.Queue` ya es thread-safe para un put o un get. El lock de productores hace atómico
    "¿cabe el lote completo? → encolarlo": así un lote nunca queda a medio encolar (se
    persistiría una parte y el reintento del consumidor contaría dos veces esas ocurrencias).
    Los consumidores solo sacan elementos, así que el espacio comprobado no puede disminuir.
    """

    def __init__(self, capacidad: int) -> None:
        self.capacidad = capacidad
        self._cola: queue.Queue[Tarea | None] = queue.Queue(maxsize=capacidad)
        self._lock_productores = threading.Lock()

    def encolar_lote(self, cargas: list[Any]) -> SeguimientoLote:
        seguimiento = SeguimientoLote(len(cargas))
        with self._lock_productores:
            pendientes = self._cola.qsize()
            if pendientes + len(cargas) > self.capacidad:
                raise ColaLlena(pendientes, self.capacidad)
            for i, carga in enumerate(cargas):
                self._cola.put_nowait(Tarea(seguimiento, i, carga))
        return seguimiento

    def tomar(self) -> Tarea | None:
        return self._cola.get()

    def terminar(self, consumidores: int) -> None:
        for _ in range(consumidores):
            self._cola.put(None)  # una píldora por despachador

    def pendientes(self) -> int:
        return self._cola.qsize()
