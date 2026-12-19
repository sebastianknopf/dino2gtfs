"""DINO 2.1.2 profile."""
from dino2gtfs.inspectors.fares import FaresInspector
from dino2gtfs.inspectors.link_geometry import LinkGeometryInspector
from dino2gtfs.inspectors.notice import NoticeInspector
from dino2gtfs.inspectors.route import RouteInspector
from dino2gtfs.inspectors.stop import StopInspector
from dino2gtfs.inspectors.trip import TripInspector
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.global_id import GlobalIdInspector
from dino2gtfs.inspectors.unique_id import UniqueIdInspector
from dino2gtfs.profiles.base_profile import ProfileBase
from dino2gtfs.transformers.agency import AgencyTransformer
from dino2gtfs.transformers.base_transformer import TransformerBase
from dino2gtfs.transformers.calendar import CalendarTransformer
from dino2gtfs.transformers.fares import FaresTransformer
from dino2gtfs.transformers.notices import NoticesTransformer
from dino2gtfs.transformers.routes import RoutesTransformer
from dino2gtfs.transformers.shapes import ShapesTransformer
from dino2gtfs.transformers.stops import StopsTransformer
from dino2gtfs.transformers.transfers import TransfersTransformer
from dino2gtfs.transformers.trips import TripsTransformer


class Dino212Profile(ProfileBase):
    """DINO 2.1.2 conversion and inspection profile."""

    name: str = "dino212_default"
    profile_name: str = "DINO 2.1.2 profile"
    transformers: tuple[type[TransformerBase], ...] = (
        AgencyTransformer,
        StopsTransformer,
        ShapesTransformer,
        RoutesTransformer,
        CalendarTransformer,
        TripsTransformer,
        FaresTransformer,
        TransfersTransformer,
        NoticesTransformer,
    )
    inspectors: tuple[type[InspectorBase], ...] = (
        GlobalIdInspector, 
        LinkGeometryInspector, 
        UniqueIdInspector,
        RouteInspector,
        StopInspector,
        TripInspector,
        FaresInspector,
        NoticeInspector,
    )
