"""The data contract: what one row from the API must look like.

Built from real v3 responses inspected on 2026-12-19. Unknown columns are rejected too, so a
change in the API's shape stops the run instead of passing unnoticed.
"""

from datetime import datetime
from typing import Annotated, Literal, Self

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from dtm_sentinel.source import AdminLevel

Text = Annotated[str, Field(min_length=1)]
Count = Annotated[int, Field(ge=0)]


class ContractError(ValueError):
    """The API response does not match the contract."""


class Admin0Row(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Text
    admin0Name: Text
    admin0Pcode: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    numPresentIdpInd: Count
    reportingDate: datetime
    yearReportingDate: int
    monthReportingDate: Annotated[int, Field(ge=1, le=12)]
    roundNumber: Annotated[int, Field(ge=1)]
    displacementReason: Text
    # Only site assessments carry the sex split, so it may be empty.
    numberMales: Count | None
    numberFemales: Count | None
    idpOriginAdmin1Name: Text
    idpOriginAdmin1Pcode: Text
    # BA = baseline assessment, SA = site assessment. Two measurements of the same people:
    # never add them together (docs/decision-log.md).
    assessmentType: Literal["BA", "SA"]

    @model_validator(mode="after")
    def date_parts_agree(self) -> Self:
        parts = (self.yearReportingDate, self.monthReportingDate)
        if (self.reportingDate.year, self.reportingDate.month) != parts:
            raise ValueError("yearReportingDate/monthReportingDate disagree with reportingDate")
        return self


class Admin1Row(Admin0Row):
    id: int
    admin1Name: Text
    # Codes were "NGA008" up to 2025 and "NG008" from 2026; both are accepted.
    admin1Pcode: Annotated[str, Field(pattern=r"^[A-Z]{2,3}\d{3}$")]


class Admin2Row(Admin1Row):
    admin2Name: Text
    admin2Pcode: Annotated[str, Field(pattern=r"^[A-Z]{2,3}\d{6}$")]


ROW_MODELS: dict[AdminLevel, type[Admin0Row]] = {0: Admin0Row, 1: Admin1Row, 2: Admin2Row}


def validate(df: pd.DataFrame, level: AdminLevel) -> pd.DataFrame:
    """Return the rows with proper types, or raise ContractError naming what is wrong."""
    model = ROW_MODELS[level]
    expected = list(model.model_fields)
    missing = sorted(set(expected) - set(df.columns))
    unknown = sorted(set(df.columns) - set(expected))
    if missing or unknown:
        raise ContractError(
            f"admin {level}: API columns changed (missing: {missing}, unknown: {unknown})"
        )
    records = df.astype(object).where(df.notna(), None).to_dict("records")
    try:
        rows: list[Admin0Row] = TypeAdapter(list[model]).validate_python(  # type: ignore[valid-type]
            records
        )
    except ValidationError as exc:
        shown = [
            f"row {e['loc'][0]} {'.'.join(map(str, e['loc'][1:]))}: {e['msg']}"
            for e in exc.errors(include_url=False, include_input=False)[:5]
        ]
        raise ContractError(
            f"admin {level}: {exc.error_count()} invalid value(s); first: " + "; ".join(shown)
        ) from exc
    out = pd.DataFrame([r.model_dump() for r in rows], columns=expected)
    return out.astype({"numberMales": "Int64", "numberFemales": "Int64"})
