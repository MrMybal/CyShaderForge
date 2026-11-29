# Projet portable CyShaderForge v1


[Current user manual · English](../../Documentation/Documentation.html#/en/project-format/v1) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/project-format/v1)

Le v1 reste accepté. Le [format v2](PROJECT_FORMAT_V2.md) étend les ressources, types numériques et pipelines graphiques ; les limites de cette page décrivent le contrat v1 historique.

Le fichier UTF-8 `project.cysf.json` suit JSON Schema 2020-12 : [project.schema.json](../cyshaderforge/schemas/project.schema.json). Un bundle est un dossier ; ses chemins sont relatifs à ce fichier. Le démonstrateur constitue un exemple complet et chargeable, avec ses vrais fichiers binaires.

## Champs

| Champ | Contrat |
|---|---|
| `schemaVersion` | Entier 1 ; une version inconnue est rejetée |
| `name`, `backend` | Nom lisible ; `d3d12` ou `vulkan`, fixé pour l’expérience |
| `source.file` | Fichier HLSL principal |
| `source.dependencies` | Liste exhaustive des includes ; includes littéraux entre guillemets, relatifs au fichier incluant |
| `source.entry`, `profile` | Point d’entrée et `cs_6_0` à `cs_6_8`, selon capacité réelle du GPU |
| `source.options` | Options DXC dans la liste autorisée du schéma ; aucun argument d’output/include arbitraire |
| `source.definitions` | Définitions de préprocesseur portables ; chaque clé/valeur est vérifiée |
| `resources` | Nom logique, `srv`/`uav`, registre et dtype ; espace de registre 0 |
| `tests` | Cas nommés, taille de buffers, données, constantes, dispatch et oracle facultatif |
| `comparison` | Tolérances absolue/relative et politique des valeurs non finies |
| `constraints` | Autorisations numériques, changement des groupes, tokens et consignes métier |
| `benchmark` | Cas à mesurer, échauffements, répétitions, paires, CV maximal et gain minimal |
| `adjustable` | Domaine documenté des paramètres explorables, transmis à l’agent ; pas une substitution automatique de code |
| `integration` | Métadonnées opaques du producteur/host ; jamais exécutées par le cœur |

## Ressources et constantes

La v1 accepte jusqu’à 16 buffers structurés scalaires, chacun contenant `count` éléments little-endian de quatre octets. Types : `uint32`, `int32`, `float32`. Il faut au moins un UAV observable ; les noms et les couples kind/registre sont uniques. Les alias, tableaux de descripteurs, compteurs Append/Consume, textures, samplers, structures et CBV externes ne sont pas implémentés.

Les constantes sont jusqu’à 32 DWORDs au registre `b0, space0`. Il faut fournir le padding du cbuffer HLSL : le démonstrateur emploie `[Count, 0, 0, 0]`, soit 16 octets. Pour passer un flottant, fournir ses bits IEEE754 sous forme d’un entier non signé. La réflexion du DXIL ou SPIR-V vérifie la taille du cbuffer et les types/bindings de ressources supportés avant le dispatch. Sous Vulkan, le mapping est set 0 : `tN -> N`, `uN -> 32+N`, `b0 -> 64`, avec un uniform buffer pour b0.

Le worker vérifie les groupes de threads réels par réflexion et les limites de dispatch. D3D12 contrôle le shader model ; Vulkan contrôle les capacités SPIR-V, sous-groupes, modes flottants et mémoire partagée par rapport aux possibilités du device effectivement activées. Les types 16 bits explicites restent refusés par ce backend Vulkan. Aucun CUDA ou code propre à un fournisseur n’intervient.

## Cas de test

```json
{
  "id": "partial_group",
  "count": 65,
  "constants": [65, 0, 0, 0],
  "buffers": {
    "Input": {"file": "inputs/partial_group.bin"},
    "Output": {"generator": "fill", "value": 3735928559}
  },
  "expected": {"Output": "inputs/partial_group.expected.bin"}
}
```

Chaque ressource doit être initialisée. Choisir exactement une source : `file`, `values`, ou `generator` (`fill` avec `value`, ou `random` avec `seed`). Les fichiers contiennent exactement `count*4` octets. Les valeurs inline sont converties dans le dtype déclaré. Les oracles `expected`, s’ils sont fournis, doivent couvrir tous les UAV ; l’original lui-même doit les passer.

Un cas peut spécifier `groups: [x,y,z]` pour un dispatch fixe, ou `elements: [x,y,z]` pour calculer `ceil(elements / numthreads)` à partir de la variante compilée. Sans ces champs, le domaine est `[count,1,1]`. `groups` et `elements` sont mutuellement exclusifs. D3D12 accepte 1 à 65535 groupes par axe et au plus 1024 threads par groupe. Vulkan utilise les limites par axe, nombre d’invocations et mémoire partagée publiées dans le rapport matériel ; elles peuvent différer. Un buffer physiquement vide n’est pas supporté en v1.

Le maximum est de 128 tests, 16 777 216 éléments par buffer, 2 MiB par fichier source et 512 MiB de fichiers d’entrée du bundle. Les réservations ou la mémoire réellement disponible peuvent imposer une limite inférieure. Les compteurs, données et oracles sont copiés dans le snapshot ; les entrées originales ne sont jamais modifiées par un essai.

## Numérique et contraintes

Les entiers sont comparés exactement, quelles que soient les tolérances flottantes. Pour `float32`, la règle est `|a-r| <= absolute + relative*|r|`. `nonfinite: reject` rejette toute paire comprenant NaN/Inf ; `same` accepte deux NaN ou deux infinis de même signe. Les rapports indiquent le nombre de différences, les écarts maximaux et les premiers indices fautifs.

Sans autorisation d’approximation, `-Gis` est ajouté aux options effectives. La v1 refuse certains types/intrinsics explicitement interdits et les tokens déclarés, mais ce filtrage textuel ne prouve pas l’équivalence mathématique. Les consignes libres sont fournies à l’agent ; leur respect général requiert une revue humaine ou des vérifications spécialisées. Les tests définissent la portée effectivement vérifiée. Les modifications de layout/bindings et les modifications de groupe interdites sont contrôlées automatiquement.

## Export

```text
export/
  project/                 projet avec la source sélectionnée et ses tests
  shader.dxil / shader.spv  artefact compilé de la variante selon le backend
  changes.diff             différences avec le parent
  report.json              rapport et classement de cette configuration
  integration-result.json  hashes, parent, source, patch et métadonnées host
  checksums.json           empreintes des fichiers exportés
  experiment/              graphe complet reprenable, original inclus
    history.sqlite3
    project/
    variants/<id>/         sources, logs, validation et mesures brutes
```

Le shader et ses includes s’utilisent sans IA. L’artefact DXIL/SPIR-V reste soumis au contrat de ressources et aux capacités de sa cible. Sur un autre GPU/pilote ou backend, créer une nouvelle expérience à partir du projet et mesurer à nouveau.
