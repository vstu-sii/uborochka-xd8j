"""Render dependency-free SVG charts from load-test summary files."""

import argparse
import csv
from pathlib import Path


WIDTH = 800
HEIGHT = 420
LEFT = 78
RIGHT = 30
TOP = 58
BOTTOM = 64


def render_chart(
    output: Path, series: list[tuple[str, list[tuple[float, float]]]], ylabel: str
) -> None:
    points = [point for _, values in series for point in values]
    if not points:
        return
    x_values = [x for x, _ in points]
    y_values = [y for _, y in points]
    x_min, x_max = min(x_values), max(x_values)
    if x_min == x_max:
        x_max = x_min + 1
    y_max = max(y_values) or 1
    y_max *= 1.15
    plot_width = WIDTH - LEFT - RIGHT
    plot_height = HEIGHT - TOP - BOTTOM

    def x_pos(value: float) -> float:
        return LEFT + (value - x_min) / (x_max - x_min) * plot_width

    def y_pos(value: float) -> float:
        return TOP + plot_height - (value / y_max) * plot_height

    colors = ("#2563eb", "#dc2626", "#059669")
    elements = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{LEFT}" y="30" font-family="sans-serif" font-size="18" font-weight="bold">{ylabel} vs concurrent users</text>',
        f'<line x1="{LEFT}" y1="{TOP + plot_height}" x2="{WIDTH - RIGHT}" y2="{TOP + plot_height}" stroke="#444"/>',
        f'<line x1="{LEFT}" y1="{TOP}" x2="{LEFT}" y2="{TOP + plot_height}" stroke="#444"/>',
        f'<text x="{WIDTH / 2}" y="{HEIGHT - 18}" text-anchor="middle" font-family="sans-serif" font-size="14">Concurrent users</text>',
        f'<text x="20" y="{HEIGHT / 2}" text-anchor="middle" transform="rotate(-90 20 {HEIGHT / 2})" font-family="sans-serif" font-size="14">{ylabel}</text>',
    ]
    for tick in range(5):
        value = y_max * tick / 4
        y = y_pos(value)
        elements.append(
            f'<line x1="{LEFT}" y1="{y:.1f}" x2="{WIDTH - RIGHT}" y2="{y:.1f}" stroke="#e5e7eb"/>'
        )
        elements.append(
            f'<text x="{LEFT - 8}" y="{y + 4:.1f}" text-anchor="end" font-family="sans-serif" font-size="11">{value:.1f}</text>'
        )
    for index, (name, values) in enumerate(series):
        color = colors[index % len(colors)]
        coordinates = " ".join(f"{x_pos(x):.1f},{y_pos(y):.1f}" for x, y in values)
        elements.append(
            f'<polyline points="{coordinates}" fill="none" stroke="{color}" stroke-width="3"/>'
        )
        for x, y in values:
            elements.append(
                f'<circle cx="{x_pos(x):.1f}" cy="{y_pos(y):.1f}" r="4" fill="{color}"/>'
            )
        elements.append(
            f'<text x="{LEFT + 16 + index * 190}" y="{HEIGHT - 42}" fill="{color}" font-family="sans-serif" font-size="13">{name}</text>'
        )
    elements.append("</svg>")
    output.write_text("\n".join(elements) + "\n")


def read_series(
    base_dir: Path, key: str
) -> list[tuple[str, list[tuple[float, float]]]]:
    series = []
    for scenario in ("pillow", "mock-gigachat"):
        path = base_dir / scenario / "summary.csv"
        if not path.exists():
            continue
        with path.open(newline="") as file:
            rows = list(csv.DictReader(file))
        values = [(float(row["users"]), float(row[key])) for row in rows]
        if values:
            series.append((scenario, values))
    return series


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-dir",
        type=Path,
        default=Path("docs/evidence/lab5/load-testing"),
    )
    args = parser.parse_args()
    render_chart(
        args.base_dir / "rps.svg",
        read_series(args.base_dir, "rps"),
        "Requests per second",
    )
    render_chart(
        args.base_dir / "latency-p95.svg",
        read_series(args.base_dir, "p95_ms"),
        "p95 latency (ms)",
    )


if __name__ == "__main__":
    main()
