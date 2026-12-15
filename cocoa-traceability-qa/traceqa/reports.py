"""Sorties : fichiers de corrections, export Power BI, GeoJSON EUDR, carte interactive,
tableau de bord HTML et figures statiques pour le README."""
import html
import json

import folium
import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from . import config as C  # noqa: E402
from .kobo import parse_geoshape  # noqa: E402
from .kpis import STATUS_FARMER, STATUS_PLOT  # noqa: E402

# Palette de statut (fixe) : toujours accompagnée d'un pictogramme et d'un libellé
STATUS_COLOR = {"Conforme": "#0aac23", "À corriger": "#fbb315", "À risque": "#dc3c3d",
                "Prêt EUDR": "#0aac23", "Bloqué (risque EUDR)": "#dc3c3d"}
STATUS_INK = {"#fbb315": "#0b0b0b"}  # texte sombre sur le jaune « avertissement »
STATUS_ICON = {"Conforme": "✓", "Prêt EUDR": "✓", "À corriger": "!", "À risque": "✕", "Bloqué (risque EUDR)": "✕"}
SEVERITY_ICON = {"critique": "✕", "majeure": "!", "mineure": "·"}
SERIES_1 = "#257de0"
PROTECTED = "#008a17"


def nb(x, dec=0):
    """Nombre au format français (espace fine insécable pour les milliers)."""
    x = 0.0 if round(x, dec) == 0 else x  # évite « -0,0 »
    s = f"{x:,.{dec}f}".replace(",", " ").replace(".", ",")
    return s


def pct(x, dec=0):
    return f"{nb(100 * x, dec)} %"


# ------------------------------------------------------------------ fichiers de données
def write_tables(plots, farmers, anomalies, deliveries, recon, kpis, by_provider, by_coop, by_check, recall):
    C.OUT.mkdir(parents=True, exist_ok=True)
    C.POWERBI.mkdir(parents=True, exist_ok=True)
    enc = "utf-8-sig"  # s'ouvre correctement dans Excel

    anomalies.to_csv(C.OUT / "anomalies.csv", index=False, encoding=enc)
    corr = C.OUT / "corrections_par_prestataire"
    corr.mkdir(exist_ok=True)
    cols = ["severity", "label", "detail", "entity_id", "farmer_id", "village", "coop_id"]
    for prov, grp in anomalies[anomalies.entity_type.eq("plot")].groupby("provider"):
        grp[cols].to_csv(corr / f"corrections_{prov.replace(' ', '_')}.csv", index=False, encoding=enc)

    plots.drop(columns="geometry").to_csv(C.POWERBI / "dim_parcelles.csv", index=False, encoding=enc)
    farmers.to_csv(C.POWERBI / "dim_planteurs.csv", index=False, encoding=enc)
    anomalies.to_csv(C.POWERBI / "fait_anomalies.csv", index=False, encoding=enc)
    deliveries.to_csv(C.POWERBI / "fait_livraisons.csv", index=False, encoding=enc)
    recon.to_csv(C.POWERBI / "rapprochement_sap.csv", index=False, encoding=enc)
    by_provider.to_csv(C.POWERBI / "kpi_prestataires.csv", index=False, encoding=enc)
    by_coop.to_csv(C.POWERBI / "kpi_cooperatives.csv", index=False, encoding=enc)
    by_check.to_csv(C.POWERBI / "kpi_controles.csv", index=False, encoding=enc)
    recall.to_csv(C.OUT / "evaluation_detection.csv", index=False, encoding=enc)
    with open(C.OUT / "kpis.json", "w", encoding="utf-8") as fh:
        json.dump(kpis, fh, ensure_ascii=False, indent=2)

    # GeoJSON de géolocalisation pour la déclaration de diligence raisonnée (parcelles conformes)
    ok = plots[plots.status.eq("Conforme") & plots.farmer_id.isin(farmers.farmer_id)]
    ok = ok.merge(farmers[["farmer_id", "full_name", "village"]], on="farmer_id")
    dds = gpd.GeoDataFrame({
        "ProducerName": ok.full_name, "ProducerCountry": "CM", "ProductionPlace": ok.village,
        "Area": ok.reliable_area_ha.round(4), "PlotId": ok.plot_id,
    }, geometry=ok.geometry, crs=C.CRS_GPS)
    dds.to_file(C.OUT / "eudr_geolocalisation_parcelles_conformes.geojson", driver="GeoJSON",
                COORDINATE_PRECISION=7)
    plots.to_file(C.OUT / "parcelles_controlees.geojson", driver="GeoJSON")


