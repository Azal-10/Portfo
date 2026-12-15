# Traçabilité cacao : contrôle qualité des données EUDR

> **EN** · A Python pipeline that audits cocoa traceability data the way a Traceability Data Analyst would before an
> EU Deforestation Regulation (EUDR) due-diligence statement: it parses KoboToolbox/ODK field exports, validates GPS
> points and farm polygons with GeoPandas/Shapely, screens plots against protected areas and post-2020 deforestation
> alerts, checks the farmer census, reconciles SAP goods receipts (LFA1/MSEG) with traced purchases, and publishes KPIs,
> an interactive map and a dashboard. All data is **synthetic** (Cameroon, 600 farmers, 919 plots); errors are injected
> on purpose, and the pipeline detects **142 / 142** of them with **0 false positives**.

![Tableau de bord](docs/tableau_de_bord_haut.png)

## Le problème

Depuis le règlement européen contre la déforestation (**EUDR**, règlement UE 2023/1115), chaque lot de cacao vendu en
Europe doit pouvoir être relié aux parcelles qui l'ont produit, **géolocalisées** (un point GPS sous 4 ha, un
**polygone** au-delà) et **exemptes de déforestation après le 31 décembre 2020**. Sur le terrain, les données arrivent
avec des erreurs : polygones qui se croisent, latitude et longitude inversées, parcelles en double, surfaces fausses,
fiches de recensement incomplètes, et volumes achetés que la surface ne peut pas expliquer.

Ce projet automatise les contrôles qu'un analyste de traçabilité fait avant de déclarer un volume conforme.

## Ce que fait le pipeline

```
Export KoboToolbox (geopoint, geoshape) ─┐
Recensement des planteurs ───────────────┤
Achats tracés ───────────────────────────┼─► 24 contrôles ─► statuts EUDR ─► KPI ─► tableau de bord, carte,
Extraits SAP : LFA1, MSEG (mvt 101) ─────┤                                          listes de corrections,
Aires protégées, alertes déforestation ──┘                                          export Power BI, GeoJSON EUDR
```

