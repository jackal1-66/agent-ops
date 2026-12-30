"""Tests of the running cluster under load: python scripts/operations.py TEST... | report

Every test sends requests at a fixed rate through the ingress (scripts/load.js), disturbs the
cluster meanwhile, and writes what the clients saw to results/operations/TEST.json. "report" makes
the table results/operations/README.md from these files.

Needs the environment of scripts/env.sh and the tools k6, kubectl, helm and docker.
"""

import csv
import json
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results" / "operations"
NAMESPACE = "agent-ops"
RELEASE = "agent-ops"
CHART = ROOT / "deploy" / "charts" / "agent-ops"
API = "app.kubernetes.io/component=api"
# What "fast enough" means for a search without re-ranking: 95 of 100 within half a second.
TARGET_MS = 500

type Result = dict[str, Any]


def run(*command: str, check: bool = True) -> str:
    done = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    if check and done.returncode:
        raise RuntimeError(f"{' '.join(command)}\n{done.stdout}{done.stderr}")
    return done.stdout.strip()


def kubectl(*arguments: str, check: bool = True) -> str:
    return run("kubectl", "-n", NAMESPACE, *arguments, check=check)


def percentile(values: list[float], share: float) -> float | None:
    return statistics.quantiles(values, n=1000)[round(share * 1000) - 1] if values else None


class Load:
    """k6 in the background. Knows the time and result of every single request afterwards."""

    def __init__(self, steps: str) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.csv = Path(self.folder.name) / "requests.csv"
        self.events: list[dict[str, Any]] = []
        self.process = subprocess.Popen(  # noqa: S603
            ["k6", "run", "--quiet", "--no-usage-report", "--out", f"csv={self.csv}",  # noqa: S607
             "-e", f"LOAD={steps}", str(ROOT / "scripts" / "load.js")],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )  # fmt: skip
        self.steps = steps
        self.start = time.time()

    def note(self, what: str) -> None:
        second = round(time.time() - self.start, 1)
        print(f"  {second:6.1f} s  {what}", flush=True)
        self.events.append({"second": second, "event": what})

    def requests(self) -> list[tuple[float, float, bool, str]]:
        """Second of the test, milliseconds, success, and the kind of failure of each request."""
        rows: dict[str, list[tuple[float, float, str]]] = {"http_req_duration": [], "dropped": []}
        with self.csv.open(newline="", encoding="utf-8") as file:
            for row in csv.DictReader(file):
                if row["metric_name"] == "http_req_duration":
                    status = row["status"]
                    reason = "" if status == "200" else (row["error_code"] or status)
                    second = float(row["timestamp"]) - self.start
                    rows["http_req_duration"].append((second, float(row["metric_value"]), reason))
        return [(s, ms, not reason, reason) for s, ms, reason in rows["http_req_duration"]]

    def finish(self) -> Result:
        output, _ = self.process.communicate(timeout=900)
        requests = self.requests()
        if not requests:
            raise RuntimeError(f"no requests were made:\n{output}")
        failed = [(second, reason) for second, _, good, reason in requests if not good]
        times = [ms for _, ms, good, _ in requests if good]
        reasons = sorted({reason for _, reason in failed})
        # k6 sends fewer requests than asked for if all its virtual users are still waiting.
        asked = sum(
            int(rate) * int(duration.rstrip("s"))
            for rate, duration in (step.split(":") for step in self.steps.split(","))
        )
        return {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "image": image(),
            "load": self.steps,
            "asked": asked,
            "requests": len(requests),
            "failed": len(failed),
            "failures_by_code": {r: sum(x == r for _, x in failed) for r in reasons},
            "first_failure_s": round(min(s for s, _ in failed), 1) if failed else None,
            "last_failure_s": round(max(s for s, _ in failed), 1) if failed else None,
            "p50_ms": round(percentile(times, 0.5) or 0),
            "p95_ms": round(percentile(times, 0.95) or 0),
            "p99_ms": round(percentile(times, 0.99) or 0),
            "events": self.events,
        }


def image() -> str:
    path = "jsonpath={.spec.template.spec.containers[0].image}"
    return kubectl("get", "deployment", f"{RELEASE}-api", "-o", path).rsplit("/", 1)[-1]


