[app]
title = GPS Packet Sender
package.name = gpspacketsender
package.domain = in.rymgrenergy

source.dir = .
source.include_exts = py,png,jpg,kv,atlas

version = 1.0

# kivymd 1.1.1 pairs with kivy 2.3.0; pycryptodome gives AES-GCM on Android,
# certifi + openssl give working HTTPS for the Mines portal call.
requirements = python3,kivy==2.3.0,kivymd==1.1.1,pycryptodome,certifi,openssl

orientation = portrait
fullscreen = 0

# Sending packets and the portal check both need the network.
android.permissions = INTERNET,ACCESS_NETWORK_STATE

android.api = 34
android.minapi = 24
android.archs = arm64-v8a,armeabi-v7a
android.accept_sdk_license = True

# Use the runner's pre-installed SDK and DON'T let buildozer auto-update build
# tools — left to itself it grabs the newest version, which is an unstable "rc"
# with no aidl, and the build dies. CI provisions a stable build-tools instead.
android.sdk_path = /usr/local/lib/android/sdk
android.skip_update = True

# Buildozer CLONES python-for-android from git and runs THAT (not any pip p4a),
# so this tag is what actually fixes the toolchain. v2024.01.21 targets Python
# 3.11.5 + Kivy 2.3.0 — the combo that compiles. (master targets Python 3.14,
# which Kivy 2.3.0 cannot build against.)
p4a.branch = v2024.01.21

[buildozer]
log_level = 2
warn_on_root = 1
