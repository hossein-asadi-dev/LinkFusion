# Windows setup and routing

[Quick start](../README.md#windows-quick-start) · [WSL setup](#wsl-setup) · [Full Tunnel and Kill Switch](#full-tunnel-and-kill-switch) · [Wi-Fi hotspot](#share-a-full-tunnel-over-wi-fi)

## Install the client

Run `Setup.cmd` from the project folder as your normal Windows user. It creates a separate `.venv` for this checkout. Install OpenSSH Client in Windows Optional Features if `ssh.exe` is missing. Setup also checks for `curl.exe` and Python 3.13 x64 with Tk.

Setup needs Internet access for missing packages. For an offline UDP/TUN
install with Python already installed, pass `-Wheelhouse C:\wheels` and
`-SingBox C:\runtime\sing-box.exe`. The wheels and executable must match
the pinned hashes. Each Windows account stores profiles outside the checkout.
Different checkouts under one account can see the same saved profiles.
Avoid running multiple clients at once.

Run `.\Setup.cmd -Mode Check` to verify the complete installation. A proxy-only installation can run UDP even if the check reports a missing routing or WSL component.

## Deployment notes

- For Windows routing, install the matching sing-box 1.14.12 binary in
  `%LOCALAPPDATA%\LinkFusionRuntime\sing\sing-box-1.14.12-windows-amd64\`.
  The elevated helper checks its SHA-256 digest.
- WSL2 distribution `LinkFusionLab` runs QEMU with an MPTCP-capable Linux kernel.
  The live guest sources are in `guest/`. The locally built initramfs at
  `/root/linkfusion.img` and the kernel are external dependencies.

Run `.\.venv\Scripts\python.exe tests\ui_smoke.py` from Windows to check mode switching without changing
network routes. The test uses simulated telemetry.

## WSL setup

Enable WSL 2 with virtualization support before running
`Setup.cmd -Mode Full`. This imports the pinned Alpine x86_64 minirootfs
as `LinkFusionLab`, installs packages using Alpine's signed repositories
and builds `/root/linkfusion.img` from `guest/`. The installation uses
`%LOCALAPPDATA%\LinkFusionRuntime`. It does not need a prebuilt private
guest image. If a download fails, fix WSL networking and repeat the command.
Rerun setup after changing guest sources, with all LinkFusion sessions closed.
The guest kernel is separate from the WSL kernel.

## Choose a transport

The profile controls which protocols are available. Start with **UDP** for a local proxy or Windows routing. **SSH** is proxy-only and requires the classic launcher. With **MPTCP**, choose a mode below the routing controls.

- **Speed** distributes traffic over multiple links.
- **Stability** duplicates traffic on each link and caps download at about 4 Mbps.
  Two links can use roughly twice the data. Switch modes during an MPTCP session.

![MPTCP profile with the Speed and Stability choices below the routing controls](screenshots/mptcp.png)

*Example profile and adapters. Selecting Full Tunnel here takes effect when you connect.*

## Route Windows traffic

The local HTTP CONNECT proxy listens on `127.0.0.1:18765`. To route applications without configuring a proxy in each one, select **Route Windows traffic** and click **Connect** or **Apply**. Approve the Windows elevation prompt.

With **Full Tunnel** off, LinkFusion routes public IPv4 TCP via
HTTP CONNECT. In UDP/KCP mode it covers TCP ports 80 and 443. Other
ports in that mode, native UDP, IPv6 and DNS stay direct. Avoid simultaneous
system-wide VPNs.

## Full Tunnel and Kill Switch

1. Select the config, adapters and UDP or MPTCP.
2. Select **Route Windows traffic** and **Full Tunnel**. Enable **Kill
   Switch** if you want to block direct Internet on failure.
3. Press **Connect** or **Apply** and accept the Windows elevation prompt.
   The existing loopback proxy must pass both HTTPS and UDP DNS checks.
4. Press **Disconnect** to return to direct Internet access.

Full Tunnel routes public IPv4 and IPv6 TCP and UDP through the relay.
The TUN uses SOCKS5 and UDP-over-TCP v2. DNS requests on port 53 are
handled through the relay using Cloudflare DNS (1.1.1.1). IPv6 destinations
require working IPv6 egress on the relay. There is no direct Internet
fallback in the Full Tunnel routing rules. Local networks, loopback and
the relay's own IPv4 address remain outside the TUN. ICMP and other IP
protocols are outside the TCP/UDP proxy. UDP encapsulation can add latency
when the underlying reliable transport retransmits packets.

Kill Switch is optional and applies to the whole PC. After tunnel startup,
it installs persistent outbound Windows Firewall rules in the
`LinkFusion.KillSwitch.v1` group. A crash, closing the window or unexpected
disconnection keeps the rules in place. Reconnect with the same relay or
choose **Disconnect**. For independent recovery, run
`LinkFusion-Recover.cmd` and approve UAC. It removes only the four named
LinkFusion rules. Keep Windows Firewall enabled. The switch allows local
network access and communication with the relay address. It blocks direct
port 53 on non-tunnel network addresses.

The client checks Cloudflare over the proxy before elevation, through Windows
after startup and periodically through Windows while connected. Failed startup,
two consecutive failed connectivity checks, loss of the owner or disconnect stop the
helper. It only owns its sing-box child and temporary adapter. It does not
rewrite system proxy settings or physical adapter DNS. Existing TCP sessions
may need to reconnect when switching routes.

See the [relay requirements](admin.md#full-tunnel-support) if Full Tunnel fails the initial connectivity checks.

## Share a Full Tunnel over Wi-Fi

Use Windows 11 24H2 or newer with a Wi-Fi adapter that supports Windows
Mobile hotspot. LinkFusion uses the [per-session Windows tethering API](https://learn.microsoft.com/en-us/uwp/api/windows.networking.networkoperators.networkoperatortetheringmanager).
No relay changes or new server ports are required.

1. Select the input adapters, a UDP or MPTCP profile, **Route Windows traffic**
   and **Full Tunnel**. Click **Connect** or **Apply** and approve Windows routing.
2. Once connected, open **Hotspot** and choose **Start sharing**.
   Wait for **ON**. Select **Show QR** and scan the code with the other
   device's camera to join. Use **Hide QR** when done. The code contains
   the current Wi-Fi name and password and is generated locally in memory.
   Use **Show** for manual entry. If you upgraded, rerun `Setup.cmd` once
   to install QR support.
3. On the other device join the displayed network. During the first test,
   disable other data paths on that device. Compare the public IP shown by
   [Cloudflare trace](https://speed.cloudflare.com/cdn-cgi/trace) on both devices.
   Check the `ip=` line on the same address family. Test DNS and your apps too.
4. Choose **Stop sharing** to leave the PC connected. **Disconnect** also
   ends sharing. Closing the hotspot dialog alone keeps sharing active.

The app requests the exact tunnel profile, checks Windows source address
selection and the Wi-Fi Direct adapter, and refuses conflicting sharing
configurations. It never switches the source to a physical adapter. Windows
chooses the band. If the driver cannot run Wi-Fi and hotspot concurrently,
use a separate adapter or wired uplink. The temporary SSID and password
change on every start. Clients share the current user's relay allowance.

![Hotspot window with two example devices, separate traffic counters and a masked password](screenshots/hotspot.png)

*The device list shows Wi-Fi associations. Verify connectivity on the device before relying on sharing.*

**Connected devices** appears below the password when the QR code is hidden.
It shows the current Windows client list, live Mbps and session totals from
each device's perspective. Select a row to see its MAC address. The isolated
counter uses Windows Packet Monitor on the hotspot adapter only. It counts
unicast IPv4/IPv6 bytes by MAC in memory, without saving packets or a
device history. Changing a randomized MAC starts a new counter. These
totals can include local traffic and differ from relay billing. When native
counters are unavailable, a single stable device may show an explicitly
marked adapter estimate. Dashes mean no measurement is available.

If Wi-Fi connects but websites fail, try the same Cloudflare trace URL
on the PC and the device. When available, the selected row reports IPv4
UDP DNS queries/replies and TCP 443 SYN/SYN-ACK counts. Compare changes
while loading the page. These counts include retries and background
traffic and cannot confirm page delivery. Encrypted DNS and QUIC traffic
do not appear as ordinary DNS and TCP handshakes.

For an optional workaround, select one device and click **Enable web proxy**.
Set that Wi-Fi network's manual HTTP proxy to the displayed hotspot address
and port on the device. Use the current values each time you start the
proxy. It forwards HTTPS CONNECT on port 443 and bodyless HTTP GET/HEAD
on port 80. The relay resolves the hostname and returns the actual site's
response, including connectivity probes.
Apps that ignore proxy settings still need working Windows sharing. The
listener is bound to the private hotspot IPv4 address, accepts the selected
device's IP only and stops if its association disappears or sharing ends.
It makes no firewall changes. Local firewall policy can prevent connections.
Open the exact **Test on device** URL (including http and the port) in
the device browser. That page only checks the local connection. Follow
its HTTPS link to check Internet access. The **Cloudflare** status in
LinkFusion tracks CONNECT requests for speed.cloudflare.com for this
session. If it stays at **not requested** after a DNS error, the browser
has not sent that hostname through this proxy. Check the saved Wi-Fi
proxy and try another browser. **Data returned** counts bytes from the
remote side, which can include TLS errors. It cannot confirm that a page
rendered. **HTTPS with data** compares tunnels with return traffic against
accepted tunnels. HTTP replies can include redirects and errors.

In UDP Full Tunnel mode, hotspot CONNECT requests and Windows SOCKS
requests share the same 256-stream limit. The device proxy accepts up
to 32 simultaneous connections from the selected device. **Busy** counts
capacity refusals. **Retried** counts negotiations retried once after
the local relay reports HTTP 503, before forwarding application data.
A 502 from the relay is reported separately. If Windows changes the
hotspot or its routing, check the message in the LinkFusion dialog and
verify the current proxy port when starting a new session.

Use **Stop web proxy** and reset the device's Wi-Fi proxy to **None** when done.

The Windows Kill Switch applies
to the PC and is not a guarantee against leaks on downstream devices.
If Windows reports a shutdown failure, verify **Settings → Network & internet
→ Mobile hotspot** is off before reconnecting.
