"""Contrôles qualité des données de traçabilité : géolocalisation, géométrie, risque EUDR,
recensement, volumes et rapprochement SAP.

Chaque contrôle produit des lignes d'anomalie normalisées :
entity_type, entity_id, check, label, severity, family, detail.
"""
import re

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point, Polygon
from shapely.validation import explain_validity, make_valid

from . import config as C
from .kobo import parse_geopoint, parse_geoshape

PHONE_RE = re.compile(r"^\+2376\d{8}$")
MANDATORY_FIELDS = ["gender", "birth_year", "id_number", "phone", "village"]
GEO_FAMILIES = {"Géolocalisation", "Géométrie"}


def anomaly(entity_type, entity_id, check, detail=""):
    label, severity, family = C.CHECKS[check]
    return {"entity_type": entity_type, "entity_id": entity_id, "check": check, "label": label,
            "severity": severity, "family": family, "detail": detail}


def in_cameroon_bbox(lat, lon):
    lon_min, lat_min, lon_max, lat_max = C.CAMEROON_BBOX
    return lat_min <= lat <= lat_max and lon_min <= lon <= lon_max


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    h = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * 6371 * np.arcsin(np.sqrt(h))


def describe_invalidity(poly):
    """Traduit le diagnostic de Shapely, par exemple « Self-intersection[9.45 4.59] »."""
    m = re.match(r"(.+?)\[([-\d.]+) ([-\d.]+)\]", explain_validity(poly))
    if not m:
        return explain_validity(poly)
    reason = {"Self-intersection": "des côtés se croisent", "Ring Self-intersection": "le contour se recoupe"}.get(
        m.group(1), m.group(1))
    return f"{reason} près de lat {float(m.group(3)):.5f}, lon {float(m.group(2)):.5f}"


# ------------------------------------------------------------------ chargement
def load_inputs():
    s = {"dtype": str}
    alerts = gpd.read_file(C.REF / "forest_loss_alerts.geojson")
    alerts["detection_date"] = pd.to_datetime(alerts.detection_date).dt.strftime("%Y-%m-%d")
    return {
        "farmers": pd.read_csv(C.RAW / "farmers_census.csv", dtype={"id_number": str, "phone": str}),
        "kobo": pd.read_csv(C.RAW / "plots_kobo_export.csv"),
        "deliveries": pd.read_csv(C.RAW / "deliveries.csv"),
        "lfa1": pd.read_csv(C.RAW / "sap_lfa1_vendors.csv", **s),
        "mseg": pd.read_csv(C.RAW / "sap_mseg_receipts.csv", dtype={"LIFNR": str, "BWART": str, "MBLNR": str}),
        "villages": pd.read_csv(C.REF / "villages.csv"),
        "coops": pd.read_csv(C.REF / "cooperatives.csv"),
        "protected": gpd.read_file(C.REF / "protected_areas.geojson"),
        "alerts": alerts,
    }


