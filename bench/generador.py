"""Lotes sintéticos con la forma de LecturaTelemetria (Equipo 2), deterministas por semilla.

Cada planta tiene un banco de baterías, un panel y una turbina. Las lecturas salen ordenadas
por fechaHora, como las devuelve Telemetría, así que cada bloque de un worker es un tramo de
tiempo que toca todos los activos: varios workers escriben las mismas claves a la vez.

Perfiles de activo:
- normal (50 %): sin violaciones.
- caliente (35 %): ~40 % de lecturas en violación, mitad advertencia y mitad crítica.
- marginal (15 %): exactamente 3 lecturas críticas repartidas en el tiempo. Es el caso de la
  "alerta crítica perdida": las 3 caen en bloques distintos y basta perder una para no
  llegar al mínimo de 3.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

from app.modelos import LecturaEntrada

INICIO = datetime(2026, 11, 26, tzinfo=timezone.utc)
PASO = timedelta(seconds=10)

# tipo: (sufijo, métrica, unidad, normal(azar), advertencia, crítica)
ACTIVOS = {
    "banco_baterias": ("BB-01", "temperatura", "C", lambda r: round(r.uniform(35, 39), 1), 42.0, 47.0),
    "panel_solar": ("PS-07", "potencia", "W", lambda r: round(r.uniform(950, 1050), 1), 700.0, 450.0),
    "turbina": ("TB-03", "velocidad_viento", "m/s", lambda r: round(r.uniform(8, 18), 1), 22.0, 27.0),
}


def generar(cantidad: int, plantas: int, semilla: int) -> list[LecturaEntrada]:
    azar = random.Random(semilla)
    activos = []
    for p in range(1, plantas + 1):
        planta = f"PL-{p:03d}"
        for tipo, (sufijo, metrica, unidad, normal, adv, crit) in ACTIVOS.items():
            perfil = azar.choices(["normal", "caliente", "marginal"], weights=[50, 35, 15])[0]
            activos.append((planta, f"{planta}-{sufijo}", tipo, metrica, unidad, normal, adv, crit, perfil))
    pasos = math.ceil(cantidad / len(activos))
    marcas = {pasos // 4, pasos // 2, (3 * pasos) // 4} if pasos >= 4 else set(range(pasos))

    lecturas: list[LecturaEntrada] = []
    for paso in range(pasos):
        fecha = INICIO + paso * PASO
        for planta, activo, tipo, metrica, unidad, normal, adv, crit, perfil in activos:
            if len(lecturas) == cantidad:
                return lecturas
            valor = normal(azar)
            if perfil == "caliente" and azar.random() < 0.4:
                valor = adv if azar.random() < 0.5 else crit
            elif perfil == "marginal" and paso in marcas:
                valor = crit
            lecturas.append(LecturaEntrada(plantaId=planta, activoId=activo, tipoActivo=tipo,
                                           fechaHora=fecha, metrica=metrica, valor=valor, unidad=unidad))
    return lecturas
