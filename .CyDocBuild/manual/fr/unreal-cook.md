---
id: unreal-cook
title: Appliquer un override source validé
description: Utiliser un moteur source correspondant, conserver le retour arrière et auditer le job exact au cook.
section: Unreal Engine
parent: unreal
order: 34
sourceRevision: 1
previous: unreal-materials
next: quest
---

## Exigence de moteur source {#source-engine}

Un moteur installé peut capturer, compiler et exécuter les validations éditeur prises en charge. L’interception automatique et la substitution au cook demandent l’extension RenderCore fournie, **compilée dans un moteur source privé**. Le plugin refuse l’installation si elle manque. Installer le plugin ne peut pas activer des hooks absents du binaire moteur.

Générez le patch avec `integrations/unreal/generate_engine_patch.py`, examinez/appliquez-le dans la copie privée du moteur, puis recompilez éditeur, ShaderCompileWorker et hôte à la même révision. Le générateur vérifie les ancres sources 5.5–5.8 et ne modifie aucun moteur installé. Les identités Build.version et RenderCore lient captures et overrides ; recapturez/revalidez après changement de build.

Sous UE 5.5, `r.ShaderCompiler.JobCache=1` est nécessaire pour que le prétraitement passe par le hook. Le plugin refuse les opérations dépendantes si ce prétraitement est indisponible. UE 5.6–5.8 prétraitent avant soumission au worker et ne demandent pas cette protection du cache.

## Préparer, installer et annuler {#overrides}

1. Capturez le job exact du cook et compilez le candidat dans ce contexte.
2. Validez la variante sélectionnée par son workload hôte représentatif. Gardez l’identifiant de validation et les preuves de sonde si nécessaires.
3. Utilisez `unreal-stage EXPERIMENT VARIANT NEW_PACKAGE --validation-id VALIDATION_ID` pour préparer un paquet à examiner.
4. Examinez source finale et identités. `unreal-override-install PACKAGE --engine ENGINE --host-project UPROJECT` installe un override durable du projet avec reçu de transaction.
5. `unreal-override-rollback --host-project UPROJECT --transaction TRANSACTION_ID` restaure l’état précédent de cette transaction.

Un override est indexé par source/contexte/permutation exacts, pas par remplacement textuel général. La substitution d’un binaire résident en mémoire est un mécanisme distinct et n’installe pas de modification source durable.

## Auditer le cook {#cook}

Utilisez `unreal-cook MAP --engine ENGINE --host-project UPROJECT --capture-filter FILTER --destination NEW_DIRECTORY`. Un filtre précis borne les captures sans réduire la portée du cook demandé. Android utilise `--target-platform Android_ASTC` et la configuration mobile du projet.

Conservez journaux, captures, événements d’audit et empreintes des sorties. Vérifiez l’application réelle du contexte voulu. Des compteurs absents restent inconnus (`null`), distincts de zéro. Un dépassement de délai garde journaux et reçu de délai, pas de reçu de cook réussi. Les modifications `validation_only` restent limitées à la validation même si un cook les exerce.

Le parcours Global compute nommé sous UE 5.5 source comprend un recook audité et le shader sélectionné dans un jeu packagé sur NVIDIA/AMD. Le chemin Mesh Material BasePass pixel comprend scènes et recook audité ; il ne fournit pas de preuve en jeu packagé pour des matériaux arbitraires. Validez indépendamment le workload hôte final.