def pods(selector: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = json.loads(kubectl("get", "pods", "-l", selector, "-o", "json"))[
        "items"
    ]
    return items


def is_ready(pod: dict[str, Any]) -> bool:
    conditions = pod["status"].get("conditions", [])
    ready = any(c["type"] == "Ready" and c["status"] == "True" for c in conditions)
    return ready and "deletionTimestamp" not in pod["metadata"]


def wait_until(condition: Callable[[], bool], seconds: float, what: str) -> None:
    end = time.time() + seconds
    while time.time() < end:
        try:
            if condition():
                return
        except RuntimeError:
            pass
        time.sleep(1)
    raise RuntimeError(f"not within {seconds} seconds: {what}")


def all_ready() -> bool:
    deployments = json.loads(kubectl("get", "deployments", "-o", "json"))["items"]
    good = all(
        d["status"].get("readyReplicas", 0) >= d["spec"]["replicas"]
        and d["status"].get("updatedReplicas", 0) == d["status"].get("replicas", 0)
        for d in deployments
    )
    return good and database_ready()


def database_ready() -> bool:
    cluster = json.loads(kubectl("get", "cluster", "agent-ops-db", "-o", "json"))
    ready: bool = cluster["status"].get("readyInstances") == cluster["spec"]["instances"]
    return ready


@contextmanager
def load(name: str, steps: str) -> Iterator[Load]:
    """Load around the test; afterwards the result goes to a file."""
    print(name, flush=True)
    wait_until(all_ready, 300, "everything ready before the test")
    test = Load(steps)
    try:
        yield test
        result = test.finish()
    finally:
        if test.process.poll() is None:
            test.process.kill()
    RESULTS.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, indent=1)
    (RESULTS / f"{name}.json").write_text(text + "\n", encoding="utf-8")
    print({k: v for k, v in result.items() if k != "events"}, flush=True)


def revision() -> int:
    history: list[dict[str, Any]] = json.loads(
        run("helm", "-n", NAMESPACE, "history", RELEASE, "-o", "json")
    )
    return max(int(r["revision"]) for r in history if r["status"] == "deployed")


def upgrade(*arguments: str, check: bool = True) -> str:
    return run("helm", "-n", NAMESPACE, "upgrade", RELEASE, str(CHART), "--reuse-values",
               *arguments, check=check)  # fmt: skip


def other_tag() -> str:
    """The same image under a second name: enough to replace all pods of the service."""
    now = kubectl("get", "deployment", f"{RELEASE}-api", "-o",
                  "jsonpath={.spec.template.spec.containers[0].image}")  # fmt: skip
    new = f"{now}-next"
    run("docker", "tag", now, new)
    run("docker", "push", "--quiet", new)
    return new.rsplit(":", 1)[-1]


def rolling_update() -> None:
    """A new version, then the way back with `helm rollback`, both under load."""
    tag = other_tag()
    before = revision()
    with load("rolling_update", "8:100s") as test:
        time.sleep(5)
        test.note(f"helm upgrade to {tag}")
        upgrade("--set", f"image.tag={tag}", "--wait", "--timeout", "5m")
        test.note("helm: all pods of the new version are ready")
        time.sleep(3)
        test.note(f"helm rollback to revision {before}")
        run("helm", "-n", NAMESPACE, "rollback", RELEASE, str(before), "--wait", "--timeout", "5m")
        test.note("helm: all pods of the old version are ready")


def broken_release() -> None:
    """A version that cannot start must not replace the one that works."""
    before = revision()
    with load("broken_release", "8:75s") as test:
        time.sleep(5)
        test.note("helm upgrade with a setting that the program refuses (0 candidates)")
        output = run(
            "helm", "-n", NAMESPACE, "upgrade", RELEASE, str(CHART), "--reuse-values",
            "--set-string", "config.AGENT_OPS_CANDIDATES=0", "--wait", "--timeout", "30s",
            check=False,
        )  # fmt: skip
        status = json.loads(run("helm", "-n", NAMESPACE, "status", RELEASE, "-o", "json"))
        test.note(f"helm gave up after 30 seconds, status: {status['info']['status']}")
        broken = [p for p in pods(API) if not is_ready(p)]
        test.note(f"{len(broken)} new pod not ready, {len(pods(API)) - len(broken)} old ones ready")
        run("helm", "-n", NAMESPACE, "rollback", RELEASE, str(before), "--wait", "--timeout", "2m")
        test.note(f"helm rollback to revision {before} finished")
        if status["info"]["status"] != "failed":
            raise RuntimeError(f"the broken version was accepted:\n{output}")


def api_pod_killed() -> None:
    """One of the pods of the service disappears without a warning."""
    with load("api_pod_killed", "8:45s") as test:
        time.sleep(10)
        victim = pods(API)[0]["metadata"]["name"]
        test.note(f"killed {victim}")
        kubectl("delete", "pod", victim, "--grace-period=0", "--force")
        wait_until(lambda: sum(map(is_ready, pods(API))) >= 2, 60, "a new pod")
        test.note("two pods ready again")


def primary() -> str:
    return kubectl("get", "cluster", "agent-ops-db", "-o", "jsonpath={.status.currentPrimary}")


def database_primary_killed() -> None:
    """The primary of PostgreSQL disappears: the standby has to take over."""
    with load("database_primary_killed", "8:75s") as test:
        time.sleep(10)
        victim = primary()
        test.note(f"killed {victim}, the primary")
        kubectl("delete", "pod", victim, "--grace-period=0", "--force")
        wait_until(lambda: primary() != victim, 60, "another primary")
        test.note(f"{primary()} is the primary")
        wait_until(database_ready, 120, "two database pods")
        test.note("primary and standby ready")


