<p align="center">
  <img src="repotopo/site/hero.svg" width="100%" alt="Illustration de modules, de leurs connexions et d’une liaison manquante">
</p>

<h1 align="center">RepoTopo</h1>
<p align="center"><strong>Comprendre les connexions du code. Repérer celles qui manquent.</strong></p>

[English (primary documentation)](README.md) · **Français**

**Interface disponible :** anglais (par défaut) · français · 日本語 (japonais, Japon) · 한국어 (coréen, Corée du Sud).

Analyseur de topologie de dépôts GitHub : il reconstruit le graphe réel des
modules d'un dépôt, repère ce qui n'est relié à rien, propose des liaisons à
faire et rédige un prompt global de correction. Fenêtre web locale avec une
structure 3D animée, serveur MCP, ligne de commande.

Python 3.11+, bibliothèque standard seulement. Rien du dépôt analysé n'est
exécuté (lecture statique, clone nu sans hooks ni sous-modules).

## Installation

**Windows 10/11 — [Télécharger le dernier installateur depuis Releases](https://github.com/Memorithm/repotopo/releases/latest/download/RepoTopo-Setup.exe).**
C’est le lien permanent unique. Chaque nouvelle version fusionnée sur main est
publiée dans Releases après réussite des tests et de l’installation Windows.
Les anciennes versions et leurs sommes de contrôle restent inchangées. Lancez l’installateur téléchargé. Il apporte son propre Python et son propre Git, ne demande pas de
droits administrateur et ajoute un raccourci *RepoTopo* (menu Démarrer, bureau
en option) qui ouvre la fenêtre dans le navigateur. L'installeur n'est pas
encore signé : si SmartScreen avertit, choisissez *Informations
complémentaires* puis *Exécuter quand même* ; son SHA-256 est publié à côté.

Pour Linux et macOS, une commande dans le terminal (Python 3.11+ et git requis) :

```bash
# Linux, macOS
curl -fsSL https://raw.githubusercontent.com/Memorithm/repotopo/main/install.sh | sh
```

L'installeur utilise `uv` ou `pipx` s'ils sont présents, sinon un
environnement virtuel privé (`~/.local/share/repotopo`,
`%LOCALAPPDATA%\repotopo`), et met la commande `repotopo` dans le PATH.
`REPOTOPO_REF` épingle un tag ou un commit complet. Le script est court :
lisez-le avant si vous préférez. Équivalent à la main :
`pipx install https://github.com/Memorithm/repotopo/archive/main.zip`. Sans
installer : `python3 -m repotopo …` depuis un clone.

## Démarrage

```bash
repotopo serve --open                # http://127.0.0.1:8765/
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
repotopo analyze owner/repo [--weeks 8] [--base REV] [--force]
repotopo compare owner/repo@main owner/repo@ma-branche
repotopo local CHEMIN --repo owner/repo [--rev SHA] [--out DOSSIER] \
    [--receipts DOSSIER] [--repo-id ID | --offline]
repotopo receipt cargo-log JOURNAL --repo owner/repo --sha SHA_COMPLET \
    [--repo-id ID] [--source URL] [--entry ID] [--out FICHIER]
repotopo mcp
```

Chaque analyse produit `index.html` (page autonome, hors ligne), `report.json`,
`report.md` (bilan de la dernière fusion) et `prompt.md`.

Dans la vue Problèmes, **Tout exporter — HTML** télécharge un catalogue
autonome et imprimable des anomalies ; **Tout exporter — JSON** télécharge
le rapport complet. Les deux incluent toutes les anomalies détectées, y
compris celles acceptées, sans tenir compte de la recherche, des filtres
ou de la pagination. Les fichiers sont générés localement dans le navigateur ;
les rapports des dépôts privés doivent rester privés.

### Actualiser, supprimer et inspecter le fonctionnement attendu

Dans la galerie des analyses locales, **↻** relance une analyse du même dépôt,
avec la référence et les paramètres historiques d’origine (une branche évolue,
un commit épinglé reste fixe). Un changement d’identité GitHub est refusé.
**×** retire uniquement l’analyse locale sélectionnée et son rapport réutilisable,
après confirmation : le dépôt GitHub, les objets Git en cache, les profils
privés et les autres révisions sont préservés. Les reçus externes `--receipts` acceptés sont conservés
en privé avec leur rapport et leurs empreintes complètes (sans mémoriser les
chemins de l’utilisateur), puis réutilisés lors de l’actualisation. Une sélection
de preuves différente n’écrase pas le rapport initial ; les anciens reçus non
conservés doivent être réimportés s’ils ne sont plus présents dans le profil.

**Fonctionnement** montre les exécutables déclarés, les dépendances statiques,
les extraits du README, les commandes et sorties documentées, les captures
matricielles locales référencées et les chemins d’artefacts déclarés. Les reçus
d’exécution importés pour la révision exacte sont distingués. Un reçu peut contenir des métadonnées `outputs` (nom, SHA-256, octets et type/résumé facultatifs) ; elles sont présentées comme déclarées par le reçu, sans téléchargement ni exécution indépendante. Aucun code du
dépôt n’est exécuté ni image d’aperçu récupérée à distance. Actualisez un ancien
rapport pour récupérer cet aperçu documentaire.

## Serveur MCP

`.mcp.json` à la racine déclare le serveur pour Claude Code. Ailleurs :

```json
{"mcpServers": {"repotopo": {"command": "repotopo", "args": ["mcp"]}}}
```

Outils : `analyze_repo`, `list_issues`, `suggest_links`, `get_prompt`,
`get_layers`, `get_module`, `compare_revisions`, `list_reports`, et les outils
typés (avec `outputSchema`) destinés aux agents :

- `get_paths` : plus courts chemins des entrées vers une réponse, chaque saut
  avec sa ligne de code et ses six axes de preuve, la première rupture marquée ;
- `list_anomalies` : problèmes classés par impact, chacun avec sa
  justification (`impact_why`), son emplacement et ses axes de preuve ;
- `diff_revisions` : liaisons ajoutées et supprimées, preuves modifiées ;
- `get_subsystem_prompt` : prompt de correction limité à un paquet, un préfixe
  de chemin ou une couche ;
- `get_evidence` : les six axes d'un module ou d'une liaison, avec leurs reçus.

Les outils de lecture acceptent `lang` (`en`, `fr`, `ja`, `ko`) et `report`.
Sans `report`, le dernier rapport est cherché par l'**ID GitHub immuable** du
dépôt (lu par l'API), jamais par son seul nom ; hors ligne, `report` est
obligatoire. Le serveur ne lit que les rapports déjà présents sur la machine et
les dépôts accessibles au jeton de l'appelant ; il ne conserve aucun jeton.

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

### Résolution Rust

Les noms sont résolus statiquement, sans cargo : arbres `use`, réexports
`pub use` (y compris globs et modules réexportés depuis une autre crate), alias
`use x as y` et `extern crate`, renommages Cargo `package =` et `[lib] name`,
définitions et appels `macro_rules!`, blocs `impl Trait for`. Le code sous
`#[cfg(test)]` (ou `cfg(all(test, …))`), où qu'il soit dans le fichier, ne crée
jamais de liaison produit ; ses tests unitaires (`#[test]`, `tokio::test`,
`rstest`, `test_case`, `proptest!`…) sont comptés par module, `#[ignore]` à
part. Les commandes `cargo` des workflows sont analysées (`-p`, `--workspace`,
`--exclude`, `--lib`, `--bin`, `--no-run`, `-- --ignored`, features) :
`cargo test --bin x` ne lance pas les tests de la bibliothèque. Un chemin non
résolu est signalé comme **non résolu** sur son module, jamais transformé en
liaison. Chaque liaison garde le fichier et la ligne qui la créent et sa
méthode de résolution (`path`, `reexport`, `macro`, `glob`, `impl`).

### Statuts d'un module

produit · lancé en CI ou par un lanceur · exécutable sans lancement détecté · API
publique (bibliothèque) · tests en CI · tests seulement · chaîne morte ·
orphelin. Une façade de réexport n'est jamais traitée comme du code mort.
*Consommateur* (produit, workflow, API…) et *testé* (CI, local, aucun) sont deux
champs distincts : un module sans consommateur mais dont les tests unitaires
tournent en CI est un *îlot non raccordé*, pas un orphelin.

### Axes de preuve

Chaque module et chaque liaison portent six axes indépendants : **déclaré**,
**compilé** (une compilation CI le couvre, features comprises), **testé**,
**observé** (invocation vue à l'exécution), **décision** (contribution à une
réponse) et **efficacité** (gain mesuré par ablation). Chacun vaut `proven`,
`partial`, `failed`, `absent`, `stale` ou `unknown`. La lecture statique ne
prouve au mieux que les trois premiers : une CI verte ne rend jamais une
liaison *efficace*. Les trois derniers ne viennent que de reçus.

Un reçu est un fichier JSON (`"schema": "repotopo.receipt/v1"`) lié au dépôt
(`repo`, `repo_id` facultatif) et à un `sha` complet, avec `entry`, `source`
(URL du run…) et au choix : `tests` (`[{crate, name, status, target}]`),
`counters` (`{module ou "a>b": nombre}`), `decision` (`{id: {share, metric}}`),
`ablation` (`[{target, metric, with, without, better, n, significant}]`). Un
reçu d'un autre SHA rend ses axes `stale` ; un reçu d'un autre ID de dépôt est
rejeté. `receipt cargo-log` convertit un journal `cargo test` (journaux GitHub
Actions compris) en reçu.

Les liaisons proposées sont des hypothèses (dépendances communes,
co-modifications, noms proches) à vérifier.

### Chemins, impact et révisions

La vue **Chemins** trace les plus courts chemins des entrées (exécutables
produit d'abord) vers une réponse (`responses` du profil, ou tout module),
filtrés par couche et par niveau de preuve, ruptures en pointillé. Un clic sur
une liaison montre sa ligne de code exacte et les reçus derrière chaque axe.
Avec deux révisions, elle montre les liaisons ajoutées (vert) et supprimées
(rouge) et les preuves modifiées. Les problèmes sont classés par **impact** :
gravité d'abord, puis chemin produit, dépendants transitifs, entrées qui
atteignent le module, tests, reçus et travail récent ; la taille pèse peu.

### Exports complets des couches, chemins et preuves

- Dans **Couches**, export JSON ou Markdown de toutes les familles, couches,
  sources des noms, fichiers, options CLI et cibles exactes, anomalies liées
  (y compris acceptées), classifications et preuves disponibles. Une API
  publique n’est pas un exécutable sans lancement détecté. Une option CLI
  déclarée par un exécutable lancé ne prouve pas l’exécution de cette option.
  Les états décrivent la structure statique, pas une preuve d’exécution.
  Actualiser les anciens rapports pour appliquer la classification corrigée.
- Dans **Chemins et preuves**, export JSON ou Markdown du graphe orienté
  intégral (y compris les connexions exécutable-module), des six axes
  (preuves manquantes explicitement inconnues), références, reçus, différences
  de révision et de la vue sélectionnée, séparément. Le graphe permet
  d’explorer les chemins ; il ne prétend pas énumérer tous les parcours
  possibles ni retracer l’exécution réelle. Aucun envoi hors du navigateur.

## Profils

Un profil facultatif affine l'analyse d'un dépôt. Les profils ne sont pas dans
ce dépôt : `REPOTOPO_PROFILES` désigne leur dossier racine, organisé en
`<owner>/<repo>/` (minuscules) :

- `config.json` : `product_entries` (cibles produit), `responses` (modules qui
  produisent les réponses, bouts des chemins), `application` (`true` :
  un module public sans usage interne est orphelin, au lieu d'API publique),
  `accepted` (clé de problème → raison), `prompt_rules`, `activity_days`,
  `giant_module_loc` ;
- `external_launchers.json` : lancements relevés dans d'autres dépôts ;
- `overlays/*.json` : cartes d'architecture dont chaque élément porte une preuve
  vérifiée dans le code ;
- `snapshots/*.json.gz` : mesures avec empreintes des sources (périmées si le
  code change).

```bash
REPOTOPO_PROFILES=~/mes-profils repotopo analyze owner/repo
```

Un profil peut contenir des éléments privés : gardez-le dans un dépôt privé.

## Langues

L’anglais est la langue principale et celle proposée par défaut lors d’une
nouvelle installation. La fenêtre web, les rapports et l’option `lang` des outils
MCP sont disponibles en anglais (`en`), français (`fr`), japonais/日本語
(`ja`, Japon) et coréen/한국어 (`ko`, Corée du Sud).

L’installateur Windows propose l’anglais en premier et le français en option.
Les choix explicites de langue sont conservés. Les fichiers `prompt.md` et
`report.md` restent en anglais ; les identifiants techniques restent stables.

**Langues prévues (pas encore disponibles) :** arabe / العربية (`ar`), ourdou /
اردو (`ur`) et hindi / हिन्दी (`hi`). L’arabe et l’ourdou nécessitent notamment une
interface de droite à gauche et une validation du texte bidirectionnel.
Voir la [feuille de route des langues (anglais)](docs/LANGUAGES.md).


## Sécurité

- Serveur web sur `127.0.0.1` seulement ; requêtes POST avec en-tête
  `X-Repotopo` et origine locale ; hôte vérifié (anti-rebinding DNS).
- Révisions extraites par `git archive` en flux : liens et fichiers spéciaux
  ignorés, chemins remontants refusés, entrées, octets et durée bornés, dossier
  temporaire supprimé en cas d'échec.
- Noms de dépôts et références validés (pas d'option déguisée en révision).

## Provenance et cache

Chaque rapport enregistre l'ID GitHub immuable du dépôt, le SHA complet du
code, la version, l'empreinte du paquet et le commit de repotopo, l'empreinte
du profil et la version du graphe. La clé de cache les couvre tous : un
nouveau repotopo, un profil modifié ou d'autres paramètres recalculent même à
SHA du dépôt identique. Les rapports sont rangés sous l'ID du dépôt
(`reports/gh<id>/…`) ; un dépôt renommé puis recréé sous le même nom ne récupère
jamais les rapports de son prédécesseur, et sans ID connu rien n'est réutilisé.
Écritures atomiques (dossier temporaire puis échange), verrouillées, permissions
privées (fichiers `0600`, dossiers `0700`). Le serveur web garde une file
bornée (HTTP 429 au-delà), fusionne les demandes identiques et peut annuler une
analyse en cours.

## Maintenance des versions

Incrémenter `repotopo.__version__` pour toute révision de main modifiant
l’installateur. Une version publiée n’est jamais écrasée. Avant la construction,
les PR qui modifient l’installateur vérifient que leur version dépasse les tags
stables publiés et la version actuelle de main. La publication contrôle encore
le commit exact et le tag immuable ; les PR concurrentes ne réservent pas de tag.
Le workflow Windows
publie uniquement sur main après qualification ; une exécution manuelle sur
main avec `release: true` permet de reprendre une publication manquée.
Les artefacts de PR servent aux tests CI, pas à la distribution.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Licences des bibliothèques embarquées : `repotopo/vendor/LICENSES.txt`
(Cytoscape.js, fCoSE, 3d-force-graph avec three.js, MIT).

## Studio 3D optionnel (Unreal Engine 5.9)

RepoTopo conserve par défaut son interface navigateur et sa CLI, sans installation d’Unreal. Le [projet natif optionnel](studio/RepoTopoStudio/README.md) est livré en code source à compiler avec votre propre installation d’Unreal 5.9. Le bouton Studio est disponible uniquement après configuration de l’exécutable autonome. Voir [le raccord local et les instructions de compilation](docs/STUDIO.md). Les impulsions simulées ne sont pas des traces d’exécution réelles.

Édition Windows facultative comprenant le Studio Unreal compilé : [construction et qualification de RepoTopo-Unreal.exe](docs/UNREAL-WINDOWS.md). Le téléchargement Latest classique reste indépendant. Aucun installateur Unreal n'est publié avant vérification effective du runtime empaqueté et installé.
