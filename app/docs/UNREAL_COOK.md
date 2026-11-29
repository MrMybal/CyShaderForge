# Unreal : application durable, cook audité et contrôle runtime


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-cook/overrides) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-cook/overrides)

Le parcours traite le HLSL **avant** sa compilation par Unreal. L’override s’applique à un job exact, identifié par le moteur, le shader, la Vertex Factory, la permutation, l’environnement de compilation et la source prétraitée. Il peut donc viser un Global Shader, un Material/Mesh Material ou un job enregistré par un plugin moteur. Le binaire cuit final fonctionne sans LLM ni CyShaderForge.

La qualification réelle de chaque étape est consignée dans [le rapport de livraison](../../data/reports/unreal019/VALIDATION.md). La présence d’une commande dans ce document ne constitue pas une preuve de cook ou d’exécution réussie.

Le parcours Global compute complet est effectivement qualifié sur le moteur source UE 5.5.4 : capture d’un vrai job de cook, variante à mémoire partagée au code machine différent, oracle GPU, rejet d’une mauvaise variante, installation, recook audité et jeu packagé. Le runtime NVIDIA et AMD intégré charge exactement le hash de la variante sélectionnée. Les preuves sont dans `data/reports/unreal019/source-cook-roundtrip-v5/`.

Le parcours Material/Mesh Material est également qualifié sur un vrai job BasePass pixel : capture au cook, compilation identique au shader résident, comparaison des trois vues avec sonde, rejet d’une mauvaise variante, installation puis recook avec audit (`data/reports/unreal019/source-material-cook/`). Cette preuve ne remplace pas les essais de scènes dans le jeu packagé.

## Moteur source privé

Les Installed Builds permettent les captures explicites, la compilation et les validations en scène. L’interception automatique des jobs et du cook exige l’extension RenderCore. Le plugin vérifie sa présence compilée ; l’installation d’overrides est refusée si l’extension est absente.

Editor-only smoke, raster and Material fixtures require `HasEditorOnlyData` and are excluded from game cooks. They remain available for explicit Editor captures. Both `Cook` and `CookGlobalShaders` can apply `validation_only` overrides for testing; that state does not claim runtime validation.

Read-only compiler and capture operations use Unreal's `-nowrite` option to prevent Editor settings migrations from rewriting project INI files. Cook operations still write their normal generated output; retain and check the project's source configuration separately.

```powershell
$py='./runtime/python/Scripts/python.exe'
& $py integrations/unreal/generate_engine_patch.py --engine D:/UE-Source --destination data/rendercore-hooks.patch
# Examiner le patch puis l’appliquer dans une copie source privée du moteur.
git -C D:/UE-Source apply --check C:/Projects/CyShaderForge/data/rendercore-hooks.patch
git -C D:/UE-Source apply C:/Projects/CyShaderForge/data/rendercore-hooks.patch
```

Le générateur vérifie la version 5.5–5.8 et les ancres du code source. Il échoue si elles ont changé. L’ordre des includes primaires est conservé. Il ne modifie aucune installation. Recompiler l’éditeur, ShaderCompileWorker et le projet hôte avec cette même révision. Ne pas mélanger des DLL/worker provenant de builds différents.

Sous UE 5.5, `r.ShaderCompiler.JobCache=1` est nécessaire : sa désactivation déplace le prétraitement dans ShaderCompileWorker, hors du hook du plugin. Le plugin refuse alors captures, overrides, règles et remplacements Material, enregistre `preprocess_available=false` dans l’audit et demande une sortie en erreur si un cook exige ces transformations. L’éditeur reste utilisable. UE 5.6, 5.7 et 5.8 prétraitent les jobs avant leur soumission au worker et ne nécessitent pas cette protection du cache.

Le cooker dispose aussi d’un délai propre, même lorsqu’il est appelé directement par `unreal_cook.execute` (`timeout_seconds`, 1 à 86400, 1800 par défaut). Le parcours SDK réserve dix secondes du budget `worker_timeout` à sa terminaison. L’arrêt du processus et de ses descendants utilise le propriétaire de processus CyToolsCore. Un dépassement conserve `cook.engine.log` et écrit `cook-timeout.json`, sans créer de reçu de cook réussi.

