import hashlib
import io
import urllib.error
from pathlib import Path

import pandas as pd
import pytest

from terra_project_ll97_dataset.dataset import ll84_source
from terra_project_ll97_dataset.util import common

BBL = common.LL84_BBL


def _csv_bytes(*rows: dict) -> bytes:
    frame = pd.DataFrame(rows)
    return frame.to_csv(index=False).encode("utf-8")


def _row(bbl: str, year: int, electricity: float) -> dict:
    return {
        BBL: bbl,
        "Calendar Year": year,
        "Electricity Use - Grid Purchase (kWh)": electricity,
    }


def test_file_hash_is_the_exact_bytes_and_row_order_does_not_change_rows_hash(tmp_path):
    first = _csv_bytes(
        _row("1000010001", 2023, 1),
        _row("2000020002", 2024, 2),
    )
    reversed_rows = _csv_bytes(
        _row("2000020002", 2024, 2),
        _row("1000010001", 2023, 1),
    )
    path = tmp_path / "ll84.csv"
    path.write_bytes(first)
    disclosure = ll84_source.load_ll84_disclosure(str(path), 2024)

    assert disclosure.file_sha256 == hashlib.sha256(first).hexdigest()
    assert disclosure.calendar_year == 2024
    assert disclosure.rows == 1
    assert disclosure.frame[BBL].tolist() == ["2000020002"]
    other_path = tmp_path / "reversed.csv"
    other_path.write_bytes(reversed_rows)
    other = ll84_source.load_ll84_disclosure(str(other_path), 2024)
    assert other.rows_sha256 == disclosure.rows_sha256
    assert other.file_sha256 != disclosure.file_sha256


def test_download_keeps_the_latest_year_and_records_the_url(monkeypatch):
    payload = _csv_bytes(
        _row("1000010001", 2023, 1),
        _row("1000010001", 2024, 9),
        _row("2000020002", 2024, 4),
    )

    def fake_from_url(cls, url=ll84_source.LL84_OPEN_DATA_CSV_URL):
        assert url == ll84_source.LL84_OPEN_DATA_CSV_URL
        return cls(source=url, payload=payload)

    monkeypatch.setattr(
        ll84_source.Ll84File,
        "from_url",
        classmethod(fake_from_url),
    )
    disclosure = ll84_source.load_ll84_disclosure(None, None)

    assert disclosure.source == ll84_source.LL84_OPEN_DATA_CSV_URL
    assert disclosure.calendar_year == 2024
    assert disclosure.rows == 2
    assert disclosure.file_sha256 == hashlib.sha256(payload).hexdigest()
    changed = payload.replace(b"2024", b"2030", 1)
    changed_disclosure = ll84_source.Ll84File(
        source=disclosure.source,
        payload=changed,
    ).disclosure(None)
    assert changed_disclosure.rows_sha256 != disclosure.rows_sha256


def test_missing_requested_year_names_the_available_years():
    payload = _csv_bytes(_row("1000010001", 2024, 1))
    with pytest.raises(ll84_source.Ll84SourceError, match="Available years: 2024"):
        ll84_source.Ll84File(
            source="ll84.csv",
            payload=payload,
        ).disclosure(1999)


