"""Load the LL97 covered-buildings list from a CSV or the DOB workbook.

The DOB Covered Buildings List for filing year 2026 is one Excel file.
It lists buildings for several sustainability laws. A download keeps the
rows marked on the LL97 list and stores each BIN as Building ID.

Every load records the raw file hash and a hash of the rows actually
used. A later republication of the same URL changes those hashes.
"""

import hashlib
import io
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass

import pandas as pd

LL97_CBL_XLSX_URL = "https://www.nyc.gov/assets/buildings/excel/cbl26.xlsx"
CBL_SHEET = "Sustainability_CBL"
# Filing year of LL97_CBL_XLSX_URL. A new annual file needs a new URL.
CBL_FILING_YEAR = 2026
ON_LL97_CBL = "On LL97 CBL (Y/N)"
BIN = "BIN"
TEN_DIGIT_BBL = "10 Digit BBL"
BBL = "BBL"
BUILDING_ID = "Building ID"
DOWNLOAD_TIMEOUT_SECONDS = 300
UNFILTERED_YEAR = "unfiltered"


class Ll97SourceError(Exception):
    """The covered-buildings list could not be read."""


@dataclass(frozen=True)
class Ll97Disclosure:
    """Covered-building rows plus the fingerprint of their file.

    Attributes:
        frame: Rows used by the run.
        source: Local path or the DOB workbook URL.
        filing_year: Year of the downloaded list, or None when a local
            CSV was not filtered.
        rows: Number of rows in frame.
        file_sha256: SHA-256 of the exact file bytes that were read.
        rows_sha256: SHA-256 of the rows in frame. Row and column order
            do not change this hash. A changed value means the inputs
            to the calculations changed.
    """

    frame: pd.DataFrame
    source: str
    filing_year: int | None
    rows: int
    file_sha256: str
    rows_sha256: str

    def manifest(self) -> str:
        """Return the fingerprint written next to the output CSVs.

        Returns:
            Five labeled lines, ending in a newline. The same text is
            printed on stdout.
        """
        if self.filing_year is None:
            year = UNFILTERED_YEAR
        else:
            year = str(self.filing_year)
        return (
            f"source: {self.source}\n"
            f"filing_year: {year}\n"
            f"rows: {self.rows}\n"
            f"file_sha256: {self.file_sha256}\n"
            f"rows_sha256: {self.rows_sha256}\n"
        )


def rows_sha256(frame: pd.DataFrame) -> str:
    """Return a hash of frame that ignores row and column order.

    The CSV serialization matches the LL84 rows hash, so a reordered
    file does not look like a change.

    Args:
        frame: Rows used by the run.

    Returns:
        SHA-256 hex digest of those rows serialized as CSV.
    """
    columns = sorted(frame.columns)
    ordered = frame.loc[:, columns].sort_values(columns, kind="mergesort")
    payload = ordered.to_csv(index=False, lineterminator="\n")
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _identifier_as_text(series: pd.Series) -> pd.Series:
    """Return series as text, without a trailing .0 on whole numbers.

    Args:
        series: A BBL or building-id column from the workbook.

    Returns:
        The same values as pandas strings.
    """
    if pd.api.types.is_numeric_dtype(series):
        numeric = pd.to_numeric(series, errors="coerce").round()
        return numeric.astype("Int64").astype("string")
    return series.astype("string")


def _missing_cbl_columns(columns: list[str]) -> list[str]:
    """Return covered-list headers that columns does not provide.

    Args:
        columns: Headers after surrounding whitespace is removed.

    Returns:
        Missing names, in report order. BBL may be supplied as
        "10 Digit BBL". Building ID may be supplied as BIN.
    """
    missing = []
    if BBL not in columns and TEN_DIGIT_BBL not in columns:
        missing.append(BBL)
    if BUILDING_ID not in columns and BIN not in columns:
        missing.append(BIN)
    if ON_LL97_CBL not in columns:
        missing.append(ON_LL97_CBL)
    return missing


def _raise_missing_columns(missing: list[str]) -> None:
    """Raise Ll97SourceError naming every missing header.

    Args:
        missing: Header names, in report order.

    Raises:
        Ll97SourceError: Always. The message names every entry.
    """
    if len(missing) == 1:
        message = (
            "LL97 Covered Buildings List is missing required column: "
            f"{missing[0]!r}"
        )
    else:
        names = ", ".join(repr(column) for column in missing)
        message = (
            "LL97 Covered Buildings List is missing required columns: "
            f"{names}"
        )
    raise Ll97SourceError(message)


