# What every service in the cluster shares: ingress, operators, metrics, traces.
module "platform" {
  source = "./modules/platform"

  grafana_admin_password = var.secrets.grafana_admin_password
  secrets_revision       = var.secrets_revision
}

# agent-ops itself: namespace, access rules, secrets, database, release.
module "service" {
  source = "./modules/service"

  image_tag        = var.image_tag
  ci               = var.ci
  secrets          = var.secrets
  secrets_revision = var.secrets_revision
  trace_endpoint   = module.platform.trace_endpoint

  # The operators must exist before the objects that they manage, and be removed after them.
  depends_on = [module.platform]
}

output "url" {
  value = "http://${module.service.host}:58088"
}
