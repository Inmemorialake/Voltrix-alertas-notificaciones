# Copie a terraform.tfvars (ignorado por git) y ajuste. Terraform lo lee automáticamente.
instance_type = "t3.micro"
# Rango de salida de la red de la universidad (la IP cambia dentro de este /22).
ssh_cidr = "45.5.164.0/22"
# Telemetría del Equipo 2 (hoja Coordinacion_Voltrix). Vacía: lecturas de ejemplo.
telemetria_url = "http://18.188.183.183:8080"
# Su dominio, con un registro A hacia la Elastic IP. Vacío: solo HTTP en el 8080, sin Caddy.
# El valor por defecto es el dominio del Equipo 3: otra cuenta no puede sacar su certificado.
dominio = ""
