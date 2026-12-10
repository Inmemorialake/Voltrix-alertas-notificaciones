# Diseño: servicio de Alertas y Notificaciones

**Equipo 3 · Voltrix Energy**\
Curso 750023C Infraestructuras Paralelas y Distribuidas, Univalle, 2026-2\
Profesor: Manuel Alejandro Pastrana Pardo, PhD

| Integrante | Código | Correo | Rol en la célula |
| --- | --- | --- | --- |
| Andrés Gerardo González Rosero | 202416541 | andres.gerardo.gonzalez@correounivalle.edu.co | Por definir |
| Juan David Guar | 202341909 | juan.guar@correounivalle.edu.co | Por definir |
| Sarahy Gisselle Caicedo Betancourth | 202610315 | sarahy.caicedo@correounivalle.edu.co | Por definir |
| Verónica Andreina Granados López | 202123263 | veronica.granados@correounivalle.edu.co | Por definir |
| Freddy Alexander Melo Buitrago | 202125498 | freddy.melo@correounivalle.edu.co | Por definir |

El contrato vigente es [`openapi.yaml`](../openapi.yaml), que sigue la plantilla común de Voltrix Energy (Equipo 1, hoja Coordinacion_Voltrix). Si este documento y el contrato difieren, manda el contrato.

| Versión | Fecha | Cambio |
| --- | --- | --- |
| 1.0 | 19 nov 2026 | Diseño y contrato iniciales |
| 1.1 | 26 nov 2026 | Alineado con la plantilla común y con el contrato de Telemetría de Plantas (Equipo 2): `modo=paralelo`, puerto 8080, 429 por sobrecarga, IDs del Inventario, valores en minúscula, forma de la lectura del Equipo 2 y `resumenPorActivo` para el Equipo 6 |
| 1.2 | 26 nov 2026 | Avance 1 implementado: despliegue concreto en EC2 (`t3.micro`, Ubuntu 24.04, Terraform) y en Floci 2.5.0 (EKS 1.33, IAM con enforcement). Detalle en [avance-1.md](avance-1.md) y [decisiones.md](decisiones.md) |
| 1.3 | 30 nov 2026 | EC2: HTTPS con Caddy en 80/443 (los navegadores fuerzan HTTPS en `.dev`) y acceso de operación por SSM Session Manager ([D26–D28](decisiones.md)) |
| 1.4 | 1 dic 2026 | Avance 2: se restaura la etapa de notificación (cola acotada y despachadores), registro con comprobar-y-crear atómico, `INSERT ... ON CONFLICT DO UPDATE` por alerta, consumo de Telemetría sin filtro `tipoActivo` y benchmark de punta a punta. Este documento describe el código de la versión 1.1.0 ([D29–D34](decisiones.md), [avance-2.md](avance-2.md)) |
| 1.5 | 10 dic 2026 | Entrega final: sin cambios en el código del servicio. Verificado contra el contrato 1.2.0 del Equipo 2 y corregido el despliegue de Floci desde cero ([D35, D36](decisiones.md), [informe-final.md](informe-final.md)) |

## 1. Responsabilidad del servicio

Alertas y Notificaciones evalúa las lecturas de telemetría contra umbrales operativos y registra las alertas de condiciones críticas o urgentes, sin duplicarlas ni perderlas. Es un servicio de entidad: su dato principal es la alerta y su estado.

- **Consume:** Telemetría de Plantas (Equipo 2), con `GET /telemetria/{plantaId}`, los filtros `desde` y `hasta` y paginación con `X-Next-Offset`.
- **Lo consume:** Mantenimiento Predictivo (Equipo 6), que lee `GET /alertas/estado` y toma de `resumenPorActivo` los conteos `alertasActivas` y `alertasCriticas` de cada activo.
- **Condiciones que detecta** (las del caso): sobrecalentamiento de bancos de baterías, caída de generación de paneles solares y viento fuera del rango operativo de las turbinas.
- **Problema que corrige:** el sistema actual produjo notificaciones duplicadas y perdió una alerta crítica por una condición de carrera entre dos procesos que escribían el mismo registro de estado. Este servicio debe demostrar que ese caso ya no ocurre.

Fuera de alcance: el envío real de correos o SMS. El despacho de cada notificación se simula con una latencia declarada (`LATENCIA_DESPACHO_MS`, 20 ms por defecto), porque lo evaluado es el control de concurrencia y no el proveedor.

