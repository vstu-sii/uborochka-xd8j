"""Poll a read-only HTTP endpoint and save timestamped availability samples."""

import argparse
import csv
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen


def percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(quantile * len(ordered)) - 1)]


def safe_url(url: str) -> str:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return urlunsplit((parsed.scheme, host, parsed.path, "", ""))


def probe(url: str, timeout_seconds: float) -> dict[str, object]:
    started_at = datetime.now(timezone.utc)
    started = time.monotonic()
    status_code = None
    error_type = ""
    error_message = ""

    try:
        request = Request(url, headers={"User-Agent": "uborochka-uptime-check/1.0"})
        with urlopen(request, timeout=timeout_seconds) as response:
            status_code = response.status
    except HTTPError as error:
        status_code = error.code
        error_type = type(error).__name__
        error_message = f"HTTP status {error.code}"
        error.close()
    except (TimeoutError, URLError, OSError) as error:
        reason = getattr(error, "reason", error)
        error_type = type(error).__name__
        error_message = str(reason).replace("\n", " ")[:200]

    finished_at = datetime.now(timezone.utc)
    latency_ms = round((time.monotonic() - started) * 1000, 3)
    success = status_code is not None and 200 <= status_code < 300
    return {
        "started_at_utc": started_at.isoformat(),
        "finished_at_utc": finished_at.isoformat(),
        "status_code": status_code if status_code is not None else "",
        "success": success,
        "latency_ms": latency_ms,
        "error_type": error_type,
        "error_message": error_message,
    }


def collect(
    url: str,
    *,
    duration_seconds: float,
    interval_seconds: float,
    timeout_seconds: float,
) -> tuple[list[dict[str, object]], bool]:
    started = time.monotonic()
    deadline = started + duration_seconds
    next_probe = started
    samples = []
    interrupted = False

    try:
        while next_probe <= deadline:
            delay = next_probe - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            samples.append(probe(url, timeout_seconds))
            next_probe += interval_seconds
    except KeyboardInterrupt:
        interrupted = True

    return samples, interrupted


def summarize(
    samples: list[dict[str, object]],
    *,
    url: str,
    requested_duration_seconds: float,
    interval_seconds: float,
    timeout_seconds: float,
    interrupted: bool,
) -> dict[str, object]:
    latencies = [float(sample["latency_ms"]) for sample in samples]
    successes = sum(bool(sample["success"]) for sample in samples)
    first = samples[0] if samples else {}
    started_at = samples[0]["started_at_utc"] if samples else None
    ended_at = samples[-1]["finished_at_utc"] if samples else None
    actual_duration = 0.0
    if started_at and ended_at:
        start = datetime.fromisoformat(str(started_at))
        end = datetime.fromisoformat(str(ended_at))
        actual_duration = round((end - start).total_seconds(), 3)

    return {
        "url": safe_url(url),
        "observation_started_at_utc": started_at,
        "observation_ended_at_utc": ended_at,
        "requested_duration_seconds": requested_duration_seconds,
        "actual_duration_seconds": actual_duration,
        "interval_seconds": interval_seconds,
        "timeout_seconds": timeout_seconds,
        "checks": len(samples),
        "successful_checks": successes,
        "failed_checks": len(samples) - successes,
        "availability_percent": (
            round(successes * 100 / len(samples), 3) if samples else 0.0
        ),
        "mean_latency_ms": round(mean(latencies), 3) if latencies else 0.0,
        "p50_latency_ms": round(percentile(latencies, 0.50), 3),
        "p95_latency_ms": round(percentile(latencies, 0.95), 3),
        "p99_latency_ms": round(percentile(latencies, 0.99), 3),
        "first_probe": first,
        "first_probe_is_cold_start_candidate": bool(first),
        "interrupted": interrupted,
        "latency_population": "all probes, including unsuccessful probes",
    }


def write_results(
    output_path: Path,
    samples: list[dict[str, object]],
    summary: dict[str, object],
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = (
        "started_at_utc",
        "finished_at_utc",
        "status_code",
        "success",
        "latency_ms",
        "error_type",
        "error_message",
    )
    with output_path.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(samples)

    summary_path = output_path.with_suffix(".summary.json")
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Read-only endpoint URL")
    parser.add_argument(
        "--duration-seconds", type=float, default=600, help="Observation duration"
    )
    parser.add_argument(
        "--interval-seconds", type=float, default=30, help="Time between checks"
    )
    parser.add_argument(
        "--timeout-seconds", type=float, default=10, help="Per-request HTTP timeout"
    )
    parser.add_argument("--output", type=Path, required=True, help="CSV output path")
    args = parser.parse_args()
    parsed_url = urlsplit(args.url)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        parser.error("--url must be an absolute http(s) URL")
    if not 0 < args.duration_seconds <= 3600:
        parser.error("--duration-seconds must be in (0, 3600]")
    if not 0 < args.interval_seconds <= 3600:
        parser.error("--interval-seconds must be in (0, 3600]")
    if not 0.1 <= args.timeout_seconds <= 60:
        parser.error("--timeout-seconds must be in [0.1, 60]")
    return args


def main() -> None:
    args = parse_args()
    samples, interrupted = collect(
        args.url,
        duration_seconds=args.duration_seconds,
        interval_seconds=args.interval_seconds,
        timeout_seconds=args.timeout_seconds,
    )
    summary = summarize(
        samples,
        url=args.url,
        requested_duration_seconds=args.duration_seconds,
        interval_seconds=args.interval_seconds,
        timeout_seconds=args.timeout_seconds,
        interrupted=interrupted,
    )
    write_results(args.output, samples, summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
