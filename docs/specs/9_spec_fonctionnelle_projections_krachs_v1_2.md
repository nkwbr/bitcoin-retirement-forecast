# Spécification fonctionnelle — Projections sélectionnables et krachs cycliques

**Projet :** Bitcoin Retirement Forecast (application Python)
**Bloc :** 9 — Projections sélectionnables, projection moyenne, krachs cycliques, sélecteur et graphique des krachs du dashboard
**Version :** v1.2
**Statut :** 🔶 En rédaction — validation de niko attendue
**Historique :** fait évoluer la v1.1. La v1.1 appliquait la chute sommet → creux à une courbe qui est une moyenne sur 12 mois : les creux projetés passaient sous les creux passés. La chute appliquée se mesure désormais par rapport à la moyenne des 12 clôtures mensuelles précédentes, et un creux projeté ne descend plus sous le creux précédent (§4.6, §4.7, §4.9). Le graphique garde les drawdowns sommet → creux.
**Date :** 29 décembre 2026
**Documents parents :** Cadrage v3.0 ; Spec Agrégation v1.3 ; Spec Moteur de prix v1.1 ; Spec Flux v1.1
**Convention de langue :** identifiants, champs, libellés UI et logs en **anglais** ; prose en **français**.

> Le HOW est en Spec technique 8 v1.2, le transport HTTP en Spec technique 7 v1.4, les cas de test en Plan de tests v1.3.

---

## 1. Objectifs du bloc

- **Proposer** cinq projections de prix sélectionnables, toutes prudentes.
- **Partir** du même point pour toutes : l'ancre calculée par l'Agrégation, recalée à chaque nouvelle clôture mensuelle.
- **Appliquer**, sur option, un krach tous les 4 ans à n'importe quelle projection, avec une profondeur extrapolée des krachs déjà enregistrés.
- **Montrer** la profondeur des krachs passés et celle des krachs extrapolés.
- **Produire** la même structure de prix annuels que le Moteur de prix, pour que le module Flux reste inchangé.

---

## 2. Périmètre

### 2.1 Ce que ce bloc fait

Il calcule les prix nominaux annuels de la projection choisie, applique l'option krach, et définit le comportement du sélecteur dans le dashboard.

### 2.2 Ce que ce bloc ne fait pas

- Il ne modifie pas la formule de la power law (Moteur de prix v1.1).
- Il ne calcule ni l'ancre (Agrégation) ni le stack et le runway (Flux).
- Il n'appelle aucune API : toutes les projections sont des formules locales.
- Il ne prédit pas la date réelle d'un krach : il simule un calendrier régulier.
- Il n'affiche pas plusieurs projections superposées. `[V2]`

---

## 3. Données en entrée

| Champ | Type | Source | Obligatoire |
|---|---|---|---|
| `anchor_year` | entier | Agrégation | Oui |
| `anchor_price` | décimal USD, moyenne des 12 dernières clôtures | Agrégation | Oui |
| `mm_anchor` | taux | Agrégation | Oui (power law, et moyenne à travers elle) |
| `inflation_rate` | taux | Paramètre utilisateur (Flux) | Oui (stagnation réelle, et moyenne à travers elle) |
| Clôtures quotidiennes | série `day`, `price` : sommets et creux publiés, plus les jours synchronisés | Base persistante | Oui si l'option krach est active |
| Clôtures mensuelles | série `month`, `price` | Base persistante | Oui si l'option krach est active |
| `projection` | identifiant | Dashboard | Non, défaut `power_law` |
| `crash` | booléen | Dashboard | Non, défaut inactif |

---

## 4. Règles fonctionnelles

Notations : `P0 = anchor_price`, `n = année − anchor_year`. À l'ancre, toute projection vaut `P0`. Les années projetées vont de `anchor_year + 1` à `HORIZON` (2072).

### 4.1 Liste des projections

| Identifiant | Libellé UI | Règle |
|---|---|---|
| `power_law` (défaut) | Power law (bear) | Moteur de prix v1.1 |
| `gold_share` | Gold share (bear) | §4.2 |
| `vaneck_bear` | VanEck bear | §4.3 |
| `real_stagnation` | Real stagnation | §4.4 |
| `average` | Average of all projections | §4.5 |

Dans tous les cas, `arr_theo(année) = prix(année) / prix(année − 1) − 1`.

### 4.2 Part de l'or

La part du Bitcoin dans la valeur totale de l'or suit une courbe logistique, de sa part à l'ancre vers un plafond.

