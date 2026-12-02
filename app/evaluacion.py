"""Evaluación de lecturas contra umbrales."""

from __future__ import annotations

import statistics
import uuid
from abc import ABC, abstractmethod
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone

from app.concurrencia import Registro, RegistroPorFranjas
from app.modelos import Alerta, LecturaEntrada


@dataclass(frozen=True)
class Umbral:
    id: str
    tipo_activo: str
    metrica_entrada: str  # la que llega de Telemetría
    metrica: str  # la que se evalúa y se registra en la alerta
    operador: str  # gt | fuera_rango
    advertencia: float
    critico: float
    critico_inferior: float | None = None
    lecturas_minimas: int = 3


# Mismos valores que app/migraciones/002_semilla.sql (docs/diseno.md, sección 3).
UMBRALES: dict[tuple[str, str], Umbral] = {
    (u.tipo_activo, u.metrica_entrada): u
    for u in (
        Umbral("UMB-BB-TEMPERATURA", "banco_baterias", "temperatura", "temperatura", "gt", 40, 45),
        Umbral("UMB-PS-CAIDA", "panel_solar", "potencia", "caida_potencia", "gt", 20, 40),
        Umbral("UMB-TB-VIENTO", "turbina", "velocidad_viento", "velocidad_viento", "fuera_rango", 20, 25, 3),
    )
}

SEGMENTO_TIPO = {"PS": "panel_solar", "TB": "turbina", "BB": "banco_baterias"}


def tipo_de_activo(lectura: LecturaEntrada) -> str | None:
    """`tipoActivo` de la lectura o, si falta, el segmento del ID del Inventario (PL-002-BB-01)."""
    if lectura.tipoActivo:
        return lectura.tipoActivo
    for segmento in lectura.activoId.upper().split("-"):
        if segmento in SEGMENTO_TIPO:
            return SEGMENTO_TIPO[segmento]
    return None


def clasificar(umbral: Umbral, valor: float) -> tuple[str, float] | None:
    """Devuelve (severidad, umbral aplicado) o None si el valor está en rango."""
    if umbral.operador == "fuera_rango" and umbral.critico_inferior is not None and valor < umbral.critico_inferior:
        return "critica", umbral.critico_inferior
    if valor > umbral.critico:
        return "critica", umbral.critico
    if valor > umbral.advertencia:
        return "advertencia", umbral.advertencia
    return None


@dataclass
class Deteccion:
    umbral: Umbral
    plantaId: str
    activoId: str
    severidad: str
    umbral_aplicado: float
    valor: float
    fecha: datetime


@dataclass
class ResultadoLote:
    alertas: list[Alerta]
    lecturas_evaluadas: int


def calcular_medianas(lecturas: list[LecturaEntrada]) -> dict[str, float]:
    # La caída de un panel se mide contra la mediana de su potencia en el lote.
    potencias: dict[str, list[float]] = defaultdict(list)
    for lec in lecturas:
        if lec.metrica == "potencia" and tipo_de_activo(lec) == "panel_solar":
            potencias[lec.activoId].append(lec.valor)
    return {activo: statistics.median(v) for activo, v in potencias.items()}


def detectar(lecturas: list[LecturaEntrada], medianas: dict[str, float]) -> list[Deteccion]:
    detecciones = []
    for lec in lecturas:
        tipo = tipo_de_activo(lec)
        umbral = UMBRALES.get((tipo, lec.metrica)) if tipo else None
        if umbral is None:
            continue
        valor = lec.valor
        if umbral.metrica == "caida_potencia":
            mediana = medianas.get(lec.activoId, 0)
            if mediana <= 0:
                continue
            valor = round(max(0.0, (mediana - lec.valor) / mediana * 100), 2)
        clase = clasificar(umbral, valor)
        if clase:
            detecciones.append(Deteccion(umbral, lec.plantaId, lec.activoId, clase[0], clase[1], valor, lec.fechaHora))
    return detecciones


def clave(det: Deteccion) -> tuple[str, str, str]:
    return det.activoId, det.umbral.metrica, det.severidad