Le bilan inclut `rules_status`, `rules_status_complete` et `rules_applied_total`, lus depuis `rules-status.json`. Une absence de compteurs reste inconnue (`null`), distincte de zéro application. Les compteurs négatifs, non entiers ou mal formés sont refusés. L’audit de paquet Android est également vérifié et lié au hash de l’APK ; il ne qualifie pas l’équivalence runtime.

L’extension fournit aussi `FinalizeCaptured` : les variantes issues du hook avant stripping repassent par le traitement natif des sources et des hashes. Le plugin restaure les métadonnées de paramètres racines depuis le type de shader enregistré. Sans cette étape, une compilation isolée peut produire des octets différents de ceux du cook. Les nouvelles captures et les overrides sont liés aux empreintes de `Build.version` et RenderCore ; un changement de build exige une nouvelle capture/validation.

## Capturer les vrais jobs du cook

```powershell
& $py app/cysf.py unreal-cook /Game/MyMap --engine D:/UE-Source --host-project D:/MyProject/MyProject.uproject --capture-filter M_MyMaterial --destination data/cook-reference --worker-timeout 1800
& $py app/cysf.py unreal-jobs data/cook-reference/index.json
```

Le processus utilise `-run=Cook`, une sortie isolée et un audit RenderCore. Les formats réellement compilés viennent de la configuration de la plateforme choisie. Pour Quest, utiliser `--target-platform Android_ASTC` : les options Vulkan mobile, multiview et de précision viennent alors de la configuration Android du projet. La clé de cache des shader maps inclut une identité d’audit fraîche pour provoquer une compilation observable. Le filtre borne les captures ; il ne change pas la portée du cook demandé. Choisir un filtre précis pour éviter des milliers de sources.

Le dossier conserve `cook.json`, `index.json`, les captures natives `captures/<context>/`, `audit/session.json`, les événements `audit/applied-<context>.json`, les sorties cuites et leurs empreintes. L’index est directement utilisable par les opérations de sélection, lots et import existantes. Un cook ne remplace pas la validation des sorties.

## Préparer, installer et annuler une modification

Importer une capture du véritable job cible, proposer la transformation puis valider sa variante dans une [scène représentative](UNREAL_SCENES.md). Un Global compute contrôlé peut aussi utiliser l’oracle entier indépendant et ses valeurs de garde. Les captures reconstruites depuis des debug dumps ne sont pas installables comme overrides de jobs automatiques : leur identité reconstruite ne suffit pas.

```powershell
& $py app/cysf.py unreal-stage data/experiment VARIANT data/override-package --validation-id VALIDATION
& $py app/cysf.py unreal-override-install data/override-package --engine D:/UE-Source --host-project D:/MyProject/MyProject.uproject
& $py app/cysf.py unreal-cook /Game/MyMap --engine D:/UE-Source --host-project D:/MyProject/MyProject.uproject --required-contexts CONTEXT_SHA256 --destination data/cook-candidate
& $py app/cysf.py unreal-override-rollback --host-project D:/MyProject/MyProject.uproject --transaction TRANSACTION
```

La préparation conserve les sources et les preuves ; elle n’active rien. L’installation recalcule les comparaisons des lectures GPU, vérifie les empreintes puis écrit uniquement `Config/CyShaderForge/overrides.json` et ses paquets immuables dans le projet. Les transactions, sauvegardes et reçus sont dans `Saved/CyShaderForge/OverrideTransactions/`. Le rollback refuse d’écraser un manifeste modifié depuis l’installation. Les paquets restent disponibles pour audit.

Les overrides `validation_only` (sans preuve de validation jointe) sont installables et appliqués au cook, pour pouvoir tester avant de valider. `host_validated` signifie que les sorties déclarées ont passé leur validation ; cela ne démontre pas un gain de performance. Le hook vérifie la version exacte du moteur, le contexte, la source originale et les preuves avant d’appliquer la substitution.