```
valeur_or(année) = 26,32e12 × 1,03 ^ (année − 2026)
part_0 = P0 × offre_btc(anchor_year) / valeur_or(anchor_year)

si part_0 >= 0,10 × 0,95 ou anchor_year >= 2050
alors part(année) = part_0
sinon
    r = (0,10 − part_0) / part_0
    k = ln( 0,95 / 0,05 × r ) / (2050 − anchor_year)
    part(année) = 0,10 / ( 1 + r × e^(−k × n) )

prix(année) = part(année) × valeur_or(année) / offre_btc(année)
```

La part atteint donc 95 % du plafond en 2050. Si le Bitcoin est déjà à ce niveau ou au-dessus, sa part reste constante : pas de saut, et pas de gain supplémentaire face à l'or.

`offre_btc(année)` est l'offre émise en fin d'année, calculée avec le calendrier des halvings : 210 000 blocs par palier, récompense initiale de 50 BTC, 52 560 blocs par an, hauteur 980 813 estimée fin 2026. L'émission s'arrête quand la récompense passe sous 1 satoshi.

### 4.3 VanEck bear

```
prix(année) = P0 × 1,02 ^ n
```

Le taux de 2 % est la croissance annuelle du cas « bear » publié par VanEck le 8 janvier 2026. Seul le taux est repris : le point de départ reste `P0`.

### 4.4 Stagnation réelle

```
prix(année) = P0 × (1 + inflation_rate) ^ n
```

Le pouvoir d'achat d'un bitcoin reste constant. Cette projection sert de stress test.

### 4.5 Moyenne

```
prix(année) = ( power_law × gold_share × vaneck_bear × real_stagnation ) ^ (1/4)
```

Moyenne **géométrique**, année par année, des quatre autres projections. Elle évite que la courbe la plus haute domine le résultat. C'est un scénario central pratique, pas une prévision plus fiable.

### 4.6 Mesure des krachs passés

Les cycles sont des fenêtres fixes de 4 années civiles : 2009-2012, 2013-2016, 2017-2020, 2021-2024, 2025-2028, etc.

```
pour chaque fenêtre :
    drawdown = plus forte baisse entre une clôture quotidienne et le plus haut
               déjà atteint dans la même fenêtre
    fenêtre terminée si la base contient une clôture datée du 31 décembre de sa
               dernière année, ou d'un jour postérieur
```

Une clôture quotidienne est le prix à 24:00 UTC. La même mesure vaut pour tous les cycles. Les extrêmes en séance ne sont pas utilisés : ils varient d'une plateforme à l'autre, surtout en 2011.

| Cycle | Sommet | Creux | Drawdown |
|---|---|---|---|
| 2009-2012 | 8 juin 2011, 29,03 $ | 18 novembre 2011, 2,11 $ | −92,7 % |
| 2013-2016 | 4 décembre 2013, 1 134,93 $ | 14 janvier 2015, 175,64 $ | −84,5 % |
| 2017-2020 | 16 décembre 2017, 19 640,51 $ | 15 décembre 2018, 3 185,07 $ | −83,8 % |
| 2021-2024 | 8 novembre 2021, 67 541,76 $ | 9 novembre 2022, 15 758,29 $ | −76,7 % |
| 2025-2028 (en cours) | 6 octobre 2025, 124 824,45 $ | mis à jour à chaque lancement | environ −65,5 % au 5 décembre 2026 |

**Seconde mesure : la chute sous la moyenne.** Une projection est une moyenne annuelle, pas un sommet. Pour chaque cycle, on mesure donc aussi :

```
moyenne_12m = moyenne des 12 clôtures mensuelles qui précèdent le mois du creux
sous_moyenne = 1 − prix du creux / moyenne_12m
```

| Cycle | Prix du creux | Moyenne 12 mois | Sous la moyenne |
|---|---|---|---|
| 2009-2012 | 2,11 $ | 5,09 $ | −58,6 % |
| 2013-2016 | 175,64 $ | 500,99 $ | −64,9 % |
| 2017-2020 | 3 185,07 $ | 7 993,19 $ | −60,2 % |
| 2021-2024 | 15 758,29 $ | 33 570,13 $ | −53,1 % |
| 2025-2028 (en cours) | 43 018 $ | 72 894,22 $ | −41,0 % |

Un cycle sans 12 clôtures mensuelles avant son creux, ou dont le creux n'est pas sous cette moyenne, n'entre pas dans l'extrapolation.

**Sources des données.**

