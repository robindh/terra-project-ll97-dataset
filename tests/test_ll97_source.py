import hashlib
import io
import urllib.error
from pathlib import Path

import pandas as pd
import pytest

from terra_project_ll97_dataset.dataset import ll97_source

BBL = ll97_source.BBL
BUILDING_ID = ll97_source.BUILDING_ID


def _csv_bytes(*rows: dict) -> bytes:
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


def _workbook_bytes(
    *rows: dict,
    sheet_name: str = ll97_source.CBL_SHEET,
) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame(rows).to_excel(
            writer,
            sheet_name=sheet_name,
            index=False,
        )
    return buffer.getvalue()


def _cbl_row(bbl, building_id, on_ll97: str, address: str = "1 Main") -> dict:
    return {
        " BBL": bbl,
        "BIN ": building_id,
        " On LL97 CBL (Y/N) ": on_ll97,
        "DOF BBL Address ": address,
    }


def test_local_csv_is_unfiltered_and_hashes_the_exact_bytes(tmp_path: Path):
    payload = _csv_bytes(
        {BBL: " 1-00001-0001 ", BUILDING_ID: "A"},
        {BBL: "2000020002", BUILDING_ID: "B"},
    )
    path = tmp_path / "ll97.csv"
    path.write_bytes(payload)
    disclosure = ll97_source.load_ll97_covered_buildings(str(path))

    assert disclosure.source == str(path)
    assert disclosure.filing_year is None
    assert disclosure.rows == 2
    assert disclosure.file_sha256 == hashlib.sha256(payload).hexdigest()
    assert disclosure.frame[BBL].tolist() == [" 1-00001-0001 ", "2000020002"]
    assert "filing_year: unfiltered\n" in disclosure.manifest()
    reversed_rows = _csv_bytes(
        {BBL: "2000020002", BUILDING_ID: "B"},
        {BBL: " 1-00001-0001 ", BUILDING_ID: "A"},
    )
    other = ll97_source.Ll97File(
        source="other.csv",
        payload=reversed_rows,
    ).unfiltered_disclosure()
    assert other.rows_sha256 == disclosure.rows_sha256
    assert other.file_sha256 != disclosure.file_sha256


def test_workbook_keeps_ll97_rows_and_renames_bin(monkeypatch):
    payload = _workbook_bytes(
        _cbl_row(1000010010, 1086268, "Y", "301 Comfort"),
        _cbl_row(1000010010, 1086270, "n", "301 Comfort"),
        _cbl_row("2000020002", "22", " Y "),
    )

    def fake_from_url(cls, url=ll97_source.LL97_CBL_XLSX_URL):
        assert url == ll97_source.LL97_CBL_XLSX_URL
        return cls(source=url, payload=payload)

    monkeypatch.setattr(
        ll97_source.Ll97File,
        "from_url",
        classmethod(fake_from_url),
    )
    disclosure = ll97_source.load_ll97_covered_buildings(None)

    assert disclosure.source == ll97_source.LL97_CBL_XLSX_URL
    assert disclosure.filing_year == 2026
    assert disclosure.rows == 2
    assert disclosure.frame[BBL].tolist() == ["1000010010", "2000020002"]
    assert disclosure.frame[BUILDING_ID].tolist() == ["1086268", "22"]
    assert "BIN" not in disclosure.frame.columns
    assert disclosure.file_sha256 == hashlib.sha256(payload).hexdigest()
    assert "filing_year: 2026\n" in disclosure.manifest()


def test_ten_digit_bbl_header_is_accepted():
    payload = _workbook_bytes(
        {
            "10 Digit BBL": 3000030003,
            "BIN": 7,
            "On LL97 CBL (Y/N)": "Y",
        }
    )
    disclosure = ll97_source.Ll97File(
        source="cbl.xlsx",
        payload=payload,
    ).covered_disclosure()
    assert disclosure.frame[BBL].tolist() == ["3000030003"]
    assert disclosure.frame[BUILDING_ID].tolist() == ["7"]


def test_row_order_does_not_change_the_rows_hash():
    first = _workbook_bytes(
        _cbl_row(1000010001, 1, "Y"),
        _cbl_row(2000020002, 2, "Y"),
    )
    second = _workbook_bytes(
        _cbl_row(2000020002, 2, "Y"),
        _cbl_row(1000010001, 1, "Y"),
    )
    left = ll97_source.Ll97File(source="a", payload=first).covered_disclosure()
    right = ll97_source.Ll97File(
        source="b",
        payload=second,
    ).covered_disclosure()
    assert left.rows_sha256 == right.rows_sha256
    changed = _workbook_bytes(
        _cbl_row(1000010001, 1, "Y"),
        _cbl_row(2000020002, 9, "Y"),
    )
    other = ll97_source.Ll97File(
        source="a",
        payload=changed,
    ).covered_disclosure()
    assert other.rows_sha256 != left.rows_sha256


def test_missing_bin_names_the_column():
    payload = _workbook_bytes(
        {"BBL": "1000010001", "On LL97 CBL (Y/N)": "Y"}
    )
    with pytest.raises(ll97_source.Ll97SourceError, match="'BIN'"):
        ll97_source.Ll97File(
            source="cbl.xlsx",
            payload=payload,
        ).covered_disclosure()


def test_missing_sheet_names_the_sheet():
    payload = _workbook_bytes(
        _cbl_row(1000010001, 1, "Y"),
        sheet_name="Other",
    )
    with pytest.raises(
        ll97_source.Ll97SourceError,
        match="Sustainability_CBL",
    ):
        ll97_source.Ll97File(
            source="cbl.xlsx",
            payload=payload,
        ).covered_disclosure()


def test_workbook_with_no_ll97_rows_is_rejected():
    payload = _workbook_bytes(_cbl_row(1000010001, 1, "N"))
    with pytest.raises(ll97_source.Ll97SourceError, match="no rows marked"):
        ll97_source.Ll97File(
            source="cbl.xlsx",
            payload=payload,
        ).covered_disclosure()


def test_download_failure_names_the_url(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(ll97_source.Ll97SourceError, match="cbl26.xlsx"):
        ll97_source.Ll97File.from_url()


def test_bytes_that_are_not_a_workbook_are_rejected():
    with pytest.raises(
        ll97_source.Ll97SourceError,
        match="not an Excel workbook",
    ):
        ll97_source.Ll97File(
            source="cbl.xlsx",
            payload=b"not-a-workbook",
        ).covered_disclosure()
