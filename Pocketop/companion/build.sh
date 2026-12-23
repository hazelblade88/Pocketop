#!/bin/sh
# Builds PocketopCompanion.apk on Ubuntu/Debian (or WSL).
# sudo apt install default-jdk aapt apksigner zipalign dalvik-exchange android-sdk-platform-23
set -e
cd "$(dirname "$0")"
JAR=/usr/lib/android-sdk/platforms/android-23/android.jar
mkdir -p build/classes
[ -f build/key.jks ] || keytool -genkeypair -keystore build/key.jks -storepass pocketop -keypass pocketop \
    -alias p -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Pocketop"
javac --release 8 -cp "$JAR" -d build/classes src/com/naveen/pocketop/*.java
dalvik-exchange --dex --min-sdk-version=26 --output=build/classes.dex build/classes
aapt package -f -M AndroidManifest.xml -S res -I "$JAR" -F build/raw.apk
(cd build && aapt add raw.apk classes.dex)
zipalign -f -p 4 build/raw.apk build/aligned.apk
apksigner sign --ks build/key.jks --ks-pass pass:pocketop --out ../PocketopCompanion.apk build/aligned.apk