## 2. Arquitectura del servicio

Una petición `POST /alertas` recorre cuatro etapas: obtiene las lecturas, las evalúa con N workers que escriben en un registro compartido protegido por locks, encola las alertas del lote en una cola thread-safe acotada y espera a que un pool de despachadores las guarde en PostgreSQL y envíe sus notificaciones. Responde con lo que quedó guardado.

```mermaid
flowchart TB
    TEL["Telemetría de Plantas<br/>(Equipo 2)"]
    MAN["Mantenimiento Predictivo<br/>(Equipo 6)"]
    subgraph SVC["Servicio Alertas y Notificaciones (Equipo 3)"]
        API["API REST<br/>FastAPI"]
        PART["Particionador<br/>del lote"]
        W1["Worker 1"]
        W2["Worker 2"]
        WN["Worker N"]
        REG[("Registro del lote: contadores y<br/>alertas creadas (64 locks por franja)")]
        COLA[["Cola de notificaciones<br/>queue.Queue(COLA_MAX)"]]
        D1["Despachador 1"]
        DN["Despachador M"]
    end
    DB[("PostgreSQL<br/>índice único parcial")]
    NOT["Proveedor de notificaciones<br/>(simulado: LATENCIA_DESPACHO_MS)"]

    TEL -- "GET /telemetria/{plantaId}" --> API
    API --> PART
    PART --> W1
    PART --> W2
    PART --> WN
    W1 --> REG
    W2 --> REG
    WN --> REG
    REG -- "alertas del lote (todo o nada)" --> COLA
    COLA --> D1
    COLA --> DN
    D1 -- "INSERT ... ON CONFLICT" --> DB
    DN -- "INSERT ... ON CONFLICT" --> DB
    D1 --> NOT
    DN --> NOT
    API -- "consulta" --> DB
    MAN -- "GET /alertas/estado" --> API
```

| Componente | Tecnología | Función |
| --- | --- | --- |
| API REST | Python 3.12, FastAPI, Uvicorn (puerto 8080) | Expone los endpoints del contrato, valida entradas, agrega `X-Request-Id` y registra `X-Equipo-Consumidor` |
| Cliente de Telemetría | httpx, URL en `TELEMETRIA_URL` | Un barrido paginado por planta con `X-Next-Offset`; reintenta 429 según `Retry-After`; fallos → 502 |
| Evaluador | `concurrent.futures.ThreadPoolExecutor` | Parte el lote en N bloques contiguos y los evalúa en paralelo (`app/evaluacion.py`) |
| Registro del lote | `dict` + 64 `threading.Lock` | Suma violaciones por (activo, métrica, severidad) y crea cada alerta una sola vez (`app/concurrencia.py`) |
| Cola de notificaciones | `queue.Queue(maxsize=COLA_MAX)` + lock de productores | Desacopla evaluación y despacho; un lote entra completo o se rechaza con 429 |
| Despachadores | `DESPACHADORES` hilos, pool fijo del proceso | Guardan cada alerta con `INSERT ... ON CONFLICT DO UPDATE` y envían la notificación simulada (`app/procesamiento.py`) |
| Base de datos | PostgreSQL 16 (alpine) | Umbrales y alertas; el índice único parcial evita duplicados entre peticiones y réplicas |

Configuración (solo variables de entorno): `WORKERS` (4), `DESPACHADORES` (4), `COLA_MAX` (2000), `LATENCIA_DESPACHO_MS` (20), `MAX_CONCURRENCIA` (16), `TELEMETRIA_URL` y `DB_MAX_CONEXIONES` (por defecto, despachadores + 2).

## 3. Modelo de datos y umbrales

El servicio guarda dos tablas: `umbral` (la regla) y `alerta` (el estado vigente de cada condición detectada). La clave de deduplicación de una alerta es `(activo_id, metrica, severidad)` mientras su estado sea `activa`, y la protege un índice único parcial.

```mermaid
erDiagram
    UMBRAL ||--o{ ALERTA : "se aplica en"
    LECTURA }o--o| ALERTA : "dispara o actualiza"
    UMBRAL {
        string id PK
        string tipoActivo "panel_solar, turbina, banco_baterias"
        string metrica
        string operador "gt, lt, fuera_rango"
        float valorAdvertencia
        float valorCritico
        int lecturasMinimas
    }
    ALERTA {
        string id PK
        string plantaId
        string activoId
        string tipoActivo
        string metrica
        string severidad "advertencia, critica"
        string estado "activa, resuelta"
        float valorObservado
        float umbralAplicado
        int ocurrencias
        datetime primeraDeteccion
        datetime ultimaDeteccion
    }
    LECTURA {
        string plantaId "viene de Telemetría"
        string activoId
        datetime fechaHora
        string metrica
        float valor
        string unidad
    }
```

