# SoundLive TV — prototype 0.1.0

Lecteur NDI autonome pour Android TV (API 26+), et téléphones/tablettes Android pour essai. Application distincte de SoundLive Camera. La version 0.2.0 ajoute l'association HTTPS et le contrôle bidirectionnel avec la régie v1.4.218 minimum.

## Compilation Ubuntu

Le SDK NDI Android officiel doit avoir été obtenu et extrait conformément à sa licence. Aucune bibliothèque propriétaire ni APK ne sont publiés dans Git.

```bash
export NDI_SDK_DIR="$HOME/Téléchargements/NDI SDK for Android"
export ANDROID_HOME="$HOME/Android/Sdk"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
cd android-tv
gradle --no-daemon :app:assembleDebug
```

Compile API 35, AGP 8.7.3, Java 17+, CMake 3.22.1, NDK Android disponible. Les ABI armeabi-v7a et arm64-v8a sont sélectionnées selon les bibliothèques présentes dans le SDK. Vérifier la présence de libndi.so dans le ZIP APK.

```bash
unzip -l app/build/outputs/apk/debug/app-debug.apk | grep -E 'lib/(armeabi-v7a|arm64-v8a)/(libndi|libsoundlive_tv)\.so'
```

## Essai sur TV

Activer les options développeur (À propos > appuyer plusieurs fois sur le numéro de build), puis le débogage USB ou réseau **si disponible sur le firmware**. Sur un LAN de confiance uniquement :

```bash
adb connect IP_DE_LA_TV:5555
adb devices -l
adb shell getprop ro.product.cpu.abilist
adb shell getprop ro.build.version.sdk
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb shell am start -n fr.soundlive.tv/.MainActivity
```

Si le fabricant ne propose pas ADB réseau, transférer l'APK sur clé USB et utiliser un gestionnaire de fichiers autorisé à installer des applications inconnues. Désactiver le débogage après les essais.

## Fonctions

- Découverte NDI locale (NsdManager et verrou multicast Wi-Fi) ; option adresse IPv4 de source pour les cas où le multicast est filtré.
- Réception via SDK NDI et rendu natif SurfaceView, conversion BGRX/BGRA vers RGBA, SIMD NEON quand disponible.
- Audio PCM stéréo (deux premiers canaux) ou mono sur les haut-parleurs TV.
- Modes Low (proxy choisi par le SDK, résolution non imposée) / High (flux principal).
- Affichage plein écran, maintien du rétroéclairage pendant l'activité, retour au menu par OK ou Retour.
- Source et qualité mémorisées, reconnexion du récepteur NDI, résolution reçue et cadence affichée, compteurs de rendu et pertes d'échantillons audio.
- Aucun démarrage forcé de l'application au boot, aucune modification système.

Tester d'abord OBS 720p25 en Ethernet, Low puis High. Low ne garantit pas 720p, le SDK et l'émetteur choisissent le proxy. L'audio du prototype utilise un tampon non bloquant pour ne pas bloquer le rendu vidéo ; la synchronisation A/V à long terme et la latence ne sont pas encore validées. Les capacités CPU, ABI et le firmware exact de la STRONG SRT32HC4432 restent à confirmer sur l'appareil.

Le pilotage régie et la page d’attente standard sont disponibles ; les médias locaux et les aperçus ne sont pas encore pris en charge.

## Android TV en mode 32 bits

Un processeur ARMv8-A 64 bits peut exécuter un Android 32 bits. Pour construire un APK exclusivement ARM32, avec la bibliothèque NDI officielle correspondante :

```bash
gradle --no-daemon clean :app:assembleDebug -PtvAbi=armeabi-v7a
unzip -l app/build/outputs/apk/debug/app-debug.apk | grep '\.so$'
```

La compilation échoue explicitement si la bibliothèque NDI ARM32 est absente. La présence d'ARM64 dans un APK universel n'empêche pas normalement son installation sur Android ARM32 si toutes les bibliothèques nécessaires sont aussi disponibles en armeabi-v7a. Ce test ne permet pas à lui seul d'établir la cause du refus d'installation.

## Diagnostic d'installation sans ADB

