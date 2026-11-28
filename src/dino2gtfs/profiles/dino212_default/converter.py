"""DINO 2.1.2 converter."""
import logging
import sqlite3
from pathlib import Path
from collections.abc import Mapping
from typing import Any

from dino2gtfs.transformers.agency import AgencyTransformer
from dino2gtfs.transformers.base_transformer import TransformerBase
from dino2gtfs.transformers.calendar import CalendarTransformer
from dino2gtfs.transformers.notices import NoticesTransformer
from dino2gtfs.transformers.routes import RoutesTransformer
from dino2gtfs.transformers.shapes import ShapesTransformer
from dino2gtfs.transformers.stops import StopsTransformer
from dino2gtfs.transformers.transfers import TransfersTransformer
from dino2gtfs.transformers.trips import TripsTransformer

LOGGER = logging.getLogger(__name__)

class Dino212Converter:
    """Run the transformers selected for this profile."""

    transformers: tuple[type[TransformerBase], ...] = (
        AgencyTransformer, StopsTransformer, ShapesTransformer, RoutesTransformer, CalendarTransformer,
        TripsTransformer, TransfersTransformer, NoticesTransformer,
    )

    def convert(self, database: sqlite3.Connection, destination: Path, settings: Mapping[str, Any]) -> None:
        LOGGER.info("starting transformations with DINO 2.1.2 profile")
        
        for transformer in self.transformers:
            instance = transformer()
            instance.initialize(database, settings)
            instance.transform(database, settings)