`Lectura` no se guarda en este servicio: llega en el lote o desde Telemetría, se evalúa y se descarta. Tiene la forma de `LecturaTelemetria` del Equipo 2, que no incluye el tipo de activo. El servicio lo deduce del segmento del ID del Inventario: `PS` panel_solar, `TB` turbina, `BB` banco_baterias (por ejemplo, `PL-002-BB-01`). No usa el filtro `tipoActivo` del Equipo 2 porque, en su servicio real, devuelve solo una parte de las lecturas ([D32](decisiones.md)). Los campos adicionales de su lectura, como `estadoReportado`, se ignoran.

Umbrales iniciales. Son supuestos del equipo y están en el código (`UMBRALES` en `app/evaluacion.py`) y en la semilla de la base de datos (`002_semilla.sql`): cambiarlos requiere publicar una versión nueva.

| Tipo de activo | Métrica que llega | Métrica evaluada | Advertencia | Crítica |
| --- | --- | --- | --- | --- |
| banco_baterias | `temperatura` (°C) | `temperatura` | > 40 | > 45 |
| panel_solar | `potencia` (W) | `caida_potencia` (%) | > 20 | > 40 |
| turbina | `velocidad_viento` (m/s) | `velocidad_viento` | > 20 | < 3 o > 25 |

Telemetría entrega la potencia del panel en W, no la caída. La caída se calcula comparando cada lectura con la mediana de potencia del mismo panel en la ventana evaluada.

Una alerta se crea cuando una clave (activo, métrica, severidad) acumula `lecturasMinimas` lecturas en violación dentro del lote evaluado (por defecto 3). Esto filtra picos aislados y no depende del orden en que los workers procesen las lecturas. El contador por clave es uno de los recursos compartidos que se protegen en la sección 5.

## 4. Contrato de la API

El contrato completo está en `openapi.yaml` (OpenAPI 3.0.3, validado; también en `openapi.json`) y se publica con Redoc en GitHub Pages. Respeta las secciones marcadas COMÚN de la plantilla.

| Método y ruta | Qué hace | Respuestas |
| --- | --- | --- |
| `POST /alertas` | Evalúa un lote de lecturas (en el cuerpo, o traídas de Telemetría con `plantaId`, `desde` y `hasta`) y registra o actualiza alertas. Parámetros comunes `modo` (`secuencial` o `paralelo`) y `workers`. | 200, 400, 429, 502, 503 |
| `GET /alertas/estado` | Página de alertas con totales por severidad y `resumenPorActivo`. Filtros: `plantaId`, `activoId`, `severidad`, `estado`, `limit`, `offset`. | 200, 400, 429, 503 |
| `GET /health` | Esquema común `Salud`: estado del servicio y de su base de datos. | 200, 503 |
| `GET /openapi.yaml` | Devuelve el contrato. | 200 |

Convenciones comunes que aplica el servicio:

- Los consumidores envían `X-Equipo-Consumidor: equipo-<N>` y toda respuesta incluye `X-Request-Id`; ambos quedan en los logs como evidencia de consumo real.
- Errores con el esquema común `Error` (`codigo`, `mensaje`, `requestId`, `detalles`).
- 429 con `Retry-After` ante sobrecarga (máximo de peticiones simultáneas o cola de notificaciones llena), 503 si la base de datos no responde y 502 si Telemetría falla.
- Fechas RFC 3339 con zona horaria.

La respuesta de `POST /alertas` incluye `MetricasProcesamiento` (`modo`, `workers`, `elementos`, `duracionMs`) y `duplicadasEvitadas`, así que cada llamada deja evidencia del efecto de la técnica.

Ejemplo de petición:

```json
{
  "lecturas": [
    { "plantaId": "PL-002", "activoId": "PL-002-BB-01", "tipoActivo": "banco_baterias",
      "fechaHora": "2026-11-25T13:05:00Z", "metrica": "temperatura",
      "valor": 46.3, "unidad": "C" }
  ]
}
```

