terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes" }
    helm       = { source = "hashicorp/helm" }
  }
}

locals {
  charts    = "${path.module}/../../../charts"
  namespace = kubernetes_namespace_v1.this.metadata[0].name
  database  = "agent-ops-db"
}

resource "kubernetes_namespace_v1" "this" {
  metadata {
    name = "agent-ops"
    labels = {
      # Kubernetes itself refuses pods here that run as root or ask for extra rights.
      "pod-security.kubernetes.io/enforce" = "restricted"
    }
  }
}

# --- Secrets: write-only, so their values are in the cluster but not in the state of Terraform ---

resource "kubernetes_secret_v1" "database_owner" {
  metadata {
    name      = "agent-ops-db-owner"
    namespace = local.namespace
  }
  type = "kubernetes.io/basic-auth"
  data_wo = {
    username = "agent_ops"
    password = var.secrets.db_password
  }
  data_wo_revision = var.secrets_revision
}

resource "kubernetes_secret_v1" "object_store" {
  metadata {
    name      = "agent-ops-object-store"
    namespace = local.namespace
  }
  data_wo = {
    ACCESS_KEY_ID     = var.secrets.backup_access_key
    SECRET_ACCESS_KEY = var.secrets.backup_secret_key
  }
  data_wo_revision = var.secrets_revision
}

resource "kubernetes_secret_v1" "service" {
  metadata {
    name      = "agent-ops"
    namespace = local.namespace
  }
  data_wo = {
    # "-rw" is the Service that always points to the primary.
    AGENT_OPS_DATABASE_URL = "postgresql://agent_ops:${var.secrets.db_password}@${local.database}-rw:5432/agent_ops?sslmode=require"
    AGENT_OPS_LLM_API_KEY  = var.secrets.model_key
  }
  data_wo_revision = var.secrets_revision
}

# --- Access ---

# The identity of our pods. It has no role, so it may do nothing: no program here needs the API
# server, and the pods do not even get its token.
resource "kubernetes_service_account_v1" "service" {
  metadata {
    name      = "agent-ops"
    namespace = local.namespace
  }
  automount_service_account_token = false
}

# People on call may look at everything here except secrets, restart a deployment and scale it.
resource "kubernetes_role_v1" "on_call" {
  metadata {
    name      = "on-call"
    namespace = local.namespace
  }
  rule {
    api_groups = ["", "apps", "batch", "autoscaling", "networking.k8s.io", "policy", "postgresql.cnpg.io"]
    resources = [
      "pods", "pods/log", "services", "endpoints", "events", "configmaps", "persistentvolumeclaims",
      "deployments", "replicasets", "jobs", "horizontalpodautoscalers", "ingresses",
      "networkpolicies", "poddisruptionbudgets", "clusters", "backups", "scheduledbackups",
    ]
    verbs = ["get", "list", "watch"]
  }
  rule {
    api_groups = ["apps"]
    resources  = ["deployments", "deployments/scale"]
    verbs      = ["patch"]
  }
}

resource "kubernetes_role_binding_v1" "on_call" {
  metadata {
    name      = "on-call"
    namespace = local.namespace
  }
  role_ref {
    api_group = "rbac.authorization.k8s.io"
    kind      = "Role"
    name      = kubernetes_role_v1.on_call.metadata[0].name
  }
  subject {
    api_group = "rbac.authorization.k8s.io"
    kind      = "Group"
    name      = "agent-ops-on-call"
  }
}

# No pod here accepts connections unless another rule allows them (see the two charts).
resource "kubernetes_network_policy_v1" "deny_incoming" {
  metadata {
    name      = "deny-incoming"
    namespace = local.namespace
  }
  spec {
    pod_selector {}
    policy_types = ["Ingress"]
  }
}

# --- Database and service ---

# The Helm provider compares the version and the values of a chart, but not its files: an edited
# template would not be installed. So a checksum of the files is one of the values.
locals {
  checksums = { for chart in ["database", "agent-ops"] : chart => sha256(join("", [
    for file in sort(fileset("${local.charts}/${chart}", "**")) : filesha256("${local.charts}/${chart}/${file}")
  ])) }
}

resource "helm_release" "database" {
  name      = local.database
  namespace = local.namespace
  chart     = "${local.charts}/database"

  values = [yamlencode({
    chartChecksum     = local.checksums["database"]
    credentialsSecret = kubernetes_secret_v1.database_owner.metadata[0].name
    backup            = { credentialsSecret = kubernetes_secret_v1.object_store.metadata[0].name }
  })]
}

resource "helm_release" "service" {
  name      = "agent-ops"
  namespace = local.namespace
  chart     = "${local.charts}/agent-ops"

  # Finished only when all pods are ready and the documents are loaded. The first time, computing
  # their vectors without a GPU takes most of it.
  wait          = true
  wait_for_jobs = true
  timeout       = 1800

  values = concat(
    var.ci ? [file("${local.charts}/agent-ops/values-ci.yaml")] : [],
    [yamlencode({
      chartChecksum      = local.checksums["agent-ops"]
      image              = { tag = var.image_tag }
      secretName         = kubernetes_secret_v1.service.metadata[0].name
      secretRevision     = tostring(var.secrets_revision)
      serviceAccountName = kubernetes_service_account_v1.service.metadata[0].name
      ingress            = { host = var.host }
      tracing            = { endpoint = var.trace_endpoint }
    })],
    var.ci ? [yamlencode({ modelServer = { image = "localhost:5001/agent-ops-fake-models:${var.image_tag}" } })] : [],
  )

  depends_on = [helm_release.database, kubernetes_network_policy_v1.deny_incoming]
}