- Les sommets et creux publiés viennent de Coin Metrics (`PriceUSD`), comme la base de clôtures mensuelles. Ils sont livrés dans `data/seed_cycle_extremes.csv` et régénérés avec elle.
- Le cycle en cours est complété à chaque lancement par les clôtures quotidiennes déjà contenues dans la réponse CoinGecko des 365 derniers jours. Il n'y a aucun appel supplémentaire.
- Le creux du 5 décembre 2026 (environ 43 018 $ en clôture, 40 800 à 40 900 $ en séance selon la plateforme) entre en base à la première synchronisation. Tant qu'aucune synchronisation n'a abouti, le cycle en cours affiche −49,1 %, le dernier creux publié.
- Si l'application n'est pas lancée pendant plus d'un an, un creux peut manquer jusqu'à la publication suivante.

### 4.7 Profondeur des krachs futurs

```
ln(mesure) = a + b × (début de fenêtre)      régression linéaire, fenêtres terminées seulement
mesure(krach futur) = min( 0,95 ; e^(a + b × début de sa fenêtre) )

faite deux fois, sur les mêmes cycles :
    drawdown      sommet → creux        affiché dans le graphique
    sous_moyenne  moyenne 12 mois → creux   appliqué à la projection
```

- Le cycle en cours est affiché mais n'entre pas dans le calcul tant que sa fenêtre n'est pas terminée, car son creux peut encore se creuser.
- Le calcul se met à jour seul : le cycle 2025-2028 sera intégré avec la clôture du 31 décembre 2028.

| Krach | Sommet → creux (affiché) | Sous la moyenne (appliqué) |
|---|---|---|
| 2030 | −68,8 % | −51,8 % |
| 2034 | −64,9 % | −49,8 % |
| 2038 | −61,2 % | −48,0 % |
| 2070 | −38,5 % | −35,5 % |

### 4.8 Calendrier des krachs

Les années de creux sont 2026 + 4k. Ce calage suit les creux de fin 2018, fin 2022 et le marché baissier de 2026 ; celui du cycle 2013 est tombé en janvier 2015.

```
krachs appliqués = années de creux comprises entre anchor_year + 1 et HORIZON
```

Un krach tombant l'année d'ancre n'est pas appliqué : ses effets sont déjà, au moins en partie, dans la moyenne des 12 dernières clôtures.

### 4.9 Application à une projection

Une projection est une tendance lissée, sans sommet : une moyenne annuelle. La chute appliquée est donc `sous_moyenne`, pas le drawdown sommet → creux.

```
plancher = prix du creux du dernier cycle dont l'année de creux prévue est ≤ anchor_year
           (le cycle en cours compte seulement si son creux date de l'année prévue ou après,
            et n'est pas au-dessus de la moyenne 12 mois ; sinon, cycle précédent)

pour chaque krach, dans l'ordre :
    prix_creux = max( prix(creux) × (1 − sous_moyenne) ; plancher )
    prix_creux = min( prix_creux ; prix(creux) )        jamais au-dessus de la tendance
    plancher   = max( plancher ; prix_creux )
    ratio(creux) = prix_creux / prix(creux)

ratio(creux + 1) = ratio(creux) ^ (2/3)
ratio(creux + 2) = ratio(creux) ^ (1/3)
ratio(creux + 3) = 1                       retour sur la tendance, année du sommet suivant
prix_avec_krach(année) = prix(année) × ratio(année)
```

