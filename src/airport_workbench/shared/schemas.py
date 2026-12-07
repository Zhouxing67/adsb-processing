"""Shared API base schemas and GeoJSON primitives."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue

SortDir = Literal["asc", "desc"]


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def normalize_optional_text(value: str | None) -> str | None:
    """Trim whitespace and collapse blank strings to None."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def normalize_optional_code(value: str | None) -> str | None:
    """Trim and uppercase aviation codes (stand, runway, ref)."""
    if value is None:
        return None
    cleaned = value.strip().upper()
    return cleaned or None


def normalize_optional_enum(value: str | None) -> str | None:
    """Trim and lowercase enum-like filter fields (movement, status, failure_type)."""
    if value is None:
        return None
    cleaned = value.strip().lower()
    return cleaned or None


def normalize_code_list(values: list[str]) -> list[str]:
    """Trim and uppercase codes while preserving '' so explicit blank filters stay non-empty."""
    return [value.strip().upper() if value.strip() else "" for value in values]


class PointGeometry(ApiModel):
    type: Literal["Point"] = "Point"
    coordinates: tuple[float, float]


class LineStringGeometry(ApiModel):
    type: Literal["LineString"] = "LineString"
    coordinates: list[tuple[float, float]]


class GeoJsonFeature(ApiModel):
    type: Literal["Feature"] = "Feature"
    geometry: PointGeometry | LineStringGeometry
    properties: dict[str, JsonValue]


class GeoJsonFeatureCollection(ApiModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[GeoJsonFeature]
