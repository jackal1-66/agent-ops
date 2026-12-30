variable "kubeconfig" {
  description = "File with address and key of the cluster"
  type        = string
}

variable "image_tag" {
  description = "Git commit of the images"
  type        = string
}

variable "ci" {
  description = "Fake models with fixed answers and small sizes, for CI"
  type        = bool
  default     = false
}

# Secrets come from .env through the environment (TF_VAR_...). "ephemeral" means that Terraform
# never writes them into its state or a plan.
variable "secrets" {
  type = object({
    db_password            = string
    model_key              = string
    backup_access_key      = string
    backup_secret_key      = string
    grafana_admin_password = string
  })
  sensitive = true
  ephemeral = true
}

variable "secrets_revision" {
  description = "Any number that changes when the secrets change: Terraform cannot compare them"
  type        = number
}
