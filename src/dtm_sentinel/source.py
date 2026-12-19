"""The only module that talks to the DTM API.

Everything else receives plain DataFrames, so the client can be swapped or faked in tests.
"""

from typing import Literal, Protocol

import pandas as pd
from dtmapi import DTMApi, DTMApiError

AdminLevel = Literal[0, 1, 2]
ADMIN_LEVELS: tuple[AdminLevel, ...] = (0, 1, 2)


class SourceError(RuntimeError):
    """The DTM API could not be reached, refused the key, or returned an error."""


class Source(Protocol):
    """What the pipeline needs from a data source."""

    def fetch(
        self, level: AdminLevel, *, operation: str | None = None, from_round: int | None = None
    ) -> pd.DataFrame: ...


class DtMSource:
    """Thin wrapper around the official `dtmapi` client, fixed to one country."""

    def __init__(self, country: str = "Nigeria", client: DTMApi | None = None) -> None:
        self.country = country
        # With no client given, dtmapi reads DTMAPI_SUBSCRIPTION_KEY from the environment.
        self._client = client if client is not None else DTMApi()

    def fetch(
        self, level: AdminLevel, *, operation: str | None = None, from_round: int | None = None
    ) -> pd.DataFrame:
        method = getattr(self._client, f"get_idp_admin{level}_data")
        filters: dict[str, str | int] = {"CountryName": self.country}
        if operation is not None:
            filters["Operation"] = operation
        if from_round is not None:
            filters["FromRoundNumber"] = from_round
        try:
            return pd.DataFrame(method(**filters))
        except DTMApiError as exc:
            raise SourceError(f"DTM API request failed at admin {level}: {exc}") from exc
