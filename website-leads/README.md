# Service de prospects du site vitrine

Reçoit le formulaire du site (`POST /api/leads`). Processus, réseau et base SQLite séparés de l'application :
aucun import de `backend/`, aucun accès à PostgreSQL, aucune route de lecture publique.

Protections : origine vérifiée, validation stricte côté serveur, pot de miel, limite par adresse et globale,
corps borné à 32 Ko, consentement obligatoire, pas d'adresse IP conservée, courriel d'alerte sans donnée personnelle.

| Variable | Rôle |
|---|---|
| `LEADS_DATABASE`, `LEADS_ORIGIN`, `LEADS_RETENTION_DAYS` | obligatoires ; la durée de conservation est une décision humaine |
| `LEADS_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `LEADS_MAIL_FROM`, `LEADS_MAIL_TO` | alerte facultative (STARTTLS) |

Suivi : `python cli.py list | show | status | note | export | stats | purge | delete`.

## Limites

- Pas d'interface web de suivi commercial : elle demande authentification et rôles, à traiter avec le CMS.
- `purge` doit être planifiée ; aucune tâche n'est installée. La limite de débit repart à zéro au redémarrage.
- Sauvegarde du volume non configurée. `compose.example.yml` n'a été ni appliqué ni testé sur le VPS.
