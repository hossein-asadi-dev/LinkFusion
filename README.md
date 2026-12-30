# LinkFusion

Windows desktop app for combining independent internet connections through a Linux relay.

LinkFusion can select download and upload paths independently, adapt to
changes in link quality and compare individual paths with a combined session.
It requires a Linux relay and a personal config. No relay access is bundled.

## Windows quick start

On Windows x64, run `Setup.cmd` from the extracted project folder. This creates
a private Python environment for this checkout, installs pinned packages,
and verifies the sing-box binary for routing. If Python 3.13 x64 with Tk
is missing, setup tries the Windows Package Manager. Enable the OpenSSH
Client optional feature if needed. Run setup as your Windows user.

| PowerShell command | Purpose |
| --- | --- |
| `.\Setup.cmd -Mode Proxy` | UDP proxy only, without sing-box or WSL |
| `.\Setup.cmd` | UDP proxy and optional TUN routing |
| `.\Setup.cmd -Mode Full` | Also prepare MPTCP in a separate WSL 2 distribution |
| `.\Setup.cmd -Mode Check` | Verify all three components without installing packages |
| `.\LinkFusion.cmd` | Launch the client |

Setup needs Internet access for missing packages. For an offline UDP/TUN
install with Python already installed, pass `-Wheelhouse C:\wheels` and
`-SingBox C:\runtime\sing-box.exe`. The wheels and executable must match
the pinned hashes. Each Windows account stores profiles outside the checkout.
Different checkouts under one account can see the same saved profiles.
Avoid running multiple clients at once.

Hosting your own relay? Follow the [Linux server guide](docs/server.md)
for a fresh restricted installation and the first personal config.