def read_cbl_workbook(payload: bytes) -> pd.DataFrame:
    """Read LL97 rows from the DOB Covered Buildings workbook.

    Args:
        payload: Exact xlsx bytes.

    Returns:
        Rows marked on the LL97 list. BIN is renamed to Building ID,
        and a "10 Digit BBL" column is renamed to BBL.

    Raises:
        Ll97SourceError: The workbook, sheet, or a required header is
            missing, or no row is marked on the LL97 list.
    """
    try:
        frame = pd.read_excel(
            io.BytesIO(payload),
            sheet_name=CBL_SHEET,
            engine="openpyxl",
        )
    except ValueError as error:
        raise Ll97SourceError(
            "LL97 Covered Buildings List has no "
            f"{CBL_SHEET!r} sheet."
        ) from error
    except zipfile.BadZipFile as error:
        raise Ll97SourceError(
            "LL97 Covered Buildings List is not an Excel workbook."
        ) from error
    frame.columns = [str(column).strip() for column in frame.columns]
    missing = _missing_cbl_columns(list(frame.columns))
    if missing:
        _raise_missing_columns(missing)
    renames = {}
    if BBL not in frame.columns:
        renames[TEN_DIGIT_BBL] = BBL
    if BUILDING_ID not in frame.columns:
        renames[BIN] = BUILDING_ID
    if renames:
        frame = frame.rename(columns=renames)
    frame[BBL] = _identifier_as_text(frame[BBL])
    frame[BUILDING_ID] = _identifier_as_text(frame[BUILDING_ID])
    covered = frame[ON_LL97_CBL].astype("string").str.strip().str.upper()
    selected = frame.loc[covered == "Y"].copy()
    if selected.empty:
        raise Ll97SourceError(
            "LL97 Covered Buildings List has no rows marked on the "
            "LL97 CBL."
        )
    return selected


def read_covered_buildings_csv(payload: bytes) -> pd.DataFrame:
    """Read a local covered-buildings CSV, keeping BBL as text.

    Args:
        payload: Exact CSV bytes.

    Returns:
        Every row. A local file is not limited to one filing year.
    """
    return pd.read_csv(io.BytesIO(payload), dtype={BBL: "string"})


@dataclass(frozen=True)
class Ll97File:
    """One covered-buildings file and the place it was read from.

    Attributes:
        source: Local path or the DOB workbook URL.
        payload: Exact file bytes from that place.
    """

    source: str
    payload: bytes

    def covered_disclosure(self) -> Ll97Disclosure:
        """Return the LL97 rows from this DOB workbook.

        Returns:
            Covered rows and the fingerprint of this file.

        Raises:
            Ll97SourceError: The workbook cannot be read as the
                Covered Buildings List.
        """
        frame = read_cbl_workbook(self.payload)
        return self._disclosure(frame, CBL_FILING_YEAR)

    def unfiltered_disclosure(self) -> Ll97Disclosure:
        """Return every row of this local CSV.

        Returns:
            All rows and the fingerprint of this file.
        """
        frame = read_covered_buildings_csv(self.payload)
        return self._disclosure(frame, None)

    def _disclosure(
        self,
        frame: pd.DataFrame,
        filing_year: int | None,
    ) -> Ll97Disclosure:
        """Build the fingerprint for rows taken from this file.

        Args:
            frame: Rows that the run will use.
            filing_year: Filing year of a downloaded list, or None when
                the file was not filtered.

        Returns:
            The rows and this file's fingerprint.
        """
        return Ll97Disclosure(
            frame=frame,
            source=self.source,
            filing_year=filing_year,
            rows=len(frame),
            file_sha256=hashlib.sha256(self.payload).hexdigest(),
            rows_sha256=rows_sha256(frame),
        )

    @classmethod
    def from_path(cls, path: str) -> "Ll97File":
        """Read a local covered-buildings CSV and keep that path.

        Args:
            path: Existing CSV path. Recorded as the manifest source.

        Returns:
            The file bytes and that path.
        """
        with open(path, "rb") as handle:
            return cls(source=path, payload=handle.read())

    @classmethod
    def from_url(cls, url: str = LL97_CBL_XLSX_URL) -> "Ll97File":
        """Download the DOB Covered Buildings List and keep that URL.

        Args:
            url: Workbook address. Defaults to the filing-year 2026
                list and is recorded as the manifest source.

        Returns:
            The workbook bytes and that URL.

        Raises:
            Ll97SourceError: The download failed.
        """
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "terra-project-ll97-dataset"},
        )
        try:
            with urllib.request.urlopen(
                request,
                timeout=DOWNLOAD_TIMEOUT_SECONDS,
            ) as response:
                payload = response.read()
        except urllib.error.URLError as error:
            raise Ll97SourceError(
                "Could not download the LL97 Covered Buildings List "
                f"from {url}: {error.reason}"
            ) from error
        return cls(source=url, payload=payload)


def load_ll97_covered_buildings(path: str | None) -> Ll97Disclosure:
    """Load covered-building rows and the fingerprint of their file.

    Args:
        path: Local CSV. None downloads the DOB Covered Buildings List
            for filing year 2026 and keeps rows marked on the LL97 list.

    Returns:
        The rows and hashes that identify the file and the rows used.

    Raises:
        Ll97SourceError: The download failed, or the workbook cannot
            be read as the Covered Buildings List.
    """
    if path is None:
        return Ll97File.from_url().covered_disclosure()
    return Ll97File.from_path(path).unfiltered_disclosure()
