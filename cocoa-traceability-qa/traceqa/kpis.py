"""Statuts EUDR (parcelle, planteur) et indicateurs de pilotage."""
import numpy as np
import pandas as pd

BLOCKING = ["critique", "majeure"]
STATUS_PLOT = ["Conforme", "À corriger", "À risque"]
STATUS_FARMER = ["Prêt EUDR", "À corriger", "Bloqué (risque EUDR)"]


def assign_statuses(plots, anomalies, farmers):
    a_plot = anomalies[anomalies.entity_type.eq("plot")]
    risk = set(a_plot.loc[a_plot.family.eq("Risque EUDR"), "entity_id"])
    blocking = set(a_plot.loc[a_plot.severity.isin(BLOCKING), "entity_id"])
    plots = plots.copy()
    plots["status"] = np.select([plots.plot_id.isin(risk), plots.plot_id.isin(blocking)],
                                ["À risque", "À corriger"], "Conforme")
    labels = a_plot.groupby("entity_id").label.agg(" | ".join)
    plots["anomalies"] = plots.plot_id.map(labels).fillna("")
    plots["n_anomalies"] = plots.plot_id.map(a_plot.groupby("entity_id").size()).fillna(0).astype(int)

    a_farm = anomalies[anomalies.entity_type.eq("farmer")]
    farmer_blocking = set(a_farm.loc[a_farm.severity.isin(BLOCKING), "entity_id"])
    by_farmer = plots.groupby("farmer_id").status
    any_risk = by_farmer.agg(lambda s: s.eq("À risque").any())
    all_ok = by_farmer.agg(lambda s: s.eq("Conforme").all())
    farmers = farmers.copy()
    farmers["n_plots"] = farmers.farmer_id.map(plots.groupby("farmer_id").size()).fillna(0).astype(int)
    ready = farmers.farmer_id.map(all_ok).fillna(False).astype(bool) & ~farmers.farmer_id.isin(farmer_blocking)
    farmers["status"] = np.select([farmers.farmer_id.map(any_risk).fillna(False).astype(bool), ready],
                                  ["Bloqué (risque EUDR)", "Prêt EUDR"], "À corriger")
    return plots, farmers


def compute_kpis(plots, farmers, anomalies, deliveries, recon):
    known = plots[plots.farmer_id.isin(farmers.farmer_id)]
    polys = known[known.capture_type.eq("polygon")]
    geo = anomalies[anomalies.entity_type.eq("plot") & anomalies.family.isin(["Géométrie", "Géolocalisation"])
                    & anomalies.severity.isin(BLOCKING) & ~anomalies.check.eq("area_mismatch")]
    kg_by_status = deliveries.merge(farmers[["farmer_id", "status"]], on="farmer_id").groupby("status").weight_kg.sum()
    sap_total = recon.sap_received_kg.sum()
    untraced = recon.gap_kg.clip(lower=0).sum()
    compliant = kg_by_status.get("Prêt EUDR", 0.0)

    k = {
        "farmers": len(farmers),
        "plots": len(known),
        "mapped_area_ha": float(known.reliable_area_ha.sum()),
        "mapping_coverage": float(farmers.n_plots.gt(0).mean()),
        "polygon_first_pass_valid": float(1 - polys.plot_id.isin(geo.entity_id).mean()),
        "census_completeness": float(1 - farmers.farmer_id.isin(
            anomalies.loc[anomalies.check.eq("missing_fields"), "entity_id"]).mean()),
        "plots_compliant": float(known.status.eq("Conforme").mean()),
        "farmers_ready": float(farmers.status.eq("Prêt EUDR").mean()),
        "sap_received_t": sap_total / 1000,
        "traced_t": deliveries.weight_kg.sum() / 1000,
        "compliant_t": compliant / 1000,
        "compliant_share_of_received": compliant / sap_total,
        "at_risk_t": kg_by_status.get("Bloqué (risque EUDR)", 0.0) / 1000,
        "to_fix_t": kg_by_status.get("À corriger", 0.0) / 1000,
        "untraced_t": untraced / 1000,
        "anomalies": len(anomalies),
        "anomalies_critical": int(anomalies.severity.eq("critique").sum()),
        "anomalies_major": int(anomalies.severity.eq("majeure").sum()),
        "anomalies_minor": int(anomalies.severity.eq("mineure").sum()),
    }

    plot_blocking = anomalies[anomalies.entity_type.eq("plot") & anomalies.severity.isin(BLOCKING)]
    by_provider = known.groupby("provider").agg(plots=("plot_id", "size"),
                                                compliant=("status", lambda s: s.eq("Conforme").mean()))
    by_provider["blocking_anomalies"] = plot_blocking.groupby("provider").size()
    by_provider["anomalies_per_100_plots"] = 100 * by_provider.blocking_anomalies / by_provider.plots
    top = plot_blocking.groupby(["provider", "label"]).size().reset_index(name="n")
    top = top.sort_values("n", ascending=False).drop_duplicates("provider").set_index("provider")
    by_provider["main_issue"] = top.label
    by_provider = by_provider.reset_index()

    by_coop = farmers.groupby("coop_id").agg(farmers=("farmer_id", "size"),
                                             ready=("status", lambda s: s.eq("Prêt EUDR").mean()))
    status_counts = pd.crosstab(farmers.coop_id, farmers.status).reindex(columns=STATUS_FARMER, fill_value=0)
    by_coop = by_coop.join(status_counts).join(recon.set_index("coop_id")).reset_index()

    by_check = (anomalies.groupby(["check", "label", "severity", "family"]).size()
                .reset_index(name="n").sort_values("n", ascending=False))
    return k, by_provider, by_coop, by_check