# ------------------------------------------------------------------ parcelles
def build_plots(kobo, farmers, villages):
    """Lit l'export terrain, corrige ce qui peut l'être sans ambiguïté et contrôle chaque parcelle."""
    anomalies, records = [], []
    village_of = farmers.set_index("farmer_id").village
    vcoord = villages.set_index("village")[["lat", "lon"]]

    for r in kobo.itertuples(index=False):
        pt = parse_geopoint(r.gps_point)
        shape = parse_geoshape(r.geoshape) if r.capture_type == "polygon" else None
        swap, outside = False, False
        if not in_cameroon_bbox(pt.lat, pt.lon):
            if in_cameroon_bbox(pt.lon, pt.lat):
                swap = True
                anomalies.append(anomaly("plot", r.plot_id, "swapped_latlon",
                                         f"lu : lat {pt.lat:.4f}, lon {pt.lon:.4f} (corrigé pour la suite des contrôles)"))
            else:
                outside = True
                anomalies.append(anomaly("plot", r.plot_id, "outside_cameroon", f"lat {pt.lat:.4f}, lon {pt.lon:.4f}"))
        lat, lon = (pt.lon, pt.lat) if swap else (pt.lat, pt.lon)

        points = [pt] + (shape.points if shape else [])
        decimals = min(p.decimals for p in points)
        accuracy = max(p.accuracy_m for p in points)
        if decimals < C.MIN_DECIMALS:
            anomalies.append(anomaly("plot", r.plot_id, "low_precision", f"{decimals} décimales"))
        if accuracy > C.MAX_GPS_ACCURACY_M:
            anomalies.append(anomaly("plot", r.plot_id, "low_accuracy", f"précision annoncée {accuracy:.0f} m"))

        village = village_of.get(r.farmer_id)
        if village is not None and not outside:
            dist = haversine_km(lat, lon, *vcoord.loc[village])
            if dist > C.MAX_DIST_VILLAGE_KM:
                anomalies.append(anomaly("plot", r.plot_id, "far_from_village", f"{dist:.1f} km de {village}"))

        geom, valid = Point(lon, lat), True
        if shape is not None:
            if not shape.is_closed:
                anomalies.append(anomaly("plot", r.plot_id, "unclosed_polygon", "premier ≠ dernier sommet"))
            if shape.distinct_vertices < C.MIN_DISTINCT_VERTICES:
                anomalies.append(anomaly("plot", r.plot_id, "too_few_vertices", f"{shape.distinct_vertices} sommets"))
            ring = shape.ring_lonlat(swap)
            if len(set(ring)) >= 3:
                poly = Polygon(ring)
                if not poly.is_valid:
                    valid = False
                    anomalies.append(anomaly("plot", r.plot_id, "self_intersection", describe_invalidity(poly)))
                    poly = make_valid(poly)
                geom = poly
            else:
                valid = False
        elif r.declared_area_ha >= C.POLYGON_REQUIRED_HA:
            anomalies.append(anomaly("plot", r.plot_id, "large_plot_as_point", f"{r.declared_area_ha:.2f} ha déclarés"))

        records.append({"plot_id": r.plot_id, "farmer_id": r.farmer_id, "provider": r.provider,
                        "enumerator": r.enumerator, "mapping_date": r.mapping_date,
                        "capture_type": r.capture_type, "declared_area_ha": r.declared_area_ha,
                        "lat": lat, "lon": lon, "geometry_valid": valid, "geometry": geom})

    plots = gpd.GeoDataFrame(records, geometry="geometry", crs=C.CRS_GPS)
    metric = plots.to_crs(C.CRS_AREA)
    plots["measured_area_ha"] = np.where(plots.capture_type.eq("polygon"), metric.area / 10_000, np.nan)

    # Surface déclarée / mesurée
    m = plots.capture_type.eq("polygon") & plots.measured_area_ha.gt(0)
    rel = (plots.declared_area_ha - plots.measured_area_ha).abs() / plots.measured_area_ha
    for r in plots[m & rel.gt(C.AREA_TOLERANCE)].itertuples():
        anomalies.append(anomaly("plot", r.plot_id, "area_mismatch",
                                 f"déclarée {r.declared_area_ha:.2f} ha / mesurée {r.measured_area_ha:.2f} ha"))

    anomalies += overlap_checks(plots, metric)
    return plots, anomalies


def overlap_checks(plots, metric):
    polys = metric.loc[plots.capture_type.eq("polygon"), ["plot_id", "farmer_id", "geometry"]]
    pairs = gpd.sjoin(polys, polys, predicate="intersects")
    pairs = pairs[pairs.plot_id_left < pairs.plot_id_right]
    out = []
    for p in pairs.itertuples():
        g1, g2 = polys.geometry.loc[p.Index], polys.geometry.loc[p.index_right]
        inter = g1.intersection(g2).area
        if inter == 0:
            continue
        iou = inter / g1.union(g2).area
        share = inter / min(g1.area, g2.area)
        if iou >= C.DUPLICATE_IOU:
            out.append(anomaly("plot", p.plot_id_left, "duplicate_plot", f"identique à {p.plot_id_right}"))
            out.append(anomaly("plot", p.plot_id_right, "duplicate_plot", f"identique à {p.plot_id_left}"))
        elif share > C.OVERLAP_MIN_SHARE and p.farmer_id_left != p.farmer_id_right:
            for a, b, fb in [(p.plot_id_left, p.plot_id_right, p.farmer_id_right),
                             (p.plot_id_right, p.plot_id_left, p.farmer_id_left)]:
                out.append(anomaly("plot", a, "overlap_other_farmer",
                                   f"{share:.0%} de recouvrement avec {b} ({fb}), {inter / 10_000:.2f} ha"))
    return out


