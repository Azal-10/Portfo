import pandas as pd
import pytest

from traceqa import config as C
from traceqa.checks import build_plots, census_checks, load_inputs, run_all_checks
from traceqa.evaluate import evaluate
from traceqa.kobo import parse_geopoint, parse_geoshape

LAT, LON = 3.5150000, 11.5010000  # Mbalmayo


def ring(points, close=True, dec=7):
    pts = points + ([points[0]] if close else [])
    return ";".join(f"{la:.{dec}f} {lo:.{dec}f} 600.0 3.0" for la, lo in pts)


def square(lat, lon, side_deg=0.001):
    return [(lat, lon), (lat, lon + side_deg), (lat + side_deg, lon + side_deg), (lat + side_deg, lon)]


def run(rows):
    kobo = pd.DataFrame(rows)
    farmers = pd.DataFrame({"farmer_id": ["F1", "F2"], "village": ["Mbalmayo"] * 2})
    villages = pd.DataFrame({"village": ["Mbalmayo"], "lat": [LAT], "lon": [LON]})
    plots, anomalies = build_plots(kobo, farmers, villages)
    return plots, {(a["entity_id"], a["check"]) for a in anomalies}


def plot_row(pid, geoshape, farmer="F1", area=1.23, ptype="polygon", point=None):
    return {"plot_id": pid, "farmer_id": farmer, "provider": "P", "enumerator": "E", "mapping_date": "2025-05-01",
            "declared_area_ha": area, "capture_type": ptype, "gps_point": point or f"{LAT:.7f} {LON:.7f} 600.0 3.0",
            "geoshape": geoshape}


# --------------------------------------------------------------------- lecture Kobo
def test_parse_geopoint_reads_precision():
    g = parse_geopoint("3.5153412 11.5012 512.3 4.5")
    assert (g.lat, g.lon, g.accuracy_m, g.decimals) == (3.5153412, 11.5012, 4.5, 4)


def test_parse_geoshape_detects_unclosed_ring():
    s = parse_geoshape(ring(square(LAT, LON), close=False))
    assert not s.is_closed and s.distinct_vertices == 4
    assert s.ring_lonlat()[0] == s.ring_lonlat()[-1]  # refermé pour shapely


# --------------------------------------------------------------------- géométrie
def test_valid_square_has_no_anomaly():
    plots, found = run([plot_row("A", ring(square(LAT, LON)))])
    assert found == set()
    assert plots.measured_area_ha.iloc[0] == pytest.approx(1.23, rel=0.02)  # ~111 m × 111 m


def test_bowtie_is_flagged_invalid():
    a, b, c, d = square(LAT, LON)
    _, found = run([plot_row("A", ring([a, c, b, d]))])
    assert ("A", "self_intersection") in found


def test_swapped_coordinates_are_detected_and_corrected():
    pts = [(lo, la) for la, lo in square(LAT, LON)]
    plots, found = run([plot_row("A", ring(pts), point=f"{LON:.7f} {LAT:.7f} 600.0 3.0")])
    assert ("A", "swapped_latlon") in found
    assert ("A", "far_from_village") not in found
    assert plots.lat.iloc[0] == pytest.approx(LAT)


def test_low_precision_and_large_point():
    _, found = run([plot_row("A", "", ptype="point", area=5.2, point=f"{LAT:.3f} {LON:.3f} 600.0 3.0")])
    assert {("A", "low_precision"), ("A", "large_plot_as_point")} <= found


def test_overlap_between_farmers_and_duplicates():
    base = square(LAT, LON)
    shifted = [(la, lo + 0.0004) for la, lo in base]
    _, found = run([plot_row("A", ring(base)), plot_row("B", ring(shifted), farmer="F2"),
                    plot_row("C", ring(base), farmer="F2")])
    assert ("A", "overlap_other_farmer") in found and ("B", "overlap_other_farmer") in found
    assert ("A", "duplicate_plot") in found and ("C", "duplicate_plot") in found


def test_area_mismatch():
    _, found = run([plot_row("A", ring(square(LAT, LON)), area=3.0)])
    assert ("A", "area_mismatch") in found


# --------------------------------------------------------------------- recensement
def test_census_rules():
    farmers = pd.DataFrame({
        "farmer_id": ["F1", "F2", "F3"], "village": ["V"] * 3, "gender": ["F", None, "M"],
        "birth_year": [1980, 2012, 1975], "id_number": ["111", "222", "111"],
        "phone": ["+237655123456", "+237655123456", "655-12"],
    })
    plots = pd.DataFrame({"plot_id": ["P1", "P9"], "farmer_id": ["F1", "F404"]})
    found = {(a["entity_id"], a["check"]) for a in census_checks(farmers, plots)}
    assert found == {("P9", "unknown_farmer"), ("F2", "farmer_without_plot"), ("F3", "farmer_without_plot"),
                     ("F2", "missing_fields"), ("F1", "duplicate_farmer"), ("F3", "duplicate_farmer"),
                     ("F2", "minor_age"), ("F3", "invalid_phone")}


# --------------------------------------------------------------------- de bout en bout
@pytest.mark.skipif(not (C.RAW / "_injected_errors.csv").exists(), reason="lancer d'abord run_pipeline.py")
def test_every_injected_error_is_detected_without_false_positive():
    _, anomalies, _ = run_all_checks(load_inputs())
    recall, false_pos = evaluate(anomalies)
    assert recall.detected.sum() == recall.injected.sum()
    assert false_pos.empty
