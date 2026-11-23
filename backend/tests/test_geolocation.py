import pytest
from pydantic import ValidationError

from app.schemas import SiteCreate, SiteUpdate
from app.services.geolocation import distance_meters, is_within_geofence


def test_distance_between_same_point_is_zero() -> None:
    assert distance_meters(37.422, -122.084, 37.422, -122.084) == 0


def test_geofence_accepts_center_and_rejects_outside() -> None:
    assert is_within_geofence(0, 0, 0, 0, 1)
    assert not is_within_geofence(0, 0.01, 0, 0, 100)


def test_distance_is_symmetric() -> None:
    assert distance_meters(10, 20, 10.1, 20.1) == distance_meters(10.1, 20.1, 10, 20)


@pytest.mark.parametrize(
    ("schema", "field"),
    [
        (SiteCreate, "latitude"),
        (SiteCreate, "longitude"),
        (SiteCreate, "radius_meters"),
        (SiteUpdate, "latitude"),
        (SiteUpdate, "longitude"),
        (SiteUpdate, "radius_meters"),
    ],
)
def test_site_configuration_rejects_non_finite_geofence_values(schema, field: str) -> None:
    payload = {
        "name": "Test site",
        "latitude": 0.0,
        "longitude": 0.0,
        "radius_meters": 100.0,
        field: float("nan"),
    }

    with pytest.raises(ValidationError):
        schema(**payload)
