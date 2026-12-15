"""Point d'entrée : génère (si besoin) les données fictives, contrôle, calcule les KPI et produit les sorties.

    python run_pipeline.py            # utilise les données existantes
    python run_pipeline.py --regen    # régénère le jeu de données fictif
"""
import sys
import time

from traceqa import config as C
from traceqa.checks import load_inputs, run_all_checks
from traceqa.evaluate import evaluate
from traceqa.generate import generate
from traceqa.kpis import assign_statuses, compute_kpis
from traceqa.reports import build_dashboard, build_figures, build_map, write_tables


def main():
    t0 = time.time()
    if "--regen" in sys.argv or not (C.RAW / "plots_kobo_export.csv").exists():
        print("Génération du jeu de données fictif :", generate())

    data = load_inputs()
    plots, anomalies, recon = run_all_checks(data)
    plots, farmers = assign_statuses(plots, anomalies, data["farmers"])
    known = plots[plots.farmer_id.isin(farmers.farmer_id)]
    kpis, by_provider, by_coop, by_check = compute_kpis(plots, farmers, anomalies, data["deliveries"], recon)
    recall, false_pos = evaluate(anomalies)

    write_tables(plots, farmers, anomalies, data["deliveries"], recon, kpis, by_provider, by_coop, by_check, recall)
    build_map(known, data["protected"], data["alerts"], data["villages"])
    build_dashboard(kpis, known, by_provider, by_coop, by_check, recon, anomalies, recall)
    build_figures(known, data["protected"], data["alerts"], data["villages"], anomalies, data["kobo"])

    print(f"{kpis['plots']} parcelles, {kpis['farmers']} planteurs, {kpis['anomalies']} anomalies "
          f"({kpis['anomalies_critical']} critiques, {kpis['anomalies_major']} majeures, {kpis['anomalies_minor']} mineures)")
    print(f"Parcelles conformes : {kpis['plots_compliant']:.1%} · planteurs prêts EUDR : {kpis['farmers_ready']:.1%}")
    print(f"Volume reçu (SAP) prêt pour l'EUDR : {kpis['compliant_share_of_received']:.1%} "
          f"({kpis['compliant_t']:,.1f} t / {kpis['sap_received_t']:,.1f} t)")
    print(f"Détection : {recall.detected.sum()}/{recall.injected.sum()} erreurs injectées, "
          f"{len(false_pos)} faux positif(s)")
    print(f"Sorties dans {C.OUT} ({time.time() - t0:.1f} s)")


if __name__ == "__main__":
    main()
