# Operación del servicio

Guía para el equipo: cómo actualizar, revisar y apagar los despliegues. La instalación inicial está en el [README](../README.md).

## Credenciales y archivos locales

La cuenta AWS del curso usa el perfil `infraestructuras`, región `us-east-2`.

```bash
aws login --profile infraestructuras
export AWS_PROFILE=infraestructuras
```

Estos archivos no están en git y solo los tiene quien hizo el `apply`. Guárdelos en un lugar seguro:

| Archivo | Para qué | Si se pierde |
| --- | --- | --- |
| `deploy/iac/ec2/terraform.tfstate` | Terraform sabe qué recursos administra | No se puede modificar ni destruir la instancia con Terraform. Hay que importarlos o borrarlos desde la consola |
| `deploy/iac/ec2/voltrix-alertas.pem` | SSH a la instancia | Sin acceso SSH. Otro `apply` crea una clave nueva y reemplaza la instancia |
| `.env` (en la instancia, `/opt/voltrix-alertas/.env`) | Clave de PostgreSQL generada al arrancar | Se puede regenerar, pero los datos usan la clave original |

## EC2

### Entrar a la instancia

Desde cualquier red, con Session Manager (SSM). No usa el puerto 22: basta la sesión de `aws login`. Requiere el [session-manager-plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html) (en Arch: AUR `aws-session-manager-plugin`).

```bash
aws ssm start-session --profile infraestructuras --target $(terraform -chdir=deploy/iac/ec2 output -raw instancia_id)
sudo -i && cd /opt/voltrix-alertas
C="docker compose --env-file .env -f deploy/compose/docker-compose.yml"
```