def node_killed() -> None:
    """The worker with the database primary loses its power."""
    with load("node_killed", "8:180s") as test:
        time.sleep(10)
        victim = primary()
        node = kubectl("get", "pod", victim, "-o", "jsonpath={.spec.nodeName}")
        lost = json.loads(kubectl("get", "pods", "-o", "json"))["items"]
        count = sum(p["spec"].get("nodeName") == node for p in lost)
        test.note(f"killed node {node} with {count} of our pods and the primary {victim}")
        run("docker", "kill", node)
        try:
            path = 'jsonpath={.status.conditions[?(@.type=="Ready")].status}'
            wait_until(
                lambda: run("kubectl", "get", "node", node, "-o", path) != "True", 120, "not ready"
            )
            test.note("Kubernetes marks the node as not ready")
            wait_until(lambda: primary() != victim, 120, "another primary")
            test.note(f"{primary()} is the primary")
            wait_until(lambda: sum(map(is_ready, pods(API))) >= 2, 120, "two pods of the service")
            test.note("two pods of the service ready on the other nodes")
        finally:
            run("docker", "start", node)
            test.note("node started again")
    wait_until(all_ready, 300, "everything ready after the node came back")


def autoscaling() -> None:
    """Little load, then more than two pods can carry: do the others come, is the target kept?"""
    scale("autoscaling", "5:30s,12:210s")


def overload() -> None:
    """More load than all pods can carry: does the service become slow, or does it fail?"""
    scale("overload", "5:30s,20:150s")


def scale(name: str, rates: str) -> None:
    path = "jsonpath={.status.desiredReplicas}"
    embedders = "app.kubernetes.io/component=embedder"
    # The autoscaler removes pods only after five quiet minutes.
    wait_until(lambda: len(pods(embedders)) == 2, 600, "a start with two embedders")
    with load(name, rates) as test:
        seen = ""
        while test.process.poll() is None:
            ready = sum(map(is_ready, pods(embedders)))
            wanted = kubectl("get", "hpa", f"{RELEASE}-embedder", "-o", path)
            state = f"embedder: {wanted} pods wanted, {ready} ready"
            if state != seen:
                test.note(state)
                seen = state
            time.sleep(2)
        by_period = {}
        for start in range(0, int(time.time() - test.start), 30):
            times = [ms for s, ms, good, _ in test.requests() if good and start <= s < start + 30]
            if len(times) > 1:
                by_period[start] = round(percentile(times, 0.95) or 0)
        test.events.append({"p95_ms_by_30s": by_period, "target_ms": TARGET_MS})


TESTS = {
    test.__name__: test
    for test in (
        rolling_update,
        broken_release,
        api_pod_killed,
        database_primary_killed,
        node_killed,
        autoscaling,
        overload,
    )
}


def report() -> str:
    lines = [
        "# Operations, tested under load",
        "",
        "Written by `python scripts/operations.py report` from the files in this folder. The",
        "requests are searches without re-ranking (`scripts/load.js`), sent through the ingress at",
        "a fixed rate. A request counts as failed if it gets another status than 200, or no answer",
        "within 10 seconds.",
        "",
        "| test | requests | failed | failures between | median | 95 % within | 99 % within |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    details = []
    for name, test in TESTS.items():
        path = RESULTS / f"{name}.json"
        if not path.exists():
            lines.append(f"| {name} | not run | | | | | |")
            continue
        r = json.loads(path.read_text(encoding="utf-8"))
        window = f"{r['first_failure_s']} s and {r['last_failure_s']} s" if r["failed"] else "-"
        lines.append(
            f"| {name} | {r['requests']} | {r['failed']} | {window} | {r['p50_ms']} ms "
            f"| {r['p95_ms']} ms | {r['p99_ms']} ms |"
        )
        details += ["", f"## {name}", "", test.__doc__ or "", "", f"Load: {r['load']}. ", ""]
        if r["failures_by_code"]:
            details += [f"Failures by status or k6 error code: {r['failures_by_code']}", ""]
        for event in r["events"]:
            if "event" in event:
                details.append(f"- {event['second']} s: {event['event']}")
            else:
                details += ["", f"Target: 95 % within {event['target_ms']} ms.", ""]
                details += ["| from second | 95 % within |", "| --- | --- |"]
                details += [f"| {s} | {ms} ms |" for s, ms in event["p95_ms_by_30s"].items()]
    restore = RESULTS / "restore.json"
    if restore.exists():
        r = json.loads(restore.read_text(encoding="utf-8"))
        equal = "all tables are equal" if r["all_tables_equal"] else "**the tables differ**"
        details += [
            "",
            "## restore",
            "",
            "`scripts/restore_test.sh`: a second database, built only",
        ]
        details += [f"from the backups, was ready after {r['restore_seconds']} s; {equal}.", ""]
        details += ["| table | rows |", "| --- | --- |"]
        details += [f"| {table} | {rows} |" for table, rows in r["rows"].items()]
    return "\n".join(lines + details) + "\n"


def main() -> None:
    names = sys.argv[1:]
    if not names or any(n not in TESTS and n != "report" for n in names):
        sys.exit(f"usage: {sys.argv[0]} {'|'.join(TESTS)}|report ...")
    for name in names:
        if name == "report":
            (RESULTS / "README.md").write_text(report(), encoding="utf-8")
        else:
            TESTS[name]()


if __name__ == "__main__":
    main()
