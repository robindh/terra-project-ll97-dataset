import argparse
import os
from pathlib import Path

import pytest

from terra_project_ll97_dataset.arguments import BuildDatasetArguments
from terra_project_ll97_dataset.arguments import _dir_path
from terra_project_ll97_dataset.arguments import _file_path

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_existing_output_directory_is_accepted(tmp_path: Path):
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    assert _dir_path(str(output_dir)) == str(output_dir)


def test_output_directory_creation_failure_is_rejected(tmp_path, monkeypatch):
    def fail(path, exist_ok=False):
        raise OSError("read-only")

    monkeypatch.setattr(
        "terra_project_ll97_dataset.arguments.os.makedirs",
        fail,
    )
    with pytest.raises(argparse.ArgumentTypeError, match="not a valid path"):
        _dir_path(str(tmp_path / "blocked"))


def test_directory_is_not_a_readable_file(tmp_path: Path):
    with pytest.raises(argparse.ArgumentTypeError, match="not a valid file"):
        _file_path(str(tmp_path))


def test_ll84_year_and_verbose_are_stored(tmp_path: Path):
    output_dir = tmp_path / "out"
    args = BuildDatasetArguments().parser.parse_args(
        [
            "--ll97_dataset",
            str(FIXTURES / "ll97_synthetic.csv"),
            "--ll84_year",
            "2024",
            "--output_dir",
            str(output_dir),
            "--verbose",
        ]
    )
    assert args.ll84_year == 2024
    assert args.verbose is True
    assert args.ll84_dataset is None
    assert os.path.isdir(output_dir)


def test_output_dir_is_required():
    with pytest.raises(SystemExit):
        BuildDatasetArguments().parser.parse_args(
            [
                "--ll97_dataset",
                str(FIXTURES / "ll97_synthetic.csv"),
            ]
        )


def test_ll97_dataset_is_required(tmp_path: Path):
    with pytest.raises(SystemExit):
        BuildDatasetArguments().parser.parse_args(
            ["--output_dir", str(tmp_path / "out")]
        )
