# Voltrix Energy · Alertas y Notificaciones

Servicio del **Equipo 3** en la plataforma de monitoreo distribuido de Voltrix Energy. Evalúa lecturas de telemetría contra umbrales operativos y registra alertas **sin duplicados ni pérdidas**, con control explícito de concurrencia sobre recursos compartidos.

Proyecto del curso **750023C Infraestructuras Paralelas y Distribuidas**, Universidad del Valle, 2026-2.
Profesor: Manuel Alejandro Pastrana Pardo, PhD.

## Qué hace

- Recibe lotes de lecturas (en el cuerpo de la petición o traídas desde Telemetría de Plantas) y las evalúa en paralelo con N workers.
- Detecta sobrecalentamiento de baterías, caída de generación de paneles y viento fuera de rango en turbinas.
- Protege los recursos compartidos con control explícito de concurrencia: el contador de violaciones y el registro de alertas del lote con locks por franja, y la cola de notificaciones con `queue.Queue` acotada (429 si se llena).
- Un pool de despachadores guarda cada alerta y envía su notificación (envío simulado con latencia declarada), en paralelo.
- Entre réplicas, evita duplicados con un índice único parcial en PostgreSQL y `INSERT ... ON CONFLICT`.

## Lugar en el sistema

```mermaid
flowchart LR
    TEL["Telemetría de Plantas<br/>(Equipo 2)"] -- "GET /telemetria/{plantaId}" --> ALR["Alertas y Notificaciones<br/>(Equipo 3)"]
    MAN["Mantenimiento Predictivo<br/>(Equipo 6)"] -- "GET /alertas/estado" --> ALR
```

## API

Documentación navegable (Redoc): <https://inmemorialake.github.io/Voltrix-alertas-notificaciones/> y, desde el propio servicio, <https://voltrix-alertas.inmemorialake.dev/docs>

Contrato completo: [`openapi.yaml`](openapi.yaml) (OpenAPI 3.0.3, también en [`openapi.json`](openapi.json)). Sigue la plantilla común de Voltrix Energy (Equipo 1) registrada en la hoja Coordinacion_Voltrix.

| Método y ruta | Descripción |
| --- | --- |
| `POST /alertas` | Evalúa un lote de lecturas y registra o actualiza alertas. Admite `?modo=secuencial\|paralelo&workers=N` para el benchmark. |
| `GET /alertas/estado` | Alertas vigentes con totales por severidad y resumen por activo (lo consume el Equipo 6). |
| `GET /health` | Estado del servicio y de su base de datos. |
| `GET /openapi.yaml` | Este contrato. |
| `GET /docs` | Documentación navegable (Redoc) del mismo contrato, servida por la API; `/` redirige aquí. No forma parte del contrato. |

## Documentación

- [Diseño de la solución](docs/diseno.md): arquitectura, modelo de datos, concurrencia y benchmark. Es la única versión vigente; no se mantiene copia en Word.
- [Avance 1](docs/avance-1.md): qué se entregó, evidencia medida y pendientes.
- [Avance 2](docs/avance-2.md): benchmark, condición de carrera, consumo real del Equipo 2, Floci y limitaciones.
- [**Informe final**](docs/informe-final.md) ([PDF](docs/informe-final.pdf)): lista de verificación, resultados del 10 de diciembre, limitaciones y aportes.
- [Operación](docs/operacion.md): actualizar, revisar y apagar los despliegues; problemas conocidos.
- [Decisiones técnicas](docs/decisiones.md): qué se decidió al implementar y por qué.
- [Colección de Postman](postman/README.md): 16 peticiones con pruebas automáticas y entornos EC2, túnel y local.

## Stack

Python 3.12 · FastAPI · Uvicorn · `concurrent.futures` / `threading` · PostgreSQL 16 · Docker y docker-compose (EC2) · Kubernetes sobre Floci EKS.

## Estructura del repositorio

```text
.
├── index.html          # Página Redoc (GitHub Pages)
├── openapi.yaml        # Contrato de la API
├── openapi.json        # Mismo contrato en JSON
├── docs/               # Diseño, evidencia, operación y decisiones
├── postman/            # Colección y entornos de Postman
├── app/                # Código del servicio (FastAPI) y migraciones SQL
├── tests/              # Pruebas que validan las respuestas contra openapi.yaml
├── bench/              # Benchmark (un comando), generador de datos y resultados
├── Dockerfile          # Imagen multi-stage, usuario no root
├── deploy/
│   ├── compose/        # docker-compose para EC2 (api + db)
│   ├── k8s/            # Manifiestos para Floci EKS
│   └── iac/
│       ├── ec2/        # Terraform de la instancia EC2
│       └── floci/      # Floci + Terraform del clúster EKS
└── README.md
```

