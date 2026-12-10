import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pandas.testing as pdt
import pytest

from terra_project_ll97_dataset import build_dataset
from terra_project_ll97_dataset.arguments import BuildDatasetArguments
from terra_project_ll97_dataset.dataset import ll84_source

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
YEARLY_NAME = "dataset_estimated_emissions_cost_penalties_for_each_year.csv"
RANGE_NAME = "dataset_estimated_emissions_cost_penalties_for_year_range.csv"


def _read_frame(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, index_col="BBL", dtype={"BBL": "string"})


def _assert_unfiltered_manifest(result, output_dir: Path, ll84_path: Path, trailing: str):
    manifest = (output_dir / "ll84_source.txt").read_text()
    digest = hashlib.sha256(ll84_path.read_bytes()).hexdigest()
    assert manifest.startswith(f"source: {ll84_path}\n")
    assert "calendar_year: unfiltered\n" in manifest
    assert f"file_sha256: {digest}\n" in manifest
    assert "rows_sha256: " in manifest
    assert result.stdout == manifest + trailing


def test_ll84_source_error_is_printed_and_exits(monkeypatch, capsys):
    class Parsed:
        args = argparse.Namespace()

        def parse_args(self):
            return None

    class Boom:
        def run(self):
            raise ll84_source.Ll84SourceError("no calendar year")

    monkeypatch.setattr(
        build_dataset.arguments,
        "BuildDatasetArguments",
        lambda: Parsed(),
    )
    monkeypatch.setattr(
        build_dataset.dataset_builder,
        "DatasetBuilder",
        lambda arguments: Boom(),
    )
    with pytest.raises(SystemExit) as error:
        build_dataset.main()
    assert error.value.code == 1
    assert capsys.readouterr().err == "no calendar year\n"


def test_help_exits_zero_and_still_accepts_verbose():
    result = subprocess.run(
        [sys.executable, "-m", "terra_project_ll97_dataset.build_dataset", "--help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "--ll97_dataset" in result.stdout
    assert "--ll84_dataset" in result.stdout
    assert "--ll84_year" in result.stdout
    assert "--output_dir" in result.stdout
    assert "--verbose" in result.stdout


def test_missing_output_directory_is_created(tmp_path):
    output_dir = tmp_path / "new" / "out"
    assert not output_dir.exists()
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "terra_project_ll97_dataset.build_dataset",
            "--ll97_dataset",
            str(FIXTURES / "ll97_synthetic.csv"),
            "--ll84_dataset",
            str(FIXTURES / "ll84_synthetic.csv"),
            "--output_dir",
            str(output_dir),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    pdt.assert_frame_equal(
        _read_frame(output_dir / YEARLY_NAME),
        _read_frame(FIXTURES / YEARLY_NAME),
        check_exact=True,
    )
    pdt.assert_frame_equal(
        _read_frame(output_dir / RANGE_NAME),
        _read_frame(FIXTURES / RANGE_NAME),
        check_exact=True,
    )


def test_output_path_that_is_a_file_is_rejected(tmp_path):
    output_file = tmp_path / "not-a-directory"
    output_file.write_text("x")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "terra_project_ll97_dataset.build_dataset",
            "--ll97_dataset",
            str(FIXTURES / "ll97_synthetic.csv"),
            "--ll84_dataset",
            str(FIXTURES / "ll84_synthetic.csv"),
            "--output_dir",
            str(output_file),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "not a valid path" in result.stderr
    assert output_file.read_text() == "x"


def test_unmatched_ll97_building_is_reported(tmp_path):
    ll97 = tmp_path / "ll97.csv"
    ll97.write_text(
        (FIXTURES / "ll97_synthetic.csv").read_text() + "4000040004,D\n"
    )
    output_dir = tmp_path / "out"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "terra_project_ll97_dataset.build_dataset",
            "--ll97_dataset",
            str(ll97),
            "--ll84_dataset",
            str(FIXTURES / "ll84_synthetic.csv"),
            "--output_dir",
            str(output_dir),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    ll84_path = FIXTURES / "ll84_synthetic.csv"
    _assert_unfiltered_manifest(
        result,
        output_dir,
        ll84_path,
        (
            "1 of 4 LL97 buildings had no LL84 match. "
            "That row stays in the output with zero energy use.\n"
        ),
    )
    yearly = _read_frame(output_dir / YEARLY_NAME)
    assert "4000040004" in yearly.index
    assert yearly.loc["4000040004", "Electricity Use - Grid Purchase (kWh)"] == 0.0


def test_missing_ll84_header_names_the_column(tmp_path):
    dropped = "Natural Gas Use (kBtu)"
    ll84 = pd.read_csv(FIXTURES / "ll84_synthetic.csv").drop(columns=[dropped])
    ll84_path = tmp_path / "ll84.csv"
    ll84.to_csv(ll84_path, index=False)
    output_dir = tmp_path / "out"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "terra_project_ll97_dataset.build_dataset",
            "--ll97_dataset",
            str(FIXTURES / "ll97_synthetic.csv"),
            "--ll84_dataset",
            str(ll84_path),
            "--output_dir",
            str(output_dir),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert result.stderr == (
        "LL84 data is missing required column: "
        "'Natural Gas Use (kBtu)'\n"
    )
    assert not (output_dir / YEARLY_NAME).exists()


def test_missing_input_file_is_rejected(tmp_path):
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "terra_project_ll97_dataset.build_dataset",
            "--ll97_dataset",
            str(tmp_path / "missing.csv"),
            "--ll84_dataset",
            str(FIXTURES / "ll84_synthetic.csv"),
            "--output_dir",
            str(output_dir),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "not a valid file" in result.stderr


def test_default_threshold_from_repo_root_is_the_shipped_file(tmp_path, monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    historical = os.path.abspath(
        "./terra_project_ll97_dataset/data/carbon_thresholds_by_building_type.csv"
    )
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    args = BuildDatasetArguments().parser.parse_args(
        [
            "--ll97_dataset",
            str(FIXTURES / "ll97_synthetic.csv"),
            "--ll84_dataset",
            str(FIXTURES / "ll84_synthetic.csv"),
            "--output_dir",
            str(output_dir),
        ]
    )
    assert os.path.isfile(args.carbon_emissions_by_building_type)
    assert os.path.samefile(args.carbon_emissions_by_building_type, historical)


def test_run_from_another_working_directory_matches_golden(tmp_path):
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    other_cwd = tmp_path / "elsewhere"
    other_cwd.mkdir()
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "terra_project_ll97_dataset.build_dataset",
            "--ll97_dataset",
            str(FIXTURES / "ll97_synthetic.csv"),
            "--ll84_dataset",
            str(FIXTURES / "ll84_synthetic.csv"),
            "--output_dir",
            str(output_dir),
            "--verbose",
        ],
        cwd=other_cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    ll84_path = FIXTURES / "ll84_synthetic.csv"
    _assert_unfiltered_manifest(
        result,
        output_dir,
        ll84_path,
        "All 3 LL97 buildings matched an LL84 row.\n",
    )
    pdt.assert_frame_equal(
        _read_frame(output_dir / YEARLY_NAME),
        _read_frame(FIXTURES / YEARLY_NAME),
        check_exact=True,
    )
    pdt.assert_frame_equal(
        _read_frame(output_dir / RANGE_NAME),
        _read_frame(FIXTURES / RANGE_NAME),
        check_exact=True,
    )
