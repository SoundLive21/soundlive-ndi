# Compilation de développement
Les sources sont expérimentales et non validées sur appareil. Aucun SDK propriétaire n'est fourni.
Télécharger le SDK standard officiel : https://ndi.video/for-developers/ndi-sdk/ ; lire et accepter ses conditions avant utilisation. Consulter https://docs.ndi.video/all/developing-with-ndi/sdk/licensing et les obligations de redistribution et droits tiers.
## Android
JDK 17, Gradle 8.9, Android SDK 35, NDK et CMake 3.22.1. Préparer un dossier local contenant include/Processing.NDI.Lib.h (et les autres headers) et lib/arm64-v8a/libndi.so issus du SDK Android. Définir NDI_SDK_DIR sur ce dossier, puis :
```sh
cd mobile-camera/android
bash bundle-dock-firmware.sh
gradle :app:assembleDebug
```
Pour tester le PTZ en simulation, utiliser `bash bundle-dock-firmware.sh --simulation` avant la compilation. L’image embarquée apparaît dans **PTZ / VISCA → Gestion ESP32** lorsque sa version est supérieure à celle du dock. La compilation du firmware utilise Arduino CLI et le core ESP32 3.3.12.

APK de test : app/build/outputs/apk/debug/app-debug.apk.
## iOS
Sur macOS : Xcode et XcodeGen. Préparer le SDK iOS dans un dossier include/ et lib/ contenant la bibliothèque libndi compatible iOS arm64. Si le SDK est fourni en XCFramework, adapter la déclaration du lien XcodeGen au format réel. 
```sh
cd mobile-camera/ios
xcodegen generate
xcodebuild -project SoundLiveCamera.xcodeproj -scheme SoundLiveCamera -sdk iphoneos -configuration Debug CODE_SIGNING_ALLOWED=NO NDI_SDK_DIR=/chemin/sdk build
```
La signature avec une équipe Apple est nécessaire pour installer sur iPhone ou utiliser TestFlight.
## Validation
Vérifier sur les deux plateformes : démarrage/arrêt répété, autorisations, portrait/paysage avec mire, audio activé et coupé, 720p/1080p, cadence réelle, découverte OBS/régie hors Internet, reprise après coupure Wi-Fi et consommation. Ne pas publier de binaire avant validation de la licence, des tests et des signatures.