Dans `cook.json`, `cook_completed` et `required_contexts_exercised` sont distincts. Un contexte absent, mis en cache ou non compilé ne devient jamais une substitution exercée. `runtime_validated` reste faux : le jeu cuit doit encore être exécuté.

## Overrides refusés ou jamais appliqués

Au démarrage, chaque ligne de `Config/CyShaderForge/overrides.json` est vérifiée : chemin confiné, build moteur et RenderCore identiques, empreinte du source candidat, preuves de validation retenues. Une ligne invalide n'est plus un `checkf` qui ferme l'éditeur : elle est **refusée** avec sa raison (`Error` dans le log, ce qui fait échouer un cook), et le shader original reste utilisé. Sans l'extension RenderCore, les overrides et captures configurés sont ignorés avec une erreur explicite au lieu de planter.

`-CysfAuditDir=<dossier>` est facultatif. Le même chemin peut servir à chaque cook : si le dossier existe déjà, le hook crée dedans un sous-dossier daté pour cette session, et écrit son chemin dans le log (`CyShaderForge audit folder:`). Une écriture d'audit qui échoue est signalée par une `Error`, sans arrêter le cook. Sans audit, le log donne quand même, à la fermeture, le bilan de chaque règle (`CyShaderForge rule …: applied to N job(s)`).

Avec `-CysfAuditDir`, `session.json` liste `loaded_overrides` et `rejected_overrides` (identifiant de contexte et raison), et `overrides-status.json` est écrit à la fermeture avec `applied` et `unapplied`. Un override `unapplied` n'a été atteint par aucun job : le Material ou le moteur a changé son identité de contexte, ou la shader map venait du cache (d'où `-CysfFreshShaderKey`). `cook.json` reprend `rejected_overrides` et `unapplied_overrides` ; ils valent `null` avec un plugin plus ancien.

## Règles par plateforme

Un override remplace un shader précis, identifié par son contexte exact. Une règle, elle, réécrit **tous** les jobs d'un format de shader, quel que soit le Material. Chaque format a son propre fichier : `Config/CyShaderForge/Rules/<ShaderFormat>.json`, par exemple `SF_VULKAN_ES31_ANDROID.json` pour Quest. Une règle Quest ne peut donc jamais toucher un job PC, et un jeu de règles PC se met dans un fichier séparé :

```json
{ "schemaVersion": 1, "rules": ["strip-directional-light"] }
```

Le hook applique d'abord l'override exact s'il existe, puis les règles du format au source obtenu. Si une règle ne trouve pas son repère exactement une fois, ou si le code qui suit dépend de ce qu'elle retire, le source reste intact, et la raison est comptée. La référence Python (`cyshaderforge/unreal_rules.py`) prend les mêmes décisions sur le même texte : elle sert aux validations natives hors ligne.

| Règle | Shaders | Effet | Condition |
|---|---|---|---|
| `strip-directional-light` | `TMobileBasePassPS*` | Retire l'appel `AccumulateDirectionalLighting` de `Main`, avec la CSM et les ombres statiques qu'il évalue | Aucune directionnelle Stationary ou Movable sur la cible. Le buffer `MobileDirectionalLight` est alors nul, et la contribution retirée vaut exactement 0. |

Avec `-CysfAuditDir`, `session.json` liste `platform_rules`, chaque job réécrit laisse un `rule-<contexte>.json`, et `rules-status.json` donne, par format et par règle, le nombre de jobs réécrits et les raisons des autres. Le moteur ne passe pas la plateforme au hook de clé : un fichier de règles change la clé des shader maps de **toutes** les plateformes. Les autres formats sont donc recompilés une fois, avec un résultat identique. Pour retirer une règle, supprimez son fichier.

## Remplacement du code Material par empreinte

Une optimisation propre à un Material doit couvrir toutes ses permutations : politiques de lightmap, lumières locales, vertex factories, qualités. Le hook identifie la fonction générée `CalcPixelMaterialInputs` de chaque pixel shader de base pass par l'empreinte SHA-256 de son texte normalisé, c'est-à-dire sans espaces de fin, ni lignes vides, ni `#line`, ni `_Pragma`. Quand cette empreinte figure dans `Config/CyShaderForge/Materials/<ShaderFormat>.json`, il remplace la fonction par la version validée, `Materials/<ShaderFormat>/<empreinte>.hlsl`. Le hash de chaque fichier est vérifié au chargement.

