# Avance 2 · Alertas y Notificaciones (Equipo 3)

Entrega del 3 de diciembre de 2026: versión secuencial y versión concurrente funcionando,
benchmark local con mediciones reales, 2 réplicas en Floci EKS y consumo real de Telemetría de
Plantas (Equipo 2). Todos los números de este documento salen de ejecuciones hechas el 1 de
diciembre de 2026 (hora de Colombia) y se reproducen con los comandos de la sección 2. Las
latencias simuladas se declaran con su valor.

## 1. Lista de verificación

Requisitos del Avance 2 según el Resumen del proyecto (§6, §7, §8, §10 y §12), las Necesidades
del servicio (§3 y §4) y el Complemento (§3).

| # | Requisito | Estado | Evidencia |
| --- | --- | --- | --- |
| 1 | Versión secuencial (línea base) | Cumplido | `modo=secuencial`; [sección 3](#3-qué-se-implementó) |
| 2 | Versión concurrente con control explícito sobre recursos compartidos (locks, colas thread-safe) | Cumplido | Locks por franja, `queue.Queue` acotada y despachadores; [diseño §5](diseno.md#5-estrategia-de-concurrencia) |
| 3 | Evidenciar la condición de carrera que se evita | Cumplido | Versión B: duplicadas y perdidas frente al oráculo; [sección 4.3](#43-la-condición-de-carrera-versión-b) |
| 4 | Benchmark local, reproducible, con tiempos medidos | Cumplido | `python -m bench.benchmark`; [bench/resultados/](../bench/resultados) |
| 5 | Núcleos, RAM y SO del equipo de medición | Cumplido | [sección 4](#4-benchmark) y [entorno.json](../bench/resultados/entorno.json) |
| 6 | Justificación de la estrategia de descomposición | Cumplido | [sección 5](#5-justificación-técnica) |
| 7 | Mejora auditable, no solo declarada | Cumplido | ×7,04 de punta a punta con 8 workers; ×3,90 medido a través de la API |
| 8 | 2 réplicas en Floci EKS (Deployment, Service, ConfigMap/Secret) demostradas con kubectl | Cumplido | [evidencia/floci.txt](evidencia/floci.txt) |
| 9 | Consumo real de otro equipo, con logs de la llamada | Parcial | Llamadas reales al EC2 del Equipo 2 desde el compose local y desde Floci; falta desde **nuestra** EC2 ([sección 6](#6-consumo-real-de-telemetría-equipo-2)) |
| 10 | URL del proveedor por configuración | Cumplido | `TELEMETRIA_URL` en `.env` y en el ConfigMap |
| 11 | Memoria durante la prueba de consumo en EC2 | Pendiente | Comandos listos en la [sección 7](#7-ec2-componente-b); en local: [memoria](evidencia/consumo-equipo-2-local-memoria.txt) |
| 12 | `/health`, 429 y 503 con gracia | Cumplido | 429 por cola llena o por concurrencia, 503 sin base de datos; pruebas de contrato |
| 13 | Logs estructurados que muestran el efecto de la técnica | Cumplido | `lote evaluado` con `modo`, `workers`, `duracionMs` y `duplicadasEvitadas` |
| 14 | Fila del equipo e Integraciones en la hoja compartida | Pendiente | Valores en la [sección 9](#9-valores-para-la-hoja-coordinacion_voltrix) |

## 2. Cómo reproducirlo

```bash
uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python -r requirements-dev.txt

.venv/bin/pytest                         # 77 pruebas, incluida la de propiedad (Hypothesis)
.venv/bin/python -m bench.benchmark      # ~2 min: levanta PostgreSQL 16 en Docker y lo borra al final
.venv/bin/python -m bench.benchmark --solo-graficas   # regenera las PNG desde resultados.csv

# A través de la API (compose local levantado como indica el README)
.venv/bin/python -m bench.medir_api http://localhost:8080
```

El benchmark escribe en [`bench/resultados/`](../bench/resultados): `resultados.csv` (todas las
mediciones), `resumen.md` (las tablas completas), `entorno.json` y las dos gráficas.

## 3. Qué se implementó

`POST /alertas` recorre cuatro etapas. Los detalles están en el [diseño §2 y §5](diseno.md#2-arquitectura-del-servicio).

1. **Lecturas.** Llegan en el cuerpo o se traen de Telemetría (Equipo 2) con un barrido paginado de la planta.
2. **Evaluación.** En `modo=paralelo`, N hilos evalúan bloques del lote y suman sus violaciones en
   el **registro compartido**: 64 locks por franja; sumar al contador y *comprobar-y-crear* la
   alerta son atómicos bajo el lock de la clave.
3. **Cola de notificaciones.** Las alertas del lote entran a una `queue.Queue(maxsize=COLA_MAX)`
   compartida por todas las peticiones, *todo o nada*. Si el lote no cabe: `429 SOBRECARGA` con
   `Retry-After`.
4. **Despacho.** Un pool de `DESPACHADORES` hilos guarda cada alerta con un
   `INSERT ... ON CONFLICT DO UPDATE` atómico y envía la notificación. **El envío es simulado:
   espera `LATENCIA_DESPACHO_MS` = 20 ms**, que representa la llamada a un proveedor de correo
   o SMS (el envío real está fuera de alcance). La petición responde cuando su lote terminó.

En `modo=secuencial` todo ocurre en el hilo de la petición: evalúa y luego guarda y notifica cada alerta, una tras otra.

## 4. Benchmark

**Equipo de medición:** Intel Core i5-12450H (8 núcleos: 4 de rendimiento y 4 de eficiencia,
12 hilos), 7,5 GiB de RAM, Arch Linux (kernel 7.3.6), CPython 3.12.16 con GIL, Docker 29.10.1
y PostgreSQL 16-alpine (misma configuración que en EC2). Gobernador de CPU `powersave`, con
el cargador conectado.

**Método:** semilla 750023, 40 plantas (120 activos), 1 corrida de calentamiento y 5
repeticiones por configuración (10 para la versión B). Se reporta la mediana y el rango
intercuartílico (RIC = Q3 − Q1). Speedup = mediana de A / mediana de la versión; eficiencia =
speedup / workers. **A y C se comparan contra el oráculo secuencial en todas las repeticiones**:
en memoria, alerta por alerta (sin el `id`); de punta a punta, el estado final en PostgreSQL.
El benchmark aborta si alguna difiere.

**Datos:** generador sintético con la forma de `LecturaTelemetria`, ordenado por `fechaHora`
como lo entrega Telemetría ([`bench/generador.py`](../bench/generador.py)). Perfiles de activo:
50 % normales, 35 % *calientes* (~40 % de lecturas en violación) y 15 % *marginales* (exactamente
3 violaciones críticas repartidas en el tiempo: el caso de la «alerta crítica perdida»).

### 4.1 Evaluación en memoria (CPU pura): los hilos no aceleran

Lote de 50 000 lecturas. Tablas de 5 000 y 20 000 lecturas en [resumen.md](../bench/resultados/resumen.md).

| Versión | Workers | Mediana (ms) | RIC (ms) | Speedup | Eficiencia | CPU/pared |
| --- | --- | --- | --- | --- | --- | --- |
| A secuencial | 1 | 20,5 | 0,3 | 1,00 | 1,00 | 1,00 |
| C hilos | 1 | 24,7 | 2,1 | 0,83 | 0,83 | 0,99 |
| C hilos | 2 | 27,6 | 3,0 | 0,74 | 0,37 | 0,99 |
| C hilos | 4 | 27,7 | 2,1 | 0,74 | 0,18 | 0,99 |
| C hilos | 8 | 27,3 | 1,9 | 0,75 | 0,09 | 1,00 |
| P procesos | 1 | 199,8 | 16,3 | 0,10 | 0,10 | 0,13 |
| P procesos | 2 | 112,9 | 17,7 | 0,18 | 0,09 | 0,23 |
| P procesos | 4 | 62,1 | 19,5 | 0,33 | 0,08 | 0,37 |
| P procesos | 8 | 55,6 | 3,1 | 0,37 | 0,05 | 0,58 |

Qué dicen los datos:

- **Los hilos no aceleran la evaluación.** Con 1 a 8 hilos, la versión C queda entre 0,47× y
  0,83× del secuencial en los tres tamaños, y más hilos no bajan el tiempo. La columna *CPU/pared* lo explica: con 8
  hilos el proceso consume 1,00 s de CPU por cada segundo de reloj, es decir, **un solo núcleo
  ocupado a la vez**. Es el GIL de CPython: solo un hilo ejecuta bytecode en cada instante, así
  que repartir un cálculo puro entre hilos solo agrega el costo de coordinarlos.
- **Los procesos tampoco ganan aquí, por una razón medible.** La detección de 50 000 lecturas
  dura apenas 20,5 ms. Con 1 proceso, P tarda 199,8 ms: unos 180 ms son el costo de convertir y
  serializar las lecturas hacia el proceso hijo y las detecciones de vuelta. Más procesos reparten
  el cálculo (de 199,8 a 55,6 ms con 8), pero nunca recuperan ese costo fijo. Los procesos
  compensarían solo si el trabajo por lectura fuera mucho mayor que el de enviarla.
- Conclusión: la evaluación por sí sola no es el cuello de botella (20 ms para 50 000 lecturas)
  y no justifica paralelismo. El tiempo del servicio está en la E/S: guardar y notificar.

### 4.2 Punta a punta (evaluación + cola + despacho + PostgreSQL): los hilos sí aceleran

Lote de 5 000 lecturas (el máximo del contrato) con 98 alertas, contra PostgreSQL 16 real. En la
versión C, workers = hilos de evaluación = despachadores. Con latencia 0 ms solo queda la E/S
real de PostgreSQL.

| Versión | Workers | Latencia de despacho | Mediana (ms) | RIC (ms) | Speedup | Eficiencia |
| --- | --- | --- | --- | --- | --- | --- |
| A secuencial | 1 | 20 ms (simulada) | 2.275,1 | 19,0 | 1,00 | 1,00 |
| C hilos | 1 | 20 ms (simulada) | 2.287,3 | 7,0 | 0,99 | 0,99 |
| C hilos | 2 | 20 ms (simulada) | 1.130,9 | 9,3 | 2,01 | 1,01 |
| C hilos | 4 | 20 ms (simulada) | 578,5 | 3,5 | 3,93 | 0,98 |
| C hilos | 8 | 20 ms (simulada) | **323,3** | 26,7 | **7,04** | 0,88 |
| A secuencial | 1 | 0 ms | 227,5 | 50,6 | 1,00 | 1,00 |
| C hilos | 1 | 0 ms | 245,2 | 5,9 | 0,93 | 0,93 |
| C hilos | 2 | 0 ms | 140,1 | 5,0 | 1,62 | 0,81 |
| C hilos | 4 | 0 ms | 78,0 | 1,0 | 2,92 | 0,73 |
| C hilos | 8 | 0 ms | 45,9 | 0,4 | 4,96 | 0,62 |

- Con la latencia simulada de 20 ms, 8 despachadores llevan el lote de 2,28 s a 0,32 s (**×7,04,
  eficiencia 0,88**). Mientras un hilo espera la red, el GIL queda libre para los otros.
- **Sin ninguna latencia simulada**, solo con las escrituras reales en PostgreSQL (cada
  `INSERT ... ON CONFLICT` espera el commit y el `fsync`), 8 hilos dan **×4,96**. La ganancia
  no depende de la simulación.
- C con 1 worker cuesta lo mismo que A (0,99×): la cola y los locks agregan un sobrecosto despreciable.
- A través de la API HTTP real (compose local, 4 despachadores, `bench/medir_api.py`), el
  `duracionMs` del servicio baja de **2.229 ms a 571 ms (×3,90)** para el mismo lote
  ([api-local.txt](../bench/resultados/api-local.txt)).

![Tiempo contra workers](../bench/resultados/tiempo_vs_workers.png)
![Speedup contra workers](../bench/resultados/speedup_vs_workers.png)

### 4.3 La condición de carrera (versión B)

B es la versión C sin el lock de franja ([`bench/variantes.py`](../bench/variantes.py)); solo
existe en el benchmark. Entre leer el estado de la clave y escribirlo, B hace una **pausa
deliberada y declarada de 1 ms** para ensanchar la ventana de la carrera. También se corre con
pausa 0. **Su tiempo no es comparable con A ni con C** (incluye la pausa) y se reporta aparte.
Se cuentan, frente al oráculo secuencial:

- **duplicadas:** creaciones o notificaciones de más para la misma condición (la carrera de *comprobar-y-crear*);
- **perdidas:** alertas del oráculo que no aparecen (la *actualización perdida* al sumar bloques deja la clave por debajo del mínimo de 3);
- **ocurrencias mal:** alertas presentes con un conteo distinto del correcto.

En memoria (10 corridas por fila):

| Lecturas | Workers | Pausa | Duplicadas | Perdidas | Ocurrencias mal | Mediana (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| 5.000 | 2 / 4 / 8 | 0 ms | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 3,9 / 5,2 / 5,0 |
| 5.000 | 2 / 4 / 8 | 1 ms | 1 / 2 / 45 | 5 / 0 / 0 | 2 / 29 / 201 | 112,2 / 107,2 / 85,3 |
| 20.000 | 2 / 4 / 8 | 0 ms | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 14,1 / 12,4 / 12,8 |
| 20.000 | 2 / 4 / 8 | 1 ms | 22 / 16 / 27 | 0 / 0 / 25 | 44 / 101 / 390 | 122,6 / 124,5 / 123,0 |

De punta a punta con PostgreSQL (5 000 lecturas, despacho de 20 ms, 10 corridas por fila):

| Workers | Pausa | Notificaciones duplicadas | Alertas perdidas en BD | Ocurrencias mal en BD | Mediana (ms) |
| --- | --- | --- | --- | --- | --- |
| 2 / 4 / 8 | 0 ms | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 1.141,6 / 574,7 / 301,6 |
| 2 / 4 / 8 | 1 ms | 1 / 0 / 49 | 5 / 0 / 0 | 6 / 24 / 159 | 1.247,6 / 683,4 / 389,9 |

Lectura honesta de estos datos:

- **Con la pausa de 1 ms, B reproduce las dos fallas del caso.** Sumando todas las corridas,
  en memoria hubo 113 creaciones duplicadas y 30 alertas perdidas en 60 corridas. De punta a
  punta, **50 notificaciones duplicadas y 5 alertas perdidas en la base de datos** en 30
  corridas, más 189 alertas con ocurrencias incorrectas. **C dio 0 discrepancias en todas sus
  corridas** (el benchmark aborta si encuentra una).
- **Con pausa 0, B no falló en ninguna de las 90 corridas.** Bajo el GIL, la ventana entre leer y
  escribir dura pocas instrucciones y el intérprete rara vez cambia de hilo justo ahí. La
  carrera existe (el código no tiene lock), pero es infrecuente. Por eso la pausa se declara:
  convierte una falla rara, del tipo que en producción aparece una vez cada muchos lotes, en
  una reproducible. La prueba `test_version_b_sin_locks_reproduce_las_dos_fallas` la verifica.
- La prueba de propiedad (`test_propiedad_paralelo_con_control_igual_a_secuencial`, Hypothesis)
  generó 150 combinaciones de semilla (0 a 2³² − 1), tamaño (1 a 4 000 lecturas), plantas (1 a 40) y
  workers (1 a 16). En todas, C dio exactamente las mismas alertas que A (sin contar el `id`).

## 5. Justificación técnica

**Descomposición por datos con un recurso compartido.** El lote se parte en N bloques
contiguos en el tiempo. Cada bloque toca casi todos los activos, así que varios workers escriben
las mismas claves (activo, métrica, severidad) a la vez. Esa es la contención real de un flujo de
telemetría y la que generó las fallas del caso.

**Por qué hilos y no procesos.** El trabajo del servicio es mayormente espera de E/S (base de
datos y proveedor de notificaciones). Un hilo bloqueado en E/S libera el GIL, así que N hilos
solapan N esperas: es el ×7,04 de la sección 4.2. Para la evaluación, que es CPU pura, la
sección 4.1 mide que ni hilos ni procesos ayudan con este volumen. Además, los hilos comparten
memoria: el registro y la cola son estructuras en memoria del proceso, y eso es justamente lo que
la técnica exigida pide controlar.

**Por qué locks por franja.** Un lock global serializaría a todos los workers en cada
registro. Con 64 franjas (`hash(activoId) % 64`), dos workers esperan solo si tocan activos de la
misma franja. El lock cubre el par completo *sumar al contador + comprobar-y-crear*: no basta
con proteger cada operación por separado, porque la carrera está entre la lectura y la escritura.

**Por qué una cola acotada, todo o nada.** `queue.Queue(maxsize)` es thread-safe y desacopla la
detección del despacho. El tamaño máximo protege la memoria de la instancia de 1 GiB: si se
llena, el servicio responde 429 en lugar de crecer sin límite. Un lock de productores hace
atómico «¿cabe el lote entero? → encolarlo». Si el lote quedara a medias, se guardaría una parte,
el consumidor reintentaría tras el 429 y esa parte sumaría sus ocurrencias dos veces.

**Por qué `INSERT ... ON CONFLICT` entre réplicas.** Un lock de Python no cruza procesos ni
pods. En Floci corren 2 réplicas sobre la misma base de datos, y el índice único parcial
`(activo_id, metrica, severidad) WHERE estado = 'activa'` con `ON CONFLICT DO UPDATE` es el
lock entre réplicas: si dos transacciones guardan la misma clave a la vez, la segunda espera el
commit de la primera y actualiza. Medido en Floci: 8 lotes enviados a la vez a las 2 réplicas
terminaron en **1 fila con 24 ocurrencias** ([floci.txt](evidencia/floci.txt)). `xmax = 0` en el
`RETURNING` dice si la fila es nueva: así solo una réplica puede notificar «nueva».

## 6. Consumo real de Telemetría (Equipo 2)

**Verificación de su servicio real** (`http://18.188.183.183:8080`, 1 dic 2026, con
`X-Equipo-Consumidor: equipo-3`):

| Qué | Resultado |
| --- | --- |
| `/health` | 200 `disponible` |
| Plantas con datos | PL-001 (116 lecturas), PL-002 (34), PL-003 (80); PL-041 vacía |
| Métricas y unidades | `temperatura` en `C` (baterías) y `potencia` en `W` (paneles **y turbinas**) |
| Ventana con datos | 18 nov – 1 dic 2026 |
| `desde`/`hasta`, `limit`/`offset`, `X-Next-Offset`, `metrica`, `activoId` | Funcionan según su contrato |
| `estadoReportado` | Presente en 7 lecturas de PL-001 |
| Filtro `tipoActivo` | **Incompleto**: PL-001 `panel_solar` → 11 de 106; `banco_baterias` → 0 de 10 |

**Ajustes al cliente** ([`app/telemetria.py`](../app/telemetria.py)) para cumplir su contrato v03 y sus datos reales:

- Ignora `estadoReportado`. Antes, cualquier lectura con ese campo producía un **502**.
- **No usa el filtro `tipoActivo`**: hace un único barrido paginado de la planta y deduce el tipo
  del segmento del ID (`PS`, `TB`, `BB`), como permite nuestro contrato. Filtrar por tipo perdía
  la mayoría de las lecturas en silencio.
- Pagina hasta que falta `X-Next-Offset` y exige que el offset avance. Envía
  `X-Equipo-Consumidor: equipo-3` y propaga nuestro `X-Request-Id`.
- Ante un 429, espera `Retry-After` (como máximo 5 s) y reintenta hasta 3 veces. Si persiste, o
  hay un 5xx, un 4xx, un timeout o un formato inesperado, responde `502 DEPENDENCIA_FALLIDA` con
  `detalles[0].campo = "equipo-2"`.
- Una ventana con más de 5 000 lecturas responde 400 en lugar de recortarse.
- Pruebas con un Telemetría simulado (`httpx.MockTransport`) que sigue su contrato: paginación,
  429 con reintento, 429 persistente, 503/500/400, timeout, formato inesperado, offset que no
  avanza y ventana enorme ([`tests/test_telemetria.py`](../tests/test_telemetria.py)).

**Evidencia de consumo real.** Con el compose local apuntando a su EC2 (`TELEMETRIA_URL`), se
enviaron `POST /alertas {"plantaId","desde":"2026-11-18T00:00:00Z","hasta":"2026-12-02T00:00:00Z"}`
para las tres plantas en ambos modos. Todas respondieron 200:

| Planta | Lecturas traídas | Alertas (secuencial, base limpia) |
| --- | --- | --- |
| PL-001 | 116 | `PL-001-BB-01` temperatura crítica (5); `PL-001-PS-07` caída de potencia crítica (3) |
| PL-002 | 34 | ninguna |
| PL-003 | 80 | `PL-003-BB-03` temperatura crítica (5) |

Cada petición deja en el log la misma traza, unida por `requestId`. Extracto con campos omitidos para que quepa (líneas completas en
[consumo-equipo-2-local.jsonl](evidencia/consumo-equipo-2-local.jsonl)):

```json
{"ts": "2026-12-02T02:35:11.315+00:00", "logger": "alertas.telemetria", "mensaje": "consumo telemetría", "requestId": "45c330bf-7ac1-4c50-8601-7f921e3383b9", "equipoConsumidor": "equipo-3", "destino": "equipo-2", "metodo": "GET", "ruta": "/telemetria/PL-001", "offset": 0, "status": 200, "requestIdRemoto": "93a4f577-abf8-4f9e-8b25-7a01b6b4bb2c", "duracionMs": 382.04, "intento": 1}
{"ts": "2026-12-02T02:35:11.316+00:00", "logger": "alertas.telemetria", "mensaje": "telemetría consumida", "requestId": "45c330bf-7ac1-4c50-8601-7f921e3383b9", "equipoConsumidor": "equipo-3", "plantaId": "PL-001", "lecturas": 116}
{"ts": "2026-12-02T02:35:11.367+00:00", "logger": "alertas.api", "mensaje": "lote evaluado", "requestId": "45c330bf-7ac1-4c50-8601-7f921e3383b9", "modo": "secuencial", "workers": 1, "elementos": 116, "duracionMs": 51, "alertasNuevas": 2, "origen": "telemetria"}
```

`requestIdRemoto` es el `X-Request-Id` que devolvió el Equipo 2: con él, ellos pueden ubicar la
misma petición en sus logs (evidencia del lado del proveedor, que pide el enunciado). Desde Floci,
las dos réplicas también consumieron PL-003 ([floci.txt](evidencia/floci.txt)). La memoria
durante la tanda local se mantuvo en ~54 MiB para la API y ~23 MiB para PostgreSQL
([consumo-equipo-2-local-memoria.txt](evidencia/consumo-equipo-2-local-memoria.txt)).

**Pendiente:** la misma tanda desde **nuestra EC2** (Componente B, que es la que pide el
enunciado), con `docker stats` y `free -m` en la instancia; ver la sección 7.

## 7. EC2 (Componente B)

La instancia sigue con la versión del Avance 1 y `TELEMETRIA_URL` vacía. La actualización está
**pendiente de aprobación** y se hará por SSM, sin abrir puertos:

```bash
export AWS_PROFILE=infraestructuras AWS_REGION=us-east-2
I=i-00c45cd7c9644c74b
aws sts get-caller-identity
aws ssm send-command --instance-ids $I --document-name AWS-RunShellScript --parameters 'commands=[
  "cd /opt/voltrix-alertas && git fetch origin && git checkout <rama> && git pull --ff-only",
  "sed -i \"s|^TELEMETRIA_URL=.*|TELEMETRIA_URL=http://18.188.183.183:8080|\" .env",
  "docker compose --env-file .env -f deploy/compose/docker-compose.yml up -d --build --wait"]'
curl -s https://voltrix-alertas.inmemorialake.dev/health        # version 1.1.0

# Durante la tanda de consumo (10 POST /alertas con plantaId PL-001/2/3 desde fuera):
aws ssm send-command --instance-ids $I --document-name AWS-RunShellScript --parameters \
  'commands=["for i in $(seq 15); do date -u; docker stats --no-stream; free -m; sleep 2; done"]'
aws ssm send-command --instance-ids $I --document-name AWS-RunShellScript --parameters \
  'commands=["cd /opt/voltrix-alertas && docker compose -f deploy/compose/docker-compose.yml logs api | grep -E \"consumo telemetría|lote evaluado\""]'
# La salida se lee con: aws ssm get-command-invocation --command-id <id> --instance-id $I
```

## 8. Floci EKS (Componente A)

Redesplegado con `deploy/iac/floci/desplegar.sh` y la imagen `voltrix-alertas:1.1.0`. Evidencia
completa en [floci.txt](evidencia/floci.txt):

- `deployment.apps/alertas-api 2/2`, dos pods `Running` y `service/alertas-api ClusterIP 8080/TCP`.
- ConfigMap con `TELEMETRIA_URL=http://18.188.183.183:8080`, `DESPACHADORES=4`, `COLA_MAX=2000` y `LATENCIA_DESPACHO_MS=20`.
- `/health` por `kubectl port-forward` responde `disponible`, versión 1.1.0.
- Cada réplica consumió al Equipo 2 (PL-003, 80 lecturas): la primera creó la alerta y la
  segunda la actualizó (mismo `id`, ocurrencias 5 → 10).
- Prueba entre réplicas: 8 lotes simultáneos, 4 a cada pod, terminaron en una sola alerta activa con 24 ocurrencias.
- El usuario operador recibe `AccessDenied` en `iam:ListRoles` (mínimo privilegio).

Al volver a desplegar, Floci (almacenamiento persistente) ya tenía el clúster de la sesión
anterior, pero no el resto de los recursos, y Terraform falló con `409 Cluster already exists`.
Se resolvió con `terraform import aws_eks_cluster.this voltrix-alertas` y un nuevo
`desplegar.sh`, que reemplazó el clúster. El procedimiento está en [operacion.md](operacion.md).

## 9. Valores para la hoja Coordinacion_Voltrix

**Pestaña «Entregas»**, fila «Avance 2 · Equipo 3 · Alertas y Notificaciones»:

| Estado | Enlace a evidencia | Bloqueo o próxima acción |
| --- | --- | --- |
| En curso | https://github.com/Inmemorialake/Voltrix-alertas-notificaciones/blob/main/docs/avance-2.md | Falta actualizar nuestra EC2 a la versión 1.1.0 y repetir allí el consumo del Equipo 2 con docker stats y free -m |

Cuando la sección 7 esté hecha, cambiar el estado a **Entregada** y vaciar «Bloqueo o próxima acción».

**Pestaña «Integraciones»**, fila «3 · Alertas y Notificaciones → 2 · Telemetría de Plantas»:

| Estado | Evidencia de la llamada | Evidencia de memoria | Bloqueo o próxima acción |
| --- | --- | --- | --- |
| Programada | 1 dic 2026: GET /telemetria/{PL-001, PL-002, PL-003} con X-Equipo-Consumidor: equipo-3 desde el compose local y desde 2 réplicas en Floci; logs con requestId y requestIdRemoto en docs/evidencia/ del repositorio | Pendiente en EC2 (en local: API ~54 MiB, BD ~23 MiB) | Repetir desde nuestra EC2. Pedir al Equipo 2: arreglar el filtro tipoActivo (PL-001: 11 de 106 lecturas de paneles, 0 de 10 de baterías), emitir velocidad_viento de las turbinas y revisar lecturas repetidas con la misma fechaHora (PL-001-PS-07) |

Pasar a **Verificada** cuando exista la evidencia desde nuestra EC2. La fila del Directorio no
cambia (misma URL base, contrato y `/health`); solo «Última actualización» pasa a la fecha del
despliegue en EC2.

## 10. Limitaciones

- **El envío de notificaciones es simulado** (20 ms por notificación). El ×7,04 de punta a punta
  depende de esa latencia declarada; sin ella, la E/S real de PostgreSQL da ×4,96.
- **La versión B usa una pausa declarada de 1 ms.** Sin ella, la carrera no apareció en 90
  corridas. B solo existe en el benchmark.
- **Ni hilos ni procesos aceleran la evaluación en memoria** con este volumen (sección 4.1). La
  ganancia del servicio está en solapar E/S, no en el cálculo.
- **Con los datos actuales del Equipo 2 hay dos huecos de detección:** sus turbinas no reportan
  `velocidad_viento`, así que la regla de viento fuera de rango no se dispara; y un panel en 0 W
  durante toda la ventana (PS-09, PS-19) no genera caída, porque la caída se mide contra la
  mediana del propio panel. Los umbrales son supuestos del equipo; se coordinan para la entrega final.
- **Lecturas repetidas.** El Equipo 2 entrega varias lecturas con la misma `fechaHora` para un
  activo (PL-001-PS-07). Se cuentan como ocurrencias distintas. La alerta de caída de PS-07 sale
  de esas lecturas.
- **Persistencia por alerta, no por lote.** Cada alerta se guarda en su propia transacción para
  que los despachadores trabajen en paralelo. Si la base de datos cae a mitad de un lote, la API
  responde 503 y las alertas ya guardadas quedan; un reintento suma de nuevo sus ocurrencias.
- **`workers` en la API** controla los hilos de evaluación. Los despachadores son un pool fijo
  del proceso (`DESPACHADORES`), compartido por todas las peticiones porque la cola es común. En
  el benchmark, ambos valen N.
- **Ruido de medición:** portátil con gobernador `powersave` y otros contenedores de Docker
  inactivos en el equipo durante la corrida (carga promedio ~1,0). El RIC se reporta por eso.
- **Floci** corre en el equipo de quien ejecuta `desplegar.sh`, su PostgreSQL usa `emptyDir`
  (los datos se pierden al reiniciar el pod) y el Service es `ClusterIP`: solo se alcanza con
  `kubectl port-forward`.
