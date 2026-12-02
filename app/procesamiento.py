"""Procesamiento de un lote de punta a punta: evaluación → cola → despacho → PostgreSQL.

- modo=secuencial (versión A): un hilo evalúa y luego despacha cada alerta, una tras otra.
- modo=paralelo (versión C): N hilos evalúan bajo locks por franja; las alertas del lote se
  encolan en la cola acotada y un pool fijo de despachadores las persiste y notifica en
  paralelo. La petición espera a que su lote termine y responde con lo que quedó guardado.

El envío de la notificación es simulado (fuera de alcance: no se mandan correos ni SMS): el
despachador espera LATENCIA_DESPACHO_MS, que representa la llamada a un proveedor externo.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.concurrencia import ColaLlena, ColaNotificaciones, Registro, RegistroPorFranjas
from app.evaluacion import EvaluadorParalelo, EvaluadorSecuencial
from app.modelos import Alerta, LecturaEntrada
from app.repositorio import BaseDatosNoDisponible, RepositorioAlertas

log = logging.getLogger("alertas.despacho")

__all__ = ["ColaLlena", "Notificador", "ProcesadorLotes", "ResultadoProcesamiento"]


class Notificador:
    """Envío simulado: espera la latencia configurada y deja la notificación en el log.

    Cada lote notifica una vez cada condición que detecta; el tipo (nueva o actualizada) lo
    decide PostgreSQL al guardar, así que entre réplicas solo una puede notificar "nueva".
    `al_enviar` permite al benchmark contar las notificaciones por clave.
    """

    def __init__(self, latencia_ms: float, al_enviar: Callable[[dict[str, Any], bool], None] | None = None) -> None:
        self.latencia_s = latencia_ms / 1000
        self.al_enviar = al_enviar

    def enviar(self, fila: dict[str, Any], nueva: bool, request_id: str) -> None:
        if self.latencia_s:
            time.sleep(self.latencia_s)  # E/S simulada: libera el GIL como una llamada de red real
        if self.al_enviar is not None:
            self.al_enviar(fila, nueva)
        log.info("notificación enviada (simulada)", extra={"campos": {
            "requestId": request_id, "alertaId": fila["id"], "activoId": fila["activo_id"],
            "metrica": fila["metrica"], "severidad": fila["severidad"],
            "tipo": "nueva" if nueva else "actualizada"}})


@dataclass
class ResultadoProcesamiento:
    lecturas_evaluadas: int
    filas: list[dict[str, Any]] = field(default_factory=list)
    nuevas: int = 0


class ProcesadorLotes:
    def __init__(
        self,
        repo: RepositorioAlertas,
        notificador: Notificador,
        despachadores: int = 4,
        capacidad_cola: int = 2000,
        espera_lote_s: float = 60.0,
    ) -> None:
        self.repo = repo
        self.notificador = notificador
        self.num_despachadores = despachadores
        self.cola = ColaNotificaciones(capacidad_cola)
        self.espera_lote_s = espera_lote_s
        self._hilos: list[threading.Thread] = []
        self._secuencial = EvaluadorSecuencial()
        self._paralelo = EvaluadorParalelo()

    # ------------------------------ ciclo de vida ------------------------------
    def iniciar(self) -> None:
        for i in range(self.num_despachadores):
            hilo = threading.Thread(target=self._despachador, name=f"despachador-{i + 1}", daemon=True)
            hilo.start()
            self._hilos.append(hilo)

    def detener(self) -> None:
        self.cola.terminar(len(self._hilos))
        for hilo in self._hilos:
            hilo.join(timeout=5)
        self._hilos.clear()

    # --------------------------------- despacho ---------------------------------
    def _despachar(self, alerta: Alerta, request_id: str) -> tuple[dict[str, Any], bool]:
        fila, nueva = self.repo.guardar_alerta(alerta)  # INSERT ... ON CONFLICT
        self.notificador.enviar(fila, nueva, request_id)
        return fila, nueva

    def _despachador(self) -> None:
        while (tarea := self.cola.tomar()) is not None:
            alerta, request_id = tarea.carga
            try:
                tarea.seguimiento.completar(tarea.indice, self._despachar(alerta, request_id))
            except BaseException as exc:  # el error vuelve a la petición; el hilo sigue vivo
                tarea.seguimiento.completar(tarea.indice, error=exc)

    def retry_after(self) -> int:
        """Segundos estimados para vaciar la cola actual, como mínimo 1."""
        espera = self.cola.pendientes() * self.notificador.latencia_s / max(self.num_despachadores, 1)
        return max(1, math.ceil(espera))

    # -------------------------------- procesamiento ------------------------------
    def procesar(self, lecturas: list[LecturaEntrada], modo: str, workers: int, request_id: str,
                 registro: Registro | None = None) -> ResultadoProcesamiento:
        if modo == "secuencial":
            evaluado = self._secuencial.evaluar(lecturas)
            resultados = [self._despachar(a, request_id) for a in evaluado.alertas]
        else:
            evaluado = self._paralelo.evaluar_con_registro(lecturas, workers, registro or RegistroPorFranjas())
            seguimiento = self.cola.encolar_lote([(a, request_id) for a in evaluado.alertas])  # ColaLlena → 429
            if not seguimiento.esperar(self.espera_lote_s):
                raise BaseDatosNoDisponible(f"el lote no terminó de despacharse en {self.espera_lote_s} s")
            if seguimiento.errores:
                raise seguimiento.errores[0]
            resultados = seguimiento.resultados
        return ResultadoProcesamiento(
            lecturas_evaluadas=evaluado.lecturas_evaluadas,
            filas=[fila for fila, _ in resultados],
            nuevas=sum(nueva for _, nueva in resultados),
        )