# ------------------------------------------------------------------ carte interactive
def build_map(plots, protected, alerts, villages):
    m = folium.Map(location=[4.2, 11.0], zoom_start=7, tiles=None, control_scale=True)
    folium.TileLayer("OpenStreetMap", name="Plan (OpenStreetMap)").add_to(m)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Imagerie © Esri", name="Satellite (Esri)", show=False).add_to(m)

    folium.GeoJson(protected, name="Aires protégées (fictives)",
                   style_function=lambda f: {"color": PROTECTED, "weight": 1.5, "fillColor": PROTECTED,
                                             "fillOpacity": 0.12, "dashArray": "6 4"},
                   tooltip=folium.GeoJsonTooltip(["name"], aliases=["Aire protégée"])).add_to(m)
    folium.GeoJson(alerts, name="Alertes déforestation > 2020 (fictives)",
                   style_function=lambda f: {"color": "#dc3c3d", "weight": 1, "fillColor": "#dc3c3d",
                                             "fillOpacity": 0.35},
                   tooltip=folium.GeoJsonTooltip(["alert_id", "detection_date"],
                                                 aliases=["Alerte", "Détectée le"])).add_to(m)

    p = plots.copy()
    p["surface"] = p.apply(lambda r: f"{r.declared_area_ha:.2f} ha déclarés"
                           + (f" / {r.measured_area_ha:.2f} ha mesurés" if r.capture_type == "polygon" else ""),
                           axis=1)
    p["anomalies"] = p.anomalies.replace("", "—")
    p["statut"] = p.status.map(lambda s: f"{STATUS_ICON[s]} {s}")
    fields = ["plot_id", "farmer_id", "provider", "capture_type", "surface", "statut", "anomalies"]
    aliases = ["Parcelle", "Planteur", "Prestataire", "Relevé", "Surface", "Statut", "Anomalies"]
    for status in STATUS_PLOT:
        sub = p[p.status.eq(status)]
        fg = folium.FeatureGroup(name=f"{STATUS_ICON[status]} Parcelles : {status} ({len(sub)})")
        style = (lambda c: (lambda f: {"color": "#ffffff", "weight": 1, "fillColor": c, "fillOpacity": 0.75}))(
            STATUS_COLOR[status])
        polys = sub[sub.capture_type.eq("polygon")]
        if len(polys):
            folium.GeoJson(polys[fields + ["geometry"]], style_function=style,
                           tooltip=folium.GeoJsonTooltip(fields, aliases)).add_to(fg)
        centers = gpd.GeoDataFrame(sub[fields], geometry=gpd.points_from_xy(sub.lon, sub.lat), crs=C.CRS_GPS)
        folium.GeoJson(centers, marker=folium.CircleMarker(radius=4, fill=True, fill_opacity=1, weight=1.5),
                       style_function=(lambda c: (lambda f: {"color": "#ffffff", "fillColor": c}))(STATUS_COLOR[status]),
                       tooltip=folium.GeoJsonTooltip(fields, aliases)).add_to(fg)
        fg.add_to(m)

    for v in villages.itertuples():
        folium.CircleMarker([v.lat, v.lon], radius=6, color="#191919", weight=2, fill=True, fill_color="#ffffff",
                            fill_opacity=1, tooltip=f"{v.village} · {v.coop_id} · {v.provider}").add_to(m)

    legend = """
    <div style="position:fixed;bottom:24px;left:12px;z-index:9999;background:#fff;padding:10px 12px;
         border-radius:8px;box-shadow:0 1px 4px rgba(0,0,0,.25);font:13px system-ui,'Segoe UI',sans-serif;color:#191919">
      <b>Statut des parcelles</b><br>
      <span style="display:inline-block;width:11px;height:11px;border-radius:50%;background:#0aac23"></span> ✓ Conforme<br>
      <span style="display:inline-block;width:11px;height:11px;border-radius:50%;background:#fbb315"></span> ! À corriger<br>
      <span style="display:inline-block;width:11px;height:11px;border-radius:50%;background:#dc3c3d"></span> ✕ À risque (EUDR)<br>
      <span style="display:inline-block;width:11px;height:11px;background:rgba(220,60,61,.35);border:1px solid #dc3c3d"></span> Alerte déforestation<br>
      <span style="display:inline-block;width:11px;height:11px;background:rgba(0,138,23,.12);border:1px dashed #008a17"></span> Aire protégée<br>
      <span style="color:#666">Données fictives</span>
    </div>"""
    m.get_root().html.add_child(folium.Element(legend))
    folium.LayerControl(collapsed=False).add_to(m)
    minx, miny, maxx, maxy = plots[plots.status.ne("x")].total_bounds
    m.fit_bounds([[miny, minx], [maxy, maxx]])
    m.save(C.OUT / "carte_parcelles.html")


