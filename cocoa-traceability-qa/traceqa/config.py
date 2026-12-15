"""Paramètres du pipeline : chemins, seuils de contrôle et règles EUDR."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
REF = ROOT / "data" / "reference"
OUT = ROOT / "outputs"
POWERBI = OUT / "powerbi"
DOCS = ROOT / "docs"

# Système de coordonnées
CRS_GPS = "EPSG:4326"          # WGS84, degrés décimaux (format GPS / EUDR)
CRS_AREA = "EPSG:6933"         # projection à surfaces égales, pour les hectares et les chevauchements

# Règles EUDR (règlement UE 2023/1115)
EUDR_CUTOFF = "2020-12-31"     # aucune déforestation après cette date
POLYGON_REQUIRED_HA = 4.0      # au-delà de 4 ha, un polygone est obligatoire
MIN_DECIMALS = 6               # précision minimale attendue des coordonnées

# Seuils de contrôle qualité (hypothèses de travail, à calibrer avec le métier)
CAMEROON_BBOX = (8.4, 1.6, 16.2, 13.1)   # lon_min, lat_min, lon_max, lat_max
MAX_DIST_VILLAGE_KM = 15       # distance maximale plausible entre une parcelle et son village
MAX_GPS_ACCURACY_M = 10        # précision GPS annoncée par l'appareil
MIN_DISTINCT_VERTICES = 4      # en dessous, le contour n'a probablement pas été parcouru
AREA_TOLERANCE = 0.30          # écart toléré entre surface déclarée et surface mesurée
OVERLAP_MIN_SHARE = 0.05       # part de la plus petite parcelle au-delà de laquelle on signale un chevauchement
DUPLICATE_IOU = 0.90           # au-delà, deux parcelles sont considérées comme des doublons
MAX_YIELD_KG_HA = 1000         # rendement annuel maximal plausible (cacao, petite exploitation)
SAP_GAP_TOLERANCE = 0.02       # écart toléré entre volumes reçus (SAP) et volumes tracés
CENSUS_YEAR = 2025
MIN_FARMER_AGE = 18

SEVERITY_ORDER = {"critique": 0, "majeure": 1, "mineure": 2}

# Libellé, gravité et famille de chaque contrôle
CHECKS = {
    # Géolocalisation
    "outside_cameroon":      ("Coordonnées hors du Cameroun", "critique", "Géolocalisation"),
    "swapped_latlon":        ("Latitude et longitude inversées", "critique", "Géolocalisation"),
    "far_from_village":      ("Parcelle trop loin du village déclaré", "majeure", "Géolocalisation"),
    "low_precision":         ("Moins de 6 décimales (exigence EUDR)", "majeure", "Géolocalisation"),
    "low_accuracy":          ("Précision GPS insuffisante (> 10 m)", "mineure", "Géolocalisation"),
    # Géométrie
    "self_intersection":     ("Polygone auto-intersecté (invalide)", "critique", "Géométrie"),
    "too_few_vertices":      ("Moins de 4 sommets distincts", "majeure", "Géométrie"),
    "unclosed_polygon":      ("Polygone non fermé (corrigé automatiquement)", "mineure", "Géométrie"),
    "large_plot_as_point":   ("Parcelle ≥ 4 ha relevée en point au lieu d'un polygone", "critique", "Géométrie"),
    "area_mismatch":         ("Surface déclarée ≠ surface mesurée (> 30 %)", "majeure", "Géométrie"),
    "overlap_other_farmer":  ("Chevauchement avec la parcelle d'un autre planteur", "majeure", "Géométrie"),
    "duplicate_plot":        ("Parcelle cartographiée en double", "critique", "Géométrie"),
    # Risque EUDR
    "protected_area":        ("Parcelle dans une aire protégée", "critique", "Risque EUDR"),
    "forest_loss":           ("Déforestation détectée après le 31/12/2020", "critique", "Risque EUDR"),
    # Recensement
    "unknown_farmer":        ("Parcelle rattachée à un planteur inconnu", "critique", "Recensement"),
    "farmer_without_plot":   ("Planteur sans parcelle cartographiée", "majeure", "Recensement"),
    "missing_fields":        ("Champs obligatoires manquants", "majeure", "Recensement"),
    "duplicate_farmer":      ("Planteur enregistré en double (même pièce d'identité)", "majeure", "Recensement"),
    "minor_age":             ("Âge < 18 ans : à vérifier (risque travail des enfants)", "majeure", "Recensement"),
    "implausible_age":       ("Âge > 100 ans : saisie à vérifier", "mineure", "Recensement"),
    "invalid_phone":         ("Numéro de téléphone invalide", "mineure", "Recensement"),
    # Volumes et SAP
    "implausible_yield":     ("Volume livré incompatible avec la surface (> 1 000 kg/ha)", "majeure", "Volumes & SAP"),
    "sap_vendor_unmapped":   ("Fournisseur SAP sans correspondance traçabilité", "critique", "Volumes & SAP"),
    "sap_volume_gap":        ("Écart entre volumes reçus (SAP) et volumes tracés (> 2 %)", "majeure", "Volumes & SAP"),
}
