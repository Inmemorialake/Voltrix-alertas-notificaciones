# Componente B: una instancia EC2 con Docker que levanta deploy/compose/docker-compose.yml.

data "aws_ec2_instance_type" "elegido" {
  instance_type = var.instance_type
}

locals {
  arquitectura = contains(data.aws_ec2_instance_type.elegido.supported_architectures, "arm64") ? "arm64" : "amd64"
}

# Ubuntu 24.04 LTS oficial de Canonical, publicada como parámetro SSM (sin IDs de AMI fijos).
data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/${local.arquitectura}/hvm/ebs-gp3/ami-id"
}

data "aws_vpc" "default" {
  default = true
}

# ------------------------------ acceso SSH ------------------------------
resource "tls_private_key" "ssh" {
  algorithm = "ED25519"
}

resource "aws_key_pair" "ssh" {
  key_name   = "${var.nombre}-ssh"
  public_key = tls_private_key.ssh.public_key_openssh
}

resource "local_sensitive_file" "clave_privada" {
  filename        = "${path.module}/${var.nombre}.pem"
  content         = tls_private_key.ssh.private_key_openssh
  file_permission = "0600"
}

# ------------------------- acceso por Session Manager -------------------------
# Entrar desde cualquier red con "aws ssm start-session", sin abrir puertos. El agente
# de SSM viene en la AMI de Ubuntu; solo necesita este rol.
resource "aws_iam_role" "ssm" {
  name = "${var.nombre}-ssm"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.ssm.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "ssm" {
  name = "${var.nombre}-ssm"
  role = aws_iam_role.ssm.name
}

# ---------------------------- security group ----------------------------
resource "aws_security_group" "api" {
  name        = "${var.nombre}-sg"
  description = "Alertas y Notificaciones: solo SSH y API (8080)"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "ssh" {
  security_group_id = aws_security_group.api.id
  description       = "SSH"
  cidr_ipv4         = var.ssh_cidr
  ip_protocol       = "tcp"
  from_port         = 22
  to_port           = 22
}

resource "aws_vpc_security_group_ingress_rule" "api" {
  security_group_id = aws_security_group.api.id
  description       = "API Alertas y Notificaciones"
  cidr_ipv4         = var.api_cidr
  ip_protocol       = "tcp"
  from_port         = 8080
  to_port           = 8080
}

# HTTPS con Caddy. Abiertos a todo internet: Let's Encrypt valida desde varias ubicaciones.
resource "aws_vpc_security_group_ingress_rule" "http" {
  count             = var.dominio == "" ? 0 : 1
  security_group_id = aws_security_group.api.id
  description       = "HTTP (redireccion a HTTPS y reto ACME)"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

resource "aws_vpc_security_group_ingress_rule" "https" {
  count             = var.dominio == "" ? 0 : 1
  security_group_id = aws_security_group.api.id
  description       = "HTTPS (Caddy)"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

# Salida abierta: apt, GitHub, Docker Hub y Telemetría del Equipo 2.
resource "aws_vpc_security_group_egress_rule" "todo" {
  security_group_id = aws_security_group.api.id
  description       = "Salida"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

# -------------------------------- instancia --------------------------------
resource "aws_instance" "api" {
  ami                         = data.aws_ssm_parameter.ubuntu.insecure_value
  instance_type               = var.instance_type
  key_name                    = aws_key_pair.ssh.key_name
  iam_instance_profile        = aws_iam_instance_profile.ssm.name
  vpc_security_group_ids      = [aws_security_group.api.id]
  associate_public_ip_address = true

  user_data = templatefile("${path.module}/user-data.sh.tftpl", {
    repo_url       = var.repo_url
    repo_ref       = var.repo_ref
    telemetria_url = var.telemetria_url
    dominio        = var.dominio
  })
  user_data_replace_on_change = true

  metadata_options {
    http_tokens   = "required" # IMDSv2
    http_endpoint = "enabled"
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 8 # GiB; la capa gratuita cubre hasta 30 GiB de EBS
    encrypted   = true
  }

  # Evita sorpresas en la factura: falla en el plan si el tipo no es elegible en esta cuenta.
  lifecycle {
    # Ni una AMI nueva de Ubuntu (el parámetro SSM "current" cambia cada pocas semanas) ni editar
    # el user-data reemplazan la instancia en un apply normal: se perdería la base de datos.
    # Para estrenar AMI o user-data: terraform apply -replace=aws_instance.api
    ignore_changes = [ami, user_data]

    precondition {
      condition     = data.aws_ec2_instance_type.elegido.free_tier_eligible
      error_message = "El tipo ${var.instance_type} no es elegible para la capa gratuita en esta cuenta y región."
    }
  }

  tags = {
    Name = var.nombre
  }
}

# ------------------------------ IP fija ------------------------------
# Elastic IP: la URL de la hoja Coordinacion_Voltrix no cambia al detener y arrancar.
# Cuesta lo mismo que una IPv4 pública mientras esté asociada a la instancia encendida.
resource "aws_eip" "api" {
  domain   = "vpc"
  instance = aws_instance.api.id

  tags = {
    Name = var.nombre
  }
}
