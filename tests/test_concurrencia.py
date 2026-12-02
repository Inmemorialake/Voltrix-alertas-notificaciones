"""Núcleo concurrente: registro por franjas, cola acotada, despachadores y equivalencia con el oráculo."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.concurrencia import ColaLlena, ColaNotificaciones, RegistroPorFranjas
from app.config import Config
from app.evaluacion import EvaluadorParalelo, EvaluadorSecuencial
from app.main import create_app
from app.procesamiento import Notificador, ProcesadorLotes
from bench.generador import generar
from bench.variantes import RegistroSinLocks
from tests.conftest import BASE_URL, RepositorioFalso

en_proceso = pytest.mark.skipif(bool(BASE_URL), reason="prueba en proceso")


def sin_id(alertas):
    return sorted((a.model_dump(exclude={"id"}) for a in alertas), key=lambda d: (d["activoId"], d["metrica"], d["severidad"]))


# ------------------------------- Registro y cola -------------------------------
def test_registro_crea_cada_clave_una_vez_y_no_pierde_bloques():
    registro = RegistroPorFranjas()
    clave = ("PL-001-BB-01", "temperatura", "critica")
    barrera = threading.Barrier(16)

    def worker(i):
        barrera.wait()  # todos a la vez sobre la misma clave
        return sum(registro.registrar(clave, i, [i] * 2, minimo=3) for _ in range(50))

    with ThreadPoolExecutor(16) as ex:
        creadas = sum(ex.map(worker, range(16)))
    assert creadas == 1
    assert len(registro.grupos()[clave]) == 16 * 50 * 2


def test_cola_encola_el_lote_completo_o_nada():
    cola = ColaNotificaciones(capacidad=3)
    cola.encolar_lote(["a", "b"])
    with pytest.raises(ColaLlena):
        cola.encolar_lote(["c", "d"])  # no cabe completo
    assert cola.pendientes() == 2  # ni "c" entró
    cola.encolar_lote(["c"])
    assert cola.pendientes() == 3


def test_despachadores_procesan_en_paralelo_y_devuelven_en_orden():
    repo = RepositorioFalso()
    lecturas = generar(3000, 20, semilla=7)
    esperado = EvaluadorSecuencial().evaluar(lecturas).alertas
    procesador = ProcesadorLotes(repo, Notificador(latencia_ms=5), despachadores=8)
    procesador.iniciar()
    try:
        resultado = procesador.procesar(lecturas, "paralelo", 4, "rid")
    finally:
        procesador.detener()
    assert resultado.nuevas == len(esperado) > 0
    assert [(f["activo_id"], f["metrica"], f["severidad"]) for f in resultado.filas] == \
        [(a.activoId, a.metrica, a.severidad) for a in esperado]


# ---------------------------------- Por la API ----------------------------------
def lote_con_dos_alertas():
    filas = []
    for activo in ("PL-002-BB-01", "PL-003-BB-01"):
        filas += [{"plantaId": activo[:6], "activoId": activo, "fechaHora": f"2026-11-25T13:0{i}:00Z",
                   "metrica": "temperatura", "valor": 47, "unidad": "C"} for i in range(3)]
    return {"lecturas": filas}


@en_proceso
def test_cola_llena_responde_429_sobrecarga_con_retry_after(validar):
    app = create_app(Config(cola_max=1), repositorio=RepositorioFalso())
    with TestClient(app) as c:
        resp = validar(c.post("/alertas", json=lote_con_dos_alertas()))
    assert resp.status_code == 429
    assert resp.json()["codigo"] == "SOBRECARGA"
    assert int(resp.headers["Retry-After"]) >= 1


@en_proceso
@pytest.mark.parametrize("modo", ["secuencial", "paralelo"])
def test_base_de_datos_caida_en_el_despacho_responde_503(validar, modo):
    repo = RepositorioFalso()
    repo.caido = True
    with TestClient(create_app(Config(), repositorio=repo)) as c:
        resp = validar(c.post(f"/alertas?modo={modo}", json=lote_con_dos_alertas()))
    assert resp.status_code == 503
    assert resp.json()["codigo"] == "NO_DISPONIBLE"


@en_proceso
def test_secuencial_y_paralelo_guardan_lo_mismo(validar):
    lecturas = [l.model_dump(mode="json", exclude_none=True) for l in generar(2000, 15, semilla=3)]
    cuerpos = {}
    for modo in ("secuencial", "paralelo"):
        with TestClient(create_app(Config(latencia_despacho_ms=0), repositorio=RepositorioFalso())) as c:
            r = validar(c.post(f"/alertas?modo={modo}&workers=8", json={"lecturas": lecturas})).json()
        cuerpos[modo] = sorted((a["activoId"], a["metrica"], a["severidad"], a["ocurrencias"]) for a in r["alertas"])
        # La semilla del repositorio ya tiene alertas activas de PL-001/PL-002: esas se actualizan.
        assert r["alertasNuevas"] + r["alertasActualizadas"] == len(r["alertas"]) > 0
    assert cuerpos["secuencial"] == cuerpos["paralelo"]


# ------------------------------ Prueba de propiedad ------------------------------
@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(semilla=st.integers(0, 2**32 - 1), cantidad=st.integers(1, 4000), plantas=st.integers(1, 40),
       workers=st.integers(1, 16))
def test_propiedad_paralelo_con_control_igual_a_secuencial(semilla, cantidad, plantas, workers):
    lecturas = generar(cantidad, plantas, semilla)
    esperado = EvaluadorSecuencial().evaluar(lecturas).alertas
    obtenido = EvaluadorParalelo().evaluar(lecturas, workers).alertas
    assert sin_id(obtenido) == sin_id(esperado)


def test_version_b_sin_locks_reproduce_las_dos_fallas():
    """Criterio de aceptación del diseño: B muestra discrepancias (con la pausa declarada de 1 ms).

    Es probabilística: en las corridas de exploración, 20 000 lecturas con 8 workers dieron
    9 duplicadas y 12 perdidas en 3 repeticiones. Se repite hasta ver ambas (máx. 30).
    """
    lecturas = generar(20000, 40, semilla=750023)
    esperado = {(a.activoId, a.metrica, a.severidad) for a in EvaluadorSecuencial().evaluar(lecturas).alertas}
    duplicadas = perdidas = 0
    for _ in range(30):  # se detiene en cuanto ve ambas fallas
        claves = [(a.activoId, a.metrica, a.severidad) for a in
                  EvaluadorParalelo().evaluar_con_registro(lecturas, 8, RegistroSinLocks(0.001)).alertas]
        duplicadas += len(claves) - len(set(claves))
        perdidas += len(esperado - set(claves))
        if duplicadas and perdidas:
            break
    assert duplicadas > 0 and perdidas > 0
