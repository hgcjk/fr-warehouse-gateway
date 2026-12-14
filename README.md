# fr-warehouse-gateway · Passerelle de livraison du dernier kilomètre

**Comparer les tarifs, créer l'étiquette, suivre le colis, alerter sur les anomalies** — une passerelle de livraison pour un entrepôt implanté à l'étranger et des expéditions vers la France.

**Stack** : FastAPI · SQLAlchemy 2 · PostgreSQL 17 · Redis 7 · Alembic · Vue 3 · TypeScript · Vite · Element Plus · Pinia · Docker · Caddy · GitHub Actions

En 30 secondes : importer une commande, comparer les transporteurs, créer une étiquette de façon idempotente, suivre le colis et ouvrir une alerte s'il bloque.
En 10 minutes : lancer la pile complète en local, dans la même forme que la production.

> **Pas de démo publique pour cette version.** Tout se lance en local ; il n'y a pas d'URL de démonstration à visiter.

## Démarrage rapide

Prérequis : Docker Engine avec le plugin Compose (Docker Desktop sous Windows ou macOS).

1. Copier le fichier d'environnement de production :

   ```sh
   cp backend/.env.prod.example backend/.env.prod
   ```

   Modifier au minimum :

   | Variable | Ce qu'il faut changer |
   | --- | --- |
   | `JWT_SECRET` | Une longue chaîne aléatoire, par exemple `openssl rand -hex 32`. |
   | `POSTGRES_PASSWORD` | Le mot de passe PostgreSQL. |
   | `DATABASE_URL` | Le même mot de passe que `POSTGRES_PASSWORD`. |
   | `DEMO_USERS` | Les mots de passe des comptes `viewer` et `operator`. |

   Les URL des transporteurs pointent déjà vers les services simulés du compose ; les autres valeurs `change-me` peuvent rester telles quelles pour une démonstration locale.

2. Construire et démarrer la pile :

   ```sh
   SITE_ADDRESS=:80 docker compose -f deploy/docker-compose.prod.yml up --build
   ```

   La définition de la pile est dans [deploy/docker-compose.prod.yml](deploy/docker-compose.prod.yml).

   Sous Windows PowerShell :

   ```powershell
   $env:SITE_ADDRESS = ":80"; docker compose -f deploy/docker-compose.prod.yml up --build
   ```

3. Ouvrir `http://localhost/`. Les comptes de démonstration sont `viewer` (lecture seule) et `operator` (écriture) ; leurs mots de passe sont ceux définis dans `DEMO_USERS`.

Au premier démarrage, le conteneur API applique les migrations Alembic. Si `SEED_ON_START=true` et que la table des commandes est vide, il charge les données de démonstration et crée quelques étiquettes. Le détail du déploiement (HTTPS, certificats, volumes) est dans [deploy/README.md](deploy/README.md) ; les variables sont documentées dans [backend/.env.prod.example](backend/.env.prod.example).

## Fonctionnalités

