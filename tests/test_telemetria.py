"""Cliente de Telemetría (Equipo 2) contra respuestas simuladas con httpx.MockTransport.

El servidor simulado sigue el contrato del Equipo 2: arreglo de LecturaTelemetria, página
de hasta `limit` lecturas y X-Next-Offset mientras queden resultados.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app
from app.telemetria import ClienteTelemetria, DependenciaFallida, VentanaDemasiadoGrande
from tests.conftest import BASE_URL, RepositorioFalso

pytestmark = pytest.mark.skipif(bool(BASE_URL), reason="usa un Telemetría simulado en proceso")

DESDE = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)
HASTA = datetime(2026, 11, 25, 13, tzinfo=timezone.utc)
METRICA = {"banco_baterias": ("BB-01", "temperatura", "C"), "panel_solar": ("PS-07", "potencia", "W"),
           "turbina": ("TB-03", "velocidad_viento", "m/s")}


def filas(planta: str, tipo: str, n: int, valor: float = 46.0) -> list[dict]:
    sufijo, metrica, unidad = METRICA[tipo]
    return [{"plantaId": planta, "activoId": f"{planta}-{sufijo}",
             "fechaHora": (DESDE + timedelta(minutes=i)).isoformat().replace("+00:00", "Z"),
             "metrica": metrica, "valor": valor, "unidad": unidad,
             "estadoReportado": "operativo"}  # campo opcional del Equipo 2 que no usamos
            for i in range(n)]


class ServidorTelemetria:
    """Implementa GET /telemetria/{plantaId} del contrato del Equipo 2 sobre datos fijos."""

    def __init__(self, datos: dict[str, list[dict]], fallas: list[httpx.Response] | None = None) -> None:
        self.datos = datos
        self.fallas = list(fallas or [])  # respuestas a devolver antes de las normales
        self.peticiones: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.peticiones.append(request)
        if self.fallas:
            return self.fallas.pop(0)
        q = request.url.params
        limit, offset = int(q["limit"]), int(q["offset"])
        assert 1 <= limit <= 200
        todas = self.datos.get(q["tipoActivo"], [])
        pagina = todas[offset:offset + limit]
        cabeceras = {"X-Request-Id": str(uuid.uuid4())}
        if offset + len(pagina) < len(todas):
            cabeceras["X-Next-Offset"] = str(offset + len(pagina))
        return httpx.Response(200, json=pagina, headers=cabeceras)


def cliente(servidor, **kw) -> tuple[ClienteTelemetria, list[float]]:
    esperas: list[float] = []
    return ClienteTelemetria("http://telemetria.test", transport=httpx.MockTransport(servidor),
                             dormir=esperas.append, **kw), esperas


def test_pagina_hasta_agotar_x_next_offset_y_consulta_por_tipo():
    servidor = ServidorTelemetria({"banco_baterias": filas("PL-002", "banco_baterias", 450),
                                   "turbina": filas("PL-002", "turbina", 3, valor=10)})
    tel, _ = cliente(servidor)
    lecturas = tel.lecturas("PL-002", DESDE, HASTA, "rid-1")

    assert len(lecturas) == 453
    assert {l.tipoActivo for l in lecturas} == {"banco_baterias", "turbina"}
    # 3 páginas de baterías (0, 200, 400), 1 de paneles (vacía) y 1 de turbinas.
    pedidas = [(r.url.params["tipoActivo"], r.url.params["offset"]) for r in servidor.peticiones]
    assert pedidas == [("banco_baterias", "0"), ("banco_baterias", "200"), ("banco_baterias", "400"),
                       ("panel_solar", "0"), ("turbina", "0")]
    for r in servidor.peticiones:
        assert r.headers["X-Equipo-Consumidor"] == "equipo-3"
        assert r.headers["X-Request-Id"] == "rid-1"
        assert r.url.params["limit"] == "200"
        assert r.url.params["desde"] == "2026-11-25T12:00:00Z"
        assert r.url.params["hasta"] == "2026-11-25T13:00:00Z"


def test_429_respeta_retry_after_y_reintenta():
    servidor = ServidorTelemetria({"panel_solar": filas("PL-001", "panel_solar", 2, valor=1000)},
                                  fallas=[httpx.Response(429, headers={"Retry-After": "2"}),
                                          httpx.Response(429, headers={"Retry-After": "1"})])
    tel, esperas = cliente(servidor)
    assert len(tel.lecturas("PL-001", DESDE, HASTA, "rid")) == 2
    assert esperas == [2.0, 1.0]


def test_429_persistente_agota_reintentos_y_es_502():
    servidor = ServidorTelemetria({}, fallas=[httpx.Response(429, headers={"Retry-After": "30"})] * 10)
    tel, esperas = cliente(servidor, reintentos_429=2, espera_maxima=5)
    with pytest.raises(DependenciaFallida, match="429") as exc:
        tel.lecturas("PL-001", DESDE, HASTA, "rid")
    assert esperas == [5, 5]  # Retry-After acotado a espera_maxima
    assert len(servidor.peticiones) == 3
    assert "tras 3 intentos" in exc.value.problema


@pytest.mark.parametrize("falla", [httpx.Response(503), httpx.Response(500), httpx.Response(400)])
def test_error_del_equipo_2_es_dependencia_fallida(falla):
    tel, esperas = cliente(ServidorTelemetria({}, fallas=[falla]))
    with pytest.raises(DependenciaFallida, match=str(falla.status_code)):
        tel.lecturas("PL-001", DESDE, HASTA, "rid")
    assert esperas == []  # solo el 429 se reintenta


def test_timeout_es_dependencia_fallida():
    def lento(request):
        raise httpx.ReadTimeout("timed out", request=request)

    tel, _ = cliente(lento)
    with pytest.raises(DependenciaFallida, match="no respondió") as exc:
        tel.lecturas("PL-001", DESDE, HASTA, "rid")
    assert "ReadTimeout" in exc.value.problema


@pytest.mark.parametrize("cuerpo", [{"datos": []}, [{"plantaId": "PL-001"}], "texto"])
def test_formato_inesperado_es_dependencia_fallida(cuerpo):
    tel, _ = cliente(lambda r: httpx.Response(200, json=cuerpo))
    with pytest.raises(DependenciaFallida, match="formato inesperado"):
        tel.lecturas("PL-001", DESDE, HASTA, "rid")


def test_x_next_offset_que_no_avanza_no_deja_en_bucle():
    tel, _ = cliente(lambda r: httpx.Response(200, json=[], headers={"X-Next-Offset": "0"}))
    with pytest.raises(DependenciaFallida) as exc:
        tel.lecturas("PL-001", DESDE, HASTA, "rid")
    assert "no avanza" in exc.value.problema


def test_ventana_con_mas_de_5000_lecturas_no_se_recorta_en_silencio():
    tel, _ = cliente(ServidorTelemetria({"banco_baterias": filas("PL-001", "banco_baterias", 5001)}))
    with pytest.raises(VentanaDemasiadoGrande):
        tel.lecturas("PL-001", DESDE, HASTA, "rid")


# ------------------------- A través de POST /alertas -------------------------
def app_con(servidor) -> TestClient:
    tel, _ = cliente(servidor)
    return TestClient(create_app(Config(telemetria_url="http://telemetria.test"),
                                 repositorio=RepositorioFalso(), telemetria=tel))


def test_post_alertas_desde_telemetria_crea_alerta(validar):
    servidor = ServidorTelemetria({"banco_baterias": filas("PL-777", "banco_baterias", 250)})
    with app_con(servidor) as c:
        resp = validar(c.post("/alertas", json={"plantaId": "PL-777", "desde": "2026-11-25T12:00:00Z",
                                                "hasta": "2026-11-25T13:00:00Z"}))
    assert resp.status_code == 200
    cuerpo = resp.json()
    assert cuerpo["lecturasEvaluadas"] == 250
    assert [(a["activoId"], a["severidad"], a["ocurrencias"]) for a in cuerpo["alertas"]] == [
        ("PL-777-BB-01", "critica", 250)]
    # El X-Request-Id que se propaga al Equipo 2 es el mismo de nuestra respuesta.
    assert {r.headers["X-Request-Id"] for r in servidor.peticiones} == {resp.headers["X-Request-Id"]}


@pytest.mark.parametrize("falla", [httpx.Response(503), httpx.Response(429, headers={"Retry-After": "1"})])
def test_post_alertas_con_telemetria_caida_responde_502(validar, falla):
    with app_con(ServidorTelemetria({}, fallas=[falla] * 10)) as c:
        resp = validar(c.post("/alertas", json={"plantaId": "PL-002", "desde": "2026-11-25T12:00:00Z",
                                                "hasta": "2026-11-25T13:00:00Z"}))
    assert resp.status_code == 502
    cuerpo = resp.json()
    assert cuerpo["codigo"] == "DEPENDENCIA_FALLIDA"
    assert cuerpo["detalles"][0]["campo"] == "equipo-2"
    assert str(falla.status_code) in cuerpo["detalles"][0]["problema"]


def test_post_alertas_con_ventana_enorme_responde_400(validar):
    servidor = ServidorTelemetria({"turbina": filas("PL-002", "turbina", 5001, valor=10)})
    with app_con(servidor) as c:
        resp = validar(c.post("/alertas", json={"plantaId": "PL-002", "desde": "2026-11-25T12:00:00Z",
                                                "hasta": "2026-11-25T13:00:00Z"}))
    assert resp.status_code == 400
    assert resp.json()["detalles"][0]["campo"] == "hasta"