## 5. Estrategia de concurrencia

La técnica exigida para este servicio es el **control explícito de concurrencia sobre recursos compartidos**. Hay tres recursos compartidos dentro de un proceso y uno entre réplicas; cada uno tiene su mecanismo.

| Recurso compartido | Quién lo comparte | Condición de carrera sin control | Mecanismo (archivo) |
| --- | --- | --- | --- |
| Contador de violaciones por clave | Workers de evaluación de un lote | Dos workers leen el mismo estado y cada uno escribe su versión: se pierde un bloque, la clave no llega al mínimo y **se pierde una alerta crítica** | Lock de franja: 64 `threading.Lock`, la clave usa el de `hash(activoId) % 64` (`RegistroPorFranjas.registrar`) |
| Registro de alertas creadas | Workers de evaluación de un lote | Dos workers comprueban «no hay alerta» a la vez y ambos la crean: **notificación duplicada** | El mismo lock de franja hace atómico *sumar + comprobar-y-crear* |
| Cola de notificaciones | Todas las peticiones (productoras) y los despachadores (consumidores) | Productores y consumidores modificando una lista común; un lote encolado a medias | `queue.Queue(maxsize)` y un lock de productores que encola el lote completo o lanza `ColaLlena` → 429 (`ColaNotificaciones.encolar_lote`) |
| Fila de la alerta activa | Despachadores, peticiones y réplicas | Dos transacciones insertan la misma alerta activa | Índice único parcial y `INSERT ... ON CONFLICT DO UPDATE` en una sola sentencia (`RepositorioPostgres.guardar_alerta`) |