- **Moteur de tarification** : pipeline fixe en 7 étapes, montants en `Decimal`, arrondi uniquement à la fin. Zones `mainland` / `corsica` / `overseas` : la Corse a ses surcharges ; les départements d'outre-mer 971–976 sont classés puis déclarés indisponibles lorsqu'aucun tarif ne les couvre. Tarifs versionnés par dates (`valid_from` / `valid_to`), détail du prix (`breakdown`) renvoyé par l'API. Les tarifs d'exemple, volontairement fictifs, sont décrits dans [fixtures/tariffs/README.md](fixtures/tariffs/README.md).
- **Devis comparés** : `POST /quotes` renvoie les transporteurs disponibles triés par prix et par délai, avec le détail des coûts et les raisons d'indisponibilité. Filtres par transporteur et par mode de livraison, date de devis pour rejouer un calcul.
- **Import de commandes** : JSON et CSV (UTF-8 avec BOM accepté), lignes invalides signalées individuellement, doublons et commandes déjà présentes ignorés. Liste filtrable par statut d'expédition et mot-clé, paginée.
- **Création d'étiquette idempotente** : clé métier `(merchant_id, order_ref)`, `Idempotency-Key` optionnel avec empreinte de la requête (24 h), machine à états `pending → creating → created | failed | unknown`.
- **Incident de création** : sur un résultat `unknown`, on recherche d'abord l'étiquette par référence avant de retenter, avec la même référence ; au plus 3 appels au transporteur, puis traitement manuel.
- **Dégradation** : en cas d'échec d'un transporteur, bascule vers l'offre la moins chère **du même mode de livraison** si le surcoût est ≤ 1 € ou ≤ 10 % ; au-delà, l'utilisateur doit confirmer.
- **Étiquettes PDF** : format 100 × 150 mm, code-barres Code128, téléchargement via `GET /shipments/{shipment_id}/label.pdf`.
- **Points relais** : recherche Mondial Relay (`WSI4_PointRelais_Recherche`, SOAP), cache Redis de 24 h, passage par la couche de protection des transporteurs.
- **Suivi** : client La Poste Suivi v2 (`X-Okapi-Key`), événements dédupliqués, statuts internes unifiés, interrogation par paliers (jamais vu, proche de la livraison, puis périodique) et arrêt sur statut final. Le seuil d'inactivité qui déclenche une alerte est calculé en jours ouvrés français, jours fériés compris.
- **Alertes** : 3 règles — colis sans mise à jour depuis plus de 3 jours ouvrés, échec de livraison, retour à l'expéditeur. Une même anomalie n'a qu'une ligne, se ferme quand la condition disparaît et ne se rouvre plus après une fermeture manuelle.
- **Opérations d'entrepôt (v1.2)** : création d'étiquettes par lot (moins cher par commande ou transporteur imposé, idempotente) et impression groupée en un seul PDF ; annulation puis réémission d'une étiquette ([ADR 0006](docs/adr/0006-cancel-and-reissue-shipments.md) : un index unique partiel garantit une seule expédition active par commande) ; correction d'une commande non expédiée ; rafraîchissement manuel du suivi (même limiteur de débit que l'interrogation planifiée) ; export CSV de rapprochement ; grille tarifaire en lecture seule ; tableau de bord.
- **Interface (v1.3)** : refonte de la console (barre latérale à icônes, fil d'Ariane avec retour), mode sombre graphite mémorisé (suit le système par défaut), tableau de bord cliquable (répartition par statut → tiroir de détail des expéditions, y compris annulées ; par transporteur → commandes filtrées), copie du numéro de suivi en un clic, motif et auteur d'annulation enregistrés ; Element Plus importé à la demande (JS divisé par deux).
- **Multi-marchand** : utilisateurs et clés API en base (clé affichée une seule fois, rotation immédiate), rôle `admin` pour gérer marchands et utilisateurs ; une clé API ne voit jamais les données d'un autre marchand (réponse 404, pas 403).
- **Exploitation** : connexion JWT avec rôles `viewer` / `operator` / `admin`, clés API par marchand, journalisation JSON avec `X-Request-ID`, réinitialisation quotidienne des données de démonstration à 4 h (heure de Paris).

## Architecture

```mermaid
flowchart LR
    B[Navigateur<br/>Vue 3 + Element Plus] --> C[Caddy<br/>fichiers statiques<br/>+ reverse proxy /api]
    C --> A[FastAPI<br/>import des commandes<br/>moteur de tarifs<br/>service d'étiquettes<br/>suivi et alertes]
    A --> P[(PostgreSQL 17)]
    A --> R[(Redis 7)]
    A --> J[APScheduler<br/>suivi + reset démo]
    A --> G[Couche adaptateurs<br/>CarrierAdapter<br/>limites, retry, cache, fallback]
    G --> M[Services simulés<br/>Colissimo 8081<br/>Mondial Relay 8082<br/>La Poste 8083]
    G --> X[APIs réelles<br/>La Poste Suivi v2<br/>Mondial Relay SOAP]
```

Le navigateur ne parle qu'à Caddy : celui-ci sert le build statique du frontend et reverse `/api` vers FastAPI. Le backend, PostgreSQL, Redis et les services simulés restent sur le réseau privé du compose ; seule l'interface Caddy est exposée.

### Structure du backend

```text
backend/
├─ app/
│  ├─ api/routes/      endpoints REST : auth, devis, commandes, expéditions, points relais, suivi, alertes
│  ├─ core/            authentification JWT, journalisation JSON, erreurs unifiées
│  ├─ db/              Base SQLAlchemy, moteur et session
│  ├─ models/          merchants, users, orders, shipments, tracking_events, alerts
│  ├─ schemas/         modèles Pydantic des requêtes et réponses
│  ├─ rating/          pipeline de tarification, zones, tarifs datés, règles de poids
│  ├─ shipping/        idempotence, machine à états, orchestration des étiquettes
│  ├─ carriers/        interface CarrierAdapter, registre, Colissimo, Mondial Relay, La Poste,
│  │                   stubs Chronopost / DPD / GLS, rate limit, retry, cache, fallback
│  ├─ tracking/        règles d'anomalie, poller, jours ouvrés, mapping des statuts
│  ├─ labels/          génération du PDF et du code-barres
│  ├─ imports/         module d'import (l'analyse CSV/JSON vit dans api/routes/orders.py)
│  └─ jobs/            tâches APScheduler : suivi, évaluation des alertes, reset démo
├─ mock_services/      services HTTP Colissimo, Mondial Relay et La Poste Suivi
├─ scripts/            seed, reset, export OpenAPI, sonde Mondial Relay, scénario e2e
├─ tests/              unit / integration PostgreSQL / contract
├─ alembic/versions/   migrations de base de données
├─ Dockerfile          image API + mocks
└─ README.md           installation, dépendances et commandes backend
```

### Structure du frontend

```text
frontend/
├─ src/
│  ├─ api/             client openapi-fetch et types générés depuis api/openapi.yaml
│  ├─ components/      dialogue de création d'étiquette, tiroir de suivi, import, badge de santé
│  ├─ layouts/         coquille du back-office (navigation, en-tête, déconnexion)
│  ├─ router/          routes et garde d'authentification
│  ├─ stores/          état d'authentification Pinia
│  ├─ utils/           téléchargement de fichiers et libellés
│  └─ views/           login, accueil, devis, commandes, détail d'expédition, alertes
├─ package.json
└─ vite.config.ts      proxy /api vers le backend en développement
```

### Contrat d'API

Le contrat est code-first : FastAPI produit `api/openapi.yaml` via [backend/scripts/export_openapi.py](backend/scripts/export_openapi.py). Le frontend génère ses types avec `npm run gen:api` (`openapi-typescript` → `frontend/src/api/schema.d.ts`) et `openapi-fetch` pour les appels. La CI réexporte le contrat et échoue s'il diffère du fichier commité.

Les routes exposées sont : `/health`, `/auth/login`, `/auth/me`, `/quotes`, `/orders`, `/orders/import`, `/orders/import.csv`, `/shipments`, `/shipments/{shipment_id}`, `/shipments/{shipment_id}/confirm-fallback`, `/shipments/{shipment_id}/resolve`, `/shipments/{shipment_id}/label.pdf`, `/shipments/{shipment_id}/tracking`, `/pickup-points`, `/alerts` et `/alerts/{alert_id}/resolve`. Le contrat complet est dans [api/openapi.yaml](api/openapi.yaml), le modèle de données dans [docs/data-model.md](docs/data-model.md).

## Réel / simulé

Tous les transporteurs implémentent la même interface `CarrierAdapter` (`quote`, `create_label`, `track`, `find_pickup_points`) ; le code métier ne sait pas si l'implémentation est réelle ou simulée. Les services simulés sont des services HTTP indépendants, écrits d'après les formats de messages publics, dans `backend/mock_services/`.

| Partie | Mode | Base |
| --- | --- | --- |
| Suivi La Poste Suivi v2 | Interface réelle (clé gratuite, en-tête `X-Okapi-Key`) ; mock pour le développement, les tests et la démonstration locale | developer.laposte.fr, Suivi v2 |
| Recherche de points relais Mondial Relay | Code écrit pour le vrai service SOAP `WSI4_PointRelais_Recherche` (code de sécurité = concaténation des paramètres + clé privée, MD5 en majuscules) ; les identifiants de test publics `BDTEST13` et `BDTEST12` renvoient tous deux `STAT 95` (compte non activé), donc la démo utilise le mock | Documentation Mondial Relay Web Service v5.6 ; la nouvelle offre REST « Connect API » demande un compte, ce projet utilise SOAP |
| Création d'étiquette Mondial Relay | Simulée (format `WSI2_CreationEtiquette`, y compris HTTP 200 + code `STAT` d'erreur) | Même documentation |
| Création d'étiquette Colissimo | Simulée (format SLS ; peut reproduire « timeout alors que l'étiquette est créée ») ; l'appel réel demande un numéro de contrat et un mot de passe | Documentation technique Colissimo SLS |
| Chronopost, DPD, GLS | Uniquement des stubs : le canal répond « transporteur non activé » | Contrat d'entreprise requis |

