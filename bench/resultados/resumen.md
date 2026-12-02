# Resultados del benchmark (2026-12-02T02:21:28+00:00)

Equipo: 12th Gen Intel(R) Core(TM) i5-12450H, 12 CPU lógicas, 7.5 GiB de RAM, Arch Linux
(kernel 7.3.6-arch1-2), CPython 3.12.16 (GIL activo: True), Docker 29.10.1.
Semilla 750023, 40 plantas, calentamiento + 5 repeticiones (B: 10).
RIC = rango intercuartílico (Q3 − Q1). CPU/pared = tiempo de CPU del proceso / tiempo de pared.

## 1. Evaluación en memoria (CPU pura)

| Lecturas | Versión | Workers | Mediana (ms) | RIC (ms) | Speedup | Eficiencia | CPU/pared |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 5.000 | A secuencial | 1 | 2,4 | 0,0 | 1,00 | 1,00 | 1,00 |
| 5.000 | C hilos | 1 | 4,9 | 0,8 | 0,49 | 0,49 | 0,98 |
| 5.000 | C hilos | 2 | 4,2 | 0,8 | 0,57 | 0,29 | 0,94 |
| 5.000 | C hilos | 4 | 3,6 | 0,9 | 0,67 | 0,17 | 1,00 |
| 5.000 | C hilos | 8 | 5,1 | 0,3 | 0,47 | 0,06 | 0,97 |
| 5.000 | P procesos | 1 | 16,0 | 1,5 | 0,15 | 0,15 | 0,17 |
| 5.000 | P procesos | 2 | 9,3 | 0,3 | 0,26 | 0,13 | 0,29 |
| 5.000 | P procesos | 4 | 8,1 | 0,2 | 0,30 | 0,07 | 0,52 |
| 5.000 | P procesos | 8 | 9,1 | 0,8 | 0,26 | 0,03 | 0,64 |
| 20.000 | A secuencial | 1 | 7,7 | 0,1 | 1,00 | 1,00 | 1,00 |
| 20.000 | C hilos | 1 | 10,0 | 1,4 | 0,78 | 0,78 | 0,99 |
| 20.000 | C hilos | 2 | 10,7 | 1,6 | 0,72 | 0,36 | 0,98 |
| 20.000 | C hilos | 4 | 11,3 | 1,7 | 0,69 | 0,17 | 0,98 |
| 20.000 | C hilos | 8 | 11,3 | 2,3 | 0,69 | 0,09 | 0,97 |
| 20.000 | P procesos | 1 | 74,1 | 11,2 | 0,10 | 0,10 | 0,13 |
| 20.000 | P procesos | 2 | 35,9 | 1,0 | 0,22 | 0,11 | 0,24 |
| 20.000 | P procesos | 4 | 29,1 | 9,5 | 0,27 | 0,07 | 0,45 |
| 20.000 | P procesos | 8 | 29,5 | 2,0 | 0,26 | 0,03 | 0,50 |
| 50.000 | A secuencial | 1 | 20,5 | 0,3 | 1,00 | 1,00 | 1,00 |
| 50.000 | C hilos | 1 | 24,7 | 2,1 | 0,83 | 0,83 | 0,99 |
| 50.000 | C hilos | 2 | 27,6 | 3,0 | 0,74 | 0,37 | 0,99 |
| 50.000 | C hilos | 4 | 27,7 | 2,1 | 0,74 | 0,18 | 0,99 |
| 50.000 | C hilos | 8 | 27,3 | 1,9 | 0,75 | 0,09 | 1,00 |
| 50.000 | P procesos | 1 | 199,8 | 16,3 | 0,10 | 0,10 | 0,13 |
| 50.000 | P procesos | 2 | 112,9 | 17,7 | 0,18 | 0,09 | 0,23 |
| 50.000 | P procesos | 4 | 62,1 | 19,5 | 0,33 | 0,08 | 0,37 |
| 50.000 | P procesos | 8 | 55,6 | 3,1 | 0,37 | 0,05 | 0,58 |