# ------------------------------------------------------------------ tableau de bord
def _hbar_rows(items, vmax, fmt, tip):
    rows = []
    for label, value, extra in items:
        w = 0 if vmax == 0 else 100 * value / vmax
        rows.append(f"""<div class="hrow" data-tip="{html.escape(tip(label, value, extra))}">
          <div class="hlabel">{html.escape(label)}</div>
          <div class="htrack"><div class="hbar" style="width:{w:.1f}%"></div><span class="hval">{fmt(value)}</span></div>
        </div>""")
    return "".join(rows)


def _stacked_rows(df, statuses, label_col):
    rows = []
    for _, r in df.iterrows():
        total = sum(r[s] for s in statuses)
        segs = "".join(
            f'<div class="seg" style="flex:{r[s]};background:{STATUS_COLOR[s]}" '
            f'data-tip="{html.escape(r[label_col])} · {STATUS_ICON[s]} {s} : {r[s]} planteurs ({pct(r[s] / total)})"></div>'
            for s in statuses if r[s] > 0)
        rows.append(f"""<div class="hrow"><div class="hlabel">{html.escape(r[label_col])}</div>
          <div class="stack">{segs}</div><span class="sval">{pct(r[statuses[0]] / total)} prêts</span></div>""")
    return "".join(rows)


