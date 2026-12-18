# Registre des risques ouverts — MineFleet360

Revue documentaire du 22 novembre 2026, base main@76850401ce97df81ab9815bffaf51f6ac492d56f. Complète le [GO/NO-GO](../qa/GO_NO_GO.md) et le [constat de reprise](../audit/REPRISE_2026-11-22.md) ; ne remplace pas leurs décisions. Aucune preuve terrain nouvelle. Dernier score officiel connu : 86/100 (17 novembre), non recalculé.

## Registre priorisé

Les responsables ci-dessous sont des rôles proposés, pas des personnes désignées. Tous les risques restent ouverts jusqu'à validation de leur preuve de clôture.

| ID | Risque | Priorité | Dernier constat | Responsable proposé | Preuve de clôture |
|---|---|---|---|---|---|
| R01 | Dérive REC et migration | P0 | Dernier reçu rc.6 / schéma 0072 le 17 nov ; état actuel inconnu | Exploitation | Audit réel, version et schéma rapprochés, release/rollback approuvés et prouvés |
| R02 | Perte de données / restauration | P0 | RPO/RTO coffre externe non démontrés | Exploitation | Restauration isolée chronométrée, intégrité et seuils validés |
| R03 | Fuite inter-tenant | P0 | Contrôles et E2E synthétiques ; recette réelle à confirmer | Sécurité / QA | Recette croisée A/B sur REC, refus et traces expurgées |
| R04 | Confidentialité GPS conducteurs | P0 | Validation juridique absente | Produit / juriste | Avis professionnel, finalités, accès, rétention, information approuvés |
| R05 | Traceurs incompatibles | P0 | Aucun modèle/firmware certifié | Télématique | Qualification banc et terrain par modèle |
| R06 | GPS indisponible en réseau faible | P0 | Références différées #489–506 ; Android natif non réalisé | Mobile / QA | Qualification physique D2/D3, réseau dégradé, séparation live/historique |
| R07 | Latence GPS ou capacité insuffisante | P0 | Outils de mesure livrés, seuils réels non signés | SRE / Produit | Benchmarks staging, p95/p99 et seuils métier approuvés |
| R08 | Incident non détecté | P0 | Dernier reçu : timer désactivé ; état actuel inconnu | SRE | Supervision effective, alerte reçue et exercice documenté |
| R09 | Instabilité des E2E terrain | P1 | #507 : timeout HSE Android, relance verte ; récurrence connue | QA / Frontend | Diagnostic reproductible et correction de cause, sans suppression de tests |
| R10 | Offre commercialement non viable | P0 commercial | Tarif/contrat/SLA non approuvés | Direction / Produit | Coût-servi, entretiens clients, offre et SLA validés |
| R11 | Régression sur migrations et modules récents | P0 avant release | Lots #478–487 non attestés sur REC | QA / Exploitation | Recette finance, MFA, offline et migrations sur release exacte |

## Mise à jour du 18 décembre 2026 (P11-21, base main@de73d0fb)

Revue interne de sécurité, sans accès à la recette ni à la production. Détail et preuves :
[dossier pour l'auditeur externe](DOSSIER_AUDIT_EXTERNE.md) (audit **interne**, ne vaut pas certification).

| ID | Risque | Priorité | Dernier constat | Responsable proposé | Preuve de clôture |
|---|---|---|---|---|---|
| R03 (complément) | Fuite inter-tenant | P0 | Recette : 164 lectures croisées, 0 fuite le 16-12, mais sur `0c144291`, **avant** cockpits (#1055), rapports (#1061) et API analytique (#1073). Code : même 404 / même 403 prouvés par test sur ces surfaces (P11-21) | Sécurité / QA | Sonde d'isolation rejouée sur la recette après déploiement de ces surfaces, étendue à `/cockpits`, `/reports`, `/analytics/*` |
| R-P1121-1 | Protections de `main` incomplètes : `SAST Python`, `Secret scanning`, `backup-restore`, `ops-monitoring` non requis ; `strict` et `enforce_admins` à `false` ; analyse de secrets GitHub et protection à la poussée désactivées sur un dépôt public ; règle de revue à confirmer (réponses de l'API incohérentes) | P1 | Lecture seule du 18-12, aucun réglage modifié | Propriétaire du dépôt | Réglages appliqués par le propriétaire et relus (`gh api …/branches/main/protection`) |
| R-P1121-2 | Synthèse IA : contrôle de fidélité sur les nombres seulement ; un texte sans chiffre contraire aux constats serait affiché comme rédigé par le modèle | P1 avant activation de l'IA | Passerelle coupée par défaut ; injection de consignes impossible par les données (seuls libellés fixes et entiers partent, test P11-21) | Produit / IA | Contrôle de sens (ou relecture humaine obligatoire) décidé et testé avant activation |
| R-P1121-3 | SAST limité aux constats de gravité et confiance élevées (`bandit -lll -iii`) ; pas d'analyse CodeQL | P2 | Configuration lue le 18-12 | Sécurité | Seuil décidé ; constats moyens triés une fois |
| R-P1121-4 | Aucun audit indépendant ni test d'intrusion | P0 avant commercialisation | Dossier préparé, auditeur non désigné | Direction | Rapport d'un auditeur indépendant, constats traités |

Trous comblés par des tests dans cette revue (aucun défaut de code trouvé) : oracle d'existence de l'API
analytique, des rapports et des cockpits ; neutralisation des formules de bout en bout dans les exports ;
contenu exact envoyé à la passerelle IA (aucune saisie, aucune autre société), absence de la demande et de la
réponse dans les journaux ; clé IA réservée au conteneur de l'API ; CSP, en-têtes des proxys et de l'API ;
réponses des nouvelles surfaces jamais conservées par le service worker.

## Actions sans accès terrain

- R09 : isoler l'instabilité du démarrage HSE et conserver des diagnostics expurgés, sans jets d'authentification ni coordonnées.
- R06 : utiliser le dossier [qualification Android](../qa/GPS_ANDROID_PHYSICAL_QUALIFICATION.md) pour demander l'inventaire P1/P2 ; ne pas démarrer D2-b avant autorisation.
- R05 : préparer la demande technique fournisseur selon le protocole de qualification déjà publié.
- R10 : utiliser le protocole de validation facturation existant ; ne pas inventer de prix.

## Actions nécessitant une décision / accès

- Priorité immédiate : audit REC lecture seule puis rapprochement migrations ; aucun apply sans accord.
- Restauration externe et exercice de supervision avec environnement isolé et accord distinct.
- Juriste, fournisseur de traceur, deux Android physiques ; preuve datée et synthétique jusqu'à autorisation de pilote.
- Validation commerciale par les responsables avant toute contractualisation.

## Règle de décision

Tout P0 ouvert empêche la décision correspondante de passage. GO préparation de pilote fermé uniquement, NO-GO commercial généralisé. La clôture exige date, environnement, commit, résultat, preuve expurgée et approbateur ; un test CI vert ou un document nouveau ne suffit pas pour clore un risque terrain. Ne pas publier de secrets ni données personnelles.
