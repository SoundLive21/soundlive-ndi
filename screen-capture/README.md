# SoundLive Capture — Windows (prototype 0.1)
Windows 10/11 x64. Capture explicite d'un moniteur via DXGI Desktop Duplication et du son de la sortie Windows par défaut via WASAPI loopback. Emission NDI native à la résolution de l'écran, 25/30/50/60 images/s. Le panneau se réduit dans la zone de notification; clic droit pour démarrer, arrêter ou quitter. Aucune capture au lancement.

## Compilation
Installer Visual Studio 2022 (développement Desktop C++), CMake et le SDK NDI officiel. Installer également le runtime NDI x64 correspondant (ou placer sa DLL autorisée à côté de l'exécutable). Depuis PowerShell :
```powershell
$env:NDI_SDK_DIR = 'C:\Program Files\NDI\NDI 6 SDK'
powershell -ExecutionPolicy Bypass -File .\screen-capture\build.ps1
```
Adapter le chemin du SDK à l'installation réelle. Lancer build/Release/SoundLiveCapture.exe depuis screen-capture. Autoriser NDI sur le réseau privé si Windows le demande. Sélectionner la source dans la régie.

## Limites de cette première version
Pas encore compilée ni testée sur Windows dans cet environnement. Capture plein écran uniquement, résolution native, moniteurs non pivotés, pas de capture explicite du pointeur matériel, pas de sélection micro ou périphérique, ni de reconnexion automatique après changement de mode vidéo. Pas encore d'intégration agent/monitoring, de démarrage automatique, d'installateur signé ni de distribution du SDK. Vérifier la synchro A/V et la charge CPU/réseau sur matériel réel. Ne pas redistribuer le SDK ou runtime hors des conditions NDI.
