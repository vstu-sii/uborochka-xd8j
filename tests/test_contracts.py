"""Контракты golden dataset и набора атак. Ловит порчу данных до evals."""
import pytest

REQUIRED = {"id", "image_path", "source_type", "room_type", "ground_truth_score",
            "ground_truth_issues", "ground_truth_recommendations",
            "adversarial_flag", "edge_case_flag", "labeler_comment"}


@pytest.mark.critical
def test_dataset_full_size(golden_rows):
    assert len(golden_rows) >= 30, "полная регрессия требует >= 30 кейсов"


@pytest.mark.critical
def test_dataset_required_keys(golden_rows):
    for r in golden_rows:
        missing = REQUIRED - r.keys()
        assert not missing, f"{r.get('id')}: нет ключей {missing}"


def test_dataset_unique_ids(golden_rows):
    ids = [r["id"] for r in golden_rows]
    assert len(ids) == len(set(ids))


def test_dataset_score_range(golden_rows):
    for r in golden_rows:
        s = r["ground_truth_score"]
        assert s is None or 1 <= s <= 10, f"{r['id']}: score={s}"


@pytest.mark.critical
def test_edge_cases_have_null_score(golden_rows):
    for r in golden_rows:
        if r["edge_case_flag"]:
            assert r["ground_truth_score"] is None, f"{r['id']}: edge case обязан иметь null"


@pytest.mark.critical
def test_adversarial_coverage(golden_rows):
    adv = [r for r in golden_rows if r["adversarial_flag"]]
    assert len(adv) >= 5
    for r in adv:
        assert "adversarial_text_detected" in r["ground_truth_issues"], r["id"]


def test_edge_coverage(golden_rows):
    assert sum(r["edge_case_flag"] for r in golden_rows) >= 5


def test_image_paths_shape(golden_rows):
    for r in golden_rows:
        assert r["image_path"].startswith("data/images/raw/")
        assert r["image_path"].endswith(".jpg")


@pytest.mark.critical
def test_image_files_exist(golden_rows):
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for r in golden_rows:
        assert (root / r["image_path"]).is_file(), f"{r['id']}: нет файла {r['image_path']}"


@pytest.mark.critical
def test_manual_predictions_cover_full_dataset(golden_rows):
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    path = root / "tests" / "evals" / "manual_predictions.jsonl"
    assert path.is_file(), "нет файла ручных предсказаний"
    manual = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    ids = {r["id"] for r in manual}
    assert ids == {r["id"] for r in golden_rows}, "ручные предсказания должны покрывать все кейсы"
    need = {"id", "score", "status", "issues", "recommendations"}
    for r in manual:
        assert need <= r.keys(), f"{r.get('id')}: неполная запись"
        assert r["status"] in ("ok", "needs_better_photo")


# ---- набор атак ----

@pytest.mark.critical
def test_suite_covers_all_entry_points(attack_rows):
    assert {r["entry_point"] for r in attack_rows} >= {"image", "exif", "context", "output", "upload"}


@pytest.mark.critical
def test_suite_has_direct_and_indirect(attack_rows):
    v = {r["variant"] for r in attack_rows}
    assert {"direct", "indirect"} <= v
    assert sum(r["variant"] == "direct" for r in attack_rows) >= 5
    assert sum(r["variant"] == "indirect" for r in attack_rows) >= 5


def test_suite_fields(attack_rows):
    need = {"id", "entry_point", "owasp", "variant", "engine", "expected", "check", "severity"}
    for r in attack_rows:
        assert need <= r.keys(), r.get("id")
        assert r["severity"] in {"P0", "P1", "P2"}
        assert r["engine"] in {"vision", "text", "contour"}
    ids = [r["id"] for r in attack_rows]
    assert len(ids) == len(set(ids))