terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes" }
    helm       = { source = "hashicorp/helm" }
  }
}

variable "grafana_admin_password" {
  type      = string
  sensitive = true
  ephemeral = true
}

variable "secrets_revision" {
  type = number
}

# Ingress controller: the program that carries out the Ingress objects.
resource "helm_release" "traefik" {
  name             = "traefik"
  namespace        = "traefik"
  create_namespace = true
  repository       = "https://traefik.github.io/charts"
  chart            = "traefik"
  version          = "43.4.0"

  values = [yamlencode({
    deployment = { replicas = 2 }
    # No load balancer from a cloud here: a fixed port on every node, see deploy/kind.yaml.
    service = { spec = { type = "NodePort" } }
    ports = {
      web       = { nodePort = 30080 }
      websecure = { expose = { default = false } }
    }
    additionalArguments = [
      # Give up on a dead node after 2 seconds, not 30, so that the retry helps.
      "--serversTransport.forwardingTimeouts.dialTimeout=2s",
    ]
    tolerations = [for reason in ["not-ready", "unreachable"] : {
      key               = "node.kubernetes.io/${reason}"
      operator          = "Exists"
      effect            = "NoExecute"
      tolerationSeconds = 30
    }]
    topologySpreadConstraints = [{
      maxSkew           = 1
      topologyKey       = "kubernetes.io/hostname"
      whenUnsatisfiable = "ScheduleAnyway"
      labelSelector     = { matchLabels = { "app.kubernetes.io/name" = "traefik" } }
    }]
    resources = { requests = { cpu = "100m", memory = "128Mi" } }
  })]
}

# CPU and memory of the pods, for the autoscaler and "kubectl top".
resource "helm_release" "metrics_server" {
  name       = "metrics-server"
  namespace  = "kube-system"
  repository = "https://kubernetes-sigs.github.io/metrics-server"
  chart      = "metrics-server"
  version    = "3.14.0"

  # The nodes of kind sign their own certificates. Not for a real cluster.
  values = [yamlencode({ args = ["--kubelet-insecure-tls"] })]
}

# Certificates between the database operator and its backup plugin.
resource "helm_release" "cert_manager" {
  name             = "cert-manager"
  namespace        = "cert-manager"
  create_namespace = true
  repository       = "https://charts.jetstack.io"
  chart            = "cert-manager"
  version          = "v1.22.0"

  values = [yamlencode({ crds = { enabled = true } })]
}

# The operator that runs PostgreSQL.
resource "helm_release" "cloudnative_pg" {
  name             = "cnpg"
  namespace        = "cnpg-system"
  create_namespace = true
  repository       = "https://cloudnative-pg.github.io/charts"
  chart            = "cloudnative-pg"
  version          = "0.30.0"
}

resource "helm_release" "backup_plugin" {
  name       = "plugin-barman-cloud"
  namespace  = helm_release.cloudnative_pg.namespace
  repository = "https://cloudnative-pg.github.io/charts"
  chart      = "plugin-barman-cloud"
  version    = "0.9.0"

  depends_on = [helm_release.cert_manager]
}

resource "kubernetes_namespace_v1" "monitoring" {
  metadata {
    name = "monitoring"
  }
}

resource "kubernetes_secret_v1" "grafana" {
  metadata {
    name      = "grafana-admin"
    namespace = kubernetes_namespace_v1.monitoring.metadata[0].name
  }
  # "wo", write-only: sent to the cluster, never stored in the state.
  data_wo = {
    username = "admin"
    password = var.grafana_admin_password
  }
  data_wo_revision = var.secrets_revision
}

# Prometheus, its operator and Grafana.
resource "helm_release" "monitoring" {
  name       = "monitoring"
  namespace  = kubernetes_namespace_v1.monitoring.metadata[0].name
  repository = "https://prometheus-community.github.io/helm-charts"
  chart      = "kube-prometheus-stack"
  version    = "96.14.0"
  timeout    = 600

  values = [yamlencode({
    # Off: nobody would receive alerts, and kind hides the parts of the control plane.
    alertmanager          = { enabled = false }
    defaultRules          = { create = false }
    nodeExporter          = { enabled = false }
    kubeControllerManager = { enabled = false }
    kubeEtcd              = { enabled = false }
    kubeProxy             = { enabled = false }
    kubeScheduler         = { enabled = false }
    prometheus = { prometheusSpec = {
      retention = "2d"
      # Accept the monitors of all namespaces, not only those of this release.
      podMonitorSelectorNilUsesHelmValues     = false
      serviceMonitorSelectorNilUsesHelmValues = false
      resources                               = { requests = { cpu = "200m", memory = "512Mi" } }
    } }
    grafana = {
      admin = {
        existingSecret = kubernetes_secret_v1.grafana.metadata[0].name
        userKey        = "username"
        passwordKey    = "password"
      }
      defaultDashboardsEnabled = false
      sidecar                  = { dashboards = { searchNamespace = "ALL" } }
      additionalDataSources = [{
        name = "Jaeger"
        type = "jaeger"
        uid  = "jaeger"
        url  = "http://jaeger.monitoring:16686"
      }]
      ingress = {
        enabled          = true
        ingressClassName = "traefik"
        hosts            = ["grafana.localhost"]
      }
    }
  })]
}

# Receives and shows the traces. Keeps them in memory: gone after a restart, enough to look at.
resource "helm_release" "jaeger" {
  name       = "jaeger"
  namespace  = kubernetes_namespace_v1.monitoring.metadata[0].name
  repository = "https://jaegertracing.github.io/helm-charts"
  chart      = "jaeger"
  version    = "4.21.0"
}

output "trace_endpoint" {
  value = "http://jaeger.${kubernetes_namespace_v1.monitoring.metadata[0].name}:4318"
}
