# Resultados del benchmark (2026-12-10T16:31:50+00:00)

Equipo: 12th Gen Intel(R) Core(TM) i5-12450H, 12 CPU lógicas, 7.5 GiB de RAM, Arch Linux
(kernel 7.3.7-arch1-1), CPython 3.12.16 (GIL activo: True), Docker 29.10.1.
Semilla 750023, 40 plantas, calentamiento + 5 repeticiones (B: 10).
RIC = rango intercuartílico (Q3 − Q1). CPU/pared = tiempo de CPU del proceso / tiempo de pared.

## 1. Evaluación en memoria (CPU pura)

| Lecturas | Versión | Workers | Mediana (ms) | RIC (ms) | Speedup | Eficiencia | CPU/pared |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 5.000 | A secuencial | 1 | 2,3 | 0,1 | 1,00 | 1,00 | 1,00 |
| 5.000 | C hilos | 1 | 4,3 | 0,9 | 0,55 | 0,55 | 0,97 |
| 5.000 | C hilos | 2 | 4,3 | 0,3 | 0,54 | 0,27 | 0,96 |
| 5.000 | C hilos | 4 | 4,7 | 0,0 | 0,50 | 0,12 | 0,94 |
| 5.000 | C hilos | 8 | 4,7 | 0,4 | 0,50 | 0,06 | 0,97 |
| 5.000 | P procesos | 1 | 16,4 | 1,0 | 0,14 | 0,14 | 0,18 |
| 5.000 | P procesos | 2 | 12,0 | 1,7 | 0,20 | 0,10 | 0,29 |
| 5.000 | P procesos | 4 | 8,4 | 0,5 | 0,28 | 0,07 | 0,62 |
| 5.000 | P procesos | 8 | 9,6 | 2,3 | 0,24 | 0,03 | 0,59 |
| 20.000 | A secuencial | 1 | 7,7 | 0,0 | 1,00 | 1,00 | 1,00 |
| 20.000 | C hilos | 1 | 10,8 | 1,0 | 0,71 | 0,71 | 0,99 |
| 20.000 | C hilos | 2 | 9,6 | 0,5 | 0,80 | 0,40 | 0,98 |
| 20.000 | C hilos | 4 | 11,5 | 1,4 | 0,67 | 0,17 | 0,97 |
| 20.000 | C hilos | 8 | 13,3 | 1,9 | 0,58 | 0,07 | 0,97 |
| 20.000 | P procesos | 1 | 73,7 | 8,4 | 0,10 | 0,10 | 0,13 |
| 20.000 | P procesos | 2 | 36,2 | 1,4 | 0,21 | 0,11 | 0,25 |
| 20.000 | P procesos | 4 | 26,1 | 12,4 | 0,29 | 0,07 | 0,45 |
| 20.000 | P procesos | 8 | 24,3 | 9,9 | 0,32 | 0,04 | 0,48 |
| 50.000 | A secuencial | 1 | 18,7 | 0,1 | 1,00 | 1,00 | 1,00 |
| 50.000 | C hilos | 1 | 22,1 | 0,4 | 0,85 | 0,85 | 0,99 |
| 50.000 | C hilos | 2 | 22,5 | 0,7 | 0,83 | 0,42 | 0,99 |
| 50.000 | C hilos | 4 | 22,8 | 1,6 | 0,82 | 0,20 | 0,98 |
| 50.000 | C hilos | 8 | 24,5 | 1,0 | 0,76 | 0,10 | 0,98 |
| 50.000 | P procesos | 1 | 192,4 | 12,1 | 0,10 | 0,10 | 0,12 |
| 50.000 | P procesos | 2 | 106,1 | 7,3 | 0,18 | 0,09 | 0,23 |
| 50.000 | P procesos | 4 | 58,9 | 17,8 | 0,32 | 0,08 | 0,40 |
| 50.000 | P procesos | 8 | 50,5 | 10,2 | 0,37 | 0,05 | 0,52 |

