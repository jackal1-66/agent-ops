terraform {
  required_version = ">= 1.11" # write-only arguments

  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 3.6"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 3.3"
    }
  }

  # A file; scripts/deploy.sh chooses the place (-backend-config=path=...). A team would use shared
  # storage with locking, for example a bucket.
  backend "local" {}
}

provider "kubernetes" {
  config_path = var.kubeconfig
}

provider "helm" {
  kubernetes = {
    config_path = var.kubeconfig
  }
}