def build_dashboard(kpis, plots, by_provider, by_coop, by_check, recon, anomalies, recall):
    k = kpis
    counts = plots.status.value_counts()
    total = int(counts.sum())
    seg = "".join(
        f'<div class="tseg" style="flex:{counts.get(s, 0)};background:{STATUS_COLOR[s]};'
        f'color:{STATUS_INK.get(STATUS_COLOR[s], "#ffffff")}" '
        f'data-tip="{STATUS_ICON[s]} {s} : {counts.get(s, 0)} parcelles ({pct(counts.get(s, 0) / total)})">'
        f'{pct(counts.get(s, 0) / total) if counts.get(s, 0) / total > 0.06 else ""}</div>'
        for s in STATUS_PLOT)
    seg_legend = "".join(f'<span class="lg"><i style="background:{STATUS_COLOR[s]}"></i>{STATUS_ICON[s]} {s} '
                         f'({nb(counts.get(s, 0))})</span>' for s in STATUS_PLOT)

    prov = by_provider.sort_values("anomalies_per_100_plots", ascending=False)
    worst, nxt = prov.iloc[0], prov.iloc[1]
    prov_note = (f"{worst.provider} a {nb(worst.anomalies_per_100_plots / nxt.anomalies_per_100_plots, 1)} fois plus "
                 f"d'anomalies que {nxt.provider} : c'est là qu'il faut cibler la formation des enquêteurs.")
    prov_rows = _hbar_rows([(r.provider, r.anomalies_per_100_plots, r) for r in prov.itertuples()],
                           prov.anomalies_per_100_plots.max(), lambda v: nb(v, 1),
                           lambda l, v, r: f"{l} : {nb(v, 1)} anomalies bloquantes pour 100 parcelles · "
                                           f"{r.plots} parcelles · {pct(r.compliant)} conformes · "
                                           f"problème principal : {r.main_issue}")
    prov_table = "".join(f"<tr><td>{r.provider}</td><td class=n>{r.plots}</td><td class=n>{pct(r.compliant)}</td>"
                         f"<td class=n>{nb(r.anomalies_per_100_plots, 1)}</td><td>{html.escape(r.main_issue)}</td></tr>"
                         for r in prov.itertuples())

    coop = by_coop.sort_values("ready", ascending=False).assign(name=lambda d: d.coop_id)
    coop_rows = _stacked_rows(coop, STATUS_FARMER, "name")
    coop_legend = "".join(f'<span class="lg"><i style="background:{STATUS_COLOR[s]}"></i>{STATUS_ICON[s]} {s}</span>'
                          for s in STATUS_FARMER)

    chk = by_check.head(10)
    chk_rows = _hbar_rows([(r.label, r.n, r) for r in chk.itertuples()], chk.n.max(), lambda v: nb(v),
                          lambda l, v, r: f"{l} : {v} anomalies · gravité {r.severity} · {r.family}")

    rec = recon.sort_values("gap_pct", key=lambda s: s.abs().fillna(9), ascending=False)
    rec_rows = "".join(
        f"<tr class='{'flag' if (pd.isna(r.gap_pct) or abs(r.gap_pct) > C.SAP_GAP_TOLERANCE) else ''}'>"
        f"<td>{r.coop_id}</td><td class=n>{nb(r.sap_received_kg / 1000, 1)}</td>"
        f"<td class=n>{nb(r.traced_kg / 1000, 1)}</td><td class=n>{nb(r.gap_kg / 1000, 1)}</td>"
        f"<td class=n>{'—' if pd.isna(r.gap_pct) else nb(100 * r.gap_pct, 1) + chr(160) + '%'}</td>"
        f"<td>{'✕ fournisseur non rattaché' if pd.isna(r.gap_pct) else ('! écart à expliquer' if abs(r.gap_pct) > C.SAP_GAP_TOLERANCE else '✓ cohérent')}</td></tr>"
        for r in rec.itertuples())

    crit = anomalies[anomalies.severity.eq("critique")].head(14)
    crit_rows = "".join(f"<tr><td>{SEVERITY_ICON[r.severity]} {html.escape(r.label)}</td><td>{r.entity_id}</td>"
                        f"<td>{html.escape(str(r.detail))}</td><td>{r.provider if isinstance(r.provider, str) else '—'}</td></tr>"
                        for r in crit.itertuples())

    det = int(recall.detected.sum())
    inj = int(recall.injected.sum())

    tiles = [
        ("Couverture cartographique", pct(k["mapping_coverage"]), "planteurs ayant au moins une parcelle relevée"),
        ("Polygones valides au 1er passage", pct(k["polygon_first_pass_valid"]), "sans erreur de géométrie ni de GPS"),
        ("Complétude du recensement", pct(k["census_completeness"]), "fiches sans champ obligatoire manquant"),
        ("Planteurs prêts EUDR", pct(k["farmers_ready"]), f"sur {nb(k['farmers'])} planteurs recensés"),
        ("Volume bloqué (risque EUDR)", f"{nb(k['at_risk_t'], 1)} t", "parcelles en aire protégée ou déboisées"),
        ("Volume reçu non tracé", f"{nb(k['untraced_t'], 1)} t", "écart SAP / traçabilité"),
    ]
    tiles_html = "".join(f'<div class="tile"><div class="tl">{a}</div><div class="tv">{b}</div><div class="ts">{c}</div></div>'
                         for a, b, c in tiles)

    page = TEMPLATE
    for key, val in {
        "HERO": pct(k["compliant_share_of_received"]),
        "HERO_SUB": f"{nb(k['compliant_t'], 1)} t sur {nb(k['sap_received_t'], 1)} t reçues dans SAP proviennent "
                    f"de planteurs dont toutes les parcelles sont conformes",
        "PROV_NOTE": prov_note, "TILES": tiles_html, "SEG": seg, "SEG_LEGEND": seg_legend, "PROV_ROWS": prov_rows, "PROV_TABLE": prov_table,
        "COOP_ROWS": coop_rows, "COOP_LEGEND": coop_legend, "CHK_ROWS": chk_rows, "REC_ROWS": rec_rows,
        "CRIT_ROWS": crit_rows, "NPLOTS": nb(k["plots"]), "NFARMERS": nb(k["farmers"]),
        "NANOM": nb(k["anomalies"]), "DET": str(det), "INJ": str(inj),
    }.items():
        page = page.replace("{{" + key + "}}", val)
    (C.OUT / "tableau_de_bord.html").write_text(page, encoding="utf-8")


