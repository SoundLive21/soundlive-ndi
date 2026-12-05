# SoundLive Camera (nom provisoire)
Module mobile autonome pour SoundLive. Prototype du moteur C++ d'émission NDI® High Bandwidth. Le SDK propriétaire n'est pas inclus.
## État
Le moteur ci-dessous accepte des images BGRA orientées physiquement et du PCM float entrelacé. Les applications Android/iOS, la capture native et les builds ne sont pas encore implémentés.
## Contrat d'intégration
- Android : CameraX, conversion YUV vers BGRA avec rotation, AudioRecord, NsdManager et permissions caméra/micro/réseau.
- iOS : AVFoundation, buffers BGRA, rotation physique, audio PCM, autorisation réseau local et Bonjour _ndi._tcp.
- Portrait 720x1280 / 1080x1920, paysage 1280x720 / 1920x1080 ; 25/30 FPS par défaut.
- Arrêt de l'envoi audio et de la capture micro lorsque désactivé.
- Source locale autonome, compatible OBS et régie par découverte NDI.
- Cycle de vie : arrêter les callbacks de capture avant de détruire le moteur.
## Compilation du moteur
CMake : fournir NDI_INCLUDE_DIR (Processing.NDI.Lib.h) et NDI_LIBRARY (bibliothèque adaptée à la cible). Compiler pour chaque ABI mobile avec sa toolchain. Aucun binaire SDK dans Git.
## Validation avant publication
Confirmer les conditions commerciales et le droit d'utiliser la marque dans le nom ; tester sur appareils physiques, OBS et régie, rotation, absence de micro, réseau sans Internet, déconnexion/reconnexion et température. Signature Apple nécessaire.
NDI® is a registered trademark of Vizrt NDI AB. https://ndi.video/
