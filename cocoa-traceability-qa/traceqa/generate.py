"""Génère un jeu de données FICTIF mais réaliste de traçabilité cacao au Cameroun.

Fichiers produits (data/raw et data/reference) :
- farmers_census.csv        recensement des planteurs (données pseudonymisées)
- plots_kobo_export.csv     export terrain au format KoboToolbox / ODK (geopoint, geoshape)
- deliveries.csv            achats enregistrés sur la plateforme de traçabilité
- sap_lfa1_vendors.csv      extrait SAP : fiche fournisseurs (table LFA1)
- sap_mseg_receipts.csv     extrait SAP : entrées de marchandises (table MSEG, mouvement 101)
- villages.csv, cooperatives.csv, protected_areas.geojson, forest_loss_alerts.geojson
- _injected_errors.csv      « vérité terrain » des erreurs injectées, pour mesurer la détection

Les erreurs sont injectées volontairement, avec un taux plus élevé chez un prestataire,
pour reproduire les problèmes rencontrés sur le terrain.
"""
import json

import numpy as np
import pandas as pd
from shapely.geometry import Point, Polygon, mapping

from . import config as C

SEED = 42
M_PER_DEG_LAT = 110_574

VILLAGES = [  # nom, région, département, lat, lon (coordonnées approximatives des localités)
    ("Mbalmayo", "Centre", "Nyong-et-So'o", 3.515, 11.501),
    ("Akonolinga", "Centre", "Nyong-et-Mfoumou", 3.767, 12.250),
    ("Obala", "Centre", "Lekié", 4.168, 11.533),
    ("Bokito", "Centre", "Mbam-et-Inoubou", 4.565, 11.120),
    ("Ebolowa", "Sud", "Mvila", 2.900, 11.150),
    ("Sangmélima", "Sud", "Dja-et-Lobo", 2.933, 11.983),
    ("Kumba", "Sud-Ouest", "Meme", 4.636, 9.446),
    ("Mbanga", "Littoral", "Moungo", 4.502, 9.567),
    ("Mamfe", "Sud-Ouest", "Manyu", 5.755, 9.311),
    ("Abong-Mbang", "Est", "Haut-Nyong", 3.983, 13.183),
]
COOPS = {  # coopératives fictives et villages desservis
    "COOP01": ("Coopérative Nyong (fictive)", ["Mbalmayo", "Akonolinga"]),
    "COOP02": ("Coopérative Lekié-Mbam (fictive)", ["Obala", "Bokito"]),
    "COOP03": ("Coopérative du Sud (fictive)", ["Ebolowa", "Sangmélima"]),
    "COOP04": ("Coopérative Meme-Moungo (fictive)", ["Kumba", "Mbanga"]),
    "COOP05": ("Coopérative Manyu (fictive)", ["Mamfe"]),
    "COOP06": ("Coopérative Haut-Nyong (fictive)", ["Abong-Mbang"]),
}
PROVIDER_OF_VILLAGE = {  # prestataire de cartographie par zone
    "Mbalmayo": "Prestataire A", "Akonolinga": "Prestataire A", "Obala": "Prestataire A",
    "Bokito": "Prestataire A", "Ebolowa": "Prestataire B", "Sangmélima": "Prestataire B",
    "Abong-Mbang": "Prestataire B", "Kumba": "Prestataire C", "Mbanga": "Prestataire C",
    "Mamfe": "Prestataire C",
}
PROVIDER_ERROR_WEIGHT = {"Prestataire A": 1.0, "Prestataire B": 1.5, "Prestataire C": 4.0}

N_FARMERS = 600
VILLAGE_RADIUS_M = 6_000


# ---------------------------------------------------------------- outils géométriques
def m_per_deg_lon(lat):
    return 111_320 * np.cos(np.radians(lat))


def to_lonlat(village, xy):
    _, _, _, lat0, lon0 = village
    return [(lon0 + x / m_per_deg_lon(lat0), lat0 + y / M_PER_DEG_LAT) for x, y in xy]