Start with UDP in local proxy mode. The files in `profiles/` use reserved
documentation addresses and contain no credentials. Import a private config
from your relay operator or follow [Relay setup](#relay-setup).
Treat plain configs and text exports like passwords. Keep keys, exports,
test histories and operational logs outside your clone.

Windows routing and MPTCP require additional binaries. See
[Deployment notes](#deployment-notes) before enabling either option.

## Connect

Open `LinkFusion.cmd`. Choose **Profiles → Import text…** to paste a
`linkfusion://` config or JSON, or **Profiles → Import config…** to open a file.
Only encrypted exports prompt for a passphrase. Select your adapters and
press **Connect / Apply**. To create a config or migrate an existing installation,
see [Server profiles](#server-profiles).
Relay owners can open [LinkFusion Admin](#linkfusion-admin) separately.
The local proxy listens on `127.0.0.1:18765`. Windows routing is opt-in.
Select **Route Windows traffic** and Connect / Apply, then approve UAC.
All relay profiles support routing in MPTCP and UDP/KCP modes. SSH is proxy-only.

The default **Route Windows traffic** setting routes public IPv4 TCP via
HTTP CONNECT. In UDP/KCP mode it covers TCP ports 80 and 443. Other
ports in that mode, native UDP, IPv6 and DNS stay direct. Avoid simultaneous
system-wide VPNs.

### Full Tunnel and Kill Switch

1. Select the config, adapters and UDP or MPTCP.
2. Select **Route Windows traffic** and **Full Tunnel**. Enable **Kill
   Switch** if you want to block direct Internet on failure.
3. Press **Connect / Apply** and accept the Windows elevation prompt.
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

For a compatible relay, install `client/full_transport.py` next to the
updated `dual.py` on Linux with Python 3.11 or later. Set
`LINKFUSION_FULL=1` in the restricted launcher and in the updated MPTCP
service environment. The UDP relay then supports public TCP destinations
on all ports and UDP associations. No extra public listener is required.

The client checks Cloudflare over the proxy before elevation, through Windows
after startup and periodically through Windows while connected. Failed startup,
two consecutive failed connectivity checks, loss of the owner or disconnect stop the
helper. It only owns its sing-box child and temporary adapter. It does not
rewrite system proxy settings or physical adapter DNS. Existing TCP sessions
may need to reconnect when switching routes.

- **Speed** distributes traffic over multiple links.
- **Stability** duplicates traffic on each link and caps download at about 4 Mbps.
  Two links can use roughly twice the data. Switch modes during an MPTCP session.
- The **classic** launcher also supports SSH transport using the configured identity.

### Share a Full Tunnel over Wi-Fi

Use Windows 11 24H2 or newer with a Wi-Fi adapter that supports Windows
Mobile hotspot. LinkFusion uses the [per-session Windows tethering API](https://learn.microsoft.com/en-us/uwp/api/windows.networking.networkoperators.networkoperatortetheringmanager).
No relay changes or new server ports are required.

1. Select the input adapters, a UDP or MPTCP profile, **Route Windows traffic**
   and **Full Tunnel**. Click **Connect / Apply** and approve Windows routing.
2. Once connected, open **Wi-Fi Hotspot** and choose **Start sharing**.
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

The device count reports Wi-Fi associations. Only a test from a connected
device can verify forwarding end to end. The Windows Kill Switch applies
to the PC and is not a guarantee against leaks on downstream devices.
If Windows reports a shutdown failure, verify **Settings → Network & internet
→ Mobile hotspot** is off before reconnecting.

## Deployment notes

- For Windows routing, install the matching sing-box 1.14.12 binary in
  `%LOCALAPPDATA%\LinkFusionRuntime\sing\sing-box-1.14.12-windows-amd64\`.
  The elevated helper checks its SHA-256 digest.
- WSL2 distribution `LinkFusionLab` runs QEMU with an MPTCP-capable Linux kernel.
  The live guest sources are in `guest/`. The locally built initramfs at
  `/root/linkfusion.img` and the kernel are external dependencies.
- The Linux service is called `linkfusion-mpt-link`. It listens on TCP
  and UDP 42001, runs the MPTCP side in a network namespace and uses sing-box from
  the service user's `.local/linkfusion-mpt` directory. Only one active client is supported.
  Before deploying it, populate `/etc/linkfusion-mpt-link/service.env` from the example
  and install the matching service unit and Python file together.
- Certificate provisioning for a
  fresh pair uses `tools/provision.py`. Keep private keys outside Git. Store only
  the server key, server certificate and client certificate in `/etc/linkfusion-mpt-link/`.
  Keep only the client key and both certificates on the client after provisioning.

Run `python tests/ui_smoke.py` from Windows to check mode switching without changing
network routes. The test uses simulated telemetry.

## Automatic link selection

Speed Test uses Cloudflare by default. Choose MCI in the config to use
`speedtest.mci.ir` with downloads rounded up to whole MiB. The optional
`--relay-test` flag selects a relay-only target for compatible sessions.
A manual test keeps its new choices when both final directions have valid
results. Canceling or failing a direction restores the previous choices
and samples. If the relay cannot confirm the reset, reconnect.

**Auto-select on connect** is on by default for multi-link UDP and MPTCP Speed
sessions, including launches with `--connect`. Clear it before **Connect / Apply**
to skip the automatic Cloudflare transfers. Refresh preserves manual adapter
selections. Select newly attached links and press **Connect / Apply** to use them.

With two links, LinkFusion measures each link alone and both together twice
per direction. Each sample transfers 1 MB, for 12 MB total before overhead and
retries. With three or four links, it tries each nonempty subset once per
direction (14 or 30 MB). With more links, it measures each alone and then adds
one link at a time in descending speed order for that direction.

Download and upload can use different links. The selection favors more
completed samples, then higher median throughput, then fewer links on ties.
The result is the starting choice for this session. Canceling during selection or getting no valid
samples for a direction triggers a request to restore the previous choices.
The app does not repeat the measurements periodically.

**Live Download** and **Live Upload** show current tunnel throughput, which
falls to zero when idle. **Last combined test** shows the last measured rate
with all session links together, even if a single link won. It comes from the
comparison samples during automatic selection, Speed Test or Link Test. A dash
means no valid combined result is available. The per-adapter columns show
individual measurements and cannot be added to predict combined speed.

### Adaptive links

The desktop app enables **Adaptive links** by default for multi-link UDP and
MPTCP Speed sessions. Toggle it without reconnecting. To avoid the initial
Cloudflare transfer as well, clear **Auto-select on connect** before connecting.
Adaptive routing uses existing heartbeat delays, missed replies and live
traffic. It sends small relay control messages when changing download links.
It does not run extra speed tests. Real transfers may use a paused link again,
including metered links. Deselect a link before connecting to exclude it.

Each direction uses its own five-sample window. During sustained traffic,
**Trying** indicates a temporary change on the existing tunnel. After a
settling interval, three samples check whether a new link improves throughput
by at least 15% or removing a weak link preserves at least 95%. Inconclusive
trials revert. A 20-second cooldown limits switching and a paused link is
retried at most once a minute per direction during continuous adaptation.
The decisions estimate performance under current load. They cannot measure
unused capacity while idle. Manual tests suspend adaptation except for
the optional adaptive upload test below. Transport failover stays enabled.

With Adaptive links enabled, UDP uploads also use per-link KCP retry
percentages. Each second the client sums retries and sends over the last
five intervals. It ignores intervals with fewer than 32 sends on a link
and requires at least three usable intervals and 200 sends per link.
At 3% or more retries, with at least 2% in two of the last three usable
intervals, a link can be paced more slowly if a healthy alternative
has at most 1.5% retries. A single spike cannot trigger a reduction.

The upload scheduler steps its weight from 100% to 85%, 70% and 55%
at most once every three seconds. It paces new frames relative to the
link's rate estimate before the reduction. These percentages are weights,
so the actual traffic split depends on both links. Reducing the load can
trade peak speed for fewer retries. The weight returns in steps when
retries fall to 1.5% or below, evidence expires or a suitable alternative
disappears. A sole surviving path gets full credit immediately. Disabling
adaptation clears weights. Downloads and failover timing are unchanged.

### Manual speed measurement

**Speed Test** repeats selection in eligible sessions even when automatic
selection is off. It then measures 8 MB down and up to 4 MB up through the
local proxy, for up to 24 MB total with two links before overhead and retries.
Upload requests grow from 64 KB to 192 KB, 512 KB, 1232 KB and 2 MB, stopping
when a sample takes at least three seconds. The displayed upload rate uses the
last fully acknowledged request including setup. A later timeout preserves that
estimate. Stability duplicates traffic.

## UDP failover

Multi-link UDP sessions negotiate failover per path. Each endpoint makes
its own decisions. The new Windows client works with the existing
relay. Updating the client changes its local sensitivity only. Older peers
without negotiated failover keep their
existing packet format and cannot reroute stalled KCP conversations.
Each negotiated link sends authenticated round-trip probes about every
55 ms. The timer starts when a reply arrives. Smoothed latency and jitter
adjust the silent-path threshold between 200 and 350 ms. If packets are
still arriving, a path gets up to 650 ms for a round trip. Once traffic
has switched, only a reply to a probe sent after the switch proves recovery.
These are detection thresholds, not guarantees of end-to-end pause duration.
The sender keeps a bounded window of unacknowledged KCP segments
and sends the oldest gaps first over the surviving link, without waiting
for KCP's retry timeout. Two paced passes supplement normal KCP retries.
The per-link limit on outstanding data reduces the backlog during a switch
but can limit throughput on high-latency paths. The TUN watchdog stays active.

Link Test reports incoming rerouted KCP bytes on the surviving adapter,
including headers, retransmissions and acknowledgements. This counter can
exceed the unique application data delivered. Simulated loss leaves
the physical adapters enabled and does not test a change of local IP.

## Link Test

### Direct upload to the relay

Select a compatible restricted or system config, UDP, and one or two distinct
adapters. Enable **Relay test session** before **Connect / Apply**. This option
defaults to off and skips automatic Cloudflare calibration. Open **Link Test**
and select **Relay · 1 vs 4 streams**, **Relay · 1 stream**, or **Relay · 4 streams**.
Choose 1, 5 or 10 MB per round and press **Start test**. For a comparison this
uses 2, 10 or 20 MB of generated data in total, before tunnel overhead and retries.
The four connections split a single round's payload equally. Stop other transfers
for clearer results. Direct tests temporarily allow all session uplinks and restore
the previous choice on completion, failure or cancellation.

With **two adapters**, select **Relay · Each + both** for six separate uploads.
LinkFusion temporarily selects each adapter in turn for both directions,
then both together. It restores the prior choices after the comparison.
Each path is measured with one and four streams. The second adapter starts
with four streams to vary the order. The table shows application throughput
at the relay, with each column compared to the best single adapter for that
stream count. Use the dropdown beside **Test** to review each path's
diagnostics and compare four streams against one.

| Payload per round | Each + both | 1 vs 4 streams |
|---|---:|---:|
| 1 MB | 6 MB | 2 MB |
| 5 MB | 30 MB | 10 MB |
| 10 MB | 60 MB | 20 MB |

These are totals across adapters before overhead and retries. Failover
stays enabled and can move test traffic to a metered connection. A star
marks a completed round with rerouting, missing link acknowledgements or
unexpected activity on another link. Such rounds and incomplete rounds
are excluded from percentage comparisons. Local failover counts, time
during the round and the latest reason distinguish silence from missing
round trips. The relay can reroute independently, without a local switch.

Each round opens its local proxy connections before starting the timer.
Throughput uses the total bytes divided by elapsed time until all streams
receive the relay's OK. A failed stream invalidates the round. All rounds use
the same tunnel, scheduler and ordered queue, so four streams still share the
same underlying links. Rounds run sequentially under changing conditions. This
measures the path to the relay, excluding Cloudflare and public internet egress.
The other two-adapter test options still use Cloudflare. Windows routing
health checks also use Cloudflare when routing is enabled.

In the original direct modes, the table shows throughput acknowledged on each logical adapter and the
application payload rate at the relay. Per-link counters include other simultaneous
tunnel traffic. The report shows mean frame acknowledgement delay, repeated
KCP segments and a warning when rerouting is observed. A dash indicates
unavailable counters. Peak relay reorder wait measures the longest time a
test frame spent waiting for a missing sequence number in the relay's ordered
queue. This optional metric requires the updated relay copy of `dual.py`.
Older relay receivers still support the upload tests and show **unavailable**
for reorder wait.

The existing `--relay-test` launcher starts the receiver on the relay's
`127.0.0.1:19841` for that session only. No public port or service restart
is needed. If the launcher or port is unavailable, clear **Relay test session**
and reconnect normally. Disconnect after testing to release the listener.

### Long-running relay stability test

With **Relay test session** enabled before connecting over UDP, open
**Link Test** and choose **Relay · Stability**. Set a duration of 1–1,440
minutes and a shared limit of 1–10,000 MB. The defaults are 10 minutes
and 20 MB. Keep **Periodic** selected and press **Start test** to run
periodic single-stream uploads over
one or two connected adapters. The test pauses adaptive selection, makes
all connected upload paths eligible and restores the previous upload
choice when it ends. It leaves the download choice and failover thresholds
alone. **Cancel test** keeps the results so far.

Samples run roughly every ten seconds, up to 1 MB each. The test reduces
or skips samples if traffic is ahead of budget. Short samples measure
responsiveness and can give lower rates than a sustained speed test.
The report updates about once a second with elapsed time, acknowledged
and failed uploads, minimum, mean and maximum upload speeds, mean frame
ACK delay, and local failover counts and duration. A canceled or unfinished
sample does not contribute a speed. Rerouted traffic may also come from
a switch at the relay.

The test reserves every attempted payload in full, including failed
uploads, and never schedules more payload than the limit. It also tracks
encrypted UDP traffic in both directions across all selected adapters,
including IPv4 and UDP headers, probes, retries and unrelated tunnel
traffic. It stops at the time limit or when the budget runs out, whichever
comes first. This is a test limit, not a carrier quota. Queued packets
and retries can push traffic over the limit. Other traffic and tunnel
keepalives continue after the test until you disconnect. Traffic outside
the UDP tunnel is excluded.

**KCP retries / sends** shows repeated outbound KCP PUSH segments divided
by all outbound PUSH transmissions on each logical link during the test,
including retries in the denominator. The total uses summed counts.
ACK-only packets and separate failover replays are excluded. A dash means
no measured sends. The same percentage appears beside each link's retry
count in the other direct reports and the last combined Cloudflare upload.
This percentage measures retransmissions and cannot establish packet loss.

#### Reading the stability timeline

After the first upload, open **View timeline** during or after the run.
Four charts share the same elapsed-time axis. Each point represents one
upload attempt. Lines connect samples for readability. The gaps between
periodic uploads have no speed measurements.

* **Upload** shows acknowledged payload speed at the relay in white. Each
  adapter's color shows the rate of acknowledged tunnel bytes on that
  logical path. Frame overhead and simultaneous traffic can affect those rates.
* **KCP retries** and **Mean ACK** use counters from that upload alone.
  Missing observations appear as gaps. Red markers flag failed uploads
  or rerouting observed during a sample.
* **Upload share** divides each link's acknowledged upload bytes by the
  total across links. This differs from two-way traffic in the summary.

Move the pointer across the plots to inspect all four readings. Click to
pin a sample. Use **Lowest speed** to jump to the slowest successful
scored upload, **Previous** and **Next** to compare samples, and **60 s window**
to zoom around the selection. **Live / latest** resumes tracking. Check
the payload size before comparing speeds, especially near the data limit.
Closing the timeline leaves the test running. The live chart resets on
the next test, test type change or new session. Saved Adaptive load
timelines can be reopened from **Test history**.

Uploads under 100 kB (100,000 bytes) appear as hollow speed markers.
They count toward data usage and success or failure totals. The report
excludes them from speed statistics, **Lowest speed**, percentage changes
and adaptive upload decisions. With a very small periodic budget there
may be no qualifying speed measurements.

#### Observing Adaptive links

To exercise the actual upload policy, enable **Adaptive links** with two
UDP adapters and select **Adaptive load** next to **Relay · Stability**.
This optional mode sends back-to-back uploads of up to 1 MB each. It can
consume the full shared budget in seconds. Duration is an upper bound.
The test starts with both upload paths eligible and restores the original
selection at the end. Download selection stays fixed. The same data
accounting, cancellation and failover settings apply in both modes.

Gold lines show policy decisions. Select a timestamp in the decision list
to inspect the corresponding sample and reason. **Weight** identifies
the adapter whose scheduling weight changed. The reason uses recent
interval totals, while each chart point shows one upload. Inspect a
point to see the weights and why the policy changed or waited.
**Trial** tests a new upload route.
**Kept** accepts the trial and **Reverted** restores the prior route.
A trial needs several seconds of sustained traffic. Short runs may end
without a decision. A change in share alone can reflect packet scheduling
or rerouting. The graphs show correlations and cannot prove the cause of
a slowdown. The default **Periodic** mode keeps the original fixed selection.

#### Saved Adaptive load tests

LinkFusion saves new **Adaptive load** results automatically when a test
ends. Open **Test history** from the main window or the stability report,
even while disconnected. **Recent two** selects the two newest complete
runs. Use Ctrl or Shift and click to compare more runs. Double-click a
row to reopen its own timeline, including the recorded decision reasons,
without running another upload.

The comparison uses the oldest selected complete run as its baseline.
Mean speed changes are relative percentages and retry changes are in
percentage points (pp). Overall retries and ACK delays are weighted by
send and ACK counts, respectively. Adapter names match columns across
runs even if their order changes. The view flags different sessions,
adapters or test limits. Canceled or interrupted runs with observations
are marked **Partial** and excluded from changes. Missing measurements
show a dash. Periodic tests and attempts without results are not saved.

The local database at `%LOCALAPPDATA%\LinkFusion\adaptive-history.sqlite3`
stores timestamps, profile and adapter labels, measurements and chart
events. It contains no upload payloads or credentials. Records remain
until removed with **Delete selected** and confirmation. Older tests from
before history was enabled are unavailable.

#### Exporting selected tests

Open **Test history** and select one or more runs with Ctrl or Shift.
Choose **Export JSON…** and save the file locally. Export works offline
and includes only the selected runs, ordered by saved run ID. It leaves
the history unchanged. You can attach the resulting file to a chat.

The versioned JSON includes the oldest complete baseline ID, run times,
session and adapter labels, completion status, limits and measurements.
Each run contains three sections.

* `summary` includes speed statistics, byte counts, ACK delays, retries,
  failovers and per-adapter measurements.
* `samples` contains the numeric chart points, per-link speeds, retry
  percentages, ACK delays, traffic shares, scheduling weights and notes.
  Failed uploads have a null `upload_mbps`. Failed and undersized samples
  remain visible with `scored` set to false.
* `decisions` records each action, its time, adapter names, one-based
  link IDs and reason. Chart and decision times are seconds from run start.

Missing measurements remain null. The file includes profile and adapter
names and timestamps, so review those labels before sharing. Export does
not include connection credentials or upload payloads and sends nothing.

### Cloudflare comparison

Connect two distinct adapters in UDP mode and open **Link Test**. Set
**Upload sample** to 1 MB (default), 5 MB or 10 MB. The choice only affects
this manual test. Automatic selection and Adaptive links keep their existing
data budgets.

| Test | 1 MB | 5 MB | 10 MB |
|---|---:|---:|---:|
| Combined upload only | 1 MB | 5 MB | 10 MB |
| Compare speeds | 12 MB | 36 MB | 66 MB |
| Comparison with interruption | ~15 MB | ~39 MB | ~69 MB |

These are total test payloads across the links before overhead and retries.
**Combined upload only** runs a single transfer using both upload paths,
leaves the download selection alone, and restores the previous upload choice
on success, cancellation or failure. It updates the last combined upload
reading without reranking the paths.

**Compare speeds** runs two 1 MB downloads and two uploads of the chosen
size per configuration. Each cell
shows the median of completed Cloudflare transfers including setup, with the
number completed out of two. Percentages compare both links against the faster
single link per direction. Measurements are sequential and can vary with load.
After the test, the report shows the download and upload choices applied to
the current session.

For multi-link UDP uploads, the client schedules 12 KiB chunks by estimated
arrival time. It uses individual upload measurements when available and
learns from the spacing of consistent acknowledgements on a busy stream.
This helps a single stream fill the available window before the longer
rate estimate stabilizes. KCP retransmissions temporarily reduce the extra
queue budget and favor a healthier path. The limit on outstanding bytes
still bounds the replay backlog. This uses the existing relay protocol.

Successful per-adapter measurements are kept under
`%LOCALAPPDATA%/LinkFusion/rates` by relay and adapter name. The scheduler
uses upload measurements up to 24 hours old as initial estimates for the same
endpoint, then updates them from live acknowledgements. Combined measurements
never overwrite individual estimates. Link choices are session-specific.

**Upload split** is the share of outgoing tunnel bytes per logical link during
successful combined samples. **KCP retries** counts repeated KCP data segments
seen in the local retry window. **Mean ACK** is the average time until the
relay acknowledges each tunnel frame. It includes transit and queuing and
does not isolate time waiting for reordering on the relay. The last combined
upload also shows acknowledged throughput, ACK delay and retries by link. Background traffic
and failover can affect these counters. Pause unrelated transfers to compare.

For an optional interruption, select an adapter and 4 or 14 seconds. This
drops LinkFusion packets in both directions on that path during a 3 MB
download. It leaves the Windows adapter enabled. The report counts small
requests completed within one second during the outage, then measures time
until the first successful new probe after the path returns. The interrupted
download is reported separately. The routing watchdog stays enabled and may
disconnect the tunnel. Pause important transfers before confirming. Results
remain in the report window until a new test or session.

## Server profiles

The server list starts empty. LinkFusion remembers the last selection and
never falls back to another server. Names are labels. Only the config
determines the address, ports, username, launcher, supported transports
and speed test provider. Import, edit or delete while connected without
changing the active session until **Connect / Apply**.

### Connect with one personal config

Choose **Profiles → Import config…** for the single JSON file or **Import
text…** for a `linkfusion://` line. Select the links and press **Connect /
Apply**. The default personal config includes both UDP and MPTCP credentials.
It requires no password or activation file. Keep the file and text private.
Anyone with a copy can use the tunnel until the identity is revoked.

The restricted relay enforces access on the server. Its SSH key can launch
the UDP relay only. Editing client settings cannot grant a shell or change
the server's destination restrictions.

### Optional separate activation

Choose **Profiles → Import config…** for the JSON file or **Import text…**
for its text. Select the matching `.lfkey` when prompted. Windows stores
the installed credentials under your user account using DPAPI. Subsequent
connections use the saved profile without asking for the file again.

Keep the activation file separate from the config. Anyone with both can
activate another copy until the relay administrator revokes the identity.
Activation files are reusable. Treat access to the signed-in Windows account
as access to the installed profile.

**Copy config text** and **Export config without password…** preserve the
encrypted activation config. Editing and passphrase export are disabled for
these profiles. To replace one, obtain a new pair from the administrator.
Deleting a profile only removes its local copy.

### Move a standard connection to another Windows PC

1. On the source PC, use **Profiles → New config…** or **Load installed folder…**.
   For an existing installation, select the directory containing `server.txt`,
   `udp_key`, `known_hosts` and optionally `auth`. Check the ports and launcher
   before saving. The original files stay in place.
2. Choose **Profiles → Copy config text** for a single `linkfusion://` line,
   or **Export config without password…** to save a `*.plain.linkfusion.json`
   file. Both include private client keys. Anyone with the text or file can
   use that identity. Keep it out of Git, shared folders and clipboard sync.
3. On the destination PC, choose **Profiles → Import text…**, paste the
   line or the entire JSON and press **Import** or **Ctrl+Enter**.
   **Profiles → Import config…** also accepts the JSON file directly.
   Install the local runtime and required routing or VM dependencies separately.

For password protection, select **Export encrypted config…** and choose a
unique passphrase of at least 12 characters. Encrypted exports use scrypt
and AES-256-GCM. Keep the passphrase separate. Installed credentials are
protected with Windows user DPAPI under `%LOCALAPPDATA%\LinkFusion\profiles`.
The app uses temporary, user-restricted files while authenticating with
OpenSSH or TLS. Deleting a profile removes its local copy. Source files,
exports and test history are separate. **Export template without keys…**
shares only settings. Test history exports never include credentials.

### Create a config

- **UDP** requires the unencrypted SSH client key and a verified OpenSSH
  `known_hosts` entry for the exact IPv4 or `[IPv4]:port` for a nonstandard
  SSH port. Only the matching host key is retained. The restricted launcher
  uses the dedicated `linkfusion` user by default and sends the adapter count.
  The system launcher invokes `/opt/linkfusion/start-udp`. Classic uses the
  original user-installed UDP and SSH scripts.
- **MPTCP** requires the client certificate, its private key and the pinned
  server certificate. The installed-folder loader reads `auth/linkfusion-client.pem`,
  `auth/linkfusion-client.key` and `auth/linkfusion-server.pem`. Keep the server private key
  on the relay.
- [home.json](profiles/home.json) and [office.json](profiles/office.json)
  are templates with documentation addresses. Use **Edit config…** to add
  credentials before connecting. Old name-only aliases need a new config.
  Existing names cannot be overwritten by imports.
- The command-line selection overrides `LINKFUSION_RELAY` and the remembered
  choice. Drag a config onto `LinkFusion.cmd` or supply its path or saved name.

```powershell
.\LinkFusion.cmd .\home.linkfusion.json
.\LinkFusion.cmd home
.venv\Scripts\python client\LinkFusion.pyw --profile home --wsl
```

### Relay setup

For a restricted account, use `server/start-restricted.sh` as a root-owned
forced command with `restrict` on its authorized key. Keep `udp.py`,
`dual.py` and `bench.py` in `/opt/linkfusion`. Match the configured
UDP and MPTCP ports to the launcher and service. The examples use UDP 42002 for KCP and
TCP and UDP 42001 for the MPTCP service.

### LinkFusion Admin

Open `LinkFusion-Admin.cmd` on the administrator PC. Keep the management
key and the administrator workspace private. A consumer needs only
`LinkFusion.cmd`, its runtime and a personal config. Installing a consumer
config does not initialize the admin panel.

The panel connects over the relay's existing SSH port. It opens no listener.
It checks the pinned SSH host key and sends only public credentials when
registering an identity. Its settings and private client copies are stored
with Windows user DPAPI under `%LOCALAPPDATA%\LinkFusionAdmin`. It reads the
management key from its configured location. Keep this key in an access-
restricted folder. Anyone using the signed-in administrator account can
exercise its privileges.

| Action | Effect |
|---|---|
| Add user | Pick a unique ID, 1–8 simultaneous links, optional last valid UTC day and total MB. The panel registers fresh SSH and MPTCP credentials together. |
| Copy config | Copy a single private `linkfusion://` string. Avoid synced clipboard history. |
| Export JSON | Choose a destination. The panel creates a new private subfolder with the single client file. |
| Edit limits | Change the link cap, lifetime allowance or last valid day without reissuing credentials. Use 0 for unlimited data and an empty date for no account deadline. |
| Revoke | Block both transports and stop active sessions on their next authorization check, normally within a second. |
| Regenerate | Invalidate old copies and issue new keys. This restores revoked identities and preserves usage and limits. Send the replacement config and remove stale local copies. |

The panel polls every 20 seconds while open. **Refresh** requests a new
snapshot immediately. The relay uses recent authenticated packets to detect
online users. A lost session can take 20 seconds to disappear. After a
failed refresh, reconnect and refresh before making changes.

**Max links** counts simultaneous tunnel paths selected for the same identity.
Existing users default to 8. The relay shares the cap across UDP, MPTCP and
all copies of the config. For example, with a cap of 3, a two-link UDP
session leaves one slot for MPTCP. A paused or standby link keeps its slot
until disconnect. If a change puts a session over the limit, the relay ends
that session on its next policy check. Select fewer links and reconnect.
Regeneration preserves the cap. The relay counts logical paths. Several
paths can share a physical device or internet provider.

Usage starts when metering is installed. Both modes share one counter for
incoming and outgoing tunnel packets, including IPv4/UDP headers, retries,
duplicates and keepalives. SSH/TLS setup traffic is excluded. One MB equals
1,000,000 bytes. A packet that cannot fit stops the session. Raising the
limit permits reconnecting. The total persists across restarts and key
changes. The MPTCP certificate has its own 365-day validity. Regenerate
before that date even if the account has no expiry.

Back up the client configs securely. A public grant cannot recover private
keys. If the matching credential is unavailable on the administrator PC,
copy and export are disabled until regeneration. Replacing an identity
also invalidates any copy installed on the administrator PC.

#### Administrator setup for another installation

Prepare the restricted relay below first. Install `relay_admin.py`,
`relay_policy.py` and `relay_access.py` together in the root-owned
`/opt/linkfusion` directory. Back up the current relay files and allowlists
and check that both transports are idle. Initialize existing named users
once, as root, from that directory.

```sh
python3 -B -c "import relay_admin as a; a.handle({}, bootstrap=True)"
```

Use the updated UDP and MPTCP scripts. Set `LINKFUSION_MANAGED=1` in the
restricted SSH launcher and the MPTCP service environment. Only enable
metering after initializing the registry. The service group needs write
access to its pre-created counter files, never to the directory or the
policy. Back up `users.json`, `usage/`, `clients.pem` and the SSH allowlist
together. Only named grants are metered. Apply service changes while idle.

Initialize the panel once from a verified restricted profile on the Windows
administrator PC. Specify the existing SSH management key path and a label.
Add `--adapter Wi-Fi` to bind admin requests to that interface.

```powershell
.venv\Scripts\python admin\manager.py home "$env:USERPROFILE\.ssh\relay_admin" home
```

### Manage individual access on a restricted relay

The Windows issuer needs an installed restricted profile with verified
SSH and MPTCP server pins. For example, to issue the identity `alice`
using an existing profile named `home`, run this from the project directory.

```powershell
.venv\Scripts\python tools\issue_access.py home alice home-alice "$env:USERPROFILE\Downloads"
```

The issuer generates fresh Ed25519 and TLS client keys. The TLS certificate
is valid for 365 days. Give the user only
`Downloads\home-alice\home-alice.linkfusion.json` through a private channel.
The administrator registers the public `grant.json` from
`%LOCALAPPDATA%\LinkFusion\issued\home-alice` on the relay. Verify its
origin before granting access. Never send the client config to the relay.

To require two files, append `--separate-activation` when issuing a new
identity. Deliver the resulting `home-alice.lfkey` from the issued folder
through a separate private channel.

On the relay, install the current restricted launcher as
`/opt/linkfusion/start-restricted`, the current relay scripts and
`server/relay_access.py` under `/opt/linkfusion`. Use Python with
`cryptography>=39`. The service user needs read access to the root-owned
`.ssh/authorized_keys` and `clients.pem` in that directory. Keep both
files and their directories writable only by root. Initialize the public
bundle with any existing authorized client certificates to keep during
migration. Set `LINKFUSION_CLIENTS=/opt/linkfusion/clients.pem` for the
updated MPTCP service. Set `LINKFUSION_SERVER` to the relay public IPv4
address in both the restricted launcher environment and the MPTCP service.
Both transports reject that destination after name resolution. Use a
service-specific `IPAddressDeny=<relay IPv4>/32` as an additional MPTCP guard.
Apply service changes while idle. The relay supports one session per transport.

Run the first command as root to register the grant. Run the second only
when retiring that identity.

```sh
python3 /opt/linkfusion/relay_access.py add alice < grant.json
python3 /opt/linkfusion/relay_access.py revoke alice
```

These commands update the restricted SSH key and TLS certificate together.
Named sessions recheck access about once a second. No new ports or service
restart are needed for routine grants and revocations. Existing untagged
credentials require separate retirement after verifying both transports.

### Provision a standard relay

To generate a client identity, set `LINKFUSION_RELAY` to the intended config
name and run `tools/provision.py`. Server provisioning with `--server`
generates the server key on Linux. Exchange only the public certificates.
Use **Edit config…** to load the resulting client files.

For a diagnostic check on an idle relay, set `LINKFUSION_RELAY` to a saved
config name, then run `tools/check_relay.py` for MPTCP or
`tools/relay_test.py udp Wi-Fi` for a compatible UDP session.
The MPTCP check opens the sole authenticated client session.

### WSL setup

Enable WSL 2 with virtualization support before running
`Setup.cmd -Mode Full`. This imports the pinned Alpine x86_64 minirootfs
as `LinkFusionLab`, installs packages using Alpine's signed repositories
and builds `/root/linkfusion.img` from `guest/`. The installation uses
`%LOCALAPPDATA%\LinkFusionRuntime`. It does not need a prebuilt private
guest image. If a download fails, fix WSL networking and repeat the command.
Rerun setup after changing guest sources, with all LinkFusion sessions closed.
The guest kernel is separate from the WSL kernel.

### Installing the system launcher

server/install-relay.sh is a fresh-host installer, not an upgrade script.
It expects a verified Linux sing-box executable named lf-sing-box, a compatible
KCP wheel, the public client certificate, provision.py, udp.py, dual.py and the
server files in /root/lf-stage. It takes the public IPv4 address as its argument.
It creates a dedicated user and persistent files but the unit under /run is
temporary. Requires Python 3.12 with cryptography and venv, systemd, iproute2,
TUN and an MPTCP-capable kernel. Check port availability before deployment.

For the separate command-line throughput benchmark, run server/bench.py as the limited account
on loopback port 19841. Set LINKFUSION_BENCH=1 in the MPTCP service environment
and set /etc/linkfusion-mpt-link/benchmark to 1 for the UDP launcher. Restart only
the dedicated relay for environment changes. Run tools/relay_test.py from
Windows with mptcp or udp followed by quoted adapter names. It uses local proxy
port 18766, sends three 1 MB uploads and three 2 MB downloads, and excludes
connection setup. It measures the relay path, not Internet egress. Disable both
benchmark flags, restart the relay and stop the benchmark listener after testing.
