"""Bounded async load runner for the photo-inspection API."""

import argparse
import asyncio
import csv
import io
import json
import math
import os
import platform
import re
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

import httpx
from PIL import Image


def percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(quantile * len(ordered)) - 1)]


def make_test_image() -> bytes:
    image = Image.effect_noise((320, 320), 100).convert("RGB")
    output = io.BytesIO()
    image.save(output, format="PNG", compress_level=1)
    return output.getvalue()


def parse_size(value: str) -> int:
    match = re.fullmatch(r"\s*([\d.]+)\s*([KMGT]?i?B)\s*", value, re.IGNORECASE)
    if not match:
        return 0
    number = float(match.group(1))
    unit = match.group(2).upper()
    powers = {
        "B": 0,
        "KB": 1,
        "KIB": 1,
        "MB": 2,
        "MIB": 2,
        "GB": 3,
        "GIB": 3,
        "TB": 4,
        "TIB": 4,
    }
    return int(number * 1024 ** powers[unit])


async def run_command(*command: str) -> str:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    stdout, _ = await process.communicate()
    if process.returncode:
        return ""
    return stdout.decode(errors="replace").strip()


async def sample_docker_stats(project: str) -> list[dict[str, Any]]:
    output = await run_command(
        "docker",
        "stats",
        "--no-stream",
        "--format",
        "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}|{{.MemPerc}}",
        f"{project}-app-1",
        f"{project}-db-1",
    )
    records = []
    for line in output.splitlines():
        parts = line.split("|")
        if len(parts) != 4:
            continue
        usage = parts[2].split("/", maxsplit=1)[0].strip()
        try:
            cpu_percent = float(parts[1].rstrip("%"))
            memory_percent = float(parts[3].rstrip("%"))
        except ValueError:
            continue
        records.append(
            {
                "container": parts[0],
                "cpu_percent": cpu_percent,
                "memory_bytes": parse_size(usage),
                "memory_usage": usage,
                "memory_percent": memory_percent,
            }
        )
    return records


async def sample_postgres(project: str) -> dict[str, int] | None:
    output = await run_command(
        "docker",
        "exec",
        f"{project}-db-1",
        "psql",
        "-U",
        "uborochka",
        "-d",
        "uborochka",
        "-AtF,",
        "-c",
        "SELECT numbackends, xact_commit, xact_rollback, blks_hit, "
        "blks_read, deadlocks FROM pg_stat_database "
        "WHERE datname = current_database()",
    )
    try:
        values = [int(value) for value in output.split(",")]
    except ValueError:
        return None
    if len(values) != 6:
        return None
    keys = (
        "numbackends",
        "xact_commit",
        "xact_rollback",
        "blocks_hit",
        "blocks_read",
        "deadlocks",
    )
    return dict(zip(keys, values, strict=True))