Las dos primeras carreras son exactamente las dos fallas del caso. La versión B del benchmark quita el lock de franja y las reproduce; la versión C no ([avance-2.md §4.3](avance-2.md#43-la-condición-de-carrera-versión-b)). El diagrama muestra la notificación duplicada y cómo el lock la evita:

```mermaid
sequenceDiagram
    participant W1 as Worker 1 (bloque 1)
    participant W2 as Worker 2 (bloque 2)
    participant R as Registro del lote
    participant C as Cola de notificaciones
    Note over W1,C: Versión B, sin lock: comprobar-y-crear no es atómico
    W1->>R: leer estado de PL-002-BB-01/temperatura/critica (total 2, creada = no)
    W2->>R: leer el mismo estado (total 2, creada = no)
    W1->>R: escribir total 2 + 2 = 4, creada = sí
    W2->>R: escribir total 2 + 3 = 5, creada = sí (pisa los 2 de W1)
    Note over W1,W2: ambos devuelven «creé la alerta»
    R->>C: tras reunir a los workers: 2 alertas de la misma clave
    Note over R,C: Resultado: 2 notificaciones y 2 ocurrencias perdidas
    Note over W1,C: Versión C, con el lock de la franja
    W1->>R: adquirir lock(franja de PL-002-BB-01)
    W2->>R: adquirir lock(misma franja)
    Note over W2: espera
    W1->>R: total 2 + 2 = 4 ≥ 3 y no creada → crear
    W1->>R: liberar lock
    R-->>W2: lock concedido
    W2->>R: total 4 + 3 = 7, ya creada → solo suma
    W2->>R: liberar lock
    R->>C: tras reunir a los workers: 1 alerta con las 7 ocurrencias
    Note over R,C: Resultado: 1 notificación con ocurrencias = 7
```

Las alertas se construyen después de reunir a los workers, a partir del registro completo, así que cada alerta lleva todas sus ocurrencias y su intervalo real. La mediana de potencia de cada panel se calcula antes de repartir el lote, para que todos los bloques usen la misma referencia.

**Por qué locks por franja y no un lock global.** Un solo lock serializaría a todos los workers en cada registro. Con 64 franjas, dos workers solo esperan cuando tocan activos de la misma franja.

**Entre réplicas.** En Floci EKS corren 2 réplicas, y un lock de Python no cruza procesos. La base de datos cierra ese hueco: el índice único parcial sobre `(activo_id, metrica, severidad) WHERE estado = 'activa'` y `INSERT ... ON CONFLICT DO UPDATE SET ocurrencias = alerta.ocurrencias + EXCLUDED.ocurrencias` hacen que dos réplicas que guardan la misma condición terminen en una sola fila; la segunda transacción espera el commit de la primera. `RETURNING (xmax = 0)` dice si la fila se insertó o se actualizó, y la notificación se marca «nueva» o «actualizada» según eso: solo una réplica puede notificar «nueva».

**Sobre el GIL.** La comparación contra un umbral es una operación corta de CPU, y en CPython los hilos no la aceleran: el benchmark lo mide (×0,47–0,83 con hilos) y también mide que `ProcessPoolExecutor` pierde por el costo de serializar las lecturas. La ganancia viene de solapar la espera de E/S de los despachadores: escrituras en PostgreSQL y envío de notificaciones.

**Secuencial (`modo=secuencial`).** El mismo procesamiento en el hilo de la petición: evalúa el lote y luego guarda y notifica cada alerta, una tras otra. Es la línea base y el oráculo de resultados.

## 6. Benchmark

El benchmark ([`bench/benchmark.py`](../bench/benchmark.py)) se ejecuta en local (no en EC2) con un solo comando y declara núcleos, RAM y sistema operativo. Resultados e interpretación en [avance-2.md](avance-2.md).

| Versión | Qué es | Para qué sirve |
| --- | --- | --- |
| A. Secuencial (`modo=secuencial`) | Un hilo | Línea base de tiempo y oráculo de resultados correctos |
| B. Sin locks (solo benchmark) | Versión C sin el lock de franja, con una pausa declarada de 1 ms entre leer y escribir | Reproducir las alertas perdidas y las notificaciones duplicadas |
| C. Concurrente (`modo=paralelo`) | N hilos, locks por franja, cola acotada y N despachadores | Misma salida que A; se mide el speedup |
| P. Procesos (solo benchmark) | Detección en `ProcessPoolExecutor`, un único agregador | Comparar hilos contra procesos en la parte de CPU |

- **Mediciones:** (1) evaluación en memoria, A/C/P, lotes de 5 000, 20 000 y 50 000 lecturas; (2) versión B en memoria, con y sin pausa; (3) punta a punta con PostgreSQL 16 real en Docker, A y C, lote de 5 000 lecturas con latencia de despacho de 20 ms y de 0 ms; (4) versión B de punta a punta.
- **Datos:** generador sintético con semilla fija y la forma de las lecturas del Equipo 2, ordenado por fecha; 40 plantas; activos normales, calientes y marginales (exactamente 3 violaciones críticas repartidas en el lote).
- **Parámetros:** workers = 1, 2, 4 y 8; una corrida de calentamiento y 5 repeticiones (10 para B); mediana y rango intercuartílico.
- **Métricas:** tiempo; speedup = A / versión; eficiencia = speedup / workers; CPU del proceso / tiempo de pared; duplicadas, perdidas y ocurrencias incorrectas frente al oráculo A (en memoria y en el estado final de la base de datos).
- **Criterio de aceptación:** C coincide con A en todas las repeticiones (si no, el benchmark aborta) y B muestra discrepancias. Además, una prueba de propiedad con Hypothesis compara C con A en 150 combinaciones de semilla, tamaño, plantas y workers.
- **Reproducibilidad:** `python -m bench.benchmark` genera CSV, `resumen.md`, `entorno.json` y las gráficas PNG.

## 7. Despliegue

### Componente B: EC2 con docker-compose

- Tres contenedores en una red de compose: `api`, `db` (postgres:16-alpine) y `caddy`. La API publica el 8080 (convención común) y Caddy el 80 y el 443, con certificado de Let's Encrypt, porque los navegadores fuerzan HTTPS en todo `.dev` ([D26](decisiones.md)). `db` no publica puertos. Caddy va en el perfil `https` del compose, así que en local no se levanta.
- Límites de memoria para la instancia de 1 GiB: `api` 384 MiB, `db` 256 MiB y `caddy` 64 MiB, ambos con `restart: unless-stopped`. PostgreSQL configurado liviano (`shared_buffers=32MB`, `max_connections=20`, `work_mem=2MB`) y swap de 1 GiB en la instancia.
- `/health` para verificación; 429 por sobrecarga y 503 con la base de datos caída.
- La URL de Telemetría se inyecta por variable de entorno, nunca en el código.
- Instancia creada como código con Terraform y user-data ([`deploy/iac/ec2/`](../deploy/iac/ec2)), para que un tercero la reproduzca con `terraform apply`. La cuenta tiene el plan gratuito nuevo de AWS (créditos). Se eligió `t3.micro` (x86_64, 1 GiB) entre los tipos elegibles, y el plan falla si el tipo no es elegible ([D14, D15](decisiones.md)).
- Operación por SSM Session Manager desde cualquier red, sin abrir puertos; SSH solo desde la red de la universidad ([D28](decisiones.md)).
- Evidencia de memoria con `docker stats` y `free -m` durante la prueba de consumo.

### Componente A: Floci EKS

- Clúster EKS emulado con Floci 2.5.0, creado con Terraform ([`deploy/iac/floci/`](../deploy/iac/floci)). El rol del clúster solo lleva `AmazonEKSClusterPolicy` y la confianza se limita a `eks.amazonaws.com` de la cuenta. Un usuario operador solo puede hacer `eks:DescribeCluster`. Con el enforcement de IAM activado, Floci rechaza lo demás ([D18, D19](decisiones.md)).
- Manifiestos: Deployment con 2 réplicas (sondas de liveness y readiness sobre `/health`, `requests` y `limits` de memoria), Service `ClusterIP`, ConfigMap (workers, despachadores, capacidad de la cola, latencia de despacho, máximo de concurrencia y URL de Telemetría) y Secret (credenciales de la base de datos).
- El clúster corre en el equipo local de quien ejecuta `desplegar.sh`; el PostgreSQL de demostración usa `emptyDir`, así que sus datos no persisten al reiniciar el pod.
- Demostración con `kubectl get deploy,pods,svc` y peticiones por `kubectl port-forward` (el Service es `ClusterIP`). Las migraciones usan un advisory lock para que las 2 réplicas arranquen a la vez sin conflicto ([D6](decisiones.md)).

### Operación y hoja de coordinación

- Logs estructurados en JSON con `X-Request-Id`, `X-Equipo-Consumidor` y, por lote, `modo`, `workers`, `duracionMs` y `duplicadasEvitadas`. Cada página consumida del Equipo 2 deja `requestId`, `equipoConsumidor`, `status` y el `X-Request-Id` remoto; cada notificación, su alerta y su tipo.
- El equipo mantiene su fila en la hoja Coordinacion_Voltrix: URL base en EC2, URL del contrato (la página Redoc), URL de `/health`, servicios que consume, fecha de actualización y contacto. Las pruebas de consumo se registran en la pestaña "Integraciones".

## 8. Supuestos, pendientes y plan de trabajo

**Supuestos por confirmar con otros equipos**

- El nombre del tipo turbina: el Equipo 2 usa `turbina` y el Equipo 6 `turbina_eolica`. Se usa el del Equipo 2, a la espera de que el Equipo 1 (Inventario) defina el oficial.
- Métricas de Telemetría: verificado el 1 dic 2026 en su servicio real que emite `temperatura` (C) y `potencia` (W). **No emite `velocidad_viento`**: sus turbinas reportan `potencia`, así que la regla de viento no se dispara con sus datos. Se coordina con el Equipo 2.
- El filtro `tipoActivo` del Equipo 2, que hoy devuelve solo una parte de las lecturas; mientras tanto, el tipo se deduce del ID.
- El cálculo de la caída de potencia del panel frente a la mediana de su ventana. Un panel en 0 W durante toda la ventana no genera caída (mediana 0).
- Los valores de los umbrales, que son supuestos del equipo y no vienen en el enunciado.

**Frentes de trabajo (uno por integrante, por asignar)**

| Frente | Responsable |
| --- | --- |
| API, contrato y cliente de Telemetría | Por asignar |
| Núcleo concurrente (workers, locks, cola y despachadores) | Por asignar |
| Benchmark y evidencia de la carrera | Por asignar |
| docker-compose, EC2 e IaC | Por asignar |
| Floci EKS y manifiestos (requiere Docker en modo root) | Por asignar |

**Cronograma**

| Fecha | Entrega | Qué lleva este servicio |
| --- | --- | --- |
| 19 nov 2026 | Diseño y contrato | Diseño 1.0 y `openapi.yaml` |
| 26 nov 2026 | Avance 1 | Esqueleto en EC2 con datos de ejemplo del contrato y clúster creado en Floci EKS |
| 3 dic 2026 | Avance 2 | Versiones secuencial y paralela, benchmark preliminar, 2 réplicas y consumo real de Telemetría |
| 10 dic 2026 | Entrega final | Todo completo, IaC, consumo contra versiones finales y sustentación individual |
