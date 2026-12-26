# repotopo — consignes pour les agents

- Dépôt **public**. Aucun profil privé ici : les profils vivent hors du dépôt
  (`REPOTOPO_PROFILES`), ceux de Memorithm dans le dépôt privé RemoteOps
  (`ops/repotopo/profiles`). Ne jamais y copier d'extraits de corpus, de chemins
  ou noms de machines, de jetons ni de rapports d'un dépôt privé.
- Bibliothèque standard Python seulement (3.11+). Aucune dépendance à installer.
- L'analyseur ne doit **rien exécuter** du dépôt analysé (pas de cargo, npm, pip,
  go, hooks, sous-modules) : lecture statique seulement.
- Le serveur web écoute uniquement sur `127.0.0.1` ; ne jamais l'exposer.
- Les liaisons proposées sont des **hypothèses** : ne pas les présenter comme des preuves.
- Tests : `python3 -m unittest discover -s tests -v`.