## Publicar la documentación

GitHub Pages está activado desde la rama `main`, carpeta raíz (*Settings → Pages → Deploy from a branch*). Cada push a `main` publica [`index.html`](index.html), que lee `openapi.yaml` del mismo repo, en <https://inmemorialake.github.io/Voltrix-alertas-notificaciones/>. La ruta distingue mayúsculas: con `voltrix` en minúscula da 404.

## Reproducir desde cero

Para un tercero que parte de un clon limpio. Los dos componentes son independientes: A corre en su equipo, sin cuenta ni costo; B crea recursos reales en su cuenta de AWS.

```bash
git clone https://github.com/Inmemorialake/Voltrix-alertas-notificaciones.git
cd Voltrix-alertas-notificaciones
```

### Requisitos

| Para | Necesita |
| --- | --- |
| A · Floci EKS | Linux con Docker ≥ 28 **rootful** y Compose ≥ 2.33.1 (por `gw_priority`), AWS CLI v2, kubectl, `curl`, puertos 4566 y 6500–6599 libres. Terraform es opcional: si falta, se usa su imagen de Docker |
| B · EC2 | Cuenta de AWS con un tipo elegible para la capa gratuita, AWS CLI v2 con sesión iniciada y Terraform ≥ 1.6 |
| Pruebas y benchmark | Python 3.12 con [uv](https://docs.astral.sh/uv/) y Docker |

Medido con Docker 29.10.1, Compose 5.8.1 y kubectl 1.37.3 en un i5-12450H con 7,5 GiB de RAM.

### Pasos

**Pruebas y benchmark** (local)

```bash
uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python -r requirements-dev.txt
.venv/bin/pytest
.venv/bin/python -m bench.benchmark --salida /tmp/bench    # sin --salida sobrescribe bench/resultados
```

**Componente A: Floci EKS**

```bash
deploy/iac/floci/desplegar.sh
source deploy/iac/floci/operador.env                      # en fish: operador.fish
kubectl -n voltrix-alertas get deploy,pods,svc            # alertas-api 2/2
kubectl -n voltrix-alertas port-forward svc/alertas-api 18081:8080 &
curl localhost:18081/health
aws iam list-roles                                        # AccessDenied: mínimo privilegio
```

**Componente B: EC2**

```bash
export AWS_PROFILE=<su perfil>
cd deploy/iac/ec2
cp example.tfvars terraform.tfvars      # ajuste ssh_cidr y, si tiene uno, dominio
terraform init && terraform plan -out=tfplan
terraform apply tfplan
curl "$(terraform output -raw url_health)"                # 200 cuando termina el user-data
```

No hay pasos manuales en la instancia: el user-data crea el swap, instala Docker, clona el repositorio, genera la clave de PostgreSQL y levanta el compose. Solo si usa `dominio` debe crear a mano el registro `A` hacia la Elastic IP.

### Tiempos medidos

| Paso | Tiempo | Cuándo |
| --- | --- | --- |
| `desplegar.sh` desde estado limpio, de punta a punta | 55 s a 72 s (3 corridas) | 10 dic 2026 |
| `desplegar.sh destruir` | 65 s | 10 dic 2026 |
| Construir la imagen sin caché de capas | 10 s | 10 dic 2026 |
| `pytest` (77 pruebas) | 2 s | 10 dic 2026 |
| Benchmark completo | 111 s | 10 dic 2026 |
| EC2: del arranque a `/health` disponible | 100 s | 26 nov 2026, al crear la instancia vigente |

Los tiempos de Floci y de la imagen son con las imágenes base ya descargadas (floci, k3s, terraform, postgres, registry y python). La primera vez hay que sumar esa descarga, que depende de la red.

### Costos

- **Componente A:** ninguno.
- **Componente B:** ~0,016 USD por hora, ~11,9 USD al mes encendida 24/7 (precios de lista de `us-east-2`: `t3.micro` 0,0104 USD/h, IPv4 pública 0,005 USD/h, 8 GiB de gp3 a 0,08 USD/GiB-mes). En una cuenta con el plan gratuito se descuenta de los créditos. Es un cálculo, no una factura.

### Destruir todo

```bash
deploy/iac/floci/desplegar.sh limpiar          # Floci completo: clúster, volúmenes, red y estado local
terraform -chdir=deploy/iac/ec2 destroy        # EC2: instancia, disco, Elastic IP, red y rol. Borra la base de datos
docker compose --env-file .env -f deploy/compose/docker-compose.yml down -v    # solo si levantó el compose local
```

`destroy` necesita el `terraform.tfstate` que dejó el `apply`: no lo borre antes. Si creó un registro DNS, quítelo a mano.

## Cómo ejecutar en local

Requisitos: Docker con Compose v2. La API escucha en el puerto común `8080`.

```bash
cp .env.example .env            # cambie POSTGRES_PASSWORD
docker compose --env-file .env -f deploy/compose/docker-compose.yml up -d --build --wait
curl http://localhost:8080/health
```

Detener: `docker compose --env-file .env -f deploy/compose/docker-compose.yml down` (agregue `-v` para borrar los datos).

Configuración, solo por variables de entorno (ver [`.env.example`](.env.example)):

| Variable | Defecto | Uso |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql://voltrix:voltrix@localhost:5432/alertas` | PostgreSQL. En compose se arma con `POSTGRES_*`. |
| `TELEMETRIA_URL` | vacía | URL base de Telemetría (Equipo 2): `http://18.188.183.183:8080`. Vacía: `POST /alertas` con `plantaId` usa lecturas de ejemplo. |
| `WORKERS` | `4` | Hilos de evaluación por defecto en `modo=paralelo`. |
| `DESPACHADORES` | `4` | Hilos que guardan cada alerta (`INSERT ... ON CONFLICT`) y envían su notificación. |
| `COLA_MAX` | `2000` | Capacidad de la cola de notificaciones; un lote que no cabe completo recibe `429 SOBRECARGA`. |
| `LATENCIA_DESPACHO_MS` | `20` | Latencia **simulada** del envío de cada notificación (no se envían correos ni SMS). |
| `MAX_CONCURRENCIA` | `16` | Peticiones simultáneas antes de responder `429 SOBRECARGA` (no cuenta `/health` ni `/openapi.yaml`). |

Al arrancar, la API aplica las migraciones de [`app/migraciones/`](app/migraciones) (tablas `umbral` y `alerta`, índice único parcial y datos semilla). Usa un advisory lock, así que varias réplicas pueden arrancar a la vez.

### Pruebas

```bash
uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python -r requirements-dev.txt
.venv/bin/pytest                                          # en proceso, con repositorio en memoria
VOLTRIX_BASE_URL=http://localhost:8080 .venv/bin/pytest   # contra el servicio levantado (local o EC2)
```

Las pruebas validan cada respuesta contra [`openapi.yaml`](openapi.yaml) con `openapi-core`: códigos, esquemas y encabezados. Cubren las respuestas 200, 400, 429, 502 y 503, el cliente de Telemetría contra un servidor simulado y una prueba de propiedad (Hypothesis) que compara el modo paralelo con el secuencial. Contra un servicio real se omiten las que necesitan la base de datos solo con la semilla.

### Avance 2

`modo=secuencial` es la línea base; `modo=paralelo`, la versión con control de concurrencia. Ambos guardan las mismas alertas en PostgreSQL. Resultados medidos en [docs/avance-2.md](docs/avance-2.md):

| Medición (lote de 5 000 lecturas, 98 alertas) | Secuencial | Paralelo | Speedup |
| --- | --- | --- | --- |
| Punta a punta con PostgreSQL, 8 workers, despacho simulado de 20 ms | 2.275 ms | 323 ms | ×7,04 |
| Punta a punta con PostgreSQL, 8 workers, sin latencia simulada | 228 ms | 46 ms | ×4,96 |
| A través de la API (`duracionMs`), 4 despachadores | 2.229 ms | 571 ms | ×3,90 |

La versión sin locks (solo en el benchmark, con una pausa declarada de 1 ms) produjo 50 notificaciones duplicadas y 5 alertas perdidas en 30 corridas de punta a punta; la versión con locks, ninguna.

```bash
.venv/bin/python -m bench.benchmark          # todo: CPU, carrera y punta a punta (~2 min, usa Docker)
.venv/bin/python -m bench.medir_api http://localhost:8080   # a través de la API levantada
```

## Desplegar en EC2 (Componente B)

Requisitos: Terraform ≥ 1.6 y credenciales de AWS. La cuenta del equipo usa el perfil `infraestructuras` (`aws login --profile infraestructuras`, región `us-east-2`). La instancia clona este repositorio público, así que despliega lo que esté en `main`.

```bash
cd deploy/iac/ec2
export AWS_PROFILE=infraestructuras
terraform init
cp example.tfvars terraform.tfvars  # tipo de instancia y ssh_cidr (rango del campus)
terraform plan -out=tfplan           # revise el plan antes de aplicar
terraform apply tfplan
terraform output                     # IP, url_base, url_https, url_health, url_openapi, ssh
```

Terraform crea:
- un par de claves SSH (la privada se guarda en `deploy/iac/ec2/voltrix-alertas.pem`, ignorado por git);
- un rol de IAM con `AmazonSSMManagedInstanceCore`, para entrar con Session Manager desde cualquier red sin abrir puertos;
- un security group que solo abre los puertos 22 y 8080, y 80 y 443 si `dominio` no está vacío;
- una Elastic IP, para que la URL no cambie;
- una instancia Ubuntu 24.04 con IMDSv2 y disco gp3 cifrado de 8 GiB.

El plan falla antes de crear nada si el tipo de instancia no es elegible para la capa gratuita de la cuenta.

El [user-data](deploy/iac/ec2/user-data.sh.tftpl) hace todo lo demás:
- crea 1 GiB de swap;
- instala Docker y Compose;
- clona el repo y genera `.env` con una clave aleatoria de PostgreSQL y, si hay `dominio`, activa el perfil `https` del compose;
- levanta el compose y espera a `/health`.

Tarda unos 2 minutos; el registro queda en `/var/log/voltrix-user-data.log` y en la salida de consola (`aws ec2 get-console-output --instance-id <id> --latest`). Para eliminar todo: `terraform destroy`.

Notas de operación:

- **Costo.** La cuenta tiene el plan gratuito nuevo de AWS (créditos, vence el 10 may 2027). Una `t3.micro` encendida 24/7 consume unos 11–12 USD/mes del crédito: instancia ~7,6, IPv4 pública ~3,6 y EBS ~0,6.
- **IP fija.** Terraform asocia una Elastic IP, así que la URL no cambia al detener y arrancar la instancia. Con la instancia detenida, la Elastic IP sigue cobrando (~3,6 USD/mes).
- **El estado de Terraform es local** (`terraform.tfstate`, ignorado por git) y está en el equipo de quien hizo el `apply`. Sin ese archivo, otro integrante no puede modificar ni destruir la instancia con Terraform.
- **Red de la universidad.** El filtro Fortinet de OITEL responde `403` a las URLs sin categoría ("Unrated"), como `http://<ip>:8080` o el dominio `voltrix-alertas.inmemorialake.dev`, que es nuevo y aún no tiene categoría. Pruebe desde otra red, por ejemplo los datos del celular. La IP de salida del campus cambia dentro de `45.5.164.0/22`, por eso `ssh_cidr` usa ese rango y no una sola IP.

### Despliegue vigente

| Campo | Valor |
| --- | --- |
| Instancia | `i-00c45cd7c9644c74b`, `t3.micro` (x86_64, 1 GiB), `us-east-2` |
| URL para navegadores | <https://voltrix-alertas.inmemorialake.dev> (Caddy en 443, certificado de Let's Encrypt) |
| URL base (convención común) | `http://voltrix-alertas.inmemorialake.dev:8080` |
| `/health` | <https://voltrix-alertas.inmemorialake.dev/health> |
| Contrato | <https://voltrix-alertas.inmemorialake.dev/openapi.yaml> |
| IP (Elastic IP) | `3.151.244.68`; registro `A` DNS-only en Cloudflare |
| Desplegado | 26 nov 2026; `/health` respondió `disponible` a los 100 s del arranque. Actualizado a la versión 1.1.0 el 2 dic 2026, con `TELEMETRIA_URL` del Equipo 2 |

### HTTPS

Todo el dominio `.dev` está en la lista HSTS precargada de los navegadores: Chrome, Firefox y Edge piden `https://` aunque se escriba `http://`, y contra el 8080 (HTTP plano) fallan con `ERR_SSL_PROTOCOL_ERROR`. Por eso el compose tiene un perfil `https` con [Caddy](deploy/compose/Caddyfile), que publica 80 y 443, saca y renueva el certificado de Let's Encrypt y reenvía a la API. El 8080 sigue abierto para la convención común `http://{host}:8080`: `curl`, Postman y el código de los otros equipos no aplican HSTS. El perfil se activa con `COMPOSE_PROFILES=https` y `DOMINIO` en `.env`; en local no se levanta.

## Crear el clúster en Floci EKS (Componente A)

Requisitos: Docker **rootful** (Floci arranca un contenedor `rancher/k3s` por clúster a través del socket), AWS CLI v2 y kubectl. Terraform es opcional: si falta, el script usa la imagen `hashicorp/terraform`.

Tenga en cuenta:

- **Floci corre en el equipo local de quien ejecuta `desplegar.sh`**, no en AWS: el clúster, los pods y la base de datos viven en los contenedores de ese equipo y se apagan con él.
- **La base de datos de Floci usa `emptyDir` y no persiste**: los datos se pierden cuando se reinicia o se reemplaza el pod de PostgreSQL.
- **El Service es `ClusterIP`**, sin IP externa: se alcanza solo desde el clúster, por eso las pruebas usan `kubectl port-forward`.
- Floci guarda el clúster en un volumen persistente. Para partir de cero, use `desplegar.sh limpiar`. Problemas conocidos en [operación](docs/operacion.md#floci-eks).

```bash
deploy/iac/floci/desplegar.sh            # Floci + Terraform + kubeconfig + imagen + manifiestos
deploy/iac/floci/desplegar.sh destruir   # borra el clúster
deploy/iac/floci/desplegar.sh limpiar    # borra también Floci, sus volúmenes y el estado local
```

Qué hace el script:

1. Levanta Floci 2.5.0 ([`docker-compose.yml`](deploy/iac/floci/docker-compose.yml)) con `FLOCI_SERVICES_IAM_ENFORCEMENT_ENABLED=true`, para que Floci evalúe las políticas IAM.
2. Aplica [Terraform](deploy/iac/floci/main.tf) contra `http://localhost:4566`. Crea:
   - una VPC con 2 subredes;
   - el rol del clúster, que solo puede asumir `eks.amazonaws.com` de la misma cuenta (condición `aws:SourceAccount`) y lleva únicamente `AmazonEKSClusterPolicy`;
   - el clúster EKS 1.33;
   - un usuario operador que solo puede hacer `eks:DescribeCluster` sobre ese clúster.
3. Genera el kubeconfig con `aws eks update-kubeconfig` usando el operador.
4. Construye la imagen y la importa al nodo k3s (`ctr images import`), porque la imagen no está en un registro.
5. Aplica [`deploy/k8s/`](deploy/k8s) con Kustomize:
   - el Deployment de la API: 2 réplicas, sondas sobre `/health`, `requests` y `limits`, usuario no root y sistema de archivos de solo lectura;
   - el Service, el ConfigMap y un Secret de ejemplo;
   - un PostgreSQL de demostración.

Supuestos sobre Floci, verificados al probar:
- No acepta `test/test` en `aws eks get-token`, por eso existe el usuario operador.
- El rango de puertos 6500–6599 debe quedar libre en el host para el API server de k3s.
- El nodegroup sería solo metadatos (k3s tiene un único nodo), así que no se crea.

## Evidencia del Avance 1

Resultados medidos en [docs/avance-1.md](docs/avance-1.md). Comandos que demuestran cada punto (`B` es la URL base: `http://localhost:8080` en local o el output `url_base` de Terraform en EC2).

```bash
B=http://voltrix-alertas.inmemorialake.dev:8080

# Salud y contrato (X-Request-Id en toda respuesta)
curl -i $B/health
curl -sI $B/openapi.yaml                       # content-type: application/yaml

# Estado de alertas (lo consume el Equipo 6) con filtros y paginación
curl -s -H 'X-Equipo-Consumidor: equipo-6' "$B/alertas/estado" | jq '{totalActivas, porSeveridad, resumenPorActivo}'
curl -s "$B/alertas/estado?plantaId=PL-041&estado=todas&limit=1&offset=1" | jq '{total, datos: [.datos[].id]}'

# Evaluar un lote: crea 1 alerta crítica y devuelve MetricasProcesamiento
curl -s -X POST "$B/alertas?modo=paralelo&workers=4" -H 'Content-Type: application/json' \
  -H 'X-Equipo-Consumidor: equipo-6' -d '{"lecturas": [
  {"plantaId":"PL-002","activoId":"PL-002-BB-01","tipoActivo":"banco_baterias","fechaHora":"2026-11-25T13:05:00Z","metrica":"temperatura","valor":46.3,"unidad":"C"},
  {"plantaId":"PL-002","activoId":"PL-002-BB-01","tipoActivo":"banco_baterias","fechaHora":"2026-11-25T13:05:10Z","metrica":"temperatura","valor":47.1,"unidad":"C"},
  {"plantaId":"PL-002","activoId":"PL-002-BB-01","tipoActivo":"banco_baterias","fechaHora":"2026-11-25T13:05:20Z","metrica":"temperatura","valor":45.9,"unidad":"C"}]}' | jq

# 400 SOLICITUD_INVALIDA con el esquema común Error
curl -si -X POST $B/alertas -H 'Content-Type: application/json' \
  -d '{"lecturas":[{"plantaId":"PL-002","activoId":"PL-002-BB-01","fechaHora":"2026-11-25T13:05:00Z","metrica":"temperatura","valor":46,"unidad":"C"}],"plantaId":"PL-002"}'

# Las respuestas del servicio desplegado cumplen el contrato
VOLTRIX_BASE_URL=$B .venv/bin/pytest
```

En la instancia (`ssh -i deploy/iac/ec2/voltrix-alertas.pem ubuntu@3.151.244.68`, luego `cd /opt/voltrix-alertas`):

```bash
C="sudo docker compose --env-file .env -f deploy/compose/docker-compose.yml"
$C ps                                   # api y db healthy; solo 8080 publicado
sudo docker stats --no-stream           # api ≤ 384 MiB, db ≤ 256 MiB
free -m                                 # 1 GiB de RAM + 1 GiB de swap
$C logs api | grep equipo-6             # logs JSON con requestId y X-Equipo-Consumidor

# 503 en /health con la base de datos detenida, y recuperación
$C stop db && curl -i localhost:8080/health
$C start db && sleep 5 && curl -i localhost:8080/health
```

Floci EKS:

```bash
kubectl get nodes
kubectl -n voltrix-alertas get deploy,pods,svc            # 2/2 réplicas de alertas-api (imagen 1.1.0)
kubectl -n voltrix-alertas port-forward svc/alertas-api 18080:8080 &
curl -s localhost:18080/health
aws eks describe-cluster --name voltrix-alertas --query 'cluster.[status,version,roleArn]'
aws iam list-roles   # con el operador: AccessDenied (mínimo privilegio)
```

## Cronograma

| Fecha | Entrega | Estado |
| --- | --- | --- |
| 19 nov 2026 | Diseño y contrato OpenAPI | Entregado |
| 26 nov 2026 | Avance 1: esqueleto en EC2 y clúster en Floci EKS | Entregado |
| 3 dic 2026 | Avance 2: versiones secuencial y paralela, benchmark, 2 réplicas, consumo real | Completo ([evidencia](docs/avance-2.md#1-lista-de-verificación)) |
| 10 dic 2026 | Entrega final y sustentación | Informe completo ([evidencia](docs/informe-final.md#1-lista-de-verificación-final)); la sustentación es individual |

## Equipo 3

| Integrante | Código | Correo | GitHub |
| --- | --- | --- | --- |
| Andrés Gerardo González Rosero | 202416541 | andres.gerardo.gonzalez@correounivalle.edu.co | [@Inmemorialake](https://github.com/Inmemorialake) |
| Juan David Guar | 202341909 | juan.guar@correounivalle.edu.co | [@juan-guar](https://github.com/juan-guar) |
| Sarahy Gisselle Caicedo Betancourth | 202610315 | sarahy.caicedo@correounivalle.edu.co | [@Gimmsy](https://github.com/Gimmsy) |
| Verónica Andreina Granados López | 202123263 | veronica.granados@correounivalle.edu.co | [@DarkXPrincess](https://github.com/DarkXPrincess) |
| Freddy Alexander Melo Buitrago | 202125498 | freddy.melo@correounivalle.edu.co | [@FoxArtMotion](https://github.com/FoxArtMotion) |
