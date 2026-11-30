output "ip_publica" {
  description = "IP pública fija (Elastic IP) de la instancia."
  value       = aws_eip.api.public_ip
}

output "url_base" {
  description = "URL base para la hoja Coordinacion_Voltrix."
  value       = "http://${aws_eip.api.public_ip}:8080"
}

output "url_health" {
  value = "http://${aws_eip.api.public_ip}:8080/health"
}

output "url_openapi" {
  value = "http://${aws_eip.api.public_ip}:8080/openapi.yaml"
}

output "url_https" {
  description = "URL para navegadores (Caddy en 443). Vacía si no hay dominio."
  value       = var.dominio == "" ? "" : "https://${var.dominio}"
}

output "ssh" {
  description = "Comando para entrar a la instancia."
  value       = "ssh -i ${local_sensitive_file.clave_privada.filename} ubuntu@${aws_eip.api.public_ip}"
}

output "ssm" {
  description = "Entrar desde cualquier red (requiere session-manager-plugin)."
  value       = "aws ssm start-session --target ${aws_instance.api.id}"
}

output "tipo_instancia" {
  value = "${var.instance_type} (${local.arquitectura}, ${data.aws_ec2_instance_type.elegido.memory_size} MiB)"
}

output "instancia_id" {
  value = aws_instance.api.id
}
