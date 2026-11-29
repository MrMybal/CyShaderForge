# Sources et composants

- CyShaderForge autonome : GPL-3.0-only, copyright 2026 Cyberalien ; texte intégral dans `LICENSE` et `LICENCES/CyShaderForge.txt`. Les composants tiers conservent leurs licences propres.
- [CyMCPSDK](https://github.com/MrMybal/CyMCPSDK), MIT, version 0.7.5, commit `35d2d4fd85982d3d0ba278594e85fa37f325b4f2`. Notices du SDK et de ses dépendances, dont libcurl, dans `CyMCPSDK/`.
- [CyInstaller](https://github.com/MrMybal/CyInstaller), MIT, version 0.1.0, release du commit `410d520f2f7298f61f8046b27d1e7ce0f338a37a`. Moteur Windows x64 vérifié par SHA-256 selon `.cyinstaller/engine.lock.json`. Notices du moteur, de son interface et de leurs dépendances dans `CyInstaller/`.
- [CyUI](https://github.com/MrMybal/CyUI), MIT, version 1.3.0, commit `1e9ed1f5fb6981fb54644184766c44a3cb93691e`. Les polices JetBrains Mono embarquées sont accompagnées de la licence SIL OFL 1.1.
- [nlohmann/json](https://github.com/nlohmann/json/tree/v3.11.3), MIT, version 3.11.3.
- [imgui-bundle](https://github.com/pthom/imgui_bundle) et ses composants : notices du paquet installé dans `python/`.
- [Dear ImGui](https://github.com/ocornut/imgui), MIT ; inclus dans imgui-bundle et dans les sources de démonstration de CyUI.
- [Python](https://www.python.org/), licence PSF et notices incluses dans `Python.txt`.
- Runtime Visual C++ x64 de Microsoft : DLL redistribuables de Visual Studio, au côté du Python embarqué.
- Dépendances Python : versions exactes dans `app/requirements.lock.txt`, métadonnées et notices dans `python-packages.json` et `python/`.
- [Vulkan-Headers](https://github.com/KhronosGroup/Vulkan-Headers/tree/v1.3.296), commit `29f979ee5aa58b7b005f805ea8df7a855c39ff37`, licences Apache-2.0/MIT et notices par fichier dans `Vulkan-Headers/`.
- [SPIRV-Reflect](https://github.com/KhronosGroup/SPIRV-Reflect/tree/vulkan-sdk-1.3.296.0), commit `8542f37bd9bb202e6c49dc6a9da364c58c34d2a4`, Apache-2.0, notice dans `SPIRV-Reflect/`.
- [DXC SPIR-V Microsoft v1.9.2609](https://github.com/microsoft/DirectXShaderCompiler/releases/tag/v1.9.2609), distribution privée dans `runtime/dxc-spirv-1.9.2609`, licences Microsoft/LLVM dans `DXC-SPIRV/`. URL et SHA-256 de l’archive dans `app/dependencies.lock.json`.
- DXC D3D12, DirectX 12 et les outils Visual Studio proviennent de l’installation Windows SDK / Visual Studio de l’utilisateur.

CyGPUInspector a été consulté et ses tests locaux exécutés séparément. Aucun code ni binaire de CyGPUInspector n’est incorporé à CyShaderForge.

Le plugin Unreal optionnel utilise les en-têtes/bibliothèques du moteur installé par l’utilisateur. Sa cible initiale est UE 5.5.4. Son SHA-256 utilise le module OpenSSL 1.1.1t fourni par ce moteur ; la notice est conservée dans integrations/unreal/CyShaderForge/ThirdPartyNotices-OpenSSL.txt. Aucun moteur Unreal complet n’est redistribué dans le dépôt.
