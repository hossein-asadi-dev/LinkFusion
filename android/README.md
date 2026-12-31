# LinkFusion for Android (development build)

ARM64, Android 15+ (target 36). The Windows build script expects adb on PATH
from Unity AndroidPlayer with sibling SDK, NDK and OpenJDK directories,
SDK platform 36, Build Tools 34.0.0, Android Studio's bundled r8.jar,
Git and curl. Run from the repository root in PowerShell.

    .\android\build.ps1
    adb install --no-incremental -r android/build/LinkFusion.apk
    adb shell am start -n io.linkfusion/.Main
    .venv\Scripts\python.exe android/provision.py

Provision only on a trusted, authorized phone (model 2311DRK48G). Wait for
the device key to be generated before provisioning. Requires the Windows
Joker-Blue UDP profile and Python cryptography. Uninstalling clears the
Keystore key and requires re-provisioning. Keep build/debug.jks private.
This APK allows debugging and run-as. Do not distribute or use as a release.

Enable Wi-Fi and cellular data. Disconnect any other VPN and avoid concurrent
use of the same relay profile. Tap Connect both links and approve Android VPN.
Check VPN sends 256000 bytes each way to Cloudflare, plus protocol overhead.
Counters include other apps. Disconnect returns to normal system routing.
The control session uses Wi-Fi. Reconnect manually after network changes.
No kill switch, always-on support, data cap or hotspot sharing.
