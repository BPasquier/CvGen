---
name: career-ops
description: >-
  Pipeline Career-OPS bilingue (FR/EN) pour CvGen : veille d'offres automatisée
  (APIs ATS JSON + Playwright), évaluation multi-critères (Blocs A-F sur 5),
  adaptation ciblée de cv.yaml sans hallucination, compilation PDF A4 1 page stricte
  avec inspection visuelle, rédaction de lettre/message d'approche, préparation
  d'entretien STAR et suivi des candidatures.
---

# Career-OPS — Playbook Local (`CvGen`)

Ce skill orchestre la recherche d'emploi en mode **Human-in-the-Loop (HITL)** : tu analyses, scores, adaptes et compiles, mais l'utilisateur relit et envoie toujours lui-même ses candidatures.

## Règles d'or non négociables

1. **Zéro hallucination** : toute information ajoutée dans un `cv.yaml` adapté doit provenir strictement de `master/cv_master.yaml`. Ne jamais inventer de chiffre, de date, d'employeur, de techno ou de diplôme.
2. **Respect absolu des `guardrails` locaux** : toujours lire la section `guardrails` (confidentialité, règles d'exactitude) et `context_notes` de `master/cv_master.yaml` avant toute rédaction (CV, lettre ou préparation d'entretien), et respecter les éléments masqués par défaut (`include_by_default: false`).
3. **Fact-check obligatoire** : exécuter systématiquement `scripts/verify_facts.py <app>/cv.yaml --strict` après toute édition d'un `cv.yaml`.
4. **1 page A4 stricte (`overflow = 0 px`)** : exécuter `build.py --app <app> --strict --preview` puis **inspecter visuellement** `<app>/preview.png` pour confirmer l'équilibre visuel et l'absence de lignes orphelines.
5. **Langue automatique (FR / EN) & variantes** : détecter la langue de l'offre (`fr` ou `en`) et choisir la variante la plus pertinente dans `master/cv_master.yaml` (`variants`).

---

## Architecture du workspace

- `master/cv_master.yaml` : source de vérité personnelle (non versionnée — générée via `scripts/init_profile.py`).
- `master/profile.yaml` : critères de ciblage, dealbreakers, filtres veille et pondérations Blocs A–F.
- `master/portals.yaml` : portails et entreprises cibles pour la veille.
- `applications/<date>_<entreprise>_<poste>/` : dossier par candidature (`meta.yaml`, `job.md`, `eval.md`, `cv.yaml`, `CV_<Nom>_<Entreprise>.pdf`, `preview.png`, `cover.md`, `prep.md`).
- `inbox/leads.md` & `inbox/leads.json` : résultats filtrés de la veille.
- `tracker.md` & `tracker.csv` : tableau de bord synchronisé automatiquement.

---

## Modes opérationnels

### Mode 1 — `scan` (Veille d'offres filtrée)
1. Lancer `scripts/scan_jobs.py` avec les filtres demandés par l'utilisateur (les valeurs par défaut proviennent de `master/profile.yaml`) :
   ```bash
   python scripts/scan_jobs.py --country france --contract cdi,cdd
   ```
   Options disponibles : `--country france|francophone|france_lux|eu|all`, `--location "paris,lyon"`, `--lang fr|en|all`, `--contract cdi,cdd|cdi|all`, `--strict-contract`, `--only-api`, `--source "<nom>"`.
2. Lire `inbox/leads.md`, mettre en avant les meilleures offres nouvelles correspondant au profil, et demander lesquelles l'utilisateur souhaite évaluer.

### Mode 2 — `eval` (Évaluation d'une offre sur 5 — Blocs A à F)
Quand l'utilisateur colle une URL ou une fiche de poste :
1. Créer le dossier de candidature :
   ```bash
   python scripts/new_app.py --company "<Entreprise>" --role "<Poste>" --url "<URL>" --location "<Lieu>"
   ```
   Si l'utilisateur a collé le texte directement dans le chat, passer `--no-fetch` et écrire le texte complet dans `<app>/job.md`.
2. Lire `master/profile.yaml`, `master/cv_master.yaml` et `<app>/job.md`.
3. Remplir `<app>/eval.md` avec la grille pondérée Blocs A–F de `master/profile.yaml`, calculer le score global sur 5, donner une décision claire (`STRONG GO >= 4.0`, `GO SÉLECTIF 3.3–3.9`, `PASS < 3.3`), et mettre à jour le tracker :
   ```bash
   python scripts/tracker.py update <app> --status evaluated --score <score> --note "<résumé court>"
   ```

### Mode 3 — `tailor` & `pdf` (Adaptation du CV + Compilation 1 page stricte)
1. Partir du `<app>/cv.yaml` (initialisé dans la langue `fr` ou `en` de l'offre).
2. Adapter finement **uniquement à partir de faits présents dans `master/cv_master.yaml`** et dans le respect strict des `guardrails` :
   - Ajuster `identity.title`, `identity.subtitle` et `summary` au vocabulaire exact de l'offre.
   - Réordonner les mots-clés dans les 4 cartes `skills` (2 lignes max par carte) pour placer les compétences clés en premier.
   - Prioriser et reformuler les bullets d'expérience les plus pertinents en préservant la concision 1 page A4.
3. Vérifier les faits :
   ```bash
   python scripts/verify_facts.py <app>/cv.yaml --strict
   ```
4. Compiler et vérifier strictement le 1-page A4 :
   ```bash
   python build.py --app <app> --strict --preview
   ```
5. Si `--strict` signale un overflow ou un débordement de la barre de contact, raccourcir légèrement les formulations dans `<app>/cv.yaml` et recompiler jusqu'à `overflow: 0 px`.
6. Inspecter visuellement `<app>/preview.png` pour validation finale, puis mettre à jour le tracker :
   ```bash
   python scripts/tracker.py update <app> --status ready
   ```

### Mode 4 — `letter` (Lettre de motivation & Message d'approche)
Rédiger `<app>/cover.md` dans la langue de l'offre contenant :
1. Une **lettre de motivation courte** (200–280 mots, orientée preuves concrètes et adéquation problème/solution, zéro cliché générique).
2. Un **message court LinkedIn / e-mail** (5–7 lignes) prêt à envoyer à un recruteur ou manager technique.

### Mode 5 — `prep` (Préparation d'entretien technique & STAR)
Rédiger `<app>/prep.md` dans la langue de l'offre contenant :
1. 4–5 histoires **STAR** ancrées dans les expériences vérifiées de `master/cv_master.yaml` (en tenant compte des `context_notes` si des questions de parcours/transition peuvent être posées).
2. 6–8 questions techniques probables liées à l'offre + pistes de réponse.
3. 4–5 questions pertinentes à poser au jury / responsable technique.

### Mode 6 — `tracker` (Suivi)
Utiliser `scripts/tracker.py sync` ou `scripts/tracker.py update <app> --status <statut>` pour maintenir `tracker.md` et `tracker.csv` à jour.
