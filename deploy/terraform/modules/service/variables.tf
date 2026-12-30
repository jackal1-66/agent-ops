variable "image_tag" {
  type = string
}

variable "ci" {
  type = bool
}

variable "host" {
  description = "Name under which the ingress offers the service"
  type        = string
  default     = "agent-ops.localhost"
}

variable "trace_endpoint" {
  type = string
}

variable "secrets" {
  type = object({
    db_password       = string
    model_key         = string
    backup_access_key = string
    backup_secret_key = string
  })
  sensitive = true
  ephemeral = true
}

variable "secrets_revision" {
  type = number
}

output "host" {
  value = var.host
}
