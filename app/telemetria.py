"""Cliente de Telemetría de Plantas (Equipo 2).

Contrato del Equipo 2: GET /telemetria/{plantaId} con `desde`, `hasta`, `limit` (≤ 200) y
`offset`. La respuesta es un arreglo de LecturaTelemetria; si quedan más resultados, el
encabezado X-Next-Offset trae el offset de la página siguiente.

No se usa el filtro `tipoActivo`: en el servicio real (1 dic 2026) devuelve solo una parte de
las lecturas (PL-001: 11 de 106 de paneles y 0 de 10 de baterías), probablemente porque depende
de Inventario (Equipo 1). Se hace un único barrido de la planta y el tipo de cada lectura se
deduce del segmento del ID del Inventario (PS, TB, BB), como permite openapi.yaml.

Con TELEMETRIA_URL vacía se generan lecturas de ejemplo deterministas para la planta y
la ventana pedidas (pruebas locales sin el servicio del Equipo 2).
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from datetime import datetime, timedelta

import httpx
from pydantic import ValidationError

from app.modelos import LecturaEntrada

log = logging.getLogger("alertas.telemetria")

EQUIPO = "equipo-3"
MAX_LECTURAS = 5000  # mismo tope que `lecturas` en el cuerpo de POST /alertas
TAMANO_PAGINA = 200  # máximo que admite el contrato del Equipo 2
# Campos de LecturaTelemetria que no son de LecturaEntrada (p. ej. estadoReportado) se descartan.
CAMPOS_LECTURA = frozenset({"plantaId", "activoId", "fechaHora", "metrica", "valor", "unidad"})


class DependenciaFallida(Exception):
    """Telemetría no respondió, respondió con error o con un formato inesperado (502)."""

    def __init__(self, mensaje: str, problema: str) -> None:
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.problema = problema


class VentanaDemasiadoGrande(Exception):
    """La ventana pedida trae más de MAX_LECTURAS lecturas (400: se pide una ventana menor)."""


def _rfc3339(fecha: datetime) -> str:
    return fecha.isoformat().replace("+00:00", "Z")


def _retry_after(valor: str | None, defecto: float) -> float:
    try:
        return max(float(valor), 0.0) if valor is not None else defecto
    except ValueError:
        return defecto


class ClienteTelemetria:
    def __init__(
        self,
        base_url: str,
        timeout: float = 5.0,
        reintentos_429: int = 3,
        espera_maxima: float = 5.0,
        transport: httpx.BaseTransport | None = None,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url
        self.timeout = timeout
        self.reintentos_429 = reintentos_429
        # Tope por espera: un Retry-After enorme no debe colgar la petición del consumidor.
        self.espera_maxima = espera_maxima
        self._transport = transport
        self._dormir = dormir

    def lecturas(self, planta_id: str, desde: datetime, hasta: datetime, request_id: str) -> list[LecturaEntrada]:
        if not self.base_url:
            return lecturas_ejemplo(planta_id, desde, hasta)
        ruta = f"/telemetria/{planta_id}"
        cabeceras = {"X-Equipo-Consumidor": EQUIPO, "X-Request-Id": request_id}
        resultado: list[LecturaEntrada] = []
        try:
            with httpx.Client(base_url=self.base_url, timeout=self.timeout, headers=cabeceras,
                              transport=self._transport) as cliente:
                offset = 0
                while True:
                    params = {"desde": _rfc3339(desde), "hasta": _rfc3339(hasta),
                              "limit": TAMANO_PAGINA, "offset": offset}
                    resp = self._get(cliente, ruta, params, request_id)
                    filas = resp.json()
                    if not isinstance(filas, list):
                        raise ValueError("se esperaba un arreglo de LecturaTelemetria")
                    for fila in filas:
                        if not isinstance(fila, dict):
                            raise ValueError("cada lectura debe ser un objeto")
                        # Sin tipoActivo: el evaluador lo deduce del ID (PL-001-BB-01 → banco_baterias).
                        resultado.append(LecturaEntrada.model_validate(
                            {k: v for k, v in fila.items() if k in CAMPOS_LECTURA}))
                    if len(resultado) > MAX_LECTURAS:
                        raise VentanaDemasiadoGrande(
                            f"la ventana trae más de {MAX_LECTURAS} lecturas; reduzca el intervalo")
                    siguiente = resp.headers.get("X-Next-Offset")
                    if siguiente is None:
                        break
                    nuevo = int(siguiente)
                    if nuevo <= offset:  # protege contra un bucle si el servidor no avanza
                        raise ValueError(f"X-Next-Offset={nuevo} no avanza desde offset={offset}")
                    offset = nuevo
        except httpx.HTTPError as exc:
            raise DependenciaFallida("Telemetría de Plantas no respondió.",
                                     f"GET {ruta}: {type(exc).__name__}: {exc}") from exc
        except (ValueError, ValidationError) as exc:
            raise DependenciaFallida("Telemetría de Plantas respondió con un formato inesperado.",
                                     f"GET {ruta}: {exc}") from exc
        log.info("telemetría consumida", extra={"campos": {
            "requestId": request_id, "equipoConsumidor": EQUIPO, "plantaId": planta_id,
            "lecturas": len(resultado)}})
        return resultado

    def _get(self, cliente: httpx.Client, ruta: str, params: dict, request_id: str) -> httpx.Response:
        """GET con reintentos acotados ante 429, respetando Retry-After. Otro estado ≠ 200 es 502."""
        for intento in range(self.reintentos_429 + 1):
            inicio = time.perf_counter()
            resp = cliente.get(ruta, params=params)
            log.info("consumo telemetría", extra={"campos": {
                "requestId": request_id, "equipoConsumidor": EQUIPO, "destino": "equipo-2",
                "metodo": "GET", "ruta": ruta, "offset": params["offset"],
                "status": resp.status_code, "requestIdRemoto": resp.headers.get("X-Request-Id"),
                "xNextOffset": resp.headers.get("X-Next-Offset"),
                "duracionMs": round((time.perf_counter() - inicio) * 1000, 2), "intento": intento + 1}})
            if resp.status_code == 200:
                return resp
            if resp.status_code == 429 and intento < self.reintentos_429:
                espera = min(_retry_after(resp.headers.get("Retry-After"), 1.0), self.espera_maxima)
                self._dormir(espera)
                continue
            break
        raise DependenciaFallida(
            f"Telemetría de Plantas respondió {resp.status_code}.",
            f"GET {ruta} respondió {resp.status_code}"
            + (f" tras {self.reintentos_429 + 1} intentos" if resp.status_code == 429 else ""),
        )


def lecturas_ejemplo(planta_id: str, desde: datetime, hasta: datetime) -> list[LecturaEntrada]:
    """Una lectura cada 5 minutos por activo; el banco de baterías se sobrecalienta al final."""
    azar = random.Random(planta_id)
    paso = timedelta(minutes=5)
    n = max(1, min(int((hasta - desde) / paso), MAX_LECTURAS // 3))
    lecturas = []
    for i in range(n):
        t = desde + i * paso
        progreso = i / max(n - 1, 1)
        filas = [
            (f"{planta_id}-BB-01", "banco_baterias", "temperatura", round(38 + 9 * progreso + azar.uniform(-0.5, 0.5), 1), "C"),
            (f"{planta_id}-PS-07", "panel_solar", "potencia", round(azar.uniform(950, 1050), 1), "W"),
            (f"{planta_id}-TB-03", "turbina", "velocidad_viento", round(azar.uniform(8, 18), 1), "m/s"),
        ]
        for activo, tipo, metrica, valor, unidad in filas:
            lecturas.append(
                LecturaEntrada(plantaId=planta_id, activoId=activo, tipoActivo=tipo, fechaHora=t,
                               metrica=metrica, valor=valor, unidad=unidad)
            )
    return lecturas
