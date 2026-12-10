# Informe final · Alertas y Notificaciones (Equipo 3)

Voltrix Energy · 750023C Infraestructuras Paralelas y Distribuidas · Universidad del Valle, 2026-2\
Profesor: Manuel Alejandro Pastrana Pardo, PhD · Entrega del 10 de diciembre de 2026

| Integrante | Código |
| --- | --- |
| Andrés Gerardo González Rosero | 202416541 |
| Juan David Guar | 202341909 |
| Sarahy Gisselle Caicedo Betancourth | 202610315 |
| Verónica Andreina Granados López | 202123263 |
| Freddy Alexander Melo Buitrago | 202125498 |

Las mediciones de este informe son de ejecuciones del 10 de diciembre de 2026, salvo donde se indica otra fecha. Las horas están en UTC (Colombia: 5 horas menos).

## 1. Lista de verificación final

Requisitos de las secciones 7, 8 y 10 del Resumen del proyecto.

### Sección 7: lineamientos técnicos

| Requisito | Estado | Evidencia |
| --- | --- | --- |
| Imagen Docker reproducible | Cumplido | [Dockerfile](../Dockerfile) multi-stage, usuario no root; construida hoy sin caché en 10 s |
| A · Clúster EKS emulado con Floci | Cumplido | [final-floci.txt](evidencia/final-floci.txt): clúster `ACTIVE`, versión 1.33 |
| A · Deployment, Service, ConfigMap/Secret y 2 réplicas, con `kubectl` | Cumplido | `alertas-api 2/2`, pods `Running`, `/health` por `port-forward` ([final-floci.txt](evidencia/final-floci.txt), [deploy/k8s](../deploy/k8s)) |
| A · Clúster e IAM de mínimo privilegio como código | Cumplido | [Terraform de Floci](../deploy/iac/floci/main.tf); el operador recibe `AccessDenied` en `iam:ListRoles` y `eks:ListClusters` |
| A · Almacenamiento S3 | No aplica | El servicio no guarda objetos; su estado está en PostgreSQL |
| B · API y base de datos en EC2, dos contenedores en una red de compose | Cumplido | [docker-compose.yml](../deploy/compose/docker-compose.yml); [sección 6](#6-despliegue) |
| B · Solo se expone la API; la base de datos no es accesible desde fuera | Cumplido | `db` no publica puertos. Además del 8080 de la API, Caddy publica 80 y 443 como entrada HTTPS a la misma API ([D26](decisiones.md)) |
| B · Instancia reproducible por un tercero sin intervención manual | Cumplido | [Terraform y user-data](../deploy/iac/ec2), [Reproducir desde cero](../README.md#reproducir-desde-cero). No se recreó la instancia hoy: se verificó con `plan` |
| B · Plan de la cuenta y tipo de instancia elegible | Cumplido | Plan gratuito con créditos; el `plan` de Terraform falla si el tipo no es `free_tier_eligible` ([D15](decisiones.md)) |
| Límites de memoria, reinicio, motor liviano y swap | Cumplido | 384/256/64 MiB, `unless-stopped`, `shared_buffers=32MB`, swap de 1 GiB |
| `/health` y 429/503 con gracia | Cumplido | `/health` 200 hoy en EC2; 429 y 503 en la [suite de pruebas](../tests) |
| Prueba de baja carga con uso de memoria | Cumplido | [final-consumo-equipo-2-ec2-memoria.txt](evidencia/final-consumo-equipo-2-ec2-memoria.txt) |
| Consumo real entre células, contra el Componente B, con logs | Cumplido | Como consumidor: [final-consumo-equipo-2-ec2.jsonl](evidencia/final-consumo-equipo-2-ec2.jsonl). Como proveedor: [consumidores-ec2.jsonl](evidencia/consumidores-ec2.jsonl) |
| URL por configuración, no en el código | Cumplido | `TELEMETRIA_URL` en `.env` y en el [ConfigMap](../deploy/k8s/configmap.yaml) |
| Fila actualizada en la hoja de coordinación | Por registrar | La actualiza el equipo en la hoja compartida |
| Benchmark local con núcleos, RAM y sistema operativo | Cumplido | [Sección 5](#5-benchmark), [entorno.json](../bench/resultados/final/entorno.json) |
| Infraestructura como código, sin pasos manuales | Cumplido | Sin *drift* en EC2 ([final-terraform-plan.txt](evidencia/final-terraform-plan.txt)); Floci desde cero en 55 s |

### Sección 8: monitoreo y operación

| Requisito | Estado | Evidencia |
| --- | --- | --- |
| Logs estructurados y métricas de tiempo de respuesta | Cumplido | JSON por línea con `requestId`, `equipoConsumidor`, `status` y `duracionMs` ([sección 8](#8-monitoreo-y-operación)) |
| Evidencia del efecto de la técnica en operación | Cumplido | `lote evaluado` registra `modo`, `workers`, `duracionMs` y `duplicadasEvitadas` |

### Sección 10: resultados esperados

| Requisito | Estado | Evidencia |
| --- | --- | --- |
| Servicio funcional en EC2 con docker-compose | Cumplido | <https://voltrix-alertas.inmemorialake.dev/health> |
| El mismo servicio en Floci EKS con manifiestos | Cumplido | Misma versión, 1.1.0 ([final-floci.txt](evidencia/final-floci.txt)) |
| Consumo real y verificable de otra célula | Cumplido | 10 lotes y 16 llamadas al Equipo 2, todas 200 ([sección 7](#7-consumo-entre-células)) |
| Evidencia medible y reproducible de la técnica | Cumplido | ×7,57 con 8 workers y 0 discrepancias frente al secuencial ([sección 5](#5-benchmark)) |

## 2. Resumen

El servicio evalúa lecturas de telemetría contra umbrales y registra alertas sin duplicarlas ni perderlas, que eran las dos fallas del sistema anterior de Voltrix.

- **Técnica:** control explícito de concurrencia con locks por franja, una cola acotada y un pool de despachadores; entre réplicas, un índice único en PostgreSQL.
- **Resultado:** un lote de 5 000 lecturas con 98 alertas baja de 2 307 ms a 305 ms con 8 workers (**×7,57**), con un envío de notificaciones simulado de 20 ms. Sin esa simulación, solo con PostgreSQL, la mejora es **×3,70**.
- **Corrección:** la versión sin locks produjo 47 notificaciones duplicadas y 5 alertas perdidas en 30 corridas con una pausa declarada de 1 ms. La versión con locks, ninguna.
- **Integración:** consumimos la versión final del Equipo 2 desde EC2, y el Equipo 6 nos consume: 55 solicitudes en nuestros logs.

## 3. Arquitectura

```mermaid
flowchart LR
    TEL["Equipo 2<br/>Telemetría"]
    MAN["Equipo 6<br/>Mantenimiento"]
    subgraph SVC["Alertas y Notificaciones (Equipo 3)"]
        API["API REST<br/>FastAPI"]
        W["N workers<br/>+ registro con<br/>64 locks"]
        D["Cola acotada<br/>+ M despachadores"]
    end
    DB[("PostgreSQL<br/>índice único<br/>parcial")]
    NOT["Proveedor de<br/>notificaciones<br/>(simulado)"]
    TEL -- "lecturas" --> API
    MAN -- "consulta" --> API
    API --> W --> D
    D --> DB
    D --> NOT
```

`POST /alertas` obtiene las lecturas (del cuerpo o con `GET /telemetria/{plantaId}` del Equipo 2), las evalúa en paralelo, encola las alertas del lote, todo o nada, y responde cuando los despachadores las guardaron y notificaron. `GET /alertas/estado` entrega las alertas vigentes y el resumen por activo. El detalle de componentes, modelo de datos y umbrales está en el [diseño](diseno.md); el contrato, en [openapi.yaml](../openapi.yaml).

## 4. Técnica de concurrencia

| Recurso compartido | Carrera sin control | Mecanismo |
| --- | --- | --- |
| Contador de violaciones por activo y métrica | Dos workers leen el mismo total y uno pisa al otro: se **pierde una alerta crítica** | Lock de franja (64 `threading.Lock`) |
| Registro de alertas del lote | Dos workers comprueban «no existe» a la vez: **notificación duplicada** | El mismo lock hace atómico *sumar + comprobar-y-crear* |
| Cola de notificaciones | Un lote encolado a medias | `queue.Queue` acotada y encolado todo o nada; si no cabe, 429 |
| Fila de la alerta activa, entre réplicas | Dos pods insertan la misma alerta | Índice único parcial e `INSERT ... ON CONFLICT DO UPDATE` |

```mermaid
sequenceDiagram
    participant W1 as Worker 1
    participant W2 as Worker 2
    participant R as Registro del lote
    W1->>R: adquirir lock(franja del activo)
    W2->>R: adquirir lock(misma franja)
    Note over W2: espera
    W1->>R: total 2 + 2 = 4, supera el mínimo: crear alerta
    W1->>R: liberar
    R-->>W2: lock concedido
    W2->>R: total 4 + 3 = 7, ya creada: solo suma
    W2->>R: liberar
    Note over R: 1 alerta con 7 ocurrencias, 1 notificación
```

**Por qué hilos.** El tiempo del servicio está en esperar a la base de datos y al proveedor, no en calcular. Un hilo en espera libera el GIL, así que N hilos solapan N esperas. Para la evaluación, que es CPU pura, la tabla 5.2 muestra que ni hilos ni procesos ayudan.

**Por qué 64 locks y no uno.** Un lock global serializaría todos los registros. Con franjas, dos workers solo esperan si sus activos caen en la misma.

**Por qué la base de datos entre réplicas.** Un lock de Python no cruza procesos. Hoy en Floci, 8 lotes iguales enviados a la vez a las 2 réplicas terminaron en **1 alerta con 24 ocurrencias**, sin duplicados ([final-floci.txt](evidencia/final-floci.txt)).

La justificación completa está en [avance-2.md §5](avance-2.md#5-justificación-técnica) y las alternativas descartadas en [decisiones.md](decisiones.md).

## 5. Benchmark

**Equipo:** Intel Core i5-12450H (8 núcleos, 12 hilos), 7,5 GiB de RAM, Arch Linux (kernel 7.3.7), CPython 3.12.16 con GIL, Docker 29.10.1, PostgreSQL 16. Gobernador `powersave`, con cargador.

**Método:** datos sintéticos con semilla 750023, 40 plantas; una corrida de calentamiento y 5 repeticiones (10 para la versión sin locks). Se reporta la mediana y el rango intercuartílico (RIC). Speedup = secuencial / versión; eficiencia = speedup / workers. Cada repetición concurrente se compara con el resultado secuencial, y el benchmark aborta si difiere.

```bash
.venv/bin/python -m bench.benchmark --salida bench/resultados/final    # 111 s
```

### 5.1 Punta a punta con PostgreSQL (5 000 lecturas, 98 alertas)

| Versión | Workers | Despacho de 20 ms: mediana (RIC) | Speedup | Eficiencia | Despacho de 0 ms: mediana (RIC) | Speedup | Eficiencia |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Secuencial | 1 | 2 307,0 ms (11,4) | 1,00 | 1,00 | 168,5 ms (6,8) | 1,00 | 1,00 |
| Concurrente | 1 | 2 311,4 ms (3,3) | 1,00 | 1,00 | 175,5 ms (5,7) | 0,96 | 0,96 |
| Concurrente | 2 | 1 151,3 ms (5,4) | 2,00 | 1,00 | 120,3 ms (2,6) | 1,40 | 0,70 |
| Concurrente | 4 | 582,3 ms (2,7) | 3,96 | 0,99 | 66,3 ms (2,3) | 2,54 | 0,64 |
| Concurrente | 8 | **304,6 ms** (2,5) | **7,57** | 0,95 | **45,6 ms** (0,0) | **3,70** | 0,46 |

A través de la API en el compose local, con 4 despachadores, `duracionMs` baja de 2 256 ms a 571 ms (**×3,95**, [api-local.txt](../bench/resultados/final/api-local.txt)).

![Speedup contra workers](../bench/resultados/final/speedup_vs_workers.png)

![Tiempo contra workers](../bench/resultados/final/tiempo_vs_workers.png)

### 5.2 Evaluación en memoria (50 000 lecturas): no acelera

| Versión | 1 worker | 2 workers | 4 workers | 8 workers |
| --- | --- | --- | --- | --- |
| Hilos: mediana (speedup) | 22,1 ms (0,85) | 22,5 ms (0,83) | 22,8 ms (0,82) | 24,5 ms (0,76) |
| Procesos: mediana (speedup) | 192,4 ms (0,10) | 106,1 ms (0,18) | 58,9 ms (0,32) | 50,5 ms (0,37) |

El secuencial tarda 18,7 ms. Con hilos, el proceso ocupa un solo núcleo (CPU/pared de 0,98 a 0,99): es el GIL. Con procesos, serializar las lecturas cuesta más que evaluarlas. Las tablas de 5 000 y 20 000 lecturas están en [resumen.md](../bench/resultados/final/resumen.md).

### 5.3 La condición de carrera sin locks

Solo existe en el benchmark: la misma versión concurrente sin el lock de franja. Se suman todas las corridas de cada grupo.

| Prueba | Pausa declarada | Corridas | Duplicadas | Perdidas | Ocurrencias incorrectas |
| --- | --- | --- | --- | --- | --- |
| En memoria | 1 ms | 60 | 104 | 17 | 804 |
| Punta a punta | 1 ms | 30 | 47 | 5 | 195 |
| Ambas | 0 ms | 90 | 0 | 0 | 0 |
| **Con locks** | no aplica | todas | **0** | **0** | **0** |

Sin la pausa, la carrera no apareció en 90 corridas: la ventana dura pocas instrucciones. La pausa la hace reproducible, no la inventa.

### 5.4 Comparación con el Avance 2

La corrida del 1 de diciembre dio ×7,04 con despacho de 20 ms y ×4,96 con 0 ms ([avance-2.md §4](avance-2.md#4-benchmark)). Hoy la versión con 0 ms y 8 workers tardó lo mismo (45,6 frente a 45,9 ms), pero la secuencial fue más rápida (168,5 frente a 227,5 ms, que aquel día tuvo un RIC de 50,6), y por eso el speedup bajó a ×3,70. Esa cifra depende del disco: es la menos estable del informe.

## 6. Despliegue

```mermaid
flowchart LR
    subgraph A["Componente A: Floci EKS (equipo local)"]
        PF["kubectl<br/>port-forward"] --> SA["Service<br/>ClusterIP 8080"]
        SA --> P1["Pod api 1"]
        SA --> P2["Pod api 2"]
        P1 --> DA[("PostgreSQL<br/>emptyDir")]
        P2 --> DA
    end
    subgraph B["Componente B: EC2 t3.micro (us-east-2)"]
        CA["caddy 80/443<br/>64 MiB"] --> AP["api 8080<br/>384 MiB"]
        AP --> DB2[("db sin puertos<br/>256 MiB")]
    end
    NAV["Navegadores"] -- "HTTPS" --> CA
    NET["Otros equipos"] -- "HTTP 8080" --> AP
```

**Componente A.** Desde un estado limpio (0 contenedores, 0 volúmenes, sin estado de Terraform), `desplegar.sh` tardó **55,5 s** en dejar 2/2 réplicas listas ([final-floci.txt](evidencia/final-floci.txt)).

Esa prueba destapó un defecto real: partiendo de cero, el script falló en 2 de 2 intentos con `409 Cluster already exists`. Floci conecta su propio contenedor a la red de la VPC mientras atiende `CreateCluster`; Docker cambiaba la puerta de enlace, cortaba la conexión y Terraform reintentaba sobre un clúster ya creado. Se corrigió con `gw_priority` en el compose ([D35](decisiones.md)): después, 4 de 4 despliegues desde limpio terminaron bien.

**Componente B.** La instancia `i-00c45cd7c9644c74b` conserva su IP fija (`3.151.244.68`). Corre la versión 1.1.0, commit `1133563`; lo publicado después es documentación, evidencia y la IaC de Floci: el código del servicio no cambió. Los contenedores llevan más de 8 días arriba, sin reinicios de la API.

**Infraestructura como código.** `terraform plan` contra la cuenta real: `No changes` ([final-terraform-plan.txt](evidencia/final-terraform-plan.txt)). Requisitos, pasos, tiempos, costos y destrucción para un tercero: [README, «Reproducir desde cero»](../README.md#reproducir-desde-cero).

## 7. Consumo entre células

### 7.1 Como consumidor: Telemetría de Plantas (Equipo 2)

Diez `POST /alertas` espaciados 3 s contra nuestra EC2 (16:04:53 a 16:05:23), con PL-001, PL-002 y PL-003 en ambos modos. Los 10 respondieron 200 y generaron **16 llamadas** al Equipo 2, todas 200: PL-001 (308 lecturas) y PL-003 (272) ya superan las 200 por página y ejercitan la paginación real. Una muestra:

| Hora | Llamada | Nuestro `requestId` | `X-Request-Id` del Equipo 2 |
| --- | --- | --- | --- |
| 16:04:54 | `PL-001`, offset 0 | `a282af56-677a-4300-91fb-55a3b66f022d` | `97e9e7fd-5fa4-4e1e-9d26-f0a9c6b5bd12` |
| 16:04:54 | `PL-001`, offset 200 | `a282af56-677a-4300-91fb-55a3b66f022d` | `31dbe7eb-fba9-48a8-9049-5ae017c9946e` |
| 16:05:01 | `PL-002`, offset 0 | `5b21685b-d117-4229-96a7-b06c44516be0` | `96df445b-ded7-4288-8e43-291cd68e0eea` |
| 16:05:10 | `PL-003`, offset 0 | `c32064d2-bb6b-4dc5-986a-bf47b4faa028` | `a9c43c44-002d-4bdc-bbc9-59dd282fe2c1` |

Las 16 están en [final-consumo-equipo-2-ec2.jsonl](evidencia/final-consumo-equipo-2-ec2.jsonl).

**Memoria durante la prueba** (20 muestras, 909 MiB visibles):

| Contenedor | Límite | Mínimo | Máximo |
| --- | --- | --- | --- |
| api | 384 MiB | 20,6 MiB | 34,7 MiB |
| db | 256 MiB | 14,6 MiB | 22,8 MiB |
| caddy | 64 MiB | 20,8 MiB | 24,1 MiB |

La memoria disponible no bajó de 433 MiB y el swap usado se mantuvo en 148 MiB.

**Versión final del Equipo 2.** Su contrato (1.2.0) solo agrega una respuesta 502 documentada, que nuestro cliente ya manejaba: no hubo que cambiar código. Estado de lo que les reportamos:

| Punto | Hoy |
| --- | --- |
| Filtro `tipoActivo` | Sigue sin servir: ahora responde 502, «Falta configurar INVENTARIO_URL». No nos afecta, porque deducimos el tipo del ID |
| `velocidad_viento` de turbinas | Sigue sin llegar: 0 lecturas en las plantas consultadas |
| Lecturas repetidas | Siguen: 3 sobrantes en PL-001 y 2 en PL-002; ninguna en PL-003 |

### 7.2 Como proveedor: Mantenimiento Predictivo (Equipo 6)

Los logs de la API en EC2, desde su arranque el 2 de diciembre, tienen **55 solicitudes** con `X-Equipo-Consumidor: equipo-6`. No hay de otros equipos ([consumidores-ec2.jsonl](evidencia/consumidores-ec2.jsonl)).

| Equipo | Ruta | Status | Solicitudes | Rango |
| --- | --- | --- | --- | --- |
| 6 | `GET /alertas/estado` | 200 | 54 | 3 dic 03:39 a 10 dic 03:25 |
| 6 | `GET /health` | 200 | 1 | 10 dic 02:05 |

Son 31 solicitudes del 3 de diciembre y 24 del 10. El encabezado lo declara quien llama y el log no guarda la IP, así que se contrastó el patrón: 53 usan `estado=activa&limit=200&offset=0`, una consulta que ninguna de nuestras herramientas genera. Las otras 2 (el `/health` y un `/alertas/estado` sin filtros) no se pueden distinguir de una prueba nuestra. Además, su servicio arrancó por última vez hoy a las 03:24:04, según su `/health`, y sus últimas 5 llamadas son de las 03:24 y 03:25.

## 8. Monitoreo y operación

Cada evento es una línea JSON, unida a las demás por `requestId`:

| Evento | Qué permite verificar |
| --- | --- |
| `solicitud` | Quién llama, ruta, `status` y `duracionMs` |
| `consumo telemetría` | Cada página pedida al Equipo 2, con su `X-Request-Id` y su latencia |
| `lote evaluado` | `modo`, `workers`, `elementos`, `duracionMs`, `duplicadasEvitadas` |
| `notificación enviada (simulada)` | Alerta, severidad y si es nueva o actualizada |

```json
{"ts": "2026-12-10T16:05:07…", "mensaje": "lote evaluado", "modo": "secuencial", "workers": 1, "elementos": 272, "duracionMs": 77}
{"ts": "2026-12-10T16:05:10…", "mensaje": "lote evaluado", "modo": "paralelo",   "workers": 4, "elementos": 272, "duracionMs": 32}
```

Extracto con campos omitidos. Muestra el efecto en EC2 (3 alertas por lote), pero es una sola pareja de lotes: la comparación válida es el benchmark local. `/health` alimenta el `healthcheck` de Docker y las sondas de Kubernetes. Los procedimientos de actualización, revisión y apagado están en [operacion.md](operacion.md).

## 9. Limitaciones

- **El envío de notificaciones es simulado** (20 ms). El ×7,57 depende de ese valor; sin él es ×3,70.
- **Falsas alertas en paneles de noche.** La caída de potencia se mide contra la mediana del propio panel en la ventana. Con la serie horaria que ahora trae el Equipo 2, las horas sin sol (0 W) cuentan como caída: PS-02 de PL-001 tiene exactamente 26 lecturas en 0 W y 26 violaciones por lote. Las alertas de PS-02 y PS-03 son ese efecto, no fallas. Lo correcto sería comparar contra la misma hora de otros días.
- **Reevaluar la misma ventana vuelve a sumar ocurrencias.** No duplica alertas, pero el contador crece: el servicio no recuerda qué lecturas ya vio. Las lecturas repetidas del Equipo 2 también suman.
- **La regla de viento no se ha ejercitado con datos reales**, porque el Equipo 2 no envía `velocidad_viento`. Solo está cubierta por pruebas.
- **La carrera necesita una pausa de 1 ms** para ser reproducible en el benchmark.
- **La evaluación no se acelera** con hilos ni procesos; la ganancia está en la E/S.
- **Si la base de datos cae a mitad de un lote**, las alertas ya guardadas quedan y un reintento suma de nuevo sus ocurrencias.
- **El consumidor es autodeclarado** y no se registra la IP de origen. Los logs viven en el contenedor: recrearlo los borra.
- **EC2 no se recreó hoy.** Que no haya *drift* prueba que el código describe lo desplegado; el arranque desde cero se midió el 26 de noviembre (100 s). El estado de Terraform es local.
- **Floci** corre en un equipo local y su PostgreSQL usa `emptyDir`.

## 10. Aportes de cada integrante

**En el repositorio.** Commits sin contar *merges*, en `main` hasta `9822372` (2 dic 2026), y pull requests:

| Integrante | Cuenta | Commits | Pull requests | Aporte registrado |
| --- | --- | --- | --- | --- |
| Andrés Gerardo González Rosero | `Inmemorialake` | 54 | #2, #3 | Contrato y diseño, API, despliegue en EC2 y Floci, versión final de la concurrencia y del benchmark, cliente del Equipo 2, pruebas y documentación |
| Verónica Andreina Granados López | `DarkXPrincess` | 1 | #1 | Primera versión de la concurrencia, de la persistencia de alertas y del benchmark local ([`87b4f3c`](https://github.com/Inmemorialake/Voltrix-alertas-notificaciones/commit/87b4f3c): 11 archivos, +430 −131), base del Avance 2 |
| Juan David Guar | `juan-guar` | 0 | ninguno | Sin commits en el repositorio |
| Sarahy Gisselle Caicedo Betancourth | `Gimmsy` | 0 | ninguno | Sin commits en el repositorio |
| Freddy Alexander Melo Buitrago | `FoxArtMotion` | 0 | ninguno | Sin commits en el repositorio |

**Por fuera de git.** El historial solo muestra código y documentación, que estuvieron a cargo principalmente de Andrés Gerardo González Rosero. Según reporta el equipo, Juan David Guar, Sarahy Gisselle Caicedo Betancourth y Freddy Alexander Melo Buitrago trabajaron en tareas que no dejan commits, como la coordinación con los otros equipos y la preparación de las sustentaciones.
