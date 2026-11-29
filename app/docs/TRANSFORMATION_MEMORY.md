# Mémoire des transformations — format v1, CyShaderForge 0.10


[Current user manual · English](../../Documentation/Documentation.html#/en/memory/recipes) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/memory/recipes)

La mémoire locale conserve des recettes réutilisables et les preuves de leur application. Elle sert aux agents CyToolsCore MCP/SDK et à la préparation d’un futur corpus d’entraînement. Aucun entraînement, téléchargement de modèle ou envoi de données n’est exécuté.

## Emplacement et enregistrement

Par défaut : `data/transformation-memory/`. La variable `CYSF_MEMORY_DIR` change cet emplacement pour tous les transports. La CLI et CyUI acceptent aussi `--memory-dir`. Le SDK accepte `create_runtime(data_dir, memory_dir=...)`. Cet emplacement reste hors des workspaces temporaires MCP : `cy_finish_task` ne le supprime pas.

Les opérations `candidate`, `propose`, `unreal_propose` et les itérations terminées de `optimize` enregistrent leur résultat dans la mémoire. Un agent peut fournir le paramètre `transformation` pour rattacher plusieurs applications à la même recette. Sans recette explicite, une entrée `observed-*` conserve la description fournie ou le patch exact ; le logiciel ne devine pas que deux changements différents sont équivalents.

`memory_record` importe aussi une variante déjà enregistrée, notamment un essai terminé par délai ou annulation. La référence originale ne constitue pas une transformation. Les sources, dépendances, données du projet et artefacts de compilation doivent encore correspondre à leurs empreintes. L’import ne demande pas le GPU ni la version du compilateur d’origine et ne relance aucune mesure. Si une écriture de mémoire échoue après un essai, l’historique de l’expérience reste disponible ; `memory_record` permet de réessayer.

`memory.index.sqlite3` est un index dérivé de `memory.json` et des preuves : recherches, scores et fonctions déjà optimisées y sont lus par requêtes SQL, sans relire chaque preuve à chaque `prepare`. Il est reconstruit automatiquement (incrémentalement) dès que `memory.json` change et peut être supprimé sans perte ; dans un dossier en lecture seule, il est construit en mémoire.

Le verrou SQLite CyToolsCore protège les écritures concurrentes, avec une erreur `Busy` si un autre processus écrit. Chaque fichier est remplacé atomiquement. Un arrêt avant la publication du catalogue peut laisser un fichier de preuve non référencé ; il ne compte pas dans les scores.

## Recette schématique

Le schéma public est [transformation-v1.schema.json](../cyshaderforge/schemas/transformation-v1.schema.json).

```json
{
  "key": "unroll-v1",
  "title": "Dérouler une boucle entière de 32 itérations",
  "strategy": "loop_unroll",
  "recipe": "Remplacer [loop] par [unroll] sur la boucle fixe, sans modifier son corps ni ses gardes.",
  "preconditions": [
    "32 itérations connues à la compilation",
    "Même ordre des opérations uint et mêmes accès circulaires"
  ],
  "scope": {"mode": "standalone", "stage": "compute"}
}
```

Une clé désigne une définition immuable, y compris ses préconditions et sa portée. Réutiliser exactement cette définition pour la même opération. Une nouvelle hypothèse, approximation ou opération demande une nouvelle clé. Une catégorie générale telle que `memory_access` ne suffit pas à identifier une recette. Les clés `observed-*` sont réservées aux observations automatiques ; pour une recette organisée, la fournir dès la proposition ou lors du premier import d’un ancien historique. Une observation déjà classée ne peut pas être réétiquetée silencieusement.

Les stratégies sont celles de `strategies.py` (dont `texture_fetch_reduction`, `branch_restructuring`, `uniform_specialization`, `precision_reduction` et `math_approximation` pour le code de Material et de pixel) et `manual`. `precision_reduction` exige `constraints.allow_precision_change` ; `math_approximation` exige une tolérance non nulle. `scope` peut préciser `mode` (`standalone` ou `unreal_host`), `backend`, `stage`, `family`, `engine_version`. La portée est vérifiée contre l’expérience. Pour Unreal, le champ backend désigne le format de shader capturé, par exemple `PCD3D_SM6` ; il n’identifie pas un GPU exécutant le shader. Les préconditions restent des conditions à vérifier par l’agent et le développeur, sans preuve statique automatique.

## Fichiers et identités

```text
memory.json                 catalogue versionné, définitions, scores et configurations
memory.lock.sqlite3         verrou d’écriture géré par le système
evidence/<sha256>.json       tentative et preuves, avec empreinte dans le catalogue
```

`memory.json` contient `schemaVersion: 1`, `kind: CyShaderForge.TransformationMemory`, puis `patterns`, indexé par clé de recette. Chaque entrée contient `definition`, `evidence` (références de fichiers et SHA-256), `statistics`, `configurations`.

Une preuve contient :

- `id` : identité d’une tentative, stable après copie/export de l’historique ; `observation_id` : unité utilisée pour le score.
- `transformation`, `created`, `outcome`, `context`, `identity` : recette, verdict, matériel/pilote/compilateur/backend/conditions disponibles et empreintes d’entrée.
- `sources.before`, `sources.after`, `sources.reference`, `dependencies`, `patch` : changement par rapport au parent et référence originale séparée.
- `constraints`, `project` ou `capture`, `provenance`, `evidence` : contraintes numériques, description du contexte, IDs d’ascendance, statut, diagnostics, cas vérifiés et échantillons de temps sauvegardés.
- `split_group` : empreinte de la source originale et des dépendances, commune aux variantes et configurations associées.

Les chemins dans les diagnostics et la provenance sont des données historiques. Les sources, dépendances et mesures sont conservées dans la preuve ; les fichiers binaires d’entrée/sortie et artefacts compilés complets restent dans l’expérience. Exporter aussi celle-ci pour conserver un replay reproductible après nettoyage du workspace MCP. Les preuves de mémoire restent lisibles après ce nettoyage.

## Score et attribution

Une observation correspond au couple de programmes compilés avant/après, à la référence, aux données de test et aux conditions/configuration disponibles. Les étapes liées du pipeline entrent dans l’identité. Une copie de la même tentative n’est pas réimportée. Une nouvelle tentative du même couple est conservée, mais n’ajoute pas une unité au score. En cas de contradiction, la synthèse du couple est conservatrice : un échec ou une absence de gain empêche de compter un succès constant ; une mesure instable empêche aussi cette conclusion.

| Verdict | Contribution |
| --- | --- |
| `measured_gain` | Succès : cas de validation complets, programmes différents, comparaisons appariées complètes et stables, gain minimum satisfait dans chaque cas et chaque tour |
| `no_gain` | Échec d’efficacité sur cette configuration ; conserve le code correct |
| `rejected_validation`, `rejected_compile`, `rejected_abi` | Échec de la transformation |
| `binary_identical`, `unstable`, `inconclusive` | Observation conservée, sans crédit de gain |
| `compile_only` | Compilation Unreal et bindings uniquement ; aucun crédit de correction des sorties ou de performance |
| `validated_only` | Sorties vérifiées par un workload Unreal explicite ; aucun crédit de performance |
| `rejected_host_validation` | Échec du workload hôte sur ses cas de test, conservé comme résultat négatif |
| `lineage_gain_unattributed` | Variante issue d’un parent déjà modifié : gain de la chaîne conservé, sans attribution isolée à la dernière recette |

Le score de 0 à 100 est la borne inférieure de Wilson à 95 % de la fréquence de succès parmi les observations concluantes. Exemples synthétiques, sans mesure GPU : 1 succès/0 échec → 20,65 ; 2/0 → 34,24 ; 3/0 → 43,85 ; 3/1 → 30,06. Les observations neutres n’augmentent pas le score. `statistics` expose aussi les comptes de tentatives, observations, succès, échecs et tous les verdicts : le score seul ne suffit pas à juger la recette.

Cet indicateur descriptif ne garantit ni indépendance statistique des essais, ni efficacité sur un nouveau shader. Les corrélations entre cas proches ne sont pas corrigées. Les scores par configuration conservent GPU, pilote, backend, compilateur et conditions ; le score global n’est pas une prédiction valable sur toutes les cartes. Les statistiques de tours sont recalculées depuis les échantillons sauvegardés avant de créditer un gain. Les verdicts d’exécution ne sont pas promus sur la seule foi d’un champ `improved`.

Le benchmark actuel compare à l’original. Il ne mesure pas le bénéfice marginal de chaque transformation d’une branche. La mémoire refuse donc de créditer un gain isolé à sa dernière étape lorsque le parent diffère de l’original. L’historique et l’exemple restent disponibles. Une future comparaison appariée au parent pourra lever cette limite.

## Cibles, fonctions déjà optimisées et doublons

Une **configuration** (`configuration_id`) est l'environnement exact d'une expérience : build du driver, compilateur, worker et empreinte du code CyShaderForge. Elle change à chaque mise à jour. Une **cible** (`target.id`, module `targets.py`) n'en garde que la partie stable : plateforme, API, format de shader, constructeur/famille/modèle de GPU et appareil, par exemple *Quest 3 / Adreno 740 / Vulkan / Android*. La recherche essaie dans l'ordre `exact_configuration`, puis `same_target` (même appareil après une mise à jour), puis les niveaux historiques ci-dessous. Une cible peut être précisée par `integration.target` dans le projet (par exemple `{"rendering": {"mobile_multiview": true, "msaa_samples": 4}}`) ; ces réglages ne changent pas `target.id`. `prompt.target` ou `transformation_memory.target_guidance` donnent des hypothèses propres à la cible (bande passante sur GPU à tuiles, FP16 sur Adreno, multiview…) : ce sont des pistes à mesurer, jamais des gains.

Chaque nouvelle preuve enregistre aussi `target` et `changed_functions` (fonctions du parent modifiées par la variante). Ces champs ne font pas partie de l'identité de l'observation : réimporter une ancienne tentative ne crée pas de doublon. Quand `prepare` reçoit le code courant, `transformation_memory.already_optimized_functions` liste les recettes, toutes stratégies confondues, dont une preuve a modifié une fonction présente dans ce shader (`exact_function`, ou `renamed_function` pour une copie renommée), avec la même cible en premier. `function_replacements` trie de même les remplacements exacts de la bibliothèque de fonctions et indique `measured_on_this_target`. Une correspondance reste une piste : compiler, valider et mesurer à nouveau.

Une variante dont le programme compilé est identique à la référence, ou à une variante déjà mesurée de la même expérience, est validée mais **n'est pas re-mesurée** : `benchmarks.*.skipped`, `binary_identical_to_reference` ou `duplicate_of`. En SPIR-V, deux modules qui ne diffèrent que par des instructions de débogage (`OpName`, `OpLine`, sources, jeux NonSemantic) sont considérés identiques (`identity: spirv_without_debug_instructions`).

## Utilisation MCP / SDK / CLI / CyUI

`prepare` et `unreal_prepare` ajoutent `prompt.transformation_memory` : recettes correspondant à la stratégie et au contexte courant, exemples, preuves, scores et contrat d’enregistrement. La recherche privilégie `exact_configuration`. En l’absence de résultats exacts pour un projet autonome, elle propose des précédents du même nom de GPU (`historical_same_gpu_name`), puis éventuellement d’autres matériels (`historical_other_hardware`), toujours avec le même backend et la même étape. Cela conserve l’utilité des recettes après une mise à jour du logiciel, du compilateur ou du pilote. Un nom de GPU identique ne prouve pas que le périphérique physique ou les conditions sont identiques : les contextes complets restent joints, et leurs scores restent des observations historiques.

Le contexte courant figure dans `requested_context`. Un contexte Unreal sans mesure GPU ne reçoit pas de succès matériel autonome. L’agent doit vérifier les préconditions puis compiler, valider et mesurer sa nouvelle proposition. La mémoire ne sélectionne et n’applique jamais une variante à sa place.

Depuis 0.11, un précédent Unreal peut être proposé comme `historical_unreal_host_context` quand la configuration exacte n’est pas connue. Les preuves de compilation restent conservées lorsque des preuves de validation hôte s’y ajoutent : le reçu de validation fournit une nouvelle identité d’évaluation. Voir [les workloads et lots Unreal](UNREAL_WORKLOADS.md).

Les outils MCP sont `op_memory_record`, `op_memory_search`, `op_memory_export`, via les mêmes jobs CyToolsCore que le SDK. Le format des paramètres est exposé dans `CyTool.json`. Exemple SDK, dans une session authentifiée :

```python
runtime.submit(actor, session, "memory_search", {
    "strategy": "loop_unroll",
    "context": {"mode": "standalone", "backend": "d3d12", "stage": "compute"},
    "limit": 5
})
# Passer la définition exacte dans les paramètres d'une proposition :
runtime.submit(actor, session, "propose", {
    "experiment": experiment_path, "code": complete_hlsl,
    "transformation": recipe, "changes": explanation
})
```

```powershell
runtime/python/Scripts/python.exe app/cysf.py memory-search --strategy loop_unroll
runtime/python/Scripts/python.exe app/cysf.py memory-record D:/Experiences/Stencil VARIANT_ID --transformation-file D:/Recettes/unroll.json
runtime/python/Scripts/python.exe app/cysf.py candidate D:/Experiences/Stencil D:/Shaders/candidate.hlsl --transformation-file D:/Recettes/unroll.json
runtime/python/Scripts/python.exe app/cysf.py memory-export D:/Datasets/ShaderForge-v1
```

`memory-search --context-file contexte.json` permet les filtres matériels ; `gpu_name` filtre le nom commercial, et la clé `configuration_id` fournie par les résultats sélectionne le contexte complet. `--memory-dir` se place avant la sous-commande. `unreal-propose` accepte aussi `--transformation-file`. Les exports demandent un nouveau dossier.

Dans CyUI, l’onglet **Mémoire** affiche les recettes, scores, contextes et exemples et exporte le corpus. Le champ **Recette JSON (optionnelle)** des onglets Agent/MCP et Unreal rattache une proposition à une recette existante. Le dossier du démonstrateur s’ouvre ainsi :

```powershell
runtime/python/Scripts/python.exe app/desktop.py --tab 6 --memory-dir data/reports/transformation-memory/retained-evidence/memory
```

## Export pour un modèle spécialisé

`memory_export` produit `examples.jsonl` et `manifest.json`. Chaque ligne contient une preuve complète telle que décrite plus haut, plus `dataset_split` (`train` ou `validation`). Le manifeste précise version, SHA-256 du JSONL, distribution des verdicts, répartition et règle de séparation. Le filtre `outcomes`, par exemple `["measured_gain"]`, permet de sélectionner les étiquettes. Sans filtre, les échecs et observations neutres sont aussi conservés et explicitement étiquetés.

La séparation déterministe par source originale et dépendances place toutes les configurations et descendants connus dans le même groupe ; elle vise une répartition 80/20 par groupes, sans garantir ces proportions sur un petit corpus. Elle ne détecte pas tous les shaders sémantiquement proches ou les parentés entre projets importés séparément. Les tentatives du même `observation_id` doivent aussi être pondérées/dédupliquées pendant la préparation du modèle : elles ne constituent pas des preuves indépendantes.

Le corpus nécessite une curation avant entraînement : ne pas convertir `compile_only`, un résultat instable ou un succès de chaîne non attribué en exemple de gain prouvé. Aucun modèle n’est encore entraîné et aucune amélioration de modèle n’est revendiquée.

## Qualification de cette version

Voir [les preuves 0.10](../../data/reports/transformation-memory/VALIDATION.md). Elles couvrent les scores, répétitions contradictoires, empreintes, verrouillage, contextes, export, SDK, MCP réel avec nettoyage/redémarrage et l’affichage CyUI. Le démonstrateur importe les anciens rapports matériels sans les modifier ni réattribuer leurs mesures à 0.10. Aucun nouveau gain GPU n’est revendiqué.