Les données personnelles (noms, adresses, téléphones) sont fictives ; seuls les codes postaux et les villes sont réels, pour ne pas traiter de données personnelles réelles (RGPD). Les étiquettes PDF de démonstration portent le filigrane « DÉMONSTRATION ». Les messages et scénarios de panne du mock Mondial Relay sont documentés dans [fixtures/carriers/mondial_relay/README.md](fixtures/carriers/mondial_relay/README.md).

## Choix de conception

Les décisions et leurs compromis sont consignés dans [docs/adr/](docs/adr/README.md) :

- **[ADR 0001 — PostgreSQL plutôt que SQLite](docs/adr/0001-postgresql-vs-sqlite.md)** : l'idempotence repose sur les contraintes d'unicité et `INSERT ... ON CONFLICT` ; SQLite ne permet pas de tester sérieusement ces courses. Coût : Docker en local et un service PostgreSQL en CI.
- **[ADR 0002 — clé d'idempotence et machine à états](docs/adr/0002-idempotency-key-and-label-state-machine.md)** : la clé métier `(merchant_id, order_ref)` fait foi, l'`Idempotency-Key` est une aide avec empreinte du corps ; un `unknown` est d'abord recherché, jamais retenté à l'aveugle. Coût : le transporteur doit savoir rechercher une étiquette par référence, sinon traitement manuel.
- **[ADR 0003 — classification des erreurs, retry et dégradation](docs/adr/0003-error-classes-retry-and-fallback.md)** : quatre classes d'erreur, deux retries au maximum dans une fenêtre de 15 s, puis bascule dans le même mode de livraison sous 1 € ou 10 %. Coût : une table de correspondance des codes d'erreur à maintenir par transporteur, et pas de circuit breaker.
- **[ADR 0004 — pipeline de tarification et validité des tarifs](docs/adr/0004-rating-pipeline-and-tariff-validity.md)** : ordre fixe des sept étapes, `Decimal` de bout en bout, versions de tarifs en intervalles semi-ouverts. Coût : les règles exotiques (par exemple une remise sur les surcharges) demandent une étape explicite et une mise à jour de l'ADR.
- **[ADR 0005 — frontend séparé Vue 3 + Element Plus](docs/adr/0005-frontend-split-vue-element-plus.md)** : FastAPI ne sert que du JSON, le contrat OpenAPI est la référence, Caddy sert le frontend et `/api` sur le même domaine. Coût : une chaîne de build de plus et une régénération des types à chaque changement d'API.

### Trois incidents qui ont façonné le code

**Le doublon qui passait entre deux requêtes.** Deux `POST /shipments` simultanés pour la même commande échouaient parfois sur l'index unique de `reference`. Le `ON CONFLICT (merchant_id, order_ref)` ne couvrait que la clé métier ; selon l'ordre d'évaluation des index, PostgreSQL pouvait signaler une violation d'unicité sur `reference` au lieu de la traiter comme un conflit. Un test d'intégration PostgreSQL lançant deux créations concurrentes a permis de reproduire la course ; le correctif consiste à utiliser `ON CONFLICT DO NOTHING` sans cible, puis à relire la ligne gagnante. Le test a ensuite été rejoué 15 fois de suite sans échec.

**Le colis déjà étiqueté mais la réponse perdue.** Le mock Colissimo peut créer une étiquette puis dépasser le délai de lecture (`-SIMTIMEOUT`) : l'API enregistre `unknown`, pas `failed`. Elle recherche alors l'étiquette par la même référence : si elle existe, elle la rattache (`created`, même numéro de suivi) ; sinon seulement, elle retente avec la même référence. Après trois appels au transporteur, la commande passe en traitement manuel. Le test vérifie que `attempts` vaut 1 et que le numéro de suivi est bien celui créé par le mock.

**Mondial Relay et le code `STAT 95`.** Les identifiants de test publics `BDTEST13` puis `BDTEST12` renvoyaient HTTP 200 avec `STAT 95`, sans aucun point relais. Une sonde dédiée, `scripts/probe_mondial_relay.py`, passe par `GuardedAdapter` avec une limite d'une requête par seconde pour ne pas marteler l'API et a confirmé le diagnostic. La recherche de points relais passe donc par le mock en v1 ; le jour où un compte marchand est disponible, il suffit de changer les identifiants et `MONDIAL_RELAY_BASE_URL`, sans toucher au code métier.

## Développement local

Sans Docker pour le backend, on démarre PostgreSQL et Redis avec le compose de développement :

```sh
docker compose -f deploy/docker-compose.yml up -d --wait
```

Le compose crée la base `warehouse` et la base de test `warehouse_test`.

### Backend

```sh
cd backend
python -m venv .venv

# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS / Linux
# source .venv/bin/activate

pip install -r requirements.lock
pip install -e ".[dev]" --no-deps
cp .env.example .env          # Windows : Copy-Item .env.example .env
alembic upgrade head
python scripts/seed_demo.py
uvicorn app.main:app --reload
```

L'API écoute sur `http://127.0.0.1:8000` (documentation interactive sur `/docs`). Le script `scripts/seed_demo.py` crée le marchand de démonstration et importe les commandes de [fixtures/orders/demo_orders.csv](fixtures/orders/demo_orders.csv).

Les trois services simulés se lancent depuis `backend/`, chacun dans un terminal :

```sh
uvicorn mock_services.colissimo:app --port 8081
uvicorn mock_services.mondial_relay:app --port 8082
uvicorn mock_services.laposte_suivi:app --port 8083
```

Les URL et identifiants correspondants sont dans `backend/.env`. Pour que les mocks acceptent les appels, renseigner les valeurs par défaut des mocks : `COLISSIMO_CONTRACT_NUMBER=123456`, `COLISSIMO_PASSWORD=mock-password`, `MONDIAL_RELAY_ENSEIGNE=MOCKMR01` et `MONDIAL_RELAY_PRIVATE_KEY=mock-private-key`. Les suffixes de référence `-SIM500`, `-SIM429` et `-SIMTIMEOUT` déclenchent des pannes dans les mocks (Mondial Relay ajoute `-SIM99` et `-SIM80`).

### Frontend

```sh
cd frontend
npm install
npm run dev
```

Ouvrir `http://localhost:5173` : Vite proxifie `/api` vers le backend sur le port 8000.

### Tests et vérifications

```sh
# backend, environnement virtuel activé
python -m pytest -q
ruff check .

# frontend
npm run lint
npm run build
```

Les tests marqués `pg` utilisent `TEST_DATABASE_URL` et sont ignorés si PostgreSQL n'est pas joignable ; la CI les exécute obligatoirement. Les commandes détaillées et le tableau des dépendances sont dans [backend/README.md](backend/README.md).

## Qualité

- **Plus de 400 tests backend** : tests unitaires (tarification, erreurs, règles d'alerte, état d'expédition), tests de contrat sur les messages des transporteurs, tests d'intégration PostgreSQL (concurrence, migrations, contraintes) et tests d'API.
- **CI** : job backend (ruff, pytest avec un service PostgreSQL où les tests `pg` ne peuvent pas être ignorés, vérification du contrat OpenAPI), job frontend (`npm ci`, génération des types puis vérification qu'ils sont à jour, lint, build), job images (construction des images API et Caddy). Voir [.github/workflows/ci.yml](.github/workflows/ci.yml).
- **Secrets** : uniquement dans `backend/.env` ou `backend/.env.prod`, jamais dans le code ni dans le dépôt. Les fichiers d'exemple ne contiennent que des placeholders ; en production, l'application refuse de démarrer avec le secret JWT de développement.
- **Contrat** : `api/openapi.yaml` est généré depuis le code ; toute divergence fait échouer la CI. Les migrations Alembic sont versionnées avec le modèle.

## Limites connues

Les points ci-dessous sont ceux encore ouverts du bilan de la [semaine 2](docs/retro/week-2.md).

- Les identifiants de test publics Mondial Relay (`BDTEST12`, `BDTEST13`) renvoient `STAT 95` ; la recherche de points relais ne fonctionne qu'avec le service simulé tant qu'aucun compte marchand n'est disponible.
- Les numéros de suivi Mondial Relay ne sont pas retrouvés par le client La Poste Suivi (réponse « aucune trace ») ; il faudrait utiliser `WSI2_TracingColis`.

## English summary

- A last-mile delivery gateway for an overseas warehouse shipping to France: quote, label, track, alert.
- Backend: FastAPI, SQLAlchemy 2, PostgreSQL 17, Redis 7, Alembic; admin frontend: Vue 3, TypeScript, Vite, Element Plus, Pinia.
- A fixed seven-step rating pipeline handles Corsica surcharges, overseas departments and date-versioned tariffs with Decimal arithmetic.
- Orders are imported from JSON or CSV; label creation is idempotent on `(merchant_id, order_ref)` with a state machine and lookup-before-retry.
- A failed carrier can fall back to a cheaper option in the same delivery mode; PDF labels are generated at 100 × 150 mm.
- La Poste Suivi v2 tracking feeds three alert rules based on French business days.
- Mondial Relay pickup code targets the real SOAP API, but public test credentials return `STAT 95`, so the demo uses a mock.
- Colissimo and Mondial Relay label creation are mocked; Chronopost, DPD and GLS are disabled stubs.
- The production-shaped stack runs locally with one Docker Compose command (Caddy, API, mocks, PostgreSQL, Redis).
- More than 400 backend tests cover units, contracts and PostgreSQL integration; CI also checks the OpenAPI contract and builds both images.
- There is no public demo; all personal data is fictitious and demo labels are watermarked “DÉMONSTRATION”.
