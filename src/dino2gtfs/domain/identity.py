"""Deterministic identity checks."""
import re

from dino2gtfs.domain.errors import CollisionError

UNSAFE_CHARACTERS = re.compile(r"[\s\x00-\x1f\x7f]+")


def normalize_trip_id(identifier: str) -> str:
    """Apply the GTFS trip ID normalization used by conversion and inspection."""
    return UNSAFE_CHARACTERS.sub("_", identifier.strip())


class IdentityRegistry:
    """Reject duplicate identities for distinct source objects."""

    def __init__(self) -> None:
        self._identities: dict[tuple[str, str], str] = {}

    def register(self, entity: str, identifier: str, source_key: str) -> None:
        key = (entity, identifier)
        if key in self._identities and self._identities[key] != source_key:
            raise CollisionError(
                f"identity collision in {entity}: {identifier!r} "
                f"({self._identities[key]!r} versus {source_key!r})"
            )
        
        self._identities[key] = source_key