TEMPLATE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Traçabilité cacao · contrôle qualité EUDR</title>
<style>
.viz-root{color-scheme:light;--surface-1:#ffffff;--page:#f9f9f9;--text-primary:#191919;--text-secondary:#666666;
 --grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,.10);--series-1:#257de0;--track:#f1f3f6}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface-1:#191919;
 --page:#0b0b0b;--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;
 --border:rgba(255,255,255,.10);--series-1:#338ced;--track:#232323}}
*{box-sizing:border-box}
body{margin:0}
.viz-root{background:var(--page);color:var(--text-primary);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;
 min-height:100vh;padding:28px clamp(14px,4vw,48px) 40px}
h1{font-size:24px;margin:0 0 4px;font-weight:650}
.sub{color:var(--text-secondary);margin:0 0 22px}
.grid{display:grid;gap:16px;grid-template-columns:repeat(12,1fr)}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:18px 20px}
.c12{grid-column:span 12}.c8{grid-column:span 8}.c6{grid-column:span 6}.c4{grid-column:span 4}
@media (max-width:980px){.c8,.c6,.c4{grid-column:span 12}}
h2{font-size:15px;margin:0 0 2px;font-weight:650}
.note{color:var(--text-secondary);font-size:12.5px;margin:0 0 14px}
.hero{font-size:56px;font-weight:650;line-height:1.05;margin:6px 0 6px}
.tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
@media (max-width:700px){.tiles{grid-template-columns:repeat(2,1fr)}}
.tile{border:1px solid var(--border);border-radius:10px;padding:12px 14px}
.tl{font-size:12.5px;color:var(--text-secondary)}.tv{font-size:24px;font-weight:650;margin:2px 0}
.ts{font-size:11.5px;color:var(--text-secondary)}
.tbar{display:flex;gap:2px;height:28px;margin:10px 0 8px}
.tseg{border-radius:4px;display:flex;align-items:center;padding-left:8px;font-size:12px;font-weight:600;white-space:nowrap;overflow:visible}
.lg{display:inline-flex;align-items:center;gap:6px;margin-right:14px;font-size:12.5px;color:var(--text-secondary)}
.lg i{display:inline-block;width:10px;height:10px;border-radius:3px}
.hrow{display:grid;grid-template-columns:minmax(120px,34%) 1fr auto;align-items:center;gap:10px;padding:5px 0}
.hlabel{font-size:12.5px;color:var(--text-primary);overflow:hidden;text-overflow:ellipsis}
.htrack{position:relative;display:flex;align-items:center;gap:8px;grid-column:span 2;border-left:1px solid var(--axis);min-height:22px}
.hbar{height:16px;max-height:24px;background:var(--series-1);border-radius:0 4px 4px 0}
.hval{font-size:12.5px;color:var(--text-primary);font-variant-numeric:tabular-nums}
.stack{display:flex;gap:2px;height:16px}
.stack .seg:first-child{border-radius:0}.stack .seg:last-child{border-radius:0 4px 4px 0}
.sval{font-size:12.5px;color:var(--text-secondary);font-variant-numeric:tabular-nums;white-space:nowrap}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th{text-align:left;color:var(--text-secondary);font-weight:600;border-bottom:1px solid var(--axis);padding:6px 8px}
td{border-bottom:1px solid var(--grid);padding:6px 8px;vertical-align:top}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
tr.flag td:first-child{font-weight:650}
iframe{width:100%;height:560px;border:0;border-radius:10px}
.tip{position:fixed;pointer-events:none;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--border);
 box-shadow:0 4px 14px rgba(0,0,0,.15);border-radius:8px;padding:7px 10px;font-size:12.5px;max-width:340px;display:none;z-index:10}