async def run_stage(
    *,
    users: int,
    duration: float,
    think_time: float,
    timeout: float,
    base_url: str,
    user_prefix: str,
    shared_user: str | None,
    max_requests: int | None,
    project: str | None,
    bucket_seconds: float,
) -> dict[str, Any]:
    image_bytes = make_test_image()
    samples: list[dict[str, Any]] = []
    in_flight = 0
    max_in_flight = 0
    request_slots = 0
    slot_lock = asyncio.Lock()
    state_lock = asyncio.Lock()
    monitor_samples: list[dict[str, Any]] = []
    before_postgres = await sample_postgres(project) if project else None
    started_at = time.monotonic()
    wall_started = datetime.now(timezone.utc).isoformat()
    deadline = started_at + duration
    stop_monitor = asyncio.Event()

    async def monitor_resources() -> None:
        if not project:
            return
        while not stop_monitor.is_set():
            monitor_samples.extend(await sample_docker_stats(project))
            try:
                await asyncio.wait_for(stop_monitor.wait(), timeout=2.0)
            except TimeoutError:
                continue

    limits = httpx.Limits(
        max_connections=users,
        max_keepalive_connections=users,
    )
    timeout_config = httpx.Timeout(timeout)
    monitor_task = asyncio.create_task(monitor_resources())
    async with httpx.AsyncClient(
        base_url=base_url.rstrip("/"),
        timeout=timeout_config,
        limits=limits,
    ) as client:

        async def worker(worker_id: int) -> None:
            nonlocal in_flight, max_in_flight, request_slots
            while time.monotonic() < deadline:
                async with slot_lock:
                    if max_requests is not None and request_slots >= max_requests:
                        return
                    request_slots += 1
                user_id = shared_user or f"{user_prefix}-{worker_id:03d}"
                room_id = f"load-room-{worker_id:03d}"
                request_started = time.monotonic()
                async with state_lock:
                    in_flight += 1
                    max_in_flight = max(max_in_flight, in_flight)
                try:
                    response = await client.post(
                        "/inspection",
                        data={"room_id": room_id, "maid_id": user_id},
                        files={
                            "photo": (
                                "synthetic-noise.png",
                                image_bytes,
                                "image/png",
                            )
                        },
                    )
                    elapsed = time.monotonic() - started_at
                    sample: dict[str, Any] = {
                        "elapsed_seconds": elapsed,
                        "latency_ms": (time.monotonic() - request_started) * 1000,
                        "status_code": response.status_code,
                    }
                    if response.status_code == 200:
                        try:
                            result = response.json()["result"]
                        except (KeyError, ValueError, TypeError):
                            sample["status_code"] = 599
                            sample["error"] = "invalid_success_response"
                        else:
                            sample.update(
                                {
                                    "provider": result.get("provider", "unknown"),
                                    "model": result.get("model_used", "unknown"),
                                    "degraded": result.get("degraded", False),
                                }
                            )
                except httpx.TimeoutException:
                    sample = {
                        "elapsed_seconds": time.monotonic() - started_at,
                        "latency_ms": (time.monotonic() - request_started) * 1000,
                        "status_code": None,
                        "error": "timeout",
                    }
                except httpx.TransportError as error:
                    sample = {
                        "elapsed_seconds": time.monotonic() - started_at,
                        "latency_ms": (time.monotonic() - request_started) * 1000,
                        "status_code": None,
                        "error": type(error).__name__,
                    }
                finally:
                    async with state_lock:
                        in_flight -= 1
                samples.append(sample)
                if think_time:
                    await asyncio.sleep(think_time)

        workers = [asyncio.create_task(worker(worker_id)) for worker_id in range(users)]
        await asyncio.gather(*workers)
    stop_monitor.set()
    await monitor_task
    elapsed_seconds = time.monotonic() - started_at
    after_postgres = await sample_postgres(project) if project else None

    statuses = Counter(
        str(sample["status_code"])
        for sample in samples
        if sample["status_code"] is not None
    )
    errors = Counter(sample["error"] for sample in samples if "error" in sample)
    latencies = [sample["latency_ms"] for sample in samples]
    request_count = len(samples)
    unexpected = sum(
        1
        for sample in samples
        if sample["status_code"] not in (200, 429) or "error" in sample
    )
    providers = Counter(
        sample.get("provider", "unknown")
        for sample in samples
        if sample["status_code"] == 200
    )
    models = Counter(
        sample.get("model", "unknown")
        for sample in samples
        if sample["status_code"] == 200
    )
    degraded = sum(
        bool(sample.get("degraded"))
        for sample in samples
        if sample["status_code"] == 200
    )
    stage = {
        "users": users,
        "duration_target_seconds": duration,
        "duration_actual_seconds": round(elapsed_seconds, 3),
        "start_time_utc": wall_started,
        "image_width": 320,
        "image_height": 320,
        "image_bytes": len(image_bytes),
        "request_count": request_count,
        "successful": statuses["200"],
        "rate_limited_429": statuses["429"],
        "http_5xx": sum(
            count
            for status, count in statuses.items()
            if status.isdigit() and int(status) >= 500
        ),
        "timeouts": errors["timeout"],
        "transport_errors": sum(
            count for name, count in errors.items() if name != "timeout"
        ),
        "unexpected_errors": unexpected,
        "unexpected_error_percent": (
            100 * unexpected / request_count if request_count else 0
        ),
        "rps": request_count / elapsed_seconds if elapsed_seconds else 0,
        "mean_latency_ms": mean(latencies) if latencies else 0,
        "p50_ms": percentile(latencies, 0.50),
        "p95_ms": percentile(latencies, 0.95),
        "p99_ms": percentile(latencies, 0.99),
        "http_statuses": dict(statuses),
        "errors": dict(errors),
        "providers": dict(providers),
        "models": dict(models),
        "degraded_responses": degraded,
        "max_in_flight": max_in_flight,
        "docker_stats_samples": monitor_samples,
        "postgres_before": before_postgres,
        "postgres_after": after_postgres,
    }
    if before_postgres and after_postgres:
        stage["postgres_delta"] = {
            key: after_postgres[key] - before_postgres[key]
            for key in after_postgres
            if key != "numbackends"
        }
    stage["time_buckets"] = make_buckets(samples, bucket_seconds)
    return stage


