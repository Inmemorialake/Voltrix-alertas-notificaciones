# Avance 2 · Evidencia local

## Reproducir el benchmark

Desde la raíz del repositorio, con Python 3.12 y las dependencias de `app/requirements.txt` instaladas:

```bash
python -m bench.benchmark
```

El comando genera [bench/resultados.csv](../bench/resultados.csv). Usa semilla fija (750023),
lotes de 1.000, 10.000 y 50.000 lecturas, 40 y 80 plantas y 1, 2, 4 y 8 workers.
Cada configuración tiene una corrida de calentamiento y cinco mediciones.
La tabla usa la mediana de tiempo y el máximo de pérdidas observado por configuración.

Equipo de medición: AMD Ryzen 5 4600H (6 núcleos, 12 hilos), 15,4 GiB de RAM,
Windows 11 Home Single Language (compilación 26300) y CPython 3.12.14.

## Resultados

| Plantas | Lecturas | Versión | Workers | Mediana (ms) | Alertas perdidas | Ocurrencias perdidas |
| --- | --- | --- | --- | --- | --- | --- |
| 40 | 1.000 | Secuencial | 1 | 2,59 | 0 | 0 |
| 40 | 1.000 | Sin locks | 4 | 10,05 | 1 | 30 |
| 40 | 1.000 | Con locks | 4 | 3,25 | 0 | 0 |
| 80 | 50.000 | Secuencial | 1 | 59,74 | 0 | 0 |
| 80 | 50.000 | Sin locks | 8 | 122,98 | 0 | 1.230 |
| 80 | 50.000 | Con locks | 2 | 48,98 | 0 | 0 |

Las 24 configuraciones protegidas coincidieron con la salida secuencial en todas las
repeticiones, excluyendo el identificador aleatorio. No se observaron duplicados en
el evaluador. La carrera sin locks pierde bloques de ocurrencias y puede eliminar una
alerta completa cuando el grupo cae por debajo de tres lecturas. La variante sin locks
incluye una pausa de 1 ms entre leer y reescribir el estado para reproducir la carrera.
Su tiempo incluye esa pausa deliberada.

El escenario de 50.000 lecturas con dos workers registró una aceleración de 1,22×.
Con otros tamaños y números de workers el rendimiento varió. La medición cubre el
evaluador en memoria y excluye la red y PostgreSQL.

## Verificación de la API y persistencia

La suite de contrato pasó 45 pruebas. En una prueba adicional con PostgreSQL 16 local,
dos instancias de la API con conexiones independientes procesaron ocho lotes
simultáneos para el mismo activo. Cada lote tenía tres violaciones. El resultado fue
una alerta nueva, siete actualizaciones y un único registro activo con 24 ocurrencias
visible en `GET /alertas/estado`.
