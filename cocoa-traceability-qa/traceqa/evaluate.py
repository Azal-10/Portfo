"""Mesure la fiabilité des contrôles en comparant les anomalies détectées aux erreurs injectées."""
import pandas as pd

from . import config as C


def evaluate(anomalies):
    truth = pd.read_csv(C.RAW / "_injected_errors.csv")
    primary = truth[~truth.error_type.str.endswith("_partner")]
    found = set(zip(anomalies.entity_type, anomalies.entity_id, anomalies.check))
    primary = primary.assign(detected=[(t, i, e) in found for t, i, e in primary.itertuples(index=False)])

    recall = (primary.groupby("error_type").detected.agg(injected="size", detected="sum")
              .assign(recall=lambda d: d.detected / d.injected).reset_index())

    involved = set(zip(truth.entity_type, truth.entity_id))
    flagged = anomalies[["entity_type", "entity_id", "check"]].drop_duplicates()
    false_pos = flagged[[(t, i) not in involved for t, i in zip(flagged.entity_type, flagged.entity_id)]]
    return recall, false_pos


if __name__ == "__main__":
    from .checks import load_inputs, run_all_checks

    _, anomalies, _ = run_all_checks(load_inputs())
    recall, fp = evaluate(anomalies)
    print(recall.to_string(index=False))
    print(f"\nRappel global : {recall.detected.sum()}/{recall.injected.sum()}")
    print(f"Faux positifs (entités saines signalées) : {len(fp)}")
    if len(fp):
        print(fp.merge(anomalies, on=["entity_type", "entity_id", "check"])[["entity_id", "check", "detail"]].to_string())