def test_download_failure_names_the_url(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(ll84_source.Ll84SourceError, match="5zyy-y8am"):
        ll84_source.Ll84File.from_url()


def test_manifest_uses_unfiltered_when_no_year_is_requested(tmp_path: Path):
    payload = _csv_bytes(_row("1000010001", 2024, 1))
    path = tmp_path / "ll84.csv"
    path.write_bytes(payload)
    disclosure = ll84_source.load_ll84_disclosure(str(path), None)
    text = disclosure.manifest()
    assert "calendar_year: unfiltered\n" in text
    assert f"file_sha256: {hashlib.sha256(payload).hexdigest()}\n" in text
    assert text.endswith("\n")
    assert "rows_sha256: " in text


def test_rows_hash_ignores_column_order():
    left = pd.read_csv(io.BytesIO(_csv_bytes(_row("1000010001", 2024, 5))))
    right = left.loc[:, list(reversed(left.columns))]
    assert ll84_source.rows_sha256(left) == ll84_source.rows_sha256(right)


def test_missing_calendar_year_column_names_the_column():
    frame = pd.DataFrame({BBL: ["1000010001"]})
    with pytest.raises(ll84_source.Ll84SourceError, match="Calendar Year"):
        ll84_source.select_ll84_calendar_year(frame, None)


def test_blank_calendar_years_are_rejected():
    frame = pd.DataFrame(
        {
            BBL: ["1000010001", "2000020002"],
            "Calendar Year": ["n/a", None],
        }
    )
    with pytest.raises(
        ll84_source.Ll84SourceError,
        match="no calendar year values",
    ):
        ll84_source.select_ll84_calendar_year(frame, None)


def test_non_numeric_calendar_years_are_ignored():
    frame = pd.DataFrame(
        {
            BBL: ["1000010001", "2000020002"],
            "Calendar Year": ["see note", 2024],
        }
    )
    selected, chosen = ll84_source.select_ll84_calendar_year(frame, None)
    assert chosen == 2024
    assert selected[BBL].tolist() == ["2000020002"]


def test_requested_year_is_kept_when_a_later_year_exists():
    frame = pd.DataFrame(
        {
            BBL: ["1000010001", "1000010001"],
            "Calendar Year": [2024, 2030],
            "Electricity Use - Grid Purchase (kWh)": [9.0, 1.0],
        }
    )
    selected, chosen = ll84_source.select_ll84_calendar_year(frame, 2024)
    assert chosen == 2024
    assert selected["Electricity Use - Grid Purchase (kWh)"].tolist() == [9.0]


def test_bbl_is_read_as_text():
    payload = _csv_bytes(_row("0000000001", 2024, 1))
    dashed = _csv_bytes(_row("1-00001-0001", 2024, 1))
    assert ll84_source.read_ll84_csv(payload)[BBL].tolist() == ["0000000001"]
    assert ll84_source.read_ll84_csv(dashed)[BBL].tolist() == [
        "1-00001-0001"
    ]


def test_filtered_manifest_records_the_chosen_year(tmp_path: Path):
    payload = _csv_bytes(
        _row("1000010001", 2023, 1),
        _row("2000020002", 2024, 2),
    )
    path = tmp_path / "ll84.csv"
    path.write_bytes(payload)
    disclosure = ll84_source.load_ll84_disclosure(str(path), 2024)
    text = disclosure.manifest()
    assert text.startswith(f"source: {path}\n")
    assert "calendar_year: 2024\n" in text
    assert "rows: 1\n" in text
    assert text.endswith("\n")


def test_download_keeps_the_requested_year(monkeypatch):
    payload = _csv_bytes(
        _row("1000010001", 2023, 1),
        _row("1000010001", 2024, 9),
    )

    def fake_from_url(cls, url=ll84_source.LL84_OPEN_DATA_CSV_URL):
        return cls(source=url, payload=payload)

    monkeypatch.setattr(
        ll84_source.Ll84File,
        "from_url",
        classmethod(fake_from_url),
    )
    disclosure = ll84_source.load_ll84_disclosure(None, 2023)
    assert disclosure.calendar_year == 2023
    assert disclosure.rows == 1
    assert disclosure.frame[
        "Electricity Use - Grid Purchase (kWh)"
    ].tolist() == [1]


def test_from_path_records_the_local_path(tmp_path: Path):
    payload = _csv_bytes(_row("1000010001", 2024, 1))
    path = tmp_path / "ll84.csv"
    path.write_bytes(payload)
    ll84_file = ll84_source.Ll84File.from_path(str(path))
    assert ll84_file.source == str(path)
    assert ll84_file.payload == payload


def test_several_available_years_are_listed_in_order():
    payload = _csv_bytes(
        _row("1000010001", 2030, 1),
        _row("2000020002", 2024, 2),
        _row("3000030003", 2025, 3),
    )
    with pytest.raises(
        ll84_source.Ll84SourceError,
        match="Available years: 2024, 2025, 2030",
    ):
        ll84_source.Ll84File(
            source="ll84.csv",
            payload=payload,
        ).disclosure(1999)


def test_download_failure_includes_the_reason(monkeypatch):
    def fake_urlopen(request, timeout):
        assert timeout == ll84_source.DOWNLOAD_TIMEOUT_SECONDS
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(ll84_source.Ll84SourceError, match="timed out"):
        ll84_source.Ll84File.from_url()


def test_local_file_without_a_year_keeps_every_row(tmp_path: Path):
    payload = _csv_bytes(
        _row("1000010001", 2023, 1),
        _row("1000010001", 2024, 2),
    )
    path = tmp_path / "ll84.csv"
    path.write_bytes(payload)
    disclosure = ll84_source.load_ll84_disclosure(str(path), None)
    assert disclosure.calendar_year is None
    assert disclosure.rows == 2