`bash check-apk.sh` vérifie le ZIP, les ABI, le manifeste et la signature sur API 30. Le sous-projet indépendant `install-test` génère un APK Java sans NDI, sans bibliothèque native et sans permission, avec le même minSdk/targetSdk et un identifiant distinct. Compiler par `gradle --no-daemon -p install-test assembleDebug`. Le résultat est `install-test/build/outputs/apk/debug/install-test-debug.apk` (le nom dépend du projet Gradle ; lister le dossier pour confirmer). Si ce test s'installe mais pas le lecteur, investiguer le paquet lecteur, les bibliothèques et la place disponible. Si les deux échouent, examiner l'installation depuis la source inconnue, le stockage, le gestionnaire de paquets et le firmware. Aucun résultat n'établit à lui seul la cause exacte.

## Pilotage par la régie (0.2.0)

Ajouter un écran de type Android TV sur la régie, choisir son nom et l'IPv4 de régie, puis saisir l'adresse et le code dans le bouton Régie de la TV. Depuis 0.2.1, une IPv4 seule utilise le port de découverte HTTP 8765 ; les URL HTTPS locales standard avec port 8765 ou 8766 sont automatiquement normalisées vers cette découverte, sans transmettre les identifiants en clair. Les erreurs d'association restent affichées dans le menu. Depuis 0.2.2, l’écran d’attente reprend le dégradé et les libellés de SoundLive-NDI : nom du lecteur, nom d’écran facultatif, groupe, état vidéo, état régie, version et copyright, QR code de la régie selon les réglages global/lecteur/écran. Les derniers détails sont conservés hors ligne et supprimés à la dissociation. Après association, l’application lancée manuellement s’ouvre en plein écran ; OK / Retour / Menu affiche les réglages. Un bandeau rouge « Verrouillé par la régie » reste visible dans le menu en mode verrouillé, même hors ligne. La régie doit être en version 1.4.218 minimum (branche main). La découverte HMAC se fait localement ; le code, le jeton et les commandes passent uniquement en HTTPS avec vérification du certificat. Le mode hybride laisse les commandes locales actives ; la régie est prioritaire en cas de modification concurrente. Le mode verrouillé désactive les commandes locales de l'application, même hors ligne, sans verrouiller les fonctions système Android. En mode hybride, la dissociation locale réactive le mode autonome ; supprimer ensuite l'ancienne fiche dans la régie.

Fonctions prises en charge : source, start/stop, Low/High, volume NDI, sourdine, groupes, identification, état de lecture, RAM, stockage, CPU et trafic de l'application. L'application doit rester ouverte. Pas de redémarrage/extinction système, mises à jour distantes, médias locaux, aperçu ou démarrage automatique dans cette version. Les mesures CPU et trafic sont spécifiques au processus ; l'adresse de l'interface active peut différer de celle utilisée pour la régie sur un réseau isolé.

## Aperçu de l’écran (0.2.3)
Avec la régie 1.4.219 ou supérieure, utiliser la capture de l’écran ou le monitoring existant. Capture à la demande du rendu SoundLive TV (flux, attente, menu et identification), en PNG RGB de 240 × 135 pixels maximum, transmise par HTTPS authentifié. Aucun accès aux autres applications ou au bureau Android, aucune permission MediaProjection. Les dialogues système ne sont pas inclus. Les aperçus des autres sources NDI ne sont pas fournis par la TV. L’application doit rester ouverte.

## Icône Android TV (0.2.4)
Le logo SoundLive du dépôt est utilisé pour les icônes de toutes les densités et la bannière du lanceur Android TV (320 × 180), générées lors de la compilation. Le logo source est un PNG de 48 × 48 pixels ; les versions plus grandes sont interpolées.

## Mise à jour Android TV (0.2.6)
TV associée : la régie 1.4.220+ stocke automatiquement les APK de la version compatible depuis les releases GitHub et peut demander une mise à jour via HTTPS local, y compris sans Internet sur la TV. TV autonome : vérification non bloquante au lancement sur GitHub, proposition si une version plus récente est disponible. L’APK doit être signé avec la même clé que l’application installée ; Android demande l’autorisation des sources inconnues et la confirmation locale. Après installation, relancer SoundLive TV manuellement. La première installation de 0.2.6 reste manuelle. Publier les APK uniquement si la licence NDI autorise leur redistribution. Les releases TV utilisent le tag `tv-vX.Y.Z`, les fichiers `SoundLive-TV-armeabi-v7a.apk` et `SoundLive-TV-arm64-v8a.apk`, et ne doivent pas être marquées Latest (`--latest=false`).

