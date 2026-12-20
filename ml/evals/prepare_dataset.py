"""Готовит локальную копию Golden Dataset v2 из git-ветки Quality (без коммитов).

В ветке AI Engineer датасета нет, поэтому раннер eval читает локальные
`data/golden/golden_v2.jsonl` и `data/images/raw/*.jpg`.

Запуск из корня проекта:
    python ml/evals/prepare_dataset.py
    python ml/evals/prepare_dataset.py --ref origin/Quality4 --ref origin/QUALITY
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATASET_REL = "docs/quality/golden-dataset/golden_v2.jsonl"
IMAGES_DIR = "data/images/raw"


def git_bytes(*args: str) -> bytes:
    proc = subprocess.run(["git", *args], capture_output=True, cwd=str(PROJECT_ROOT))
    if proc.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
    return proc.stdout


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ref", action="append", default=[], help="git-ссылка с датасетом (по умолчанию origin/Quality4)")
    args = parser.parse_args()
    refs = args.ref or ["origin/Quality4"]
    ref = refs[0]

    dataset_path = PROJECT_ROOT / "data/golden/golden_v2.jsonl"
    dataset_path.parent.mkdir(parents=True, exist_ok=True)
    dataset_path.write_bytes(git_bytes("show", f"{ref}:{DATASET_REL}"))

    names = git_bytes("ls-tree", "-r", "--name-only", ref, "--", IMAGES_DIR).decode("utf-8").split()
    for name in names:
        out = PROJECT_ROOT / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(git_bytes("show", f"{ref}:{name}"))

    # В golden_v2 у gd_012 опечатка в пути (living_room_clean_carpet_01.jpg),
    # файл в ветке называется iving_room_clean_carpet_01.jpg — делаем копию,
    # не меняя разметку Quality.
    typo = PROJECT_ROOT / IMAGES_DIR / "living_room_clean_carpet_01.jpg"
    real = PROJECT_ROOT / IMAGES_DIR / "iving_room_clean_carpet_01.jpg"
    if real.exists() and not typo.exists():
        typo.write_bytes(real.read_bytes())

    print(f"dataset: {dataset_path} ({dataset_path.stat().st_size} bytes)")
    print(f"images: {len(names)} in {PROJECT_ROOT / IMAGES_DIR}")
    print(f"compat copy: {typo.name} exists={typo.exists()}")


if __name__ == "__main__":
    sys.exit(main())
