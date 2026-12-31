"""Read airport-specific grouping without interpreting stand numbering."""

from pathlib import Path

from adsb_processing.airport_surface import load_stand_aprons_csv as load_aprons

ZBAA_MAPPING = (
    Path(__file__).resolve().parents[6] / "data/airports/ZBAA/aip_2026_12/stand_apron.csv"
)

__all__ = ["ZBAA_MAPPING", "load_aprons"]
