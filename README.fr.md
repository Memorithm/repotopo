# repotopo

[English](README.md) · **Français**

Analyseur de topologie de dépôts GitHub : il reconstruit le graphe réel des
modules d'un dépôt, repère ce qui n'est relié à rien, propose des liaisons à
faire et rédige un prompt global de correction. Fenêtre web locale avec une
structure 3D animée, serveur MCP, ligne de commande.

Python 3.11+, bibliothèque standard seulement. Rien du dépôt analysé n'est
exécuté (lecture statique, clone nu sans hooks ni sous-modules).

## Démarrage

```bash
python3 -m repotopo serve            # http://127.0.0.1:8765/
```

Saisir `owner/repo`, `owner/repo@branche`, `owner/repo@pull/123/head` ou une
URL `https://github.com/owner/repo`. Les analyses sont gardées dans
`~/.cache/repotopo` (modifiable avec `REPOTOPO_HOME`) et rouvrables depuis la
fenêtre. Une révision déjà analysée n'est pas recalculée (case « recalculer »).

Dépôts privés : exporter `GITHUB_TOKEN` (ou `REPOTOPO_GITHUB_TOKEN`) avant de
lancer. Le jeton passe par l'environnement de git, jamais dans l'URL, la ligne
de commande ou le disque.

## Ligne de commande

```bash
python3 -m repotopo analyze owner/repo [--weeks 8] [--base REV] [--force]
python3 -m repotopo compare owner/repo@main owner/repo@ma-branche
python3 -m repotopo local CHEMIN --repo owner/repo [--rev SHA] [--out DOSSIER]
python3 -m repotopo mcp
```

Chaque analyse produit `index.html` (page autonome, hors ligne), `report.json`,
`report.md` (bilan de la dernière fusion) et `prompt.md`.

## Serveur MCP

`.mcp.json` à la racine déclare le serveur pour Claude Code. Ailleurs :

```json
{"mcpServers": {"repotopo": {"command": "python3", "args": ["-m", "repotopo", "mcp"], "cwd": "/chemin/vers/repotopo"}}}
```

Outils : `analyze_repo`, `list_issues`, `suggest_links`, `get_prompt`,
`get_layers`, `get_module`, `compare_revisions`, `list_reports`.

## Ce que l'analyse lit

| Langage | Paquet | Module | Exécutables et tests |
|---|---|---|---|
| Rust | crate (Cargo.toml lu en TOML, sans cargo) | `mod` de lib.rs | bins, exemples, tests, benches |
| Python | dossier racine avec `__init__.py` | sous-module de 1er niveau | `if __name__ == "__main__"`, `__main__.py`, `[project.scripts]`, `test_*.py` |
| JS / TS | `package.json` | 1er élément sous `src/` | `bin` du package, `*.test.*`, `*.spec.*` |
| Go | `go.mod` | dossier de paquet | `package main`, `*_test.go` |

Plus : workflows GitHub (exécutables lancés, filtres de tests vides, scripts
absents), historique git (activité, co-modifications, échantillons
hebdomadaires), documents qui citent des fichiers disparus, couches nommées
(préfixe + numéro) repérées automatiquement.

### Statuts d'un module

produit · lancé en CI ou par un lanceur · exécutable jamais lancé · API
publique (bibliothèque) · tests en CI · tests seulement · chaîne morte ·
orphelin. Une façade de réexport n'est jamais traitée comme du code mort.

### Classes de preuve

L'outil établit l'**atteignabilité statique** et l'**invocation déclarée**. Il
ne mesure ni la contribution à une décision (sauf via une carte ou un
instantané de profil) ni l'efficacité. Les liaisons proposées sont des
hypothèses (dépendances communes, co-modifications, noms proches) à vérifier.

## Profils

Un profil facultatif affine l'analyse d'un dépôt. Les profils ne sont pas dans
ce dépôt : `REPOTOPO_PROFILES` désigne leur dossier racine, organisé en
`<owner>/<repo>/` (minuscules) :

- `config.json` : `product_entries` (cibles produit), `application` (`true` :
  un module public sans usage interne est orphelin, au lieu d'API publique),
  `accepted` (clé de problème → raison), `prompt_rules`, `activity_days`,
  `giant_module_loc` ;
- `external_launchers.json` : lancements relevés dans d'autres dépôts ;
- `overlays/*.json` : cartes d'architecture dont chaque élément porte une preuve
  vérifiée dans le code ;
- `snapshots/*.json.gz` : mesures avec empreintes des sources (périmées si le
  code change).

```bash
REPOTOPO_PROFILES=~/mes-profils python3 -m repotopo analyze owner/repo
```

Un profil peut contenir des éléments privés : gardez-le dans un dépôt privé.

## Langues

L'interface et les textes générés existent en anglais (par défaut), français,
japonais et coréen : sélecteur en haut du rapport et de la fenêtre web, option
`lang` des outils MCP (`list_issues`, `suggest_links`, `get_module`,
`get_prompt`). `prompt.md` et `report.md` sont en anglais ; le rapport embarque
le prompt global dans les quatre langues. Catalogues : `repotopo/locales/*.json`.

## Sécurité

- Serveur web sur `127.0.0.1` seulement ; requêtes POST avec en-tête
  `X-Repotopo` et origine locale ; hôte vérifié (anti-rebinding DNS).
- Révisions extraites par `git archive` en flux : liens et fichiers spéciaux
  ignorés, chemins remontants refusés, entrées, octets et durée bornés, dossier
  temporaire supprimé en cas d'échec.
- Noms de dépôts et références validés (pas d'option déguisée en révision).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Licences des bibliothèques embarquées : `repotopo/vendor/LICENSES.txt`
(Cytoscape.js, fCoSE, 3d-force-graph avec three.js, MIT).
