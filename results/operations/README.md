# Operations, tested under load

Written by `python scripts/operations.py report` from the files in this folder. The
requests are searches without re-ranking (`scripts/load.js`), sent through the ingress at
a fixed rate. A request counts as failed if it gets another status than 200, or no answer
within 10 seconds.

| test | requests | failed | failures between | median | 95 % within | 99 % within |
| --- | --- | --- | --- | --- | --- | --- |
| rolling_update | 799 | 0 | - | 265 ms | 523 ms | 700 ms |
| broken_release | 599 | 0 | - | 249 ms | 387 ms | 520 ms |
| api_pod_killed | 359 | 1 | 12.6 s and 12.6 s | 260 ms | 397 ms | 572 ms |
| database_primary_killed | 599 | 303 | 19.1 s and 47.1 s | 254 ms | 366 ms | 470 ms |
| node_killed | 1439 | 643 | 9.6 s and 89.6 s | 259 ms | 418 ms | 585 ms |
| autoscaling | 2669 | 0 | - | 267 ms | 638 ms | 1612 ms |
| overload | 3149 | 225 | 48.6 s and 70.6 s | 401 ms | 7960 ms | 9403 ms |

## rolling_update

A new version, then the way back with `helm rollback`, both under load.

Load: 8:100s. 

- 5.0 s: helm upgrade to 1339abfa5f3c-next
- 26.2 s: helm: all pods of the new version are ready
- 29.2 s: helm rollback to revision 1
- 43.6 s: helm: all pods of the old version are ready

## broken_release

A version that cannot start must not replace the one that works.

Load: 8:75s. 

- 5.0 s: helm upgrade with a setting that the program refuses (0 candidates)
- 42.8 s: helm gave up after 30 seconds, status: failed
- 43.0 s: 1 new pod not ready, 2 old ones ready
- 43.9 s: helm rollback to revision 3 finished

## api_pod_killed

One of the pods of the service disappears without a warning.

Load: 8:45s. 

Failures by status or k6 error code: {'1502': 1}

- 10.1 s: killed agent-ops-api-6df64ccd97-2sr65
- 16.8 s: two pods ready again

## database_primary_killed

The primary of PostgreSQL disappears: the standby has to take over.

Load: 8:75s. 

Failures by status or k6 error code: {'1050': 79, '1503': 224}

- 10.1 s: killed agent-ops-db-1, the primary
- 33.1 s: agent-ops-db-2 is the primary
- 44.5 s: primary and standby ready

## node_killed

The worker with the database primary loses its power.

Load: 8:180s. 

Failures by status or k6 error code: {'1000': 32, '1050': 130, '1502': 2, '1503': 244, '1504': 235}

- 10.3 s: killed node agent-ops-worker with 5 of our pods and the primary agent-ops-db-2
- 58.4 s: Kubernetes marks the node as not ready
- 81.2 s: agent-ops-db-1 is the primary
- 95.4 s: two pods of the service ready on the other nodes
- 95.7 s: node started again

## autoscaling

Little load, then more than two pods can carry: do the others come, is the target kept?

Load: 5:30s,12:210s. 

- 0.2 s: embedder: 2 pods wanted, 2 ready
- 39.1 s: embedder: 4 pods wanted, 2 ready
- 43.4 s: embedder: 4 pods wanted, 4 ready
- 69.6 s: embedder: 6 pods wanted, 4 ready
- 73.9 s: embedder: 6 pods wanted, 6 ready

Target: 95 % within 500 ms.

| from second | 95 % within |
| --- | --- |
| 0 | 347 ms |
| 30 | 1737 ms |
| 60 | 549 ms |
| 90 | 480 ms |
| 120 | 474 ms |
| 150 | 506 ms |
| 180 | 532 ms |
| 210 | 428 ms |

## overload

More load than all pods can carry: does the service become slow, or does it fail?

Load: 5:30s,20:150s. 

Failures by status or k6 error code: {'1050': 225}

- 0.2 s: embedder: 2 pods wanted, 2 ready
- 39.1 s: embedder: 3 pods wanted, 2 ready
- 43.5 s: embedder: 3 pods wanted, 3 ready
- 54.4 s: embedder: 5 pods wanted, 3 ready
- 58.8 s: embedder: 5 pods wanted, 5 ready
- 69.8 s: embedder: 6 pods wanted, 5 ready
- 74.2 s: embedder: 6 pods wanted, 6 ready

Target: 95 % within 500 ms.

| from second | 95 % within |
| --- | --- |
| 0 | 340 ms |
| 30 | 9218 ms |
| 60 | 9043 ms |
| 90 | 753 ms |
| 120 | 835 ms |
| 150 | 778 ms |

## restore

`scripts/restore_test.sh`: a second database, built only
from the backups, was ready after 51 s; all tables are equal.

| table | rows |
| --- | --- |
| schema_migrations | 4 |
| documents | 55 |
| sections | 900 |
| chunks | 1236 |
| requests | 1 |
| citations | 0 |
| restore_test | 1 |