def footprints(plots):
    """Emprise en projection métrique : le polygone, ou un disque de la surface déclarée pour un point."""
    metric = plots.to_crs(C.CRS_AREA)
    radius = np.sqrt(plots.declared_area_ha.clip(lower=0.01) * 10_000 / np.pi)
    geom = metric.geometry.where(plots.capture_type.eq("polygon"), metric.geometry.buffer(radius))
    return gpd.GeoDataFrame(plots[["plot_id"]], geometry=geom, crs=C.CRS_AREA)


def risk_checks(plots, protected, alerts):
    """Croisement avec les aires protégées et les alertes de déforestation postérieures à la date butoir."""
    fp = footprints(plots)
    out = []
    prot = protected.to_crs(C.CRS_AREA)
    for r in gpd.sjoin(fp, prot, predicate="intersects").itertuples():
        out.append(anomaly("plot", r.plot_id, "protected_area", r.name))
    alr = alerts[pd.to_datetime(alerts.detection_date) > pd.Timestamp(C.EUDR_CUTOFF)].to_crs(C.CRS_AREA)
    for r in gpd.sjoin(fp, alr, predicate="intersects").itertuples():
        out.append(anomaly("plot", r.plot_id, "forest_loss", f"{r.alert_id}, détectée le {r.detection_date}"))
    return out


# ------------------------------------------------------------------ recensement
def census_checks(farmers, plots):
    out = []
    known = set(farmers.farmer_id)
    for r in plots[~plots.farmer_id.isin(known)].itertuples():
        out.append(anomaly("plot", r.plot_id, "unknown_farmer", f"{r.farmer_id} absent du recensement"))
    for fid in sorted(known - set(plots.farmer_id)):
        out.append(anomaly("farmer", fid, "farmer_without_plot"))

    missing = farmers[MANDATORY_FIELDS].isna()
    for idx in farmers.index[missing.any(axis=1)]:
        cols = ", ".join(missing.columns[missing.loc[idx]])
        out.append(anomaly("farmer", farmers.at[idx, "farmer_id"], "missing_fields", cols))

    dup = farmers[farmers.id_number.notna() & farmers.id_number.duplicated(keep=False)]
    for _, grp in dup.groupby("id_number"):
        for fid in grp.farmer_id:
            others = ", ".join(sorted(set(grp.farmer_id) - {fid}))
            out.append(anomaly("farmer", fid, "duplicate_farmer", f"même pièce d'identité que {others}"))

    age = C.CENSUS_YEAR - farmers.birth_year
    for r in farmers[age.lt(C.MIN_FARMER_AGE)].itertuples():
        out.append(anomaly("farmer", r.farmer_id, "minor_age", f"né en {r.birth_year}"))
    for r in farmers[age.gt(100)].itertuples():
        out.append(anomaly("farmer", r.farmer_id, "implausible_age", f"né en {r.birth_year}"))
    bad_phone = farmers.phone.notna() & ~farmers.phone.astype(str).str.match(PHONE_RE)
    for r in farmers[bad_phone].itertuples():
        out.append(anomaly("farmer", r.farmer_id, "invalid_phone", r.phone))
    return out


# ------------------------------------------------------------------ volumes et SAP
def reliable_area(plots, plot_anomalies):
    """Surface retenue par parcelle : la surface mesurée, sauf si la géométrie est douteuse."""
    # Un écart de surface met en cause la déclaration, pas le polygone : il ne disqualifie pas la mesure.
    doubtful = {a["entity_id"] for a in plot_anomalies
                if a["family"] in GEO_FAMILIES and a["severity"] in ("critique", "majeure")
                and a["check"] != "area_mismatch"}
    use_measured = plots.capture_type.eq("polygon") & ~plots.plot_id.isin(doubtful) & plots.geometry_valid
    return plots.measured_area_ha.where(use_measured, plots.declared_area_ha)