def agrupar(detecciones: list[Deteccion]) -> dict[tuple[str, str, str], list[Deteccion]]:
    grupos: dict[tuple[str, str, str], list[Deteccion]] = defaultdict(list)
    for det in detecciones:
        grupos[clave(det)].append(det)
    return grupos


def construir_alerta(clave_alerta: tuple[str, str, str], dets: list[Deteccion]) -> Alerta:
    activo, metrica, severidad = clave_alerta
    umbral = dets[0].umbral
    # Orden estable: el orden de llegada desempata fechas iguales.
    dets = sorted(dets, key=lambda d: d.fecha)
    primera = dets[0].fecha.astimezone(timezone.utc)
    return Alerta(
        id=f"ALR-{primera:%Y%m%d}-{uuid.uuid4().hex[:8]}",
        plantaId=dets[-1].plantaId,
        activoId=activo,
        tipoActivo=umbral.tipo_activo,
        metrica=metrica,
        valorObservado=dets[-1].valor,
        umbralAplicado=dets[-1].umbral_aplicado,
        severidad=severidad,
        estado="activa",
        ocurrencias=len(dets),
        primeraDeteccion=primera,
        ultimaDeteccion=dets[-1].fecha.astimezone(timezone.utc),
    )


def construir_alertas(grupos: dict[tuple[str, str, str], list[Deteccion]]) -> list[Alerta]:
    """Una alerta por clave con al menos `lecturasMinimas` violaciones (versión secuencial)."""
    return [construir_alerta(k, dets) for k, dets in sorted(grupos.items())
            if len(dets) >= dets[0].umbral.lecturas_minimas]


class Evaluador(ABC):
    modo: str

    @abstractmethod
    def evaluar(self, lecturas: list[LecturaEntrada], workers: int) -> ResultadoLote: ...


class EvaluadorSecuencial(Evaluador):
    """Línea base de un hilo (versión A del benchmark) y oráculo de resultados."""

    modo = "secuencial"

    def evaluar(self, lecturas: list[LecturaEntrada], workers: int = 1) -> ResultadoLote:
        return ResultadoLote(alertas=construir_alertas(agrupar(detectar(lecturas, calcular_medianas(lecturas)))),
                             lecturas_evaluadas=len(lecturas))


class EvaluadorParalelo(Evaluador):
    """Versión C: N hilos evalúan bloques y registran violaciones bajo locks por franja.

    Cada worker detecta las violaciones de su bloque y las suma al registro compartido. Sumar
    al contador y comprobar-y-crear la alerta ocurren bajo el lock de franja de la clave, así
    que cada clave se crea (y se notifica) una sola vez y ningún bloque se pierde.
    """

    modo = "paralelo"

    def evaluar(self, lecturas: list[LecturaEntrada], workers: int) -> ResultadoLote:
        return self.evaluar_con_registro(lecturas, workers, RegistroPorFranjas())

    def evaluar_con_registro(self, lecturas: list[LecturaEntrada], workers: int, registro: Registro) -> ResultadoLote:
        if not lecturas:
            return ResultadoLote([], 0)
        # La mediana de cada panel se calcula antes de repartir: todos los bloques usan la misma.
        medianas = calcular_medianas(lecturas)
        tamano = (len(lecturas) + workers - 1) // workers
        inicios = range(0, len(lecturas), tamano)

        def evaluar_bloque(inicio: int) -> list[tuple[str, str, str]]:
            grupos = agrupar(detectar(lecturas[inicio:inicio + tamano], medianas))
            return [llave for llave, dets in grupos.items()
                    if registro.registrar(llave, inicio, dets, dets[0].umbral.lecturas_minimas)]

        with ThreadPoolExecutor(max_workers=min(workers, len(inicios))) as executor:
            creadas = [llave for bloque in executor.map(evaluar_bloque, inicios) for llave in bloque]

        grupos = registro.grupos()
        # Con el registro protegido cada clave aparece una vez; sin locks (versión B) puede repetirse.
        return ResultadoLote([construir_alerta(k, grupos[k]) for k in sorted(creadas)], len(lecturas))


EVALUADORES: dict[str, Evaluador] = {"secuencial": EvaluadorSecuencial(), "paralelo": EvaluadorParalelo()}