## 2. Versión B en memoria (sin locks)

| Lecturas | Versión | Workers | Pausa (ms) | Duplicadas | Perdidas | Ocurrencias mal | Corridas | Mediana (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5.000 | B sin locks | 2 | 0 | 0 | 0 | 0 | 10 | 3,9 |
| 5.000 | B sin locks | 4 | 0 | 0 | 0 | 0 | 10 | 5,2 |
| 5.000 | B sin locks | 8 | 0 | 0 | 0 | 0 | 10 | 5,0 |
| 5.000 | B sin locks | 2 | 1 | 1 | 5 | 2 | 10 | 112,2 |
| 5.000 | B sin locks | 4 | 1 | 2 | 0 | 29 | 10 | 107,2 |
| 5.000 | B sin locks | 8 | 1 | 45 | 0 | 201 | 10 | 85,3 |
| 20.000 | B sin locks | 2 | 0 | 0 | 0 | 0 | 10 | 14,1 |
| 20.000 | B sin locks | 4 | 0 | 0 | 0 | 0 | 10 | 12,4 |
| 20.000 | B sin locks | 8 | 0 | 0 | 0 | 0 | 10 | 12,8 |
| 20.000 | B sin locks | 2 | 1 | 22 | 0 | 44 | 10 | 122,6 |
| 20.000 | B sin locks | 4 | 1 | 16 | 0 | 101 | 10 | 124,5 |
| 20.000 | B sin locks | 8 | 1 | 27 | 25 | 390 | 10 | 123,0 |

## 3. Punta a punta (evaluación + cola + despacho + PostgreSQL)

| Lecturas | Versión | Workers | Latencia (ms) | Mediana (ms) | RIC (ms) | Speedup | Eficiencia |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 5.000 | A secuencial | 1 | 20 | 2.275,1 | 19,0 | 1,00 | 1,00 |
| 5.000 | C hilos | 1 | 20 | 2.287,3 | 7,0 | 0,99 | 0,99 |
| 5.000 | C hilos | 2 | 20 | 1.130,9 | 9,3 | 2,01 | 1,01 |
| 5.000 | C hilos | 4 | 20 | 578,5 | 3,5 | 3,93 | 0,98 |
| 5.000 | C hilos | 8 | 20 | 323,3 | 26,7 | 7,04 | 0,88 |
| 5.000 | A secuencial | 1 | 0 | 227,5 | 50,6 | 1,00 | 1,00 |
| 5.000 | C hilos | 1 | 0 | 245,2 | 5,9 | 0,93 | 0,93 |
| 5.000 | C hilos | 2 | 0 | 140,1 | 5,0 | 1,62 | 0,81 |
| 5.000 | C hilos | 4 | 0 | 78,0 | 1,0 | 2,92 | 0,73 |
| 5.000 | C hilos | 8 | 0 | 45,9 | 0,4 | 4,96 | 0,62 |

## 4. Versión B de punta a punta

| Lecturas | Versión | Workers | Latencia (ms) | Pausa (ms) | Duplicadas | Perdidas | Ocurrencias mal | Corridas | Mediana (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5.000 | B sin locks | 2 | 20 | 0 | 0 | 0 | 0 | 10 | 1.141,6 |
| 5.000 | B sin locks | 4 | 20 | 0 | 0 | 0 | 0 | 10 | 574,7 |
| 5.000 | B sin locks | 8 | 20 | 0 | 0 | 0 | 0 | 10 | 301,6 |
| 5.000 | B sin locks | 2 | 20 | 1 | 1 | 5 | 6 | 10 | 1.247,6 |
| 5.000 | B sin locks | 4 | 20 | 1 | 0 | 0 | 24 | 10 | 683,4 |
| 5.000 | B sin locks | 8 | 20 | 1 | 49 | 0 | 159 | 10 | 389,9 |