def yield_checks(deliveries, plots, plot_anomalies):
    area = plots.assign(area=reliable_area(plots, plot_anomalies)).groupby("farmer_id").area.sum()
    kg = deliveries.groupby("farmer_id").weight_kg.sum()
    df = pd.DataFrame({"kg": kg, "area": area}).dropna()
    df["yield"] = df.kg / df.area
    return [anomaly("farmer", fid, "implausible_yield", f"{r.kg:,.0f} kg pour {r.area:.2f} ha = {r['yield']:,.0f} kg/ha")
            for fid, r in df[df["yield"].gt(C.MAX_YIELD_KG_HA)].iterrows()]


def sap_reconciliation(lfa1, mseg, deliveries, coops):
    """Rapproche les entrées de marchandises SAP (mvt 101) des livraisons tracées, par coopérative."""
    gr = mseg[mseg.BWART.eq("101")].merge(lfa1[["LIFNR", "NAME1", "SORTL"]], on="LIFNR", how="left")
    gr["coop_id"] = gr.SORTL.where(gr.SORTL.isin(coops.coop_id))
    out = []
    for (lifnr, name), grp in gr[gr.coop_id.isna()].groupby(["LIFNR", "NAME1"]):
        out.append(anomaly("vendor", lifnr, "sap_vendor_unmapped",
                           f"{name} : {grp.MENGE.sum() / 1000:,.1f} t reçues, {len(grp)} lots sans origine tracée"))
    sap = gr.groupby(gr.coop_id.fillna("NON RATTACHÉ")).MENGE.sum()
    traced = deliveries.groupby("coop_id").weight_kg.sum()
    recon = pd.DataFrame({"sap_received_kg": sap, "traced_kg": traced}).fillna(0)
    recon["gap_kg"] = recon.sap_received_kg - recon.traced_kg
    recon["gap_pct"] = np.where(recon.traced_kg > 0, recon.gap_kg / recon.traced_kg, np.nan)
    recon.index.name = "coop_id"
    recon = recon.reset_index()
    for r in recon[recon.gap_pct.abs().gt(C.SAP_GAP_TOLERANCE)].itertuples():
        sens = "non tracés (reçus sans origine documentée)" if r.gap_kg > 0 else "tracés mais non reçus"
        out.append(anomaly("coop", r.coop_id, "sap_volume_gap", f"{r.gap_pct:+.1%} soit {abs(r.gap_kg) / 1000:,.1f} t {sens}"))
    return recon, out


# ------------------------------------------------------------------ orchestration
def run_all_checks(data):
    plots, plot_an = build_plots(data["kobo"], data["farmers"], data["villages"])
    plot_an += risk_checks(plots, data["protected"], data["alerts"])
    census_an = census_checks(data["farmers"], plots)
    yield_an = yield_checks(data["deliveries"], plots, plot_an)
    recon, sap_an = sap_reconciliation(data["lfa1"], data["mseg"], data["deliveries"], data["coops"])
    anomalies = pd.DataFrame(plot_an + census_an + yield_an + sap_an).drop_duplicates(
        ["entity_type", "entity_id", "check"])
    plots["reliable_area_ha"] = reliable_area(plots, plot_an)
    return plots, enrich(anomalies, plots, data), recon


def enrich(anomalies, plots, data):
    """Ajoute le contexte (planteur, coopérative, village, prestataire) à chaque anomalie."""
    f = data["farmers"].set_index("farmer_id")
    v = data["villages"].set_index("village")
    p = plots.set_index("plot_id")
    a = anomalies.copy()
    a["farmer_id"] = np.where(a.entity_type.eq("plot"), a.entity_id.map(p.farmer_id),
                              np.where(a.entity_type.eq("farmer"), a.entity_id, None))
    a["village"] = a.farmer_id.map(f.village)
    a["coop_id"] = np.where(a.entity_type.eq("coop"), a.entity_id, a.farmer_id.map(f.coop_id))
    a["provider"] = np.where(a.entity_type.eq("plot"), a.entity_id.map(p.provider), a.village.map(v.provider))
    a["region"] = a.village.map(v.region)
    a["severity_rank"] = a.severity.map(C.SEVERITY_ORDER)
    return a.sort_values(["severity_rank", "family", "entity_id"]).drop(columns="severity_rank").reset_index(drop=True)