## Images et vidéos (0.2.7)
La régie 1.4.221 pilote les dossiers de médias de la TV : transfert HTTPS authentifié, contrôle SHA-256, cache dans les données privées de l’application, ordre et durées, retour au NDI, aperçu, remontée de progression et d’erreurs. La lecture utilise BitmapFactory et MediaPlayer Android (formats/codecs selon le firmware ; JPEG/PNG et MP4 H.264/AAC recommandés). Le cache conserve les fichiers tant qu’ils figurent au catalogue. Une diffusion déjà lancée peut continuer si la régie devient inaccessible ; l’application reste à lancer manuellement.

## Installation et relance (0.2.8)
Les appareils administrés (Device Owner, API 26+) et Android 12+ utilisent PackageInstaller.Session pour demander une installation sans interaction ; Android peut encore exiger la confirmation selon ses règles. Android 11 non administré conserve la confirmation standard. Le récepteur MY_PACKAGE_REPLACED tente de relancer uniquement après une mise à jour demandée dans SoundLive TV, dans les 30 minutes et avec la version attendue ; aucune relance au boot. Android peut refuser le démarrage en arrière-plan sur un appareil non administré ; une notification de retour est alors proposée si les notifications sont autorisées. Le mode administré est facultatif, réservé aux appareils dédiés et ne s'active pas automatiquement. Sur un appareil compatible, non déjà géré et répondant aux prérequis Android, un administrateur peut le provisionner via ADB : `adb shell dpm set-device-owner fr.soundlive.tv/.TvDeviceAdmin`. Ne pas réinitialiser une TV de production pour ce test ; certains firmwares TV ne prennent pas en charge ce mode. Conserver la clé de signature de l'application.

Sur une TV non administrée, le menu Régie → Relance après MAJ permet d’autoriser facultativement le démarrage de l’activité après remplacement de l’APK, via les réglages Android d’affichage par-dessus les autres applications. SoundLive TV ne dessine aucun overlay système et ne demande jamais cette autorisation automatiquement. Le support dépend du firmware ; elle ne permet pas une installation silencieuse sur Android 11.

## Icônes du lanceur (0.2.9)
Icône adaptative (fond noir et logo officiel dans la zone sûre), PNG classique 80–320 px, bannière opaque 16:9 à cinq densités et filtres de lancement séparés. `check-apk.sh` contrôle la présence des ressources et des deux catégories de lancement dans l’APK. Si un lanceur OEM conserve l’ancienne image après mise à jour, redémarrer la TV puis vérifier le menu Applications, sans désinstaller SoundLive TV.

## Relance après mise à jour (0.2.10)
Le marqueur de remplacement est conservé jusqu’à la reprise effective de MainActivity. Lorsque l’autorisation Android existe, deux tentatives différées et bornées sont faites après le remplacement du paquet ; si elles ne sont pas confirmées, une notification est proposée (selon les permissions). Le menu Régie affiche l’autorisation et le dernier état. Sans autorisation de lancement en arrière-plan, Android 11 peut empêcher la réouverture. Aucun démarrage au boot et aucune relance périodique. Une installation manuelle par clé USB ne déclenche pas ce mécanisme.

## Compatibilité des icônes avec les lanceurs constructeur (0.2.11)
Le manifeste référence directement deux ressources bitmap PNG (icône et bannière mipmap), sans sélection adaptative. Une activité-alias Leanback dédiée ouvre MainActivity, sans changer l’identifiant du paquet ni les données. Le composant classique reste MainActivity. Les lanceurs peuvent demander de réajouter un ancien raccourci ou de vider uniquement leur cache. Ne pas effacer les données de SoundLive TV.

## Orientation des photos (0.2.12)
Le décodage JPEG/PNG applique les huit orientations EXIF avant l'affichage, y compris les rotations 90°, 180°, 270° et les symétries. Le cadrage conserve le rapport d'aspect et ne force pas les photos portrait en paysage. Les fichiers d'origine et leur empreinte restent inchangés ; aucune réimportation nécessaire. Le décodage réduit la résolution si nécessaire pour limiter la mémoire.
