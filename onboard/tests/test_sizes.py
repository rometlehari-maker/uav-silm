"""Real size of a detection on the ground, and which animals fit it."""

import math

import pytest

from silm_recon import sizes
from silm_recon.georef import GeoReferencer, ground_size

LAT, LON = 58.3780, 24.5000


def box_for(geo, length_e, width_n, alt, roll=0.0, pitch=0.0, yaw=0.0):
    """Normalised box of a length_e x width_n rectangle centred under the aircraft."""
    xs, ys = [], []
    for n in (-width_n / 2, width_n / 2):
        for e in (-length_e / 2, length_e / 2):
            u, v = geo.ground_to_pixel(n, e, alt, roll, pitch, yaw)
            xs.append(u)
            ys.append(v)
    return (min(xs), min(ys), max(xs), max(ys))


@pytest.mark.parametrize("alt", [60.0, 100.0])
@pytest.mark.parametrize("dims", [(1.2, 0.5), (2.8, 0.9), (0.7, 0.3)])
def test_size_on_flat_ground_straight_down(alt, dims):
    geo = GeoReferencer({"hfov_deg": 32, "lens": "pinhole"}, (640, 512))
    box = box_for(geo, dims[0], dims[1], alt)
    length, width = ground_size(geo, box, LAT, LON, alt, 0, 0, 0)
    assert length == pytest.approx(dims[0], rel=0.02) and width == pytest.approx(dims[1], rel=0.02)


def test_length_holds_whatever_way_the_animal_faces():
    """The detection box is upright in the picture, so an animal standing
    diagonally fills more of it: the LENGTH stays within ~10 %, the width
    does not (a diagonal 2.0 x 0.8 m animal gives a near-square box). Measuring
    the warm blob's own outline inside the box removes this (planned)."""
    geo = GeoReferencer({"hfov_deg": 32, "lens": "pinhole"}, (640, 512))
    for yaw in (0.0, 0.4, 0.785, 1.2, 2.5):
        box = box_for(geo, 2.0, 0.8, 80, roll=math.radians(5), yaw=yaw)
        length, width = ground_size(geo, box, LAT, LON, 80, math.radians(5), 0, 0)
        assert length == pytest.approx(2.0, rel=0.10), yaw
        assert width >= 0.8 * 0.98


def test_no_size_when_the_box_reaches_above_the_horizon():
    geo = GeoReferencer({"hfov_deg": 90, "lens": "pinhole", "forward_tilt_deg": 10}, (640, 512))
    assert ground_size(geo, (0.4, 0.0, 0.6, 0.2), LAT, LON, 100, 0, 0, 0) is None


def test_which_animals_fit_a_length():
    assert sizes.fits(2.8)[0] == "moose"
    assert "roe_deer" in sizes.fits(1.15) and "moose" not in sizes.fits(1.15)
    assert sizes.fits(1.7)[:1] != [] and "hare" not in sizes.fits(1.7)
    assert sizes.fits(0.6)[0] in ("fox", "hare", "badger")
    assert sizes.fits(5.0) == []
    assert sizes.size_class(2.5) == "moose-sized" and sizes.size_class(0.2) == "smaller than a hare"
