// Load for the tests of scripts/operations.py, run by k6. Searches without re-ranking: each one
// needs the ingress, the service, an embedding and the database, but takes far less than a second.
import http from "k6/http";
import { check } from "k6";
import { SharedArray } from "k6/data";

const questions = new SharedArray("questions", () =>
  open("../eval/questions.yaml")
    .split("\n")
    .map((line) => line.match(/^\s*-?\s*question: "?(.+?)"?$/))
    .filter((match) => match)
    .map((match) => match[1]),
);

// "10:15s,40:60s": 10 requests per second for 15 seconds, then 40 for a minute.
const steps = (__ENV.LOAD || "10:30s").split(",").map((step) => step.split(":"));

export const options = {
  scenarios: {
    // An open model: requests come at a fixed rate, also if the service is slow. With a fixed
    // number of users a slow service would get fewer requests and look better than it is.
    search: {
      executor: "ramping-arrival-rate",
      startRate: Number(steps[0][0]),
      timeUnit: "1s",
      preAllocatedVUs: 200,
      maxVUs: 600,
      stages: steps.flatMap(([rate, time]) => [
        { target: Number(rate), duration: "0s" },
        { target: Number(rate), duration: time },
      ]),
    },
  },
  summaryTrendStats: ["med", "p(95)", "p(99)", "max"],
};

export default function () {
  const question = questions[Math.floor(Math.random() * questions.length)];
  const response = http.get(
    `${__ENV.URL || "http://127.0.0.1:58088"}/search?mode=vector&limit=6&q=${encodeURIComponent(question)}`,
    { headers: { Host: "agent-ops.localhost" }, timeout: "10s", tags: { name: "search" } },
  );
  check(response, { "status 200": (r) => r.status === 200 });
}
