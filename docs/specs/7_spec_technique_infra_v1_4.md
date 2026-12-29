# Spécification technique 7 — Infrastructure & transverse

**Projet :** Bitcoin Retirement Forecast (application Python)
**Bloc :** Spec technique 7 — Infrastructure & transverse (stack, persistance, synchronisation, couche HTTP, packaging)
**Version :** v1.4
**Date :** 29 décembre 2026
**Documents parents :** Cadrage v3.0 ; Spec Synchronisation v1.3 ; Plan de tests v1.3 ; Spec Flux v1.1, Agrégation v1.3, Moteur de prix v1.1, Projections et krachs v1.2 (modules métier hébergés, détaillés en **Spec technique 8**)
**Couture :** la **Spec technique 8** (moteur de calcul) définit le pipeline métier et le **schéma du DTO d'export** ; la présente spec en assure le **transport** (endpoint HTTP) et l'**hébergement** (serveur, base, packaging).
**Convention de langue :** identifiants, noms de champs, routes, codes de statut et logs en **anglais** ; prose en **français**.
**Statut :** 🔶 En rédaction — validation de niko attendue
**Historique :** fait évoluer la v1.3. `crash_outlook` expose aussi `trough_price`, `below_average` et `floor` (§4.2) ; `INSUFFICIENT_CRASH_HISTORY` précise « cycles terminés et mesurables ».
**Évolution v1.1 (rappel) :** intègre les 5 décisions de cadrage (profil persisté en SQLite ; `GET`+`POST /api/params` ; **fonctionnement keyless** sans clé CoinGecko en tests et en version finale ; **waitress** comme serveur ; `timeout=(5,10)` obligatoire) et le **mode de lancement** (clone + `python run.py` ouvrant un onglet navigateur, comme l'outil portefeuille existant).

---

## 1. Stack technique

| Composant | Choix | Version | Justification |
|---|---|---|---|
| Langage | Python | **3.13** (cible) ; 3.14 acceptable | 3.13 en maintenance, compatibilité libs garantie ; 3.15 en bêta, exclue (**vérifié**) |
| Serveur web | **Flask** | 3.x | App locale **mono-utilisateur**, calcul **synchrone** et léger (~115 lignes/an). L'async de FastAPI est surdimensionné et alourdit le packaging |
| Serveur WSGI | **waitress** | 3.x | Production-quality pur-Python, **multiplateforme** (Windows+Unix), sans dépendance hors stdlib. Le serveur de dev Flask est proscrit, même en local (doc Flask, **vérifié**) |
| Lancement | **`webbrowser`** (stdlib) | — | Ouvre un onglet sur l'URL locale au démarrage (`python run.py`), pattern de l'outil portefeuille existant |
| Validation typée | **Pydantic** | 2.x | Valide les paramètres et leurs **plages strictes** (Flux v1.1 : `initial_stack ≥ 0`, etc.) sans tirer FastAPI |
| Client HTTP | **requests** | 2.x | Un seul appel CoinGecko par lancement ; API simple et standard ; **timeout explicite obligatoire** |
| Clé (optionnelle) | variable d'environnement | — | `COINGECKO_API_KEY`, **non requise** : l'app tourne keyless. Le fichier `.env` n'est pas lu (`python-dotenv` est installé mais inutilisé) |
| Base persistante | **SQLite** via `sqlite3` (stdlib) | — | Fichier unique, zéro-config, zéro dépendance ; volume minuscule (~744 clôtures mensuelles max, plus ~365 clôtures quotidiennes par an) |
| Front | HTML/JS statique + **Chart.js** | 4.4.1, livré dans `web/static/` | Réutilisation de `btc_dashboard.html`, **repointé** sur un endpoint JSON (au lieu de SheetJS/ODS). Aucun script distant : le dashboard fonctionne hors ligne. Seules les polices viennent de Google ; sans réseau, le navigateur prend celles du système |
| Tests | **pytest** | — | Voir Plan de tests v1.3 |
| Packaging | dépôt GitHub, **licence MIT** | — | Open source ; **attribution CoinGecko obligatoire** (plan gratuit, **vérifié**) |

> **Pas d'ORM.** Le schéma est petit et figé ; SQL paramétré derrière une fine couche d'accès (DAO) suffit et évite une dépendance lourde.

---

## 2. Architecture interne (transverse)

L'application est un **serveur local** : `run.py` initialise la base, charge la base de référence (`data/seed_monthly_closes.csv`) et les sommets et creux de cycle (`data/seed_cycle_extremes.csv`), lance la synchronisation, puis démarre le serveur. Flask sert le front statique et une API JSON : `web` lit la base et passe les clôtures au pipeline métier (Spec 8).

**Figure 1 — Composants et dépendances**

```mermaid
flowchart LR
    subgraph Browser["Navigateur (front)"]
        UI["Dashboard Chart.js"]
    end
    subgraph App["Application Python (Flask, localhost)"]
        RUN["run.py - lancement"]
        WEB["web - routes + static"]
        SYNC["sync - synchronisation"]
        DOM["domain - pipeline metier (Spec 8)"]
        CFG["config - app + params"]
        STO["storage - DAO SQLite"]
    end
    DB[("SQLite - forecast.db")]
    CG["CoinGecko market_chart"]

    UI -->|"GET /api/forecast"| WEB
    UI -->|"GET et POST /api/params"| WEB
    WEB --> DOM
    RUN --> SYNC
    RUN --> WEB
    RUN --> STO
    CFG --> RUN
    WEB --> STO
    SYNC --> STO
    SYNC -->|"1 appel / lancement"| CG
    CFG --> WEB
    STO --> DB
```

**Responsabilités par paquet :**

- **`web/`** — application Flask : routes API, service des fichiers statiques du front, lecture de la base, sérialisation du DTO.
- **`sync/`** — module Synchronisation (Spec fonctionnelle v1.3) : client CoinGecko, dérivation des clôtures mensuelles, réconciliation (étape 1), interpolation (étape 2), mode dégradé.
- **`storage/`** — couche d'accès SQLite : initialisation du schéma, upsert des clôtures (avec garde `real` > `interpolated`), lecture de la série, métadonnées de synchro.
- **`config/`** — configuration applicative (hôte local, port, chemin de base). Les constantes de modèle n'y sont pas : elles vivent dans `domain/constants.py` (Spec 8 §3.1) ; validation Pydantic des paramètres de forecast.
- **`domain/`** — pipeline métier **Agrégation → Projection → Krachs (option) → Flux** : **hors périmètre de cette spec** (Spec technique 8). Pur : il ne lit pas la base ; il reçoit les clôtures de `web` et produit le DTO.

**Décomposition interne du module Synchronisation** (les règles sont en Spec fonctionnelle v1.3 §4) :

| Classe / unité | Rôle | Règle source |
|---|---|---|
| `CoinGeckoClient` | 1 appel `market_chart` ; parse `prices` ; pas de retry | 4.1, 4.9 |
| `ResponseValidator` | contrôles bloquants (structure, granularité) + non bloquants (volume, fraîcheur) | 4.3 |
| `MonthlyCloseDeriver` | conversion timestamps UTC → clôture du mois M = point daté du 1ᵉʳ de M+1 à 00:00 UTC, sans repli s'il manque (écart avec Synchro v1.3 §4.4) | 4.2, 4.4, 4.5 |
| `MonthlyCloseDeriver.derive_daily` | clôtures quotidiennes de la même réponse, jour en cours exclu ; ajoutées à `daily_close` si le jour n'y est pas déjà | Spec 9 §4.6 |
| `Reconciler` | étape 1 : écriture `real`, écrasement d'`interpolated`, `real` figé | 4.7 |
| `Interpolator` | étape 2 : interpolation linéaire entre deux bornes `real` | 4.8 |
| `SyncOrchestrator` | enchaîne le tout, produit `sync_status` + métadonnées, gère le mode dégradé | 4.9, 6.2 |

---

## 3. Structures de données

### 3.1 Schéma SQLite

Répond à la question ouverte de la Spec Synchro v1.3 §9 (format de stockage).

**Figure 2 — Schéma de la base `forecast.db`**

```mermaid
erDiagram
    MONTHLY_CLOSE {
        TEXT month PK "AAAA-MM"
        REAL price "USD"
        TEXT origin "real | interpolated"
        TEXT updated_at "ISO 8601 UTC"
    }
    DAILY_CLOSE {
        TEXT day PK "AAAA-MM-JJ"
        REAL price "USD"
    }
    APP_META {
        TEXT key PK
        TEXT value
    }
    FORECAST_PARAMS {
        TEXT key PK
        TEXT value
    }
```

```sql
CREATE TABLE IF NOT EXISTS monthly_close (
    month      TEXT PRIMARY KEY,                 -- 'YYYY-MM' (mois civil clos)
    price      REAL NOT NULL,                    -- clôture mensuelle USD (IEEE-754 double)
    origin     TEXT NOT NULL CHECK (origin IN ('real','interpolated')),
    updated_at TEXT NOT NULL                     -- horodatage ISO 8601 UTC
);

CREATE TABLE IF NOT EXISTS daily_close (        -- mesure des krachs uniquement (Spec 9 §4.6)
    day   TEXT PRIMARY KEY,                      -- 'YYYY-MM-DD' (jour civil clos, UTC)
    price REAL NOT NULL                          -- clôture quotidienne USD
);

CREATE TABLE IF NOT EXISTS app_meta (           -- last_sync_date
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS forecast_params (    -- profil unique persisté (pas de multi-profil V1)
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
```

**Décisions de typage :**
- **`price` en `REAL`** (double IEEE-754) — cohérent avec les doubles du pilote `.ods` et la tolérance du Plan de tests (« au cent + `1e-9` relatif »). On **ne** stocke **pas** en `Decimal` : l'oracle de non-régression a été validé sur des doubles.
- **`month` en `TEXT` `'YYYY-MM'`** — tri lexicographique = tri chronologique, pas de calcul calendaire (aligné Synchro §4.4).
- **`updated_at` ISO 8601 UTC** — tout est UTC (Synchro §4.5), jamais de datetime naïf.
- **`daily_close`** : sommets et creux publiés, qui écrasent les valeurs stockées à chaque lancement, plus environ 365 jours par an issus de la synchronisation. N'alimente ni l'ancre ni l'historique affiché.
- `last_sync_date` → ligne unique dans `app_meta` (clé `last_sync_date`), conforme à Synchro §6.2. `interpolated_months` / `missing_months` ne sont **pas stockés** : dérivés par requête sur `origin` / l'absence.

### 3.2 Modèles Pydantic (config & paramètres)

Le modèle de saisie est `FlowParams` (`config/params.py`), défini en **Spec 8 §4.1** et validé à l'écriture (`POST /api/params`). La classe `ForecastParams` du même fichier est un reste inutilisé. Les constantes de modèle sont hors `config/` : voir Spec 8 §3.1.

> Le **DTO d'export** (`ForecastExportDTO`, miroir JSON de `_Export`) est défini en **Spec technique 8** ; cette spec ne le transporte que (§4.2).

---

## 4. Interfaces

### 4.1 Interface d'entrée (routes consommées par le front)

| Route | Méthode | Rôle | Statut |
|---|---|---|---|
| `/` | GET | Sert le dashboard statique (`btc_dashboard.html`) | confirmé |
| `/api/forecast` | GET | Renvoie le DTO de projection (JSON) — schéma en Spec 8. Paramètres optionnels : `projection` (défaut `power_law`), `crash` (`1` pour activer, toute autre valeur = inactif) | confirmé |
| `/user-guide` | GET | Sert le guide utilisateur HTML | confirmé |
| `/static/<fichier>` | GET | Sert les fichiers livrés avec le front (Chart.js, licence MIT) | confirmé |
| `/api/sync-status` | GET | Renvoie `sync_status`, `last_sync_date`, `interpolated_months`, `missing_months` | confirmé |
| `/api/params` | GET / POST | Lit / met à jour le profil de forecast (validé Pydantic) | confirmé |

### 4.2 Interface de sortie

- **`GET /api/forecast`** → `ForecastExportDTO` sérialisé JSON (contrat **Spec 8**), complété par la couche HTTP :

| Clé | Contenu |
|---|---|
| `projections` | liste `{ id, label, summary }` des projections sélectionnables |
| `crash_outlook` | `history` (`start_year`, `drawdown`, `complete`, `trough` au format `AAAA-MM-JJ`, `trough_price`, `below_average` ou `null`), `projected` (`year`, `drawdown`, `below_average`) et `floor` (USD ou `null`). Servi avec ou sans l'option ; `null` si moins de 2 cycles terminés et mesurables |
| `params.last_close_date`, `params.last_close_price` | dernière clôture mensuelle |
| `params.reference_price_sync` | `synchronized` si la dernière clôture est celle du mois précédent (ou de M−2 jusqu'au 5 du mois), sinon `stale` |
| `params.last_sync_date_short` | date de dernière synchronisation, `AAAA-MM-JJ` ou `null` |

Le choix de projection et l'option krach ne sont **pas** persistés en base : le navigateur les garde dans `localStorage` (`btcForecast.projection`, `btcForecast.crash`). En cas de `UNKNOWN_PROJECTION` ou `INSUFFICIENT_CRASH_HISTORY`, le front revient au réglage par défaut et relance la requête. Une réponse tardive ne remplace jamais un choix plus récent.

- **`GET /api/sync-status`** → objet JSON :

```json
{
  "sync_status": "OK | UNKNOWN",
  "last_sync_date": "2026-06-04T08:12:00.123456+00:00",
  "interpolated_months": ["2014-07", "..."],
  "missing_months": []
}
```

`OK` = une synchronisation a déjà abouti ; `UNKNOWN` sinon. `missing_months` est toujours vide. Les statuts détaillés (`OK_WARN_*`, `DEGRADED_*`) ne sont pas persistés : ils vont dans le log de lancement. Le dashboard n'appelle pas cette route.

### 4.3 Interfaces externes — CoinGecko

| Élément | Valeur |
|---|---|
| Endpoint | `GET /coins/bitcoin/market_chart?vs_currency=usd&days=365` |
| Base URL | **`https://api.coingecko.com/api/v3`**, avec ou sans clé Demo (vérifié dans la documentation CoinGecko). Les clés payantes (`pro-api`) ne sont pas gérées |
| Auth | **aucune (keyless) par défaut** ; en-tête `x-cg-demo-api-key` uniquement si clé optionnelle définie (jamais requis) |
| Rate limit (**vérifié**) | keyless : ~5–30 appels/min (variable). **1 appel/lancement** → large marge. Tests : CoinGecko **mocké** (Plan de tests §7) → le rate limit keyless n'affecte jamais la suite ; seuls les lancements réels appellent l'API |
| Retry | **aucun** (Synchro §4.9) — échec → mode dégradé |
| Timeout | **obligatoire** `timeout=(5, 10)` (connect, read) — `requests` n'a aucun timeout par défaut (**vérifié**) ; expiration → `SYNC_API_ERR` → mode dégradé |
| Attribution | **obligatoire** (plan gratuit) — lien CoinGecko en pied de dashboard + mention README. |

---

## 5. Gestion des erreurs

| Erreur (code) | Condition | Comportement | Log level |
|---|---|---|---|
| `SYNC_API_ERR` | réseau / HTTP / rate limit | **bloquant** → `DEGRADED_API`, base conservée, pas de retry | ERROR |
| `SYNC_STRUCT_ERR` | `prices` absent / format inattendu | **bloquant** → `DEGRADED_STRUCT`, base conservée | ERROR |
| `SYNC_GRANULARITY_ERR` | écart médian timestamps ≠ ~24 h (±10 %) | **bloquant** → `DEGRADED_GRANULARITY`, base conservée | ERROR |
| `SYNC_VOLUME_WARN` | nb points < 360 ou > 370 | **non bloquant** → poursuite, mois manquants en interpolation | WARN |
| `SYNC_STALE_WARN` | point récent daté 1–6 j | **non bloquant** → poursuite | WARN |
| `UNKNOWN_PROJECTION` | identifiant de projection inconnu | HTTP 400, JSON `error` + `message` | — |
| `INSUFFICIENT_CRASH_HISTORY` | option krach, moins de 2 cycles terminés et mesurables | HTTP 503, JSON `error` + `message` | — |
| `INSUFFICIENT_HISTORY` | trop peu de clôtures pour l'ancrage | HTTP 503, JSON `error` + `message` | — |
| `NO_DATA` | base vide | HTTP 503, JSON `error` + `message` | — |
| `PARAM_VALIDATION` | échec validation Pydantic, HTTP 422 | rejet de saisie, JSON `error` + `detail` (Flux §5) | — |
| `INVALID_JSON` | corps de `POST /api/params` vide, illisible ou qui n'est pas un objet JSON | HTTP 400 | — |
| `INTERNAL_ERROR` | exception non gérée dans `/api/forecast` | HTTP 500, JSON `error` ; trace en log | ERROR |

`DB_LOCKED` et `SCHEMA_MISMATCH`, prévus en v1.1, ne sont pas implémentés. `[V2]`

Le mode dégradé applique **quand même** l'interpolation (étape 2) sur les trous bornables par deux `real` (Synchro §4.9). L'application reste pleinement fonctionnelle.

---

## 6. Performance et contraintes non-fonctionnelles

- **Lancement** : `python run.py` démarre waitress sur `127.0.0.1` (port 8000 par défaut, réglable par `BTC_FORECAST_PORT` ; s'il est occupé, les 19 ports suivants sont essayés) puis ouvre un onglet navigateur sur l'URL.
- **Cible lancement → prêt** : `[HYPOTHÈSE]` < 2 s hors latence réseau ; le calcul (~115 lignes × quelques colonnes) est négligeable.
- **Synchro** : 1 appel HTTP (~quelques centaines de ms) + réconciliation de 12 mois.
- **Base** : `monthly_close` ≤ ~(2072−2010)×12 ≈ **744 lignes** ; index PK suffisant. `daily_close` : ~365 lignes par an, soit environ 17 000 en 2072.
- **Quota CoinGecko** : 1 appel/lancement ≪ 10 000/mois.
- **Mémoire** : négligeable (séries en RAM, pas de streaming).

---

## 7. Sécurité

- **Aucune clé en V1** : l'app fonctionne **keyless** (tests et version finale). Aucun secret à gérer, aucune configuration utilisateur. Un hook optionnel `COINGECKO_API_KEY` (variable d'environnement) reste disponible pour les contributeurs souhaitant leur propre clé — **jamais requis, jamais commité**.
- **Liaison réseau** : le serveur Flask écoute sur **`127.0.0.1` uniquement** (jamais `0.0.0.0`) — pas d'exposition réseau, pas d'authentification nécessaire (mono-utilisateur local).
- **Données sensibles** : les paramètres financiers de l'utilisateur restent **locaux** (SQLite), jamais transmis. Aucune donnée personnelle n'est envoyée à CoinGecko (seul un GApi public est appelé).

---

## 8. Tests unitaires cibles

Critères complets en **Plan de tests v1.3** (TF4 Synchro §3.2, §4 ; intégration TF5). Cibles prioritaires côté infra :

| Cas | Input | Output attendu |
|---|---|---|
| Init schéma idempotente | base vide puis relancée | tables créées une fois, pas d'erreur au relancement |
| Upsert `real` > `interpolated` | mois `interpolated` + `real` reçu | écrasé en `real` |
| `real` figé | mois `real` + nouveau `real` reçu | aucune écriture |
| Mode dégradé conserve la base | appel CoinGecko KO | base inchangée, `DEGRADED_API`, interpolation appliquée |
| Garde granularité | timestamps horaires | `SYNC_GRANULARITY_ERR`, mode dégradé |
| Conversion UTC | timestamp ms | clé (année, mois) correcte, y compris 29 février |
| Validation params | `initial_stack = -1` | `PARAM_VALIDATION` ; `= 0` accepté |
| Sélection de projection | `?projection=<id>` / id inconnu | projection renvoyée / HTTP 400 |
| Dashboard hors ligne | page `/` | aucun script distant ; Chart.js servi par `/static/` |
| Clôtures quotidiennes | réponse simulée au lancement | jours clos ajoutés à `daily_close` ; valeurs publiées prioritaires |
| Option krach | `?crash=1` sur chaque projection | prix ≤ tendance ; `crash_outlook` identique sans l'option |

---

## 9. Points d'attention à l'implémentation

- **UTC partout** : `datetime.fromtimestamp(ts/1000, tz=timezone.utc)` ; aucun datetime naïf, aucune dépendance au fuseau machine (Synchro §4.5).
- **`price` en double, pas en `Decimal`** : l'oracle de non-régression est validé sur des doubles IEEE-754 ; changer de représentation invaliderait la tolérance « au cent + `1e-9` ».
- **Garde `real` au niveau DAO** : la hiérarchie `real` > `interpolated` s'enforce dans la couche storage (logique d'upsert), pas seulement dans le module sync. Exception : au lancement, la base de référence publiée fait foi et corrige même un `real` ; le gel ne vaut que pour la synchronisation.
- **Base URL CoinGecko unique** : une clé Demo ajoute seulement l'en-tête `x-cg-demo-api-key`.
- **Serveur** : **waitress** (multiplateforme) ; le serveur de dev Flask n'est jamais utilisé — la doc Flask le proscrit même en usage local mono-utilisateur (**vérifié**).
- **« keyless » ≠ « mode dégradé »** : le fonctionnement sans clé est le **mode standard nominal**, à ne pas confondre avec les états `DEGRADED_*` (échecs de synchro, Synchro §4.9). La parenthèse « (mode dégradé) » de Synchro v1.3 §3.1 ne désigne qu'un rate limit moins stable, pas un échec — clarification portée ici sans rouvrir la Synchro.
- **Lancement navigateur** : ouvrir l'onglet *après* le démarrage effectif du serveur (petit délai ou thread), pour ne pas charger une page avant que waitress n'écoute.
- **Couture Spec 8** : `/api/forecast` transporte le DTO produit par `domain/` ; **le schéma du DTO appartient à la Spec 8**, le transport à la Spec 7. Toute évolution du DTO se reflète des deux côtés.

---

## Décisions tranchées (séance B5)

- ✅ **Stack** : Flask + Pydantic 2.x + SQLite (`sqlite3`) + Python 3.13.
- ✅ **2 specs techniques** : 7 (infra/transverse) + 8 (métier).
- ✅ **Synchronisation** rattachée à la Spec 7 (I/O + base).
- ✅ **Front réutilisé** (`btc_dashboard.html`), repointé SheetJS/ODS → endpoint JSON.
- ✅ **Couture export** : schéma DTO en Spec 8, endpoint en Spec 7.
- ✅ **`price` en `REAL`** (double), cohérent avec l'oracle de non-régression.
- ✅ **Profil persisté** en SQLite (`forecast_params`, profil unique) ; routes `GET`+`POST /api/params`.
- ✅ **Keyless** : pas de clé CoinGecko en tests ni en version finale ; hook clé optionnel pour contributeurs.
- ✅ **waitress** comme serveur (multiplateforme).
- ✅ **`timeout=(5,10)` obligatoire** sur l'appel CoinGecko.
- ✅ **Lancement** : clone + `python run.py` → onglet navigateur (pattern outil portefeuille). Bundle exécutable double-cliquable noté `[V2]`.

## Questions ouvertes

Aucune question structurante en suspens. Points résiduels :

- [ ] **Clarification terminologique Synchro §3.1** (« mode dégradé » pour keyless) : portée ici au niveau technique ; un bump Synchro v1.4 purement rédactionnel reste possible si tu préfères figer la cohérence côté fonctionnel.

---

*Spécification technique 7 (infrastructure & transverse) v1.4. En attente de validation.*
