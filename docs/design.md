# Running agent-ops on Kubernetes: what it adds, what it costs

**In short:** for one service with a few users, one computer with Docker Compose would do. Kubernetes pays off once several services share
its cost, or once an outage of one machine is not acceptable. This page says what we get for the price and what we would do differently in a cloud.

## The parts

```
          Traefik ──► api (2 pods) ──┬─► PostgreSQL + pgvector (primary, standby) ──► object store (backups, log)
 58088 ─► (ingress)                  ├─► embedder  (2 to 6 pods, autoscaled)
                                     ├─► reranker  (1 pod)          Prometheus, Grafana, Jaeger watch all of it
                                     └─► llm       (1 pod)
```

The models are separate from the service, because they differ in everything that matters to a cluster: the service is small, starts in seconds and is
updated often; a model needs gigabytes and many cores, and rarely changes. All three model servers are the same program, llama.cpp.

## What Kubernetes adds

- **Repair without a person:** a lost pod, node or database primary is replaced. [Measured](../results/operations/README.md), with the failed requests.
- **Updates without an interruption,** and a version that does not start never replaces the one that works.
- **More copies under load,** as far as the machines allow.
- **One description of everything,** including network rules, limits and permissions, that builds the same system in CI and here.

## What it costs

- **Machines:** the control plane, operators and monitoring run before the first question is answered.
- **Knowledge:** about ten new concepts, and four systems with releases of their own (Kubernetes, the operators, the charts, Terraform).
  Kubernetes supports a version for about 14 months, so somebody upgrades at least once a year.
- **New ways to fail:** wrong labels, probes that kill healthy pods, limits that slow programs down.

## Decisions and rejected options

| Question | Choice | Rejected, and why |
| --- | --- | --- |
| Local cluster | kind | k3d: K3s replaces parts of Kubernetes, so less like a managed cluster. minikube: made for one node first |
| Database | CloudNativePG | own StatefulSet: failover and backups would be ours to invent. `pg_dump` at night: loses a day |
| Ingress | Traefik | ingress-nginx: the project has ended. Gateway API: more than one host and one service need |
| Model files | images, mounted as volumes | download at the start: slow, depends on another site. Shared disk: one more service |
| Embeddings | llama.cpp, 16-bit | PyTorch in the service: an image of gigabytes, and half as fast on this CPU |
| Packaging | Helm, installed by Terraform | Kustomize: no releases, no rollback. Argo CD: worth it with several services and people |
| Secrets | write-only through Terraform | in the values of the chart: they would be readable in every stored release |
| Metrics | kube-prometheus-stack without Alertmanager | Prometheus alone: we would write the rules for finding pods ourselves |
| Traces | Jaeger, in memory | Tempo with storage: more to run, and nobody needs traces from last week here |

## Known limits

- One reranker and one language model: if their node dies, answers stop until they run elsewhere. Search without re-ranking goes on.
- The backups lie in the same cluster, on the node of the control plane. They protect against a broken database, not against a lost cluster.
- If the database primary dies, the service fails for about half a minute; if a whole node dies, for longer, mostly until Kubernetes notices.
- No login and no TLS. The service must not be opened to a network as it is.
- All "nodes" are containers on one computer: killing one is a real test of the software, not of the hardware.

## On a public cloud (AKS, GKE)

| Here | There |
| --- | --- |
| control plane is ours | run by the provider; we upgrade the nodes |
| PostgreSQL by the operator | managed PostgreSQL with pgvector: for a small team the first thing to hand over |
| object store in the cluster | a bucket in another region, protected against deletion |
| passwords from `.env` | a secret store and workload identity: pods log in without a password |
| port 58088 | load balancer, DNS name, certificates from cert-manager |
| registry beside the cluster | private registry with a scan for known weaknesses |
| CPU for the models | a node pool with one GPU that shrinks to zero at night: the largest item on the bill |
| Terraform state in a file | in a bucket, with a lock; a plan for every pull request |

The charts stay the same. What changes is the Terraform module `platform`, and a new module for the cluster itself.