- **Plancher.** Dans les cinq cycles connus, chaque creux est resté au-dessus du précédent. Un creux projeté ne descend donc pas sous le précédent, sauf si la projection elle-même passe dessous : il n'y a alors pas de krach.
- Creux de 2030 avec une inflation de 5 % : 52 k$ (power law), 46 k$ (part de l'or), 44 k$ (moyenne), 43 k$ (stagnation réelle et VanEck). VanEck et la stagnation réelle sont retenus par le plancher (38,1 et 42,7 k$ sans lui).
- Le plancher s'applique au résultat final. Pour `average`, il porte sur la moyenne, pas sur chaque composante.
- Le prix ne dépasse jamais la tendance : aucune bulle n'est ajoutée. L'option pénalise les ventes, mais elle rend moins chers les achats DCA faits pendant un krach. Pour un profil qui accumule encore, le stack et parfois le runway peuvent donc s'améliorer.
- Toute l'année de creux est valorisée au prix du creux. C'est sévère pour les ventes de cette année-là, et favorable aux achats.
- Le krach de 2070 n'a pas fini de se résorber à l'horizon : le prix 2072 vaut 86,4 % de la tendance, ou plus si le plancher a joué en 2070.

---

## 5. Cas de rejet

| Motif | Condition de déclenchement | Comportement aval |
|---|---|---|
| `UNKNOWN_PROJECTION` | identifiant absent du §4.1 | calcul refusé ; le dashboard revient à `power_law` |
| `INSUFFICIENT_CRASH_HISTORY` | option krach active et moins de 2 fenêtres terminées et mesurables (§4.6) | calcul refusé ; le dashboard désactive l'option |

---

## 6. Données en sortie

| Champ | Type | Destination | Remarques |
|---|---|---|---|
| `nominal_price` par année | décimal USD | Flux, export | seule jointure avec le Flux, inchangée |
| `arr_theo` par année | taux | export, dashboard | négatif l'année d'un krach |
| `projection` | identifiant | export, dashboard | projection utilisée |
| `crash_cycles` | booléen | export, dashboard | option appliquée ou non |
| `projections` | liste `id`, `label`, `summary` | dashboard | alimente le menu |
| `crash_outlook` | cycles passés et krachs extrapolés | dashboard | fourni même si l'option est inactive ; `null` si moins de 2 fenêtres terminées et mesurables |

---

## 7. Paramètres configurables

Aucune constante de ce bloc n'est réglable par l'utilisateur ; elles sont ajustables par release. Seule son inflation, déjà saisie pour les dépenses, pilote la stagnation réelle et, à travers elle, la moyenne.

| Paramètre | Rôle | Valeur initiale | Nature |
|---|---|---|---|
| `GOLD_MARKET_VALUE` | valeur totale de l'or | 26,32e12 USD | relevé de fin décembre 2026, à rafraîchir |
| `GOLD_GROWTH` | croissance de la valeur de l'or | 3 %/an | hypothèse |
| `GOLD_SHARE_CAP` | plafond de part | 10 % | hypothèse |
| `GOLD_SHARE_REACHED`, `GOLD_SHARE_CAP_YEAR` | niveau atteint et échéance | 95 % en 2050 | hypothèse |
| `VANECK_BEAR_GROWTH` | croissance VanEck bear | 2 %/an | publié |
| `BLOCK_HEIGHT_REF` | hauteur de bloc fin 2026 | 980 813 | estimation, à rafraîchir avec l'or |
| `REFERENCE_YEAR` | année des deux relevés | 2026 | à changer avec eux |
| `TROUGH_YEAR_REF`, `CYCLE_YEARS` | calendrier des creux | 2026, 4 ans | calage historique |
| `CRASH_RECOVERY_YEARS` | retour à la tendance | 3 ans | hypothèse prudente |
| `MAX_DRAWDOWN` | borne de sécurité | 95 % | garde-fou |

---

## 8. Comportement du dashboard et diagrammes

- Un menu **Projection** et une case **Crash every 4 years** sont placés sous l'en-tête. Les deux se combinent librement.
- Tout changement recalcule l'ensemble du dashboard : KPI, graphiques, tableau.
- Les deux choix sont mémorisés par le navigateur, et non dans le profil de paramètres.
- Le plateau d'ARR n'est affiché que pour `power_law`.
- La carte **Estimated runway** est rouge sous 10 ans, orange de 10 à 29 ans, verte à partir de 30 ans ou si le stack ne s'épuise pas.
- Un graphique **Crash depth** montre la profondeur de chaque cycle sur un axe de temps. Il n'apparaît que si l'option krach est active :
  - krachs passés mesurés : trait plein, points pleins, placés à la date du creux ;
  - cycle en cours : point isolé d'une autre couleur, « so far » ;
  - krachs extrapolés : trait pointillé, points creux.
  - Chaque point porte sa valeur, de sommet à creux. Le sous-titre le précise, car la chute appliquée à la projection est plus faible (§4.7).
- Quand l'option krach est active, les courbes de prix et d'ARR sont tracées en segments droits, pour ne pas dépasser autour d'un krach.
- Quand l'option krach est active, une ligne affiche les cycles passés, le cycle en cours et les prochains krachs extrapolés, tous de sommet à creux, puis la chute appliquée sous la projection.

```mermaid
flowchart LR
    AGG["Agregation : ancre"] --> SEL{"Projection choisie"}
    INF["Inflation utilisateur"] --> SEL
    SEL --> PRICE["Prix annuels"]
    PRICE --> OPT{"Option krach ?"}
    OPT -->|"non"| FLOW["Flux : stack et runway"]
    HIST["Clotures quotidiennes et mensuelles"] --> FIT["Drawdowns passes et extrapolation"]
    FIT --> CRASH["Application des krachs"]
    OPT -->|"oui"| CRASH
    CRASH --> FLOW
```

---

## 9. Limites et questions ouvertes

**Limites assumées**

- L'extrapolation repose sur **4 cycles terminés**. C'est très peu : elle donne un ordre de grandeur, pas une prévision. En intégrant dès maintenant le cycle en cours (environ −65,5 % depuis le sommet, −41 % sous la moyenne), le krach de 2030 passerait de −68,8 % à environ −63 % dans le graphique, et de −51,8 % à environ −42 % sur la projection.
- **La chute sous la moyenne baisse moins régulièrement** que le drawdown : 58,6 → 64,9 → 60,2 → 53,1 %. La baisse extrapolée tient surtout au cycle 2021-2024 : sans lui, les krachs s'aggraveraient (−64 % en 2030, −73 % en 2070). Sans le cycle 2009-2012, ils seraient plus légers (−44 % en 2030, −16 % en 2070).
- La moyenne 12 mois mesurée contient déjà une partie de la baisse, alors que la projection n'en contient pas. La chute appliquée est donc plutôt sous-estimée.
- La baisse de profondeur d'un krach à l'autre vient des données, elle n'est pas imposée. Un cycle nettement plus profond pourrait inverser la tendance.
- À la clôture de janvier 2030, `anchor_year` passe à 2030 et le krach de 2030 cesse d'un coup d'être appliqué, alors qu'un seul mois de 2030 est dans la moyenne. Le runway sautera à ce moment-là. Même effet tous les 4 ans.
- Le plancher repose sur cinq cycles : c'est une régularité, pas une garantie. Il rend l'option moins sévère.
- Tant que le cycle en cours n'est pas terminé, son creux peut encore baisser, et le plancher avec lui. Pendant une année de creux, une première baisse peut donc servir de plancher trop haut jusqu'au vrai creux. Avant la première synchronisation, le plancher est le dernier creux publié (63 495 $ le 5 février 2026), donc trop haut.
- L'option peut améliorer le résultat d'un profil encore en phase d'achat (§4.9).
- Part de l'or avec une ancre tardive : la montée vers 2050 se comprime. Avec 3 % de part, la première année ferait +64 % pour une ancre en 2045.
- Si le creux d'un cycle manque en base quand sa fenêtre se termine, ce cycle entre dans l'extrapolation avec une profondeur trop faible. Sans le creux du 5 décembre 2026, un calcul intégrant ce cycle ramènerait le krach de 2030 de −63 % à −50 % (affiché) et de −42 % à −37 % (appliqué). Les sommets et creux doivent donc être republiés avant décembre 2027.
- Une clôture quotidienne synchronisée n'est jamais corrigée, sauf si la base publiée contient ce jour.
- Rien ne garantit que le rythme de 4 ans se maintienne.
- La part de l'or dépend directement de deux hypothèses, le plafond et la croissance de l'or.

**Décisions prises par niko (29 décembre 2026)**

- ✅ Rainbow Chart écarté : c'est une power law, donc un doublon.
- ✅ Formules locales, sans API supplémentaire.
- ✅ Power law bear à 30 % de la croissance théorique.
- ✅ Même point de départ pour toutes les projections, recalé chaque mois.
- ✅ Ajout d'une projection moyenne.
- ✅ Krachs tous les 4 ans, de moins en moins profonds, extrapolés des cycles enregistrés.
- ✅ Krachs mesurés sur les vrais sommets et creux, et non sur les clôtures mensuelles.
- ✅ Sommets et creux pris en clôture quotidienne, et non en séance.
- ✅ Cycle en cours exclu de l'extrapolation tant qu'il n'est pas terminé.
- ✅ Moyenne géométrique.
- ✅ Part de l'or : plafond de 10 %, atteint à 95 % en 2050, or à +3 %/an.
- ✅ Krach de l'année d'ancre non appliqué.
- ✅ Toute l'année de creux valorisée au prix du creux.
- ✅ Retour à la tendance en 3 ans, sans dépassement.
- ✅ Chute appliquée mesurée depuis la moyenne 12 mois, et plancher au creux précédent.
- ✅ Visualisation des krachs passés et projetés dans l'interface, seulement quand l'option est cochée.

---

## 10. Glossaire

| Terme | Définition |
|---|---|
| **Projection** | Série de prix nominaux annuels, de l'ancre à 2072 |
| **Drawdown** | Baisse maximale entre un sommet et le creux suivant, en % du sommet |
| **Sous la moyenne** | Écart entre le creux et la moyenne des 12 clôtures mensuelles qui le précèdent, en % |
| **Plancher** | Prix du creux précédent, sous lequel un creux projeté ne descend pas |
| **Creux** | Point bas d'un cycle ; pour une projection, année où la chute est la plus forte |
| **Tendance** | Prix de la projection sans l'option krach |
| **Fenêtre** | Période fixe de 4 années civiles servant à mesurer un cycle |
