# Installation Windows et mises à jour

[Current user manual · English](../../Documentation/Documentation.html#/en/installation/installed) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/installation/installed)

CyShaderForge 0.20.0 utilise le moteur CyInstaller 0.1.0 publié depuis le commit `410d520`. L’identifiant permanent reste `mrmybal.cyshaderforge`. Le manifeste déclare explicitement `"signing": {"mode": "github"}` : dépôt GitHub configuré, HTTPS et empreintes SHA-256, sans signature cryptographique de release ni clé embarquée.

## Installation personnelle

Exécutez le setup Windows x64 hors ligne et choisissez un dossier vide. Les réglages restent dans `%APPDATA%\CyberAlien\CyShaderForge` ; données, index, jobs, exemples, exports et journaux restent dans `%LOCALAPPDATA%\CyberAlien\CyShaderForge`. Les projets externes restent à leur emplacement. **Options → Rechercher des mises à jour** et `--check-updates` appellent le moteur de cette installation sous `_cyinstall/`. Après une mise à jour, la relance conserve `--cy-updated-from`, puis `startup`/`confirm` vérifient le démarrage. La fermeture normale enregistre les brouillons sous `recovery`.

## Mode portable autonome

Extrayez le `*-portable.zip` complet, pas le `*-portable-payload.zip`. Le reçu et le moteur appartiennent au `_cyinstall/` de cette copie. Les réglages sont `data/settings`, les autres données sous `data/` ; tout ce dossier est préservé pendant mise à jour et rollback. Déplacez le dossier entier après fermeture. Le chemin relatif du reçu permet de reprendre depuis la nouvelle racine sans toucher une autre copie. `CyInstallerUpdate.exe` et le menu applicatif utilisent ce moteur local.

Le dépôt est privé : les téléchargements manuels exigent l’accès GitHub, et les mises à jour en ligne nécessitent des assets accessibles sans authentification. Aucun jeton GitHub n’est livré.

## Migration des setups Ed25519

Les anciens paquets locaux 0.19.0 employaient Ed25519. Une installation ayant adopté cette confiance refuse le passage ordinaire à GitHub sans clé. Ne contournez pas cette protection. Sauvegardez données/réglages et projets externes, fermez, désinstallez sans `--clean`, puis installez le nouveau setup dans un dossier vide. Les chemins AppData et l’app ID restent identiques. Conservez la sauvegarde et l’ancien setup jusqu’à confirmation. Aucune ancienne release applicative n’était publiée sur GitHub lors de cette migration.

## Fabriquer une release

Compilez les binaires actuels avec `app/scripts/build.ps1`. Le paquet embarque Python, CyUI, SDK MCP, workers, DXC et documentation complète. Préparez le moteur officiel indiqué par `.cyinstaller/engine.lock.json`, vérifiez le SHA-256 de son archive contre GitHub et `SHA256SUMS.txt`, puis extrayez-le. Le script vérifie aussi les deux exécutables contre ce verrou avant exécution.

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/scripts/package_windows.py --stage dist/win-x64 --engine PATH_TO_VERIFIED_ENGINE/cyinstall.exe --out dist/v0.20.0 --offline-only
```

`PATH_TO_VERIFIED_ENGINE` désigne le moteur téléchargé et vérifié. Aucun `--key` ni workflow de signature n’est utilisé. La version vient de `pyproject.toml` et doit correspondre à CMake, `cyshaderforge.__version__`, au changelog et au tag. Publiez ensemble setup `.exe`, archive portable complète, payloads installé/portable, moteur, manifeste, `update.json` et `SHA256SUMS.txt`. `--previous` n’accepte qu’un manifeste antérieur compatible ; il ne rend pas possible une rétrogradation de confiance Ed25519. L’application ne propose pas de distribution Linux.