[data-tip]{cursor:default}
.hrow[data-tip]:hover .hbar,.seg:hover,.tseg:hover{filter:brightness(1.1)}
footer{color:var(--text-secondary);font-size:12.5px;margin-top:20px}
a{color:var(--series-1)}
</style></head>
<body><div class="viz-root">
<h1>Traçabilité cacao · contrôle qualité des données EUDR</h1>
<p class="sub">Données entièrement fictives · Cameroun, campagne 2025/2026 · {{NFARMERS}} planteurs, {{NPLOTS}} parcelles,
6 coopératives, 3 prestataires de cartographie · {{NANOM}} anomalies détectées</p>
<div class="grid">
 <div class="card c4"><h2>Volume prêt pour la déclaration EUDR</h2>
  <div class="hero">{{HERO}}</div><p class="note">{{HERO_SUB}}</p></div>
 <div class="card c8"><div class="tiles">{{TILES}}</div></div>

 <div class="card c12"><h2>Statut des parcelles</h2>
  <p class="note">Conforme : aucune anomalie bloquante · À corriger : erreur de données à reprendre sur le terrain ·
  À risque : chevauche une aire protégée ou une zone déboisée après le 31/12/2020</p>
  <div class="tbar" role="img" aria-label="Répartition des parcelles par statut">{{SEG}}</div><div>{{SEG_LEGEND}}</div></div>

 <div class="card c6"><h2>Anomalies bloquantes pour 100 parcelles, par prestataire</h2>
  <p class="note">{{PROV_NOTE}}</p>
  {{PROV_ROWS}}
  <table style="margin-top:12px"><tr><th>Prestataire</th><th class=n>Parcelles</th><th class=n>Conformes</th>
  <th class=n>Pour 100</th><th>Problème principal</th></tr>{{PROV_TABLE}}</table></div>

 <div class="card c6"><h2>Statut des planteurs par coopérative</h2>
  <p class="note">Part des planteurs dont toutes les parcelles et la fiche de recensement sont conformes.</p>
  {{COOP_ROWS}}<div style="margin-top:10px">{{COOP_LEGEND}}</div></div>

 <div class="card c6"><h2>Les 10 contrôles les plus fréquents</h2><p class="note">Nombre d'anomalies par type.</p>
  {{CHK_ROWS}}</div>

 <div class="card c6"><h2>Rapprochement SAP (entrées de marchandises) / traçabilité</h2>
  <p class="note">Tonnes reçues (MSEG, mouvement 101) comparées aux livraisons tracées, par coopérative (code SORTL de LFA1).
  Tolérance : ±2 %.</p>
  <table><tr><th>Coopérative</th><th class=n>Reçu SAP (t)</th><th class=n>Tracé (t)</th><th class=n>Écart (t)</th>
  <th class=n>Écart</th><th>Diagnostic</th></tr>{{REC_ROWS}}</table></div>

 <div class="card c12"><h2>Carte des parcelles</h2>
  <p class="note">Survolez une parcelle pour voir ses anomalies. Couches activables : statuts, aires protégées, alertes, satellite.</p>
  <iframe src="carte_parcelles.html" title="Carte interactive des parcelles"></iframe></div>

 <div class="card c12"><h2>Anomalies critiques à traiter en priorité</h2>
  <p class="note">Extrait ; la liste complète et les listes de corrections par prestataire sont exportées en CSV.</p>
  <table><tr><th>Contrôle</th><th>Entité</th><th>Détail</th><th>Prestataire</th></tr>{{CRIT_ROWS}}</table></div>
</div>
<footer>Fiabilité des contrôles mesurée sur des erreurs injectées volontairement : {{DET}} détectées sur {{INJ}}, aucun
faux positif. Projet de démonstration : Akono Zengue Lauren Axel · Python (pandas, GeoPandas, Shapely), Folium.</footer>
<div class="tip" id="tip"></div>
</div>
<script>
const tip=document.getElementById('tip');
document.addEventListener('mousemove',e=>{const t=e.target.closest('[data-tip]');
 if(!t){tip.style.display='none';return}
 tip.textContent=t.dataset.tip;tip.style.display='block';
 const x=Math.min(e.clientX+14,innerWidth-tip.offsetWidth-8),y=Math.min(e.clientY+14,innerHeight-tip.offsetHeight-8);
 tip.style.left=x+'px';tip.style.top=y+'px';});
