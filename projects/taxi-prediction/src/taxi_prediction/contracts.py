"""Framework-owned task data. No split, eligibility or feature policy."""

from copy import deepcopy
from dataclasses import dataclass

import pandas as pd
from research_data import Manifest


@dataclass(frozen=True, slots=True)
class TaskData:
    task_name: str
    _metadata: Manifest
    _flights: pd.DataFrame
    _targets: pd.DataFrame
    _evidence: pd.DataFrame

    @property
    def metadata(self) -> Manifest:
        return deepcopy(self._metadata)

    @property
    def dataset_id(self) -> str:
        return self._metadata["dataset_id"]

    @property
    def flight_keys(self) -> pd.Index:
        return self._flights.index.copy(deep=True)

    @property
    def flights(self) -> pd.DataFrame:
        return self._flights.copy()

    def columns(self, names: list[str]) -> pd.DataFrame:
        return self._flights.loc[:, names].copy()

    @property
    def targets(self) -> pd.DataFrame:
        return self._targets.copy()

    @property
    def evidence(self) -> pd.DataFrame:
        return self._evidence.copy()