| Famille | Contrôles |
|---|---|
| **Géolocalisation** | coordonnées hors du Cameroun · latitude/longitude inversées (détectées et corrigées) · parcelle à plus de 15 km de son village · moins de 6 décimales · précision GPS > 10 m |
| **Géométrie** | polygone auto-intersecté · moins de 4 sommets · polygone non fermé · parcelle ≥ 4 ha relevée en point · surface déclarée ≠ mesurée (> 30 %) · chevauchement entre planteurs · parcelle en double |
| **Risque EUDR** | intersection avec une aire protégée · intersection avec une alerte de déforestation postérieure au 31/12/2020 |
| **Recensement** | planteur inconnu · planteur sans parcelle · champs obligatoires manquants · doublon de pièce d'identité · âge < 18 ans (risque travail des enfants) · âge > 100 ans · téléphone invalide |
| **Volumes & SAP** | rendement > 1 000 kg/ha (cacao d'origine non tracée « blanchi ») · fournisseur SAP sans correspondance · écart entre entrées de marchandises SAP et volumes tracés > 2 % |

Chaque parcelle reçoit ensuite un statut : **✓ Conforme**, **! À corriger** (erreur de données à reprendre sur le
terrain) ou **✕ À risque** (aire protégée ou déforestation). Un planteur est **prêt EUDR** quand toutes ses parcelles
et sa fiche sont conformes.

![Exemples d'anomalies](docs/exemples_anomalies.png)

## Résultats sur le jeu de données fictif

| Indicateur | Valeur |
|---|---|
| Volume reçu dans SAP prêt pour la déclaration EUDR | **67 %** (648,7 t sur 973,9 t) |
| Couverture cartographique des planteurs | 99 % |
| Polygones valides au premier passage | 93 % |
| Complétude du recensement | 98 % |
| Parcelles conformes / planteurs prêts EUDR | 91 % / 80 % |
| Volume bloqué (aire protégée, déforestation) | 16,0 t |
| Volume reçu sans origine tracée | 96,8 t |

Ce que le tableau de bord fait ressortir :

- **Le prestataire C** a 19,8 anomalies bloquantes pour 100 parcelles, contre 8,8 et 8,6 pour les deux autres :
  c'est là qu'il faut cibler la formation des enquêteurs.
- **Rapprochement SAP** : la coopérative COOP04 a 12 % de volumes reçus de plus que de volumes tracés (19,8 t sans
  origine documentée), COOP06 7 % de moins, et un fournisseur SAP (négociant) n'est rattaché à aucune coopérative du
  référentiel de traçabilité (76,9 t).
- **8 planteurs** livrent plus de 1 000 kg/ha, un signal classique de cacao acheté ailleurs et déclaré sous leur nom.

![Carte des parcelles autour de Kumba](docs/carte_kumba.png)

## Fiabilité des contrôles

Le générateur injecte volontairement **142 erreurs de 23 types**, avec un taux trois à quatre fois plus élevé chez un
prestataire, et garde la liste en « vérité terrain » (`data/raw/_injected_errors.csv`). Le pipeline les détecte
**toutes, sans aucun faux positif** sur les entités saines (`outputs/evaluation_detection.csv`). Ce test tourne
dans la suite `pytest`.

Deux défauts trouvés grâce à cette évaluation, et corrigés :

- un écart de surface rendait le polygone « douteux », et le calcul du rendement se repliait alors sur la surface
  déclarée… celle qui était fausse ;
- des sommets presque alignés créaient des auto-intersections parasites après arrondi des coordonnées.

## Sorties

| Fichier | Usage |
|---|---|
| `outputs/tableau_de_bord.html` | tableau de bord (KPI, prestataires, coopératives, SAP, carte, anomalies critiques) |
| `outputs/carte_parcelles.html` | carte interactive Folium : statuts, aires protégées, alertes, fond satellite |
| `outputs/corrections_par_prestataire/*.csv` | liste de corrections à renvoyer à chaque prestataire terrain |
| `outputs/powerbi/*.csv` | tables dimensions/faits prêtes à charger dans Power BI |
| `outputs/eudr_geolocalisation_parcelles_conformes.geojson` | géolocalisation des parcelles conformes, au format GeoJSON (structure inspirée de celle attendue par le système d'information de l'UE, à valider sur la spécification officielle) |
| `outputs/anomalies.csv`, `outputs/kpis.json` | anomalies détaillées et indicateurs |

## Lancer le projet

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows (source .venv/bin/activate sous Linux/macOS)
pip install -r requirements.txt
python run_pipeline.py            # --regen pour régénérer les données fictives
pytest
```

## Structure

```
traceqa/
  config.py     seuils, règles EUDR, catalogue des contrôles
  generate.py   jeu de données fictif + erreurs injectées
  kobo.py       lecture des champs geopoint / geoshape de KoboToolbox / ODK
  checks.py     contrôles : géolocalisation, géométrie, risque, recensement, volumes, SAP
  kpis.py       statuts EUDR et indicateurs
  reports.py    tableau de bord, carte, figures, exports
  evaluate.py   comparaison détections / erreurs injectées
run_pipeline.py
tests/
```

## Limites et pistes

- **Données fictives** : coordonnées des localités approximatives, aires protégées et alertes inventées, planteurs
  pseudonymisés. Sur des données réelles, on utiliserait les limites administratives officielles, les aires protégées
  de la base WDPA et les alertes de déforestation (Global Forest Watch : GLAD, RADD).
- Les seuils (rendement maximal, tolérance de surface, distance au village) sont des hypothèses à calibrer avec les
  équipes terrain.
- Étapes suivantes : rapport Power BI branché sur `outputs/powerbi`, extraction SAP directe (RFC / OData),
  formulaire KoboToolbox avec contrôles à la saisie pour réduire les erreurs à la source.

---
Akono Zengue Lauren Axel · Data Analyst · [portfolio](https://portfo-bice.vercel.app) ·
[LinkedIn](https://www.linkedin.com/in/axel-akono)
