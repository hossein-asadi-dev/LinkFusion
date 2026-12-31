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

## Direct Joker

Run `.venv\Scripts\python.exe android/provision.py joker` with the local
Joker credentials installed under %LOCALAPPDATA%\LinkFusion\joker.
Select Direct Joker before connecting to use port 19052 without Blue.
Both networks remain active. The direct full-tunnel launcher needs
LINKFUSION_GAME=1 and game.py for gaming. The 39101 probe then ends
on Joker itself. Disable Direct Joker to return to the chain.

## Gaming Mode

Select before connecting. All apps' ordinary UDP datagrams use both live
links. TCP and port 53 retain the original transport. HEV still uses local
loopback framing. On the wire game data bypasses KCP on both hops.
The entry applies its existing direct routes. Other destinations use the
private Unix datagram bridge to the exit. Install client/game.py alongside
the updated udp.py on both servers, enable full tunnel and export
LINKFUSION_GAME=1 in the dedicated Blue exit launcher, then restart the
chain service. An old exit cannot deliver these datagrams.
The inter-relay hop sends two copies, three for frames up to 512 bytes.
Budget for additional usage, including background QUIC traffic.
UDP probes to 192.0.2.1 ports 39102 and 39101 echo at entry and exit
respectively. These reserved endpoints do not measure a game server.
