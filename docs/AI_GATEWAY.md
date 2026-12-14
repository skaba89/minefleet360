# Passerelle IA DSIG (P06-D)

**État : code prêt, coupé par défaut. Aucun échange réel avec la passerelle n'a été effectué.** Les tests utilisent un serveur HTTP local qui imite son contrat.

## Usage

Un seul : le bouton « Rédiger une synthèse » de l'écran Qualité des données (`GET /api/v1/data-quality/summary`, même permission que le rapport). Le texte est d'abord calculé par l'application ; la passerelle ne fait que le reformuler. Aucune décision n'en dépend.

## Ce qui part

Des libellés fixes, des totaux et la durée de la période. Ni société, ni site, ni engin, ni personne. La demande, la réponse et la clé ne sont pas journalisées ; seuls le résultat et la durée le sont (`app.ai_gateway`).

## Contrat relevé

Lecture de `dsig-ai-gateway@fe1ecf6` (13 décembre 2026) : `POST /v1/chat`, clé `Bearer` de portée `chat`, corps `{prompt, max_tokens}` (6 000 caractères, 256 jetons au plus), champs inconnus refusés, une seule inférence à la fois côté passerelle.

Le SDK `dsig_gateway` n'est pas utilisé : il n'est pas publié sur un registre de paquets, et un seul appel est nécessaire.

## En cas de problème

| Situation | Raison affichée à l'API | Effet |
|---|---|---|
| Passerelle coupée | `DISABLED` | texte calculé, aucun appel |
| Quota, saturation, appel déjà en cours dans ce processus | `BUSY` | texte calculé |
| Clé ou demande refusée | `REFUSED` | texte calculé |
| Panne, délai dépassé, coupe-circuit ouvert | `UNAVAILABLE` | texte calculé |
| Réponse hors contrat | `INVALID_RESPONSE` | texte calculé |
| Nombre absent du rapport, ou phrase coupée | `UNFAITHFUL` | texte du modèle écarté |

Un appel n'est jamais rejoué. Trois échecs de suite suspendent les appels 60 secondes, par processus. La connexion PostgreSQL est rendue avant l'attente.

**Limite :** le contrôle porte sur les nombres, pas sur le sens. Un texte peut associer un bon nombre au mauvais constat ; l'écran demande donc de relire et les totaux restent affichés dessous.

## Activation (accord du propriétaire requis)

1. Émettre dans la passerelle une clé dédiée à MineFleet, de portée `chat` seulement.
2. Donner à l'API un accès réseau privé à la passerelle.
3. Renseigner `MF_AI_GATEWAY_URL`, `MF_AI_GATEWAY_API_KEY`, puis `MF_AI_GATEWAY_ENABLED=true` et redémarrer l'API. Une adresse en HTTP public ou une clé de moins de 32 caractères empêche le démarrage.
4. Vérifier un échange réel en recette et mesurer la durée : le délai est de 20 s (`MF_AI_GATEWAY_TIMEOUT_SECONDS`, 60 au plus).

Retour arrière : `MF_AI_GATEWAY_ENABLED=false` et redémarrage.