def make_buckets(
    samples: list[dict[str, Any]], bucket_seconds: float
) -> list[dict[str, Any]]:
    grouped: dict[int, list[dict[str, Any]]] = {}
    for sample in samples:
        bucket = int(sample["elapsed_seconds"] // bucket_seconds)
        grouped.setdefault(bucket, []).append(sample)
    buckets = []
    for bucket, records in sorted(grouped.items()):
        latencies = [record["latency_ms"] for record in records]
        statuses = Counter(
            str(record["status_code"])
            for record in records
            if record["status_code"] is not None
        )
        buckets.append(
            {
                "bucket_start_seconds": round(bucket * bucket_seconds, 3),
                "requests": len(records),
                "rps": len(records) / bucket_seconds,
                "successful": statuses["200"],
                "rate_limited_429": statuses["429"],
                "http_5xx": sum(
                    count
                    for status, count in statuses.items()
                    if status.isdigit() and int(status) >= 500
                ),
                "p95_ms": percentile(latencies, 0.95),
            }
        )
    return buckets


def resource_summary(stages: list[dict[str, Any]]) -> dict[str, Any]:
    containers: dict[str, list[dict[str, Any]]] = {}
    for stage in stages:
        for record in stage["docker_stats_samples"]:
            containers.setdefault(record["container"], []).append(record)
    return {
        name: {
            "max_cpu_percent": max(item["cpu_percent"] for item in items),
            "max_memory_bytes": max(item["memory_bytes"] for item in items),
            "max_memory_usage": max(items, key=lambda item: item["memory_bytes"])[
                "memory_usage"
            ],
        }
        for name, items in containers.items()
        if items
    }


def escalation_allowed(stage: dict[str, Any], args: argparse.Namespace) -> bool:
    return (
        stage["p95_ms"] <= args.slo_p95_seconds * 1000
        and stage["unexpected_error_percent"] < args.slo_error_percent
        and stage["http_5xx"] == 0
        and stage["timeouts"] == 0
        and max(
            (record["cpu_percent"] for record in stage["docker_stats_samples"]),
            default=0,
        )
        < args.stop_cpu_percent
        and max(
            (record["memory_bytes"] for record in stage["docker_stats_samples"]),
            default=0,
        )
        < args.stop_memory_mb * 1024 * 1024
    )


def write_results(
    output_dir: Path,
    *,
    scenario: str,
    stages: list[dict[str, Any]],
    args: argparse.Namespace,
    image_bytes: int,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        check=False,
        capture_output=True,
        text=True,
    ).stdout.strip()
    payload = {
        "scenario": scenario,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "tested_commit": commit,
        "system": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "logical_cpu_count": os.cpu_count(),
        },
        "runner": {
            "base_url": args.base_url,
            "think_time_seconds": args.think_time,
            "request_timeout_seconds": args.timeout,
            "slo_p95_seconds": args.slo_p95_seconds,
            "slo_error_percent": args.slo_error_percent,
            "docker_project": args.project,
            "image": "synthetic Pillow ImageEffect.noise, PNG, 320x320",
            "image_bytes": image_bytes,
            "max_requests_per_stage": args.max_requests,
        },
        "stages": stages,
        "resource_summary": resource_summary(stages),
    }
    (output_dir / "summary.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    )

    columns = [
        "users",
        "duration_target_seconds",
        "duration_actual_seconds",
        "request_count",
        "successful",
        "rate_limited_429",
        "http_5xx",
        "timeouts",
        "transport_errors",
        "unexpected_errors",
        "unexpected_error_percent",
        "rps",
        "mean_latency_ms",
        "p50_ms",
        "p95_ms",
        "p99_ms",
        "degraded_responses",
        "max_in_flight",
    ]
    with (output_dir / "summary.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(
            {key: stage.get(key, 0) for key in columns} for stage in stages
        )

    bucket_columns = [
        "users",
        "bucket_start_seconds",
        "requests",
        "rps",
        "successful",
        "rate_limited_429",
        "http_5xx",
        "p95_ms",
    ]
    with (output_dir / "timeseries.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=bucket_columns, lineterminator="\n")
        writer.writeheader()
        for stage in stages:
            for bucket in stage["time_buckets"]:
                writer.writerow({"users": stage["users"], **bucket})


def parse_levels(value: str) -> list[int]:
    levels = [int(item.strip()) for item in value.split(",")]
    if not levels or any(level <= 0 for level in levels):
        raise argparse.ArgumentTypeError("levels must be positive integers")
    return levels


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--project", help="Compose project name for resource sampling")
    parser.add_argument("--levels", type=parse_levels, default=[1])
    parser.add_argument("--duration", type=float, default=30)
    parser.add_argument("--think-time", type=float, default=0.5)
    parser.add_argument("--timeout", type=float, default=15)
    parser.add_argument("--user-prefix", default="load")
    parser.add_argument("--shared-user")
    parser.add_argument("--max-requests", type=int)
    parser.add_argument("--bucket-seconds", type=float, default=5)
    parser.add_argument("--slo-p95-seconds", type=float, default=2.0)
    parser.add_argument("--slo-error-percent", type=float, default=1.0)
    parser.add_argument("--stop-cpu-percent", type=float, default=150)
    parser.add_argument("--stop-memory-mb", type=int, default=1536)
    args = parser.parse_args()

    if args.duration <= 0 or args.think_time < 0 or args.timeout <= 0:
        parser.error(
            "duration and timeout must be positive; think time cannot be negative"
        )
    if args.max_requests is not None and args.max_requests <= 0:
        parser.error("max-requests must be positive")

    image_bytes = make_test_image()
    stages = []
    for users in args.levels:
        print(
            json.dumps(
                {"event": "stage_started", "users": users, "scenario": args.scenario}
            ),
            flush=True,
        )
        stage = await run_stage(
            users=users,
            duration=args.duration,
            think_time=args.think_time,
            timeout=args.timeout,
            base_url=args.base_url,
            user_prefix=f"{args.user_prefix}-{users}",
            shared_user=args.shared_user,
            max_requests=args.max_requests,
            project=args.project,
            bucket_seconds=args.bucket_seconds,
        )
        stages.append(stage)
        print(
            json.dumps(
                {
                    "event": "stage_completed",
                    "users": users,
                    "requests": stage["request_count"],
                    "rps": round(stage["rps"], 2),
                    "p95_ms": round(stage["p95_ms"], 2),
                    "unexpected_error_percent": round(
                        stage["unexpected_error_percent"], 3
                    ),
                }
            ),
            flush=True,
        )
        if len(args.levels) > 1 and not escalation_allowed(stage, args):
            print(
                json.dumps(
                    {
                        "event": "escalation_stopped",
                        "users": users,
                        "reason": "SLO or resource guardrail reached",
                    }
                ),
                flush=True,
            )
            break
    write_results(
        args.output_dir,
        scenario=args.scenario,
        stages=stages,
        args=args,
        image_bytes=len(image_bytes),
    )


if __name__ == "__main__":
    asyncio.run(main())