- Il y a un manifeste par format de shader, comme pour les règles : un remplacement Quest ne touche jamais un shader PC.
- Ordre d'application : override exact, puis code Material, puis règles de plateforme.
- `cyshaderforge/unreal_material_code.py` calcule les mêmes empreintes, écrit les manifestes (`install`) et reproduit le remplacement (`apply`), pour les validations hors ligne.
- Une seule validation sur une permutation couvre toutes celles qui partagent le même code Material. Un Material dont le code change, après une modification dans l'éditeur, n'a plus la même empreinte et revient à l'original.
- L'audit compte les remplacements sous `<format>/material-code` dans `rules-status.json`, avec la raison des autres jobs.

## Module de contrôle dans le jeu cuit

`integrations/unreal/CyShaderForgeHarness` est un plugin Runtime facultatif, désactivé par défaut. L’activer explicitement dans un projet de contrôle et le compiler/cuire. Il définit `FCysfRuntimeProbeCS`, sans dépendance au plugin Editor, à CyToolsCore, à CyUI ou à une IA. Sans `-CysfRuntimeReport=...`, il n’exécute aucun essai.

```powershell
& $py app/cysf.py unreal-runtime-run D:/Packaged/ShaderForgeHost.exe --backend d3d12 --adapter 0 --destination data/runtime-proof --expected-output-hash HASH_COMPILATEUR
```

Le worker exécute le jeu dans un processus borné. Le shader traite les tailles 0, 1, 63, 64, 65, 257 et 4097 ; une formule CPU vérifie chaque entier et 64 éléments de garde par buffer. Le reçu conserve l’identité du shader **effectivement présent dans la shader map runtime**, le GPU, le pilote et le backend. Le vérificateur Python recalcule les verdicts depuis les fichiers binaires et refuse une identité différente si un hash de compilation a été demandé.

Le mode par défaut exige un programme utilisant les données cuites. `--allow-uncooked --project ...` sert uniquement aux essais de développement et son reçu reste marqué non cuit. `runtime-proof.json` et `checksums.json` conservent les résultats. Aucun temps GPU ni gain de jeu complet n’est déduit de ce contrôle.

Le démonstrateur reproductible est piloté par deux scripts :

```powershell
& $py app/scripts/qualify_unreal_cook.py --engine D:/UE-Source --host-project D:/MyHost/ShaderForgeHost.uproject --destination data/my-cook-proof
# Une interruption avant installation peut être reprise avec --resume.
./integrations/unreal/qualify_packaged.ps1 -Engine D:/UE-Source -HostProject D:/MyHost/ShaderForgeHost.uproject -QualificationDirectory data/my-cook-proof -Adapters 0,1
```

Le second script stage les sorties du **recook déjà audité**, compile aucun nouveau shader, retire le jeton de file server de la seule fixture packagée et exécute le même jeu sur les adaptateurs demandés. Il conserve une qualification runtime séparée au lieu de modifier le reçu de cook. La présence d’un moteur source et d’un hôte déjà construits est requise ; adapter la liste des GPU au poste.

## Familles, plateformes et limites

Le hook de compilation est commun aux familles ; il n’exige pas une nouvelle branche de l’orchestrateur pour chaque shader. L’exécution représentative exige néanmoins le renderer, les ressources, les permutations et les passes qui emploient réellement ce shader. Les shader maps spécialisées peuvent enregistrer un fournisseur avec `CyShaderForgeSceneProvider.h` ; un fournisseur absent ou une sonde invisible entraîne un refus/non-concluant.

Les essais de jeu complet, Niagara/OCIO/Compute Framework, ray tracing, mesh/work graphs, autres Vertex Factories et permutations ne sont qualifiés que lorsque leurs scénarios apparaissent dans un rapport réel. L’exécution Vulkan Unreal, Intel et Android/Quest requiert sa qualification propre. La compilation d’une cible Vulkan/Android sur Windows ne prouve pas une exécution sur Quest.