</script>
</body></html>"""


# ------------------------------------------------------------------ figures statiques (README)
def _draw_context(ax, plots, protected, alerts, bounds):
    minx, miny, maxx, maxy = bounds
    prot, alr = protected.cx[minx:maxx, miny:maxy], alerts.cx[minx:maxx, miny:maxy]
    if len(prot):
        prot.plot(ax=ax, facecolor=PROTECTED, alpha=0.12, edgecolor=PROTECTED, linestyle="--", linewidth=1)
    if len(alr):
        alr.plot(ax=ax, facecolor="#dc3c3d", alpha=0.35, edgecolor="#dc3c3d", linewidth=0.8)
    sub = plots.cx[minx:maxx, miny:maxy]
    for s in STATUS_PLOT:
        part = sub[sub.status.eq(s)]
        poly = part[part.capture_type.eq("polygon")]
        if len(poly):
            poly.plot(ax=ax, facecolor=STATUS_COLOR[s], edgecolor="white", linewidth=0.8, alpha=0.85)
        pts = part[part.capture_type.eq("point")]
        if len(pts):
            ax.scatter(pts.lon, pts.lat, s=22, color=STATUS_COLOR[s], edgecolor="white", linewidth=1, zorder=3)
    ax.set_xlim(minx, maxx)
    ax.set_ylim(miny, maxy)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlabel("")
    ax.set_ylabel("")
    for sp in ax.spines.values():
        sp.set_color("#c2c2c2")


def build_figures(plots, protected, alerts, villages, anomalies, kobo):
    C.DOCS.mkdir(exist_ok=True)
    plt.rcParams.update({"font.family": ["Segoe UI", "Segoe UI Symbol", "DejaVu Sans"], "font.size": 10, "axes.titlesize": 11})

    # 1. Vue d'un village
    v = villages.set_index("village").loc["Kumba"]
    d = 0.075
    fig, ax = plt.subplots(figsize=(8, 7.2), dpi=150)
    _draw_context(ax, plots, protected, alerts, (v.lon - d, v.lat - d, v.lon + d, v.lat + d))
    ax.scatter([v.lon], [v.lat], s=60, color="white", edgecolor="#191919", linewidth=1.5, zorder=4)
    ax.annotate("Kumba", (v.lon, v.lat), xytext=(6, 6), textcoords="offset points", fontsize=10, color="#191919")
    handles = [plt.Line2D([], [], marker="o", ls="", color=STATUS_COLOR[s], markersize=8, label=f"{STATUS_ICON[s]} {s}")
               for s in STATUS_PLOT]
    handles += [matplotlib.patches.Patch(facecolor="#dc3c3d", alpha=0.35, edgecolor="#dc3c3d",
                                         label="Alerte déforestation > 2020"),
                matplotlib.patches.Patch(facecolor=PROTECTED, alpha=0.12, edgecolor=PROTECTED, ls="--",
                                         label="Aire protégée")]
    ax.legend(handles=handles, loc="lower left", frameon=True, fontsize=9)
    ax.set_title("Parcelles autour de Kumba (prestataire C) : statut après contrôle · données fictives",
                 loc="left", color="#191919")
    fig.tight_layout()
    fig.savefig(C.DOCS / "carte_kumba.png")
    plt.close(fig)

    # 2. Exemples d'anomalies
    cases = [("self_intersection", "Polygone auto-intersecté"), ("overlap_other_farmer", "Chevauchement entre planteurs"),
             ("forest_loss", "Parcelle sur une zone déboisée après 2020"), ("protected_area", "Parcelle dans une aire protégée")]
    fig, axes = plt.subplots(1, 4, figsize=(14, 4), dpi=150)
    for ax, (check, title) in zip(axes, cases):
        ids = anomalies.loc[anomalies.check.eq(check), "entity_id"]
        target = plots[plots.plot_id.isin(ids) & plots.capture_type.eq("polygon")].iloc[0]
        b = target.geometry.bounds
        pad = max(b[2] - b[0], b[3] - b[1]) * {"protected_area": 2.5, "forest_loss": 3.0}.get(check, 1.2)
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        _draw_context(ax, plots, protected, alerts, (cx - pad, cy - pad, cx + pad, cy + pad))
        if check == "self_intersection":
            raw = kobo.loc[kobo.plot_id.eq(target.plot_id), "geoshape"].item()
            ring = parse_geoshape(raw).ring_lonlat()
            ax.plot([x for x, _ in ring], [y for _, y in ring], color="#191919", linewidth=1.2, marker="o", markersize=3)
        ax.set_title(title, loc="left", fontsize=10, color="#191919")
        ax.text(0.02, 0.02, target.plot_id, transform=ax.transAxes, fontsize=8, color="#666666")
    fig.tight_layout()
    fig.savefig(C.DOCS / "exemples_anomalies.png")
    plt.close(fig)
