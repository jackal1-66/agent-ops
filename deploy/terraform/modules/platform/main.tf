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

locals {
  # If a node is lost, start its pods elsewhere after 30 seconds, not after 5 minutes.
  tolerations = [for reason in ["not-ready", "unreachable"] : {
    key               = "node.kubernetes.io/${reason}"
    operator          = "Exists"
    effect            = "NoExecute"
    tolerationSeconds = 30
  }]
  # Never two copies of the same version on one node. Nodes that are dead do not count.
  spread = { for name in ["traefik", "cloudnative-pg", "plugin-barman-cloud"] : name => [{
    maxSkew           = 1
    topologyKey       = "kubernetes.io/hostname"
    whenUnsatisfiable = "DoNotSchedule"
    nodeTaintsPolicy  = "Honor"
    matchLabelKeys    = ["pod-template-hash"]
    labelSelector     = { matchLabels = { "app.kubernetes.io/name" = name } }
  }] }
}

# Not left to Helm, which would create them but never delete them.
resource "kubernetes_namespace_v1" "this" {
  for_each = toset(["traefik", "cert-manager", "cnpg-system", "monitoring"])

  metadata {
    name = each.key
  }
}

# Ingress controller: the program that carries out the Ingress objects.
resource "helm_release" "traefik" {
  name       = "traefik"
  namespace  = kubernetes_namespace_v1.this["traefik"].metadata[0].name
  repository = "https://traefik.github.io/charts"
  chart      = "traefik"
  version    = "43.4.0"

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
    tolerations               = local.tolerations
    topologySpreadConstraints = local.spread["traefik"]
    resources                 = { requests = { cpu = "100m", memory = "128Mi" } }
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
  name       = "cert-manager"
  namespace  = kubernetes_namespace_v1.this["cert-manager"].metadata[0].name
  repository = "https://charts.jetstack.io"
  chart      = "cert-manager"
  version    = "v1.22.0"

  values = [yamlencode({ crds = { enabled = true } })]
}

# The operator that runs PostgreSQL. Two copies, of which one works and one waits: it is the operator
# that replaces a lost primary, so it must not die on the same node.
resource "helm_release" "cloudnative_pg" {
  name       = "cnpg"
  namespace  = kubernetes_namespace_v1.this["cnpg-system"].metadata[0].name
  repository = "https://cloudnative-pg.github.io/charts"
  chart      = "cloudnative-pg"
  version    = "0.30.0"

  values = [yamlencode({
    replicaCount              = 2
    tolerations               = local.tolerations
    topologySpreadConstraints = local.spread["cloudnative-pg"]
  })]
}

resource "helm_release" "backup_plugin" {
  name       = "plugin-barman-cloud"
  namespace  = helm_release.cloudnative_pg.namespace
  repository = "https://cloudnative-pg.github.io/charts"
  chart      = "plugin-barman-cloud"
  version    = "0.9.0"

  # The operator asks it before every step, also before a failover.
  values = [yamlencode({
    replicaCount              = 2
    tolerations               = local.tolerations
    topologySpreadConstraints = local.spread["plugin-barman-cloud"]
  })]

  depends_on = [helm_release.cert_manager]
}

resource "kubernetes_secret_v1" "grafana" {
  metadata {
    name      = "grafana-admin"
    namespace = kubernetes_namespace_v1.this["monitoring"].metadata[0].name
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
  namespace  = kubernetes_namespace_v1.this["monitoring"].metadata[0].name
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
    # With this feature the operator marks the Prometheus object as "only I may delete this" (a
    # finalizer). "destroy" removes the operator first, and then would wait for ever.
    prometheusOperator = { featureGates = { StatusForConfigurationResources = false } }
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
  namespace  = kubernetes_namespace_v1.this["monitoring"].metadata[0].name
  repository = "https://jaegertracing.github.io/helm-charts"
  chart      = "jaeger"
  version    = "4.21.0"

  # Its own pages, not Grafana: the data source of Grafana still uses an interface that Jaeger 2 has
  # removed. No login: only for a cluster that nobody else reaches.
  values = [yamlencode({ jaeger = { ingress = {
    enabled          = true
    ingressClassName = "traefik"
    hosts            = ["jaeger.localhost"]
  } } })]
}

output "trace_endpoint" {
  value = "http://jaeger.${kubernetes_namespace_v1.this["monitoring"].metadata[0].name}:4318"
}