## 2. Versión B en memoria (sin locks)

| Lecturas | Versión | Workers | Pausa (ms) | Duplicadas | Perdidas | Ocurrencias mal | Corridas | Mediana (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5.000 | B sin locks | 2 | 0 | 0 | 0 | 0 | 10 | 3,8 |
| 5.000 | B sin locks | 4 | 0 | 0 | 0 | 0 | 10 | 4,1 |
| 5.000 | B sin locks | 8 | 0 | 0 | 0 | 0 | 10 | 4,6 |
| 5.000 | B sin locks | 2 | 1 | 2 | 3 | 7 | 10 | 119,5 |
| 5.000 | B sin locks | 4 | 1 | 7 | 0 | 41 | 10 | 110,6 |
| 5.000 | B sin locks | 8 | 1 | 40 | 0 | 229 | 10 | 86,0 |
| 20.000 | B sin locks | 2 | 0 | 0 | 0 | 0 | 10 | 10,0 |
| 20.000 | B sin locks | 4 | 0 | 0 | 0 | 0 | 10 | 11,5 |
| 20.000 | B sin locks | 8 | 0 | 0 | 0 | 0 | 10 | 13,0 |
| 20.000 | B sin locks | 2 | 1 | 16 | 0 | 32 | 10 | 129,1 |
| 20.000 | B sin locks | 4 | 1 | 17 | 0 | 124 | 10 | 126,5 |
| 20.000 | B sin locks | 8 | 1 | 22 | 14 | 371 | 10 | 125,6 |

## 3. Punta a punta (evaluación + cola + despacho + PostgreSQL)

| Lecturas | Versión | Workers | Latencia (ms) | Mediana (ms) | RIC (ms) | Speedup | Eficiencia |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 5.000 | A secuencial | 1 | 20 | 2.307,0 | 11,4 | 1,00 | 1,00 |
| 5.000 | C hilos | 1 | 20 | 2.311,4 | 3,3 | 1,00 | 1,00 |
| 5.000 | C hilos | 2 | 20 | 1.151,3 | 5,4 | 2,00 | 1,00 |
| 5.000 | C hilos | 4 | 20 | 582,3 | 2,7 | 3,96 | 0,99 |
| 5.000 | C hilos | 8 | 20 | 304,6 | 2,5 | 7,57 | 0,95 |
| 5.000 | A secuencial | 1 | 0 | 168,5 | 6,8 | 1,00 | 1,00 |
| 5.000 | C hilos | 1 | 0 | 175,5 | 5,7 | 0,96 | 0,96 |
| 5.000 | C hilos | 2 | 0 | 120,3 | 2,6 | 1,40 | 0,70 |
| 5.000 | C hilos | 4 | 0 | 66,3 | 2,3 | 2,54 | 0,64 |
| 5.000 | C hilos | 8 | 0 | 45,6 | 0,0 | 3,70 | 0,46 |

## 4. Versión B de punta a punta

| Lecturas | Versión | Workers | Latencia (ms) | Pausa (ms) | Duplicadas | Perdidas | Ocurrencias mal | Corridas | Mediana (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5.000 | B sin locks | 2 | 20 | 0 | 0 | 0 | 0 | 10 | 1.140,2 |
| 5.000 | B sin locks | 4 | 20 | 0 | 0 | 0 | 0 | 10 | 581,9 |
| 5.000 | B sin locks | 8 | 20 | 0 | 0 | 0 | 0 | 10 | 302,3 |
| 5.000 | B sin locks | 2 | 20 | 1 | 1 | 5 | 2 | 10 | 1.268,8 |
| 5.000 | B sin locks | 4 | 20 | 1 | 1 | 0 | 25 | 10 | 693,6 |
| 5.000 | B sin locks | 8 | 20 | 1 | 45 | 0 | 168 | 10 | 391,0 |