def blob(rng, area_m2, n_min=7, n_max=14, jitter=0.25):
    """Polygone étoilé (donc simple) d'aire donnée, centré sur l'origine."""
    n = rng.integers(n_min, n_max + 1)
    ang = (np.arange(n) + rng.uniform(-0.3, 0.3, n)) * 2 * np.pi / n  # angles croissants et bien espacés
    r = 1 + rng.uniform(-jitter, jitter, n)
    xy = np.c_[r * np.cos(ang), r * np.sin(ang)]
    xy *= np.sqrt(area_m2 / Polygon(xy).area)
    return xy


def fmt_coord(lat, lon, alt, acc, decimals=7):
    return f"{lat:.{decimals}f} {lon:.{decimals}f} {alt:.1f} {acc:.1f}"


# ---------------------------------------------------------------- génération
def generate():
    rng = np.random.default_rng(SEED)
    C.RAW.mkdir(parents=True, exist_ok=True)
    C.REF.mkdir(parents=True, exist_ok=True)
    truth = []  # (entity_type, entity_id, error_type)

    vill = {v[0]: v for v in VILLAGES}
    coop_of_village = {v: c for c, (_, vs) in COOPS.items() for v in vs}

    # --- couches de référence (dans le repère local de chaque village, en mètres)
    protected_local, alerts_local = {}, {}
    for name in ["Mbalmayo", "Kumba", "Abong-Mbang"]:
        a = rng.uniform(0, 2 * np.pi)
        cx, cy = 7_000 * np.cos(a), 7_000 * np.sin(a)
        protected_local[name] = Polygon(blob(rng, np.pi * 2_500 ** 2, 30, 40, 0.1) + [cx, cy])
    for name in vill:
        alerts_local[name] = []
        for _ in range(3):
            d, a = rng.uniform(3_000, 5_500), rng.uniform(0, 2 * np.pi)
            area = rng.uniform(5, 25) * 10_000
            year = int(rng.integers(2021, 2026))
            alerts_local[name].append(
                (Polygon(blob(rng, area, 8, 12, 0.3) + [d * np.cos(a), d * np.sin(a)]),
                 f"{year}-{rng.integers(1, 13):02d}-{rng.integers(1, 28):02d}"))

    # --- planteurs
    weights = np.array([1.2, 0.8, 1.0, 0.9, 1.1, 0.9, 1.3, 0.8, 0.6, 0.7])
    villages_f = rng.choice([v[0] for v in VILLAGES], N_FARMERS, p=weights / weights.sum())
    farmers = []
    for i, v in enumerate(villages_f, start=1):
        farmers.append({
            "farmer_id": f"CM-F-{i:05d}", "full_name": f"Planteur {i:05d}",
            "village": v, "coop_id": coop_of_village[v],
            "gender": rng.choice(["F", "M"], p=[0.3, 0.7]),
            "birth_year": int(rng.integers(1950, 2000)),
            "id_number": f"1{rng.integers(10_000_000, 99_999_999)}",
            "phone": f"+2376{rng.integers(10_000_000, 99_999_999)}",
            "census_date": str(pd.Timestamp("2025-03-01") + pd.Timedelta(days=int(rng.integers(0, 200))))[:10],
        })
    farmers = pd.DataFrame(farmers)

    # --- parcelles (surface réelle, type de relevé)
    plots = []
    orphan_farmers = set(rng.choice(farmers.farmer_id, 5, replace=False))
    for f in farmers.itertuples():
        if f.farmer_id in orphan_farmers:
            continue
        for k in range(rng.choice([1, 2, 3], p=[0.55, 0.33, 0.12])):
            area_ha = float(np.clip(rng.lognormal(np.log(1.6), 0.6), 0.3, 9))
            # marge sous 4 ha : la surface déclarée (bruitée) ne doit pas dépasser le seuil par hasard
            ptype = "polygon" if area_ha >= 3.6 or rng.random() < 0.65 else "point"
            plots.append({"plot_id": f"{f.farmer_id.replace('F', 'P')}-{k + 1}", "farmer_id": f.farmer_id,
                          "village": f.village, "true_area_ha": area_ha, "capture_type": ptype})
    plots = pd.DataFrame(plots)
    plots["provider"] = plots.village.map(PROVIDER_OF_VILLAGE)
    for f in orphan_farmers:
        truth.append(("farmer", f, "farmer_without_plot"))

    # --- choix des parcelles à corrompre (sans recouvrement entre types d'erreur)
    used = set()

    def pick(n, mask):
        pool = plots[mask & ~plots.plot_id.isin(used)]
        w = pool.provider.map(PROVIDER_ERROR_WEIGHT).to_numpy()
        ids = list(rng.choice(pool.plot_id, n, replace=False, p=w / w.sum()))
        used.update(ids)
        return ids

    is_poly = plots.capture_type.eq("polygon")
    small_poly = is_poly & plots.true_area_ha.lt(3.5)
    inj = {
        "large_plot_as_point": pick(6, plots.true_area_ha.ge(C.POLYGON_REQUIRED_HA)),
        "protected_area": pick(5, small_poly & plots.village.isin(protected_local)),
        "forest_loss": pick(6, small_poly),
        "overlap_other_farmer": pick(6, small_poly),
        "duplicate_plot": pick(4, small_poly),
        "self_intersection": pick(8, is_poly),
        "unclosed_polygon": pick(10, is_poly),
        "too_few_vertices": pick(4, small_poly),
        "area_mismatch": pick(15, is_poly),
        "swapped_latlon": pick(5, plots.true_area_ha.lt(C.POLYGON_REQUIRED_HA)),
        "far_from_village": pick(4, plots.true_area_ha.lt(C.POLYGON_REQUIRED_HA)),
        "low_precision": pick(8, plots.true_area_ha.lt(C.POLYGON_REQUIRED_HA)),
        "low_accuracy": pick(8, plots.true_area_ha.lt(C.POLYGON_REQUIRED_HA)),
    }
    err_of = {pid: e for e, ids in inj.items() for pid in ids}
    for e, ids in inj.items():
        truth += [("plot", pid, e) for pid in ids]

    # --- placement des parcelles saines dans le repère local de chaque village
    geom_local = {}
    for v, grp in plots.groupby("village"):
        placed = []
        forbidden = [a for a, _ in alerts_local[v]] + ([protected_local[v]] if v in protected_local else [])
        for p in grp.itertuples():
            shape = blob(rng, p.true_area_ha * 10_000)
            for _ in range(500):
                d, a = VILLAGE_RADIUS_M * np.sqrt(rng.random()), rng.uniform(0, 2 * np.pi)
                cand = Polygon(shape + [d * np.cos(a), d * np.sin(a)])
                zone, far_zone = cand.buffer(60), cand.buffer(400)
                if not any(far_zone.intersects(g) for g in forbidden) and not any(zone.intersects(g) for g in placed):
                    break
            placed.append(cand)
            geom_local[p.plot_id] = cand

    # --- injections géographiques
    for pid in inj["protected_area"]:
        v = plots.loc[plots.plot_id == pid, "village"].item()
        c = protected_local[v].centroid
        g = geom_local[pid]
        geom_local[pid] = Polygon(np.array(g.exterior.coords) - [g.centroid.x, g.centroid.y]
                                  + [c.x + rng.uniform(-800, 800), c.y + rng.uniform(-800, 800)])
    for pid in inj["forest_loss"]:
        v = plots.loc[plots.plot_id == pid, "village"].item()
        alert, _ = alerts_local[v][rng.integers(0, 3)]
        g = geom_local[pid]
        r = np.sqrt(alert.area / np.pi)
        geom_local[pid] = Polygon(np.array(g.exterior.coords) - [g.centroid.x, g.centroid.y]
                                  + [alert.centroid.x + 0.6 * r, alert.centroid.y])
    partners = set()
    for kind in ["overlap_other_farmer", "duplicate_plot"]:
        for pid in inj[kind]:
            row = plots.loc[plots.plot_id == pid].iloc[0]
            cand = plots[(plots.village == row.village) & (plots.farmer_id != row.farmer_id) & is_poly
                         & ~plots.plot_id.isin(used) & ~plots.plot_id.isin(partners)]
            other = cand.sample(1, random_state=int(rng.integers(1e9))).iloc[0]
            partners.add(other.plot_id)
            g = geom_local[other.plot_id]
            shift = 0.45 * np.sqrt(g.area / np.pi) if kind == "overlap_other_farmer" else 0.0
            geom_local[pid] = Polygon(np.array(g.exterior.coords) + [shift, 0])
            plots.loc[plots.plot_id == pid, "true_area_ha"] = g.area / 10_000
            truth.append(("plot", other.plot_id, f"{kind}_partner"))

    # --- export au format KoboToolbox / ODK
    rows = []
    for p in plots.itertuples():
        v = vill[p.village]
        g = geom_local[p.plot_id]
        err = err_of.get(p.plot_id)
        if err == "far_from_village":
            a = rng.uniform(0, 2 * np.pi)
            dist = rng.uniform(25_000, 35_000)
            g = Polygon(np.array(g.exterior.coords) + [dist * np.cos(a), dist * np.sin(a)])
        ring = list(g.exterior.coords)[:-1]
        if err == "too_few_vertices":
            ring = [ring[i] for i in np.linspace(0, len(ring) - 1, 3).astype(int)]
        if err == "self_intersection":
            k = len(ring) // 3
            ring[k], ring[k + len(ring) // 2] = ring[k + len(ring) // 2], ring[k]
        lonlat = to_lonlat(v, ring)
        cx, cy = to_lonlat(v, [(g.centroid.x, g.centroid.y)])[0]
        alt = rng.uniform(450, 750)
        acc = rng.uniform(15, 30) if err == "low_accuracy" else rng.uniform(2, 6)
        dec = 3 if err == "low_precision" else 7
        pts = [(lat, lon) for lon, lat in lonlat]
        center = (cy, cx)
        if err == "swapped_latlon":
            pts = [(lon, lat) for lat, lon in pts]
            center = (cx, cy)
        ptype = "point" if err == "large_plot_as_point" else p.capture_type
        geoshape = ""
        if ptype == "polygon":
            coords = pts + ([] if err == "unclosed_polygon" else [pts[0]])
            geoshape = ";".join(fmt_coord(la, lo, alt + rng.normal(0, 2), acc, dec) for la, lo in coords)
        declared = p.true_area_ha * rng.normal(1, 0.06)
        if err == "area_mismatch":
            declared = p.true_area_ha * (rng.uniform(1.7, 2.5) if rng.random() < 0.5 else rng.uniform(0.3, 0.5))
        rows.append({
            "plot_id": p.plot_id, "farmer_id": p.farmer_id, "provider": p.provider,
            "enumerator": f"{p.provider[-1]}-ENQ{rng.integers(1, 5):02d}",
            "mapping_date": str(pd.Timestamp("2025-04-01") + pd.Timedelta(days=int(rng.integers(0, 240))))[:10],
            "declared_area_ha": round(float(declared), 2), "capture_type": ptype,
            "gps_point": fmt_coord(*center, alt, acc, dec), "geoshape": geoshape,
        })
    # parcelles rattachées à un planteur inexistant
    clean_rows = [r for r in rows if r["capture_type"] == "polygon" and r["plot_id"] not in used
                  and r["plot_id"] not in partners]
    for j, idx in enumerate(rng.choice(len(clean_rows), 3, replace=False)):
        src = clean_rows[idx].copy()
        truth.append(("plot", src["plot_id"], "duplicate_plot_partner"))
        src.update({"plot_id": f"CM-P-9{j:04d}-1", "farmer_id": f"CM-F-9{j:04d}"})
        rows.append(src)
        truth.append(("plot", src["plot_id"], "unknown_farmer"))
        truth.append(("plot", src["plot_id"], "duplicate_plot"))  # copie géométrique d'une parcelle existante
    kobo = pd.DataFrame(rows)

    # --- injections dans le recensement
    fpool = farmers[~farmers.farmer_id.isin(orphan_farmers)]
    fused = set()

    def fpick(n):
        ids = list(rng.choice(fpool.farmer_id[~fpool.farmer_id.isin(fused)], n, replace=False))
        fused.update(ids)
        return ids

    for fid in fpick(15):
        cols = list(rng.choice(["gender", "birth_year", "phone"], int(rng.integers(1, 3)), replace=False))
        farmers.loc[farmers.farmer_id == fid, cols] = None
        truth.append(("farmer", fid, "missing_fields"))
    for fid in fpick(6):
        farmers.loc[farmers.farmer_id == fid, "phone"] = rng.choice(["+23765512", "+237245678901", "655-12-34"])
        truth.append(("farmer", fid, "invalid_phone"))
    for fid in fpick(3):
        farmers.loc[farmers.farmer_id == fid, "birth_year"] = int(rng.integers(2009, 2013))
        truth.append(("farmer", fid, "minor_age"))
    for fid in fpick(2):
        farmers.loc[farmers.farmer_id == fid, "birth_year"] = int(rng.integers(1905, 1920))
        truth.append(("farmer", fid, "implausible_age"))
    for fid, other in zip(fpick(5), fpick(5)):
        farmers.loc[farmers.farmer_id == fid, "id_number"] = farmers.loc[farmers.farmer_id == other, "id_number"].item()
        truth.append(("farmer", fid, "duplicate_farmer"))
        truth.append(("farmer", other, "duplicate_farmer_partner"))
    farmers["birth_year"] = farmers.birth_year.astype("Int64")

    # --- livraisons (campagne 2025/2026) : rendement réaliste de 250 à 750 kg/ha
    area_of_farmer = plots.groupby("farmer_id").true_area_ha.sum()
    inflated = set(fpick(8))
    truth += [("farmer", f, "implausible_yield") for f in inflated]
    deliveries = []
    n = 0
    for fid, area in area_of_farmer.items():
        yld = rng.uniform(1_600, 2_400) if fid in inflated else float(np.clip(rng.normal(480, 110), 250, 750))
        total = area * yld
        k = int(rng.integers(3, 9))
        parts = rng.dirichlet(np.ones(k)) * total
        coop = farmers.loc[farmers.farmer_id == fid, "coop_id"].item()
        for q in parts:
            n += 1
            day = pd.Timestamp("2025-10-01") + pd.Timedelta(days=int(rng.integers(0, 300)))
            deliveries.append({"delivery_id": f"LIV-{n:06d}", "farmer_id": fid, "coop_id": coop,
                               "delivery_date": str(day)[:10], "weight_kg": round(float(q), 1)})
    deliveries = pd.DataFrame(deliveries)

    # --- extraits SAP : fournisseurs (LFA1) et entrées de marchandises (MSEG, mvt 101)
    lfa1 = [{"LIFNR": f"20000{i}", "NAME1": name.upper(), "LAND1": "CM", "ORT01": vs[0], "SORTL": cid}
            for i, (cid, (name, vs)) in enumerate(COOPS.items(), start=1)]
    lfa1.append({"LIFNR": "200099", "NAME1": "NEGOCIANT INDEPENDANT (FICTIF)", "LAND1": "CM",
                 "ORT01": "Douala", "SORTL": ""})
    lfa1 = pd.DataFrame(lfa1)
    vendor_of = dict(zip(lfa1.SORTL, lfa1.LIFNR))
    gap_factor = {"COOP04": 1.12, "COOP06": 0.93}
    truth += [("coop", "COOP04", "sap_volume_gap"), ("coop", "COOP06", "sap_volume_gap"),
              ("vendor", "200099", "sap_vendor_unmapped")]
    d = deliveries.assign(week=pd.to_datetime(deliveries.delivery_date).dt.to_period("W-SUN"))
    mseg, doc = [], 5_000_000_000
    for (coop, week), grp in d.groupby(["coop_id", "week"]):
        doc += 1
        qty = grp.weight_kg.sum() * gap_factor.get(coop, rng.normal(1, 0.003))
        mseg.append({"MBLNR": str(doc), "ZEILE": 1, "BWART": "101", "MATNR": "CACAO-FEVES-CM",
                     "WERKS": "CM01", "LGORT": "MAG1", "CHARG": f"{coop[-2:]}{week.end_time:%y%V}",
                     "LIFNR": vendor_of[coop], "MENGE": round(float(qty), 1), "MEINS": "KG",
                     "BUDAT": f"{week.end_time:%Y%m%d}"})
    for k in range(12):
        doc += 1
        day = pd.Timestamp("2025-10-05") + pd.Timedelta(weeks=3 * k)
        mseg.append({"MBLNR": str(doc), "ZEILE": 1, "BWART": "101", "MATNR": "CACAO-FEVES-CM",
                     "WERKS": "CM01", "LGORT": "MAG1", "CHARG": f"99{day:%y%V}", "LIFNR": "200099",
                     "MENGE": round(float(rng.uniform(3_000, 9_000)), 1), "MEINS": "KG", "BUDAT": f"{day:%Y%m%d}"})
    mseg = pd.DataFrame(mseg)

    # --- écriture
    pd.DataFrame([{"village": v[0], "region": v[1], "department": v[2], "lat": v[3], "lon": v[4],
                   "coop_id": coop_of_village[v[0]], "provider": PROVIDER_OF_VILLAGE[v[0]]} for v in VILLAGES]
                 ).to_csv(C.REF / "villages.csv", index=False)
    pd.DataFrame([{"coop_id": c, "coop_name": n, "villages": ", ".join(vs)} for c, (n, vs) in COOPS.items()]
                 ).to_csv(C.REF / "cooperatives.csv", index=False)

    def fc(features):
        return {"type": "FeatureCollection", "features": features}

    def local_to_geojson(v, poly):
        return mapping(Polygon(to_lonlat(vill[v], list(poly.exterior.coords))))

    with open(C.REF / "protected_areas.geojson", "w", encoding="utf-8") as fh:
        json.dump(fc([{"type": "Feature", "geometry": local_to_geojson(v, g),
                       "properties": {"name": f"Aire protégée fictive {i}", "village_proche": v}}
                      for i, (v, g) in enumerate(protected_local.items(), start=1)]), fh, ensure_ascii=False)
    with open(C.REF / "forest_loss_alerts.geojson", "w", encoding="utf-8") as fh:
        json.dump(fc([{"type": "Feature", "geometry": local_to_geojson(v, g),
                       "properties": {"alert_id": f"ALR-{v[:3].upper()}-{i}", "detection_date": dt,
                                      "source": "Alerte fictive (type GLAD / RADD)"}}
                      for v, lst in alerts_local.items() for i, (g, dt) in enumerate(lst, start=1)]),
                  fh, ensure_ascii=False)

    farmers.to_csv(C.RAW / "farmers_census.csv", index=False)
    kobo.to_csv(C.RAW / "plots_kobo_export.csv", index=False)
    deliveries.to_csv(C.RAW / "deliveries.csv", index=False)
    lfa1.to_csv(C.RAW / "sap_lfa1_vendors.csv", index=False)
    mseg.to_csv(C.RAW / "sap_mseg_receipts.csv", index=False)
    pd.DataFrame(truth, columns=["entity_type", "entity_id", "error_type"]).to_csv(
        C.RAW / "_injected_errors.csv", index=False)
    return {"farmers": len(farmers), "plots": len(kobo), "deliveries": len(deliveries),
            "sap_receipts": len(mseg), "injected_errors": len(truth)}


if __name__ == "__main__":
    print(generate())