Desde el campus también sirve SSH (solo admite `ssh_cidr`, ver [red de la universidad](#red-de-la-universidad)):

```bash
ssh -i deploy/iac/ec2/voltrix-alertas.pem ubuntu@3.151.244.68
cd /opt/voltrix-alertas
C="sudo docker compose --env-file .env -f deploy/compose/docker-compose.yml"
```

Sin plugin ni SSH, un comando suelto con `send-command`. Corre como root **sin `$HOME`**, así que git necesita `export HOME=/root` o `-c safe.directory=…`:

```bash
ID=$(terraform -chdir=deploy/iac/ec2 output -raw instancia_id)
CID=$(aws ssm send-command --instance-ids $ID --document-name AWS-RunShellScript \
  --parameters 'commands=["export HOME=/root","cd /opt/voltrix-alertas","git -c safe.directory=* pull --ff-only","docker compose --env-file .env -f deploy/compose/docker-compose.yml up -d --build --wait"]' \
  --query Command.CommandId --output text)
aws ssm get-command-invocation --command-id $CID --instance-id $ID --query '[Status,StandardOutputContent,StandardErrorContent]' --output text
```

Si `aws ssm describe-instance-information` no lista la instancia (agente sin registrar), reiníciela con `aws ec2 reboot-instances`. Pasó una vez, al asociar el rol a una instancia que ya corría; las instancias nuevas lo traen desde el arranque.

### Desplegar una versión nueva de `main`

En la instancia:

```bash
sudo git -c safe.directory='*' pull --ff-only origin main
$C up -d --build --wait
curl -s localhost:8080/health
```

El clon de la instancia puede estar en *detached HEAD* (así estaba el 2 dic 2026), y entonces `git pull` sin argumentos falla; por eso se nombra `origin main`. Si `TELEMETRIA_URL` cambia, edítela en `/opt/voltrix-alertas/.env` antes del `up`. El procedimiento completo por SSM, tal como se usó en el Avance 2, está en [avance-2.md §7](avance-2.md#7-ec2-componente-b).

Sin SSH, use SSM (arriba). Como último recurso, `terraform apply -replace=aws_instance.api` crea una instancia nueva que clona `main`. La Elastic IP se reasocia, así que la URL no cambia.

### HTTPS (Caddy)

El navegador fuerza HTTPS en todo `.dev` (HSTS precargado), así que el dominio solo abre en un navegador por `https://voltrix-alertas.inmemorialake.dev`. Caddy corre en el perfil `https` del compose, que el user-data activa agregando `COMPOSE_PROFILES=https` y `DOMINIO` al `.env` de la instancia.

En una instancia creada antes de este cambio, después de `terraform apply` (abre 80 y 443):

```bash
printf 'COMPOSE_PROFILES=https\nDOMINIO=voltrix-alertas.inmemorialake.dev\n' | sudo tee -a .env
sudo git pull --ff-only
$C up -d --build --wait
$C logs caddy | grep -i certificate     # "certificate obtained successfully"
```

- El registro `A` de Cloudflare debe seguir en DNS-only (nube gris). Con el proxy naranja, Cloudflare termina el TLS y Caddy no recibe el reto de Let's Encrypt.
- Los certificados quedan en el volumen `caddy_data`. No lo borre (`down -v`) sin necesidad: Let's Encrypt limita a 5 certificados repetidos por semana.
- Caddy no tiene healthcheck propio; si `https://` falla y `:8080` responde, revise `$C logs caddy`.

### Conservar los logs antes de redesplegar

Recrear el contenedor `api` borra sus logs, que son la evidencia de quién nos consume. Antes de un `up --build`, guárdelos:

```bash
$C logs --no-log-prefix api | grep '"mensaje": "solicitud"' | grep -v '"equipoConsumidor": null' > consumidores.jsonl
```

No corra `pytest` ni la colección de Postman contra EC2 si va a usar los logs como evidencia: ambas envían `X-Equipo-Consumidor: equipo-6`.

### Revisar estado y logs

```bash
$C ps
$C logs -f api                       # una línea JSON por petición
$C logs api | grep equipo-6          # consumo de un equipo concreto
sudo docker stats --no-stream
free -m
sudo tail -50 /var/log/voltrix-user-data.log
```

Sin SSH, la salida del arranque se ve con:

```bash
ID=$(aws ec2 describe-instances --filters Name=tag:Name,Values=voltrix-alertas Name=instance-state-name,Values=running \
      --query "Reservations[].Instances[].InstanceId" --output text)
aws ec2 get-console-output --instance-id "$ID" --latest --output text
```

### Detener, encender o destruir

| Acción | Comando | Efecto en costo e IP |
| --- | --- | --- |
| Detener | `aws ec2 stop-instances --instance-ids <id>` | Deja de cobrar la instancia; siguen cobrando el disco (~0,6 USD/mes) y la Elastic IP (~3,6 USD/mes). La IP no cambia |
| Encender | `aws ec2 start-instances --instance-ids <id>` | El compose arranca solo (`restart: unless-stopped`) |
| Destruir | `terraform destroy` | Borra todo. La base de datos solo tiene datos de ejemplo |

Costo con la instancia encendida 24/7: ~11–12 USD/mes del crédito del plan gratuito (vence el 10 may 2027). Créditos restantes:

```bash
aws freetier get-account-plan-state --region us-east-1 --query accountPlanRemainingCredits
```

## Floci EKS

```bash
deploy/iac/floci/desplegar.sh                 # crear o actualizar (idempotente)
deploy/iac/floci/desplegar.sh destruir        # borrar el clúster
deploy/iac/floci/desplegar.sh limpiar         # borrar también Floci, sus volúmenes y el estado local
docker compose -f deploy/iac/floci/docker-compose.yml down   # apagar Floci
```

Para usar kubectl en otra terminal, el script imprime las variables necesarias (kubeconfig y credenciales del usuario operador).

Problemas conocidos:

- **`No free port available in range 6500-6599`**: algo ocupa esos puertos en el host. Floci publica ahí el API server de cada k3s; no los mapee en su `docker-compose.yml`.
- **`409 Cluster already exists` en el primer despliegue, con todo limpio** (visto y corregido el 10 dic 2026): al crear el clúster, Floci conecta su contenedor a la red de la VPC. Docker cambiaba la puerta de enlace a esa red, rehacía el puerto 4566 y cortaba el `CreateCluster` en curso; Terraform lo reintentaba y encontraba el clúster ya creado. Se evita con `gw_priority: 1` en el compose de Floci, que requiere Docker ≥ 28 y Compose ≥ 2.33.1.
- **`ResourceInUseException: Cluster already exists` justo después de borrar**: Floci tarda unos segundos en liberar el nombre. Espere y vuelva a aplicar.
- **`ResourceInUseException: Cluster already exists` al volver a desplegar días después** (visto el 1 dic 2026): Floci guarda el clúster en su volumen persistente, pero Terraform recrea la VPC y el IAM y no tiene el clúster en su estado. Lo más simple es `desplegar.sh limpiar` y volver a desplegar (la base de datos de demostración usa `emptyDir`, no hay datos que conservar). Para conservar el resto del estado de Floci, importe el clúster y vuelva a correr el script, que lo reemplaza:

  ```bash
  cd deploy/iac/floci
  docker run --rm --network host -u "$(id -u):$(id -g)" -v "$PWD":/w -w /w hashicorp/terraform:1.13 \
    import aws_eks_cluster.this voltrix-alertas     # o: terraform import ... si está instalado
  cd - && deploy/iac/floci/desplegar.sh
  ```
- **Docker no crea redes (`veth … operation not supported`)**: el kernel se actualizó y no se ha reiniciado. Reinicie el equipo.
- **Pods en `ErrImageNeverPull` o `ImagePullBackOff` de `voltrix-alertas`**: falta importar la imagen al nodo. El paso 4 del script lo hace.

## Red de la universidad

- **HTTP a la IP o al dominio da `403` con una página de Fortinet/OITEL.** El filtro bloquea las URLs sin categoría ("Unrated"): la IP y también `voltrix-alertas.inmemorialake.dev`, que es nuevo. No es un fallo del servicio. Pruebe desde otra red, como los datos del celular o la casa. Para desbloquear el dominio en el campus, use el enlace "por favor siga este enlace" de la página de bloqueo (re-evaluación de Fortinet) y pida una categoría como *Information Technology*.
- **Probar desde el campus: túnel SOCKS por la instancia.** SSH sí sale del campus, así que el tráfico puede salir a internet desde AWS:

  ```bash
  ssh -i deploy/iac/ec2/voltrix-alertas.pem -f -N -D 1080 ubuntu@3.151.244.68
  curl -i --socks5-hostname localhost:1080 https://voltrix-alertas.inmemorialake.dev/health
  ALL_PROXY=socks5h://localhost:1080 VOLTRIX_BASE_URL=http://voltrix-alertas.inmemorialake.dev:8080 .venv/bin/pytest
  google-chrome-stable --proxy-server="socks5://localhost:1080" --user-data-dir=/tmp/chrome-voltrix   # navegador por el túnel
  ```

  En Firefox: *Ajustes → Configuración de red → Proxy manual → SOCKS v5 `localhost` puerto `1080`*, y marque "DNS por proxy". Para cerrar el túnel: `pkill -f "ssh.*-D 1080"`.
- **SSH da *timeout* fuera del campus.** Es lo esperado: use SSM. Dentro del campus, la IP de salida cambia dentro de `45.5.164.0/22` (se vieron `45.5.165.19` y `45.5.167.167`). `terraform.tfvars` (copiado de `example.tfvars`) ya usa ese rango. Desde la casa no hace falta tocarlo: use SSM.
- **Equipos que consumen desde el campus** se encontrarán el mismo bloqueo. Avíseles en la hoja o en la pestaña "Integraciones".

## Hoja Coordinacion_Voltrix

Fila del Equipo 3. El dominio apunta a la Elastic IP `3.151.244.68` con un registro `A` DNS-only en Cloudflare, que se gestiona a mano. Si se destruye la Elastic IP, actualice ese registro:

| Columna | Valor |
| --- | --- |
| URL base | `http://voltrix-alertas.inmemorialake.dev:8080` (convención común; en navegadores, `https://voltrix-alertas.inmemorialake.dev`) |
| URL de `/health` | `http://voltrix-alertas.inmemorialake.dev:8080/health` |
| URL del contrato | Página Redoc del repo o `terraform output -raw url_openapi` |
| Servicios que consume | Equipo 2, Telemetría de Plantas |
| Fecha de actualización y contacto | Andrés Gerardo González Rosero |
