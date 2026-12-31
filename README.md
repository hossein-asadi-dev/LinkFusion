# LinkFusion

LinkFusion combines independent internet connections on Windows through a Linux relay. It chooses download and upload paths separately. **Adaptive links** can change those choices during a transfer without reconnecting.

**You need a personal config from a relay operator.** No relay access is bundled. To host your own, follow the [Linux server guide](docs/server.md). For an optional second UDP relay, see [Chained profiles](docs/chain.md).

[Quick start](#windows-quick-start) · [Routing](#choose-what-goes-through-the-relay) · [Speed tests](#compare-your-links) · [Guides](#guides)

![LinkFusion Overview showing both links downloading, only Wi-Fi uploading, and a cursor reading on the live graph](docs/screenshots/overview.png)

*Both links are downloading, but only Wi-Fi is uploading. All screenshots show the Windows app with simulated data.*

## Windows quick start

On **64-bit Windows** with OpenSSH Client and `curl.exe`, open PowerShell in the extracted project folder as your normal user.

```powershell
.\Setup.cmd
.\LinkFusion.cmd
```

Setup downloads missing components, creates a local Python environment and verifies the routing binary. If Python 3.13 x64 with Tk is missing, setup tries WinGet.

| Setup option | PowerShell command |
| --- | --- |
| UDP proxy only, without sing-box or WSL | `.\Setup.cmd -Mode Proxy` |
| UDP with optional Windows routing and Full Tunnel | `.\Setup.cmd` |
| Add MPTCP after enabling WSL 2 and virtualization | `.\Setup.cmd -Mode Full` |
| Verify the complete installation, including MPTCP | `.\Setup.cmd -Mode Check` |

The default setup supports **Full Tunnel** over UDP with a compatible relay. You only need `-Mode Full` for MPTCP.

## Connect

1. Choose **Import config…** for a JSON file or **Profiles → Import text…** for a `linkfusion://` line or pasted JSON. Keep the config private. Anyone with a copy of a plain config can use that connection.
2. Select the profile, **UDP** and one adapter. Leave **Route Windows traffic** off for the first check.
3. Click **Connect**. Once connected, configure your app to use the HTTP CONNECT proxy at `127.0.0.1:18765`. To check the relay's exit address, run this command and read the `ip=` line.

   ```powershell
   curl.exe -q -4 --proxy http://127.0.0.1:18765 https://speed.cloudflare.com/cdn-cgi/trace
   ```

4. Connect a second network, click **Refresh** and select both adapters. You can select up to eight, subject to your profile limit.
5. Check the estimated data use in **Selection**. To skip calibration, clear **Auto-select on connect**. Click **Apply** to restart the session with the selected adapters.

> **Using a metered connection?** Two-link calibration uses 12 MB before overhead and retries. **Adaptive links** uses live traffic and can reuse a paused link. Deselect a network and apply the change to exclude it.

<details>
<summary>First launch and profile setup</summary>

![The empty profile picker and Import config shortcut before the first connection](docs/screenshots/first-launch.png)

If **Connect** stays disabled, check that an adapter is selected and the profile has credentials for the chosen protocol. The files in `profiles/` are examples without keys. If your operator supplied individual files, choose **Profiles → New config…** and follow [Profiles and credentials](docs/profiles.md).

![New config form showing connection details and client credential selectors](docs/screenshots/profile-editor.png)

</details>

## Choose what goes through the relay

| Selection | Traffic sent through the relay |
| --- | --- |
| **Route Windows traffic** off | Only apps configured to use the local proxy |
| **Route Windows traffic** on, **Full Tunnel** off | Public IPv4 TCP on ports 80 and 443 in UDP mode, or public IPv4 TCP on all ports in MPTCP mode. DNS, IPv6 and native UDP stay direct. |
| **Route Windows traffic** and **Full Tunnel** on | Public TCP and UDP over IPv4 and IPv6, plus DNS on port 53. Local networks and the relay address stay direct. IPv6 requires relay support. |

For Windows routing, choose **UDP** or **MPTCP**, select the routing options, click **Connect** or **Apply** and approve the Windows prompt. SSH is available only with a classic profile in proxy mode.

> **Kill Switch** is optional. If enabled, closing the app or losing the tunnel can leave direct internet access blocked on the PC. Use **Disconnect** to restore normal access. If the app cannot reopen, run `.\LinkFusion-Recover.cmd` and approve the prompt. See [routing and recovery](docs/windows.md#full-tunnel-and-kill-switch).

<details>
<summary>MPTCP modes and Wi-Fi sharing</summary>

**MPTCP** adds two choices. **Speed** distributes traffic across links. **Stability** duplicates traffic, caps downloads at about 4 Mbps and can roughly double data use with two links.

![Speed and Stability mode selectors under an MPTCP profile](docs/screenshots/mptcp.png)

On a compatible Windows 11 24H2 or newer PC, connect with **Full Tunnel**, then open **Hotspot → Start sharing**. Use **Show QR** to join. Verify internet access from the other device. The device count only confirms a Wi-Fi connection. See [hotspot setup and diagnostics](docs/windows.md#share-a-full-tunnel-over-wi-fi).

![Hotspot showing two simulated devices and their individual transfer rates and totals](docs/screenshots/hotspot.png)

</details>

## Compare your links

**Overview** shows live throughput. Hover over the graph to read both rates for a previous second. **Last combined test** shows the last measured rate with all links together. It can stay visible while the live rates drop to zero.

With two distinct adapters connected in UDP mode, open **Tests** or **Link Test**, choose **Compare speeds**, then click **Start test**. At the default 1 MB sample size, six downloads and six uploads use 12 MB before overhead and retries.

![Link test comparing Wi-Fi, Ethernet 2 and both together, with separate download and upload choices](docs/screenshots/link-test.png)

In this example, combining the links raises download speed from **51.03 to 78.26 Mbps** (+53%). Upload drops from **15.08 to 13.97 Mbps** (−7%). The **Applied** row shows the choice LinkFusion made for each direction. Both links handle downloads, and Wi-Fi handles uploads.

| To answer this question | Use |
| --- | --- |
| How fast is the current session? | [Speed Test](docs/testing.md#manual-speed-measurement) on Overview |
| How much does each link contribute before traffic leaves the relay? | [Relay · Each + both](docs/testing.md#direct-upload-to-the-relay) with one and four streams |
| What happens when a link stops responding? | [Interruption test](docs/testing.md#interruption-test) to simulate an outage for 4 or 14 seconds |
| Why did the upload split change? | [Adaptive load](docs/testing.md#observing-adaptive-links) and its stability timeline |

<details>
<summary>Inspect an Adaptive decision and compare saved runs</summary>

Select two adapters and **UDP** on a compatible profile. Enable **Adaptive links** and **Relay test session** before connecting. In **Link Test**, choose **Relay · Stability**, select **Adaptive load** beside it, set a data limit and click **Start test**. Continuous uploads can consume the budget in seconds.

![Stability timeline with a pinned sample showing a reduced scheduling weight after repeated retries](docs/screenshots/timeline.png)

Select a timestamp in the decision list to inspect a gold marker. In this example, Ethernet 2 has a scheduling weight of 85% and carries about 20% of the upload. The weight controls scheduling. The share measures traffic acknowledged on each link.

![History comparing two saved Adaptive load runs by speed and retry rate](docs/screenshots/history.png)

Open **History** even when disconnected. Choose **Recent two** or select runs with Ctrl or Shift. **Export JSON…** includes the selected measurements, chart samples and decision reasons. Review profile names, adapter labels and timestamps before sharing.

</details>

## Guides

| Guide | What it covers |
| --- | --- |
| [Windows setup and routing](docs/windows.md) | Offline setup, MPTCP Speed and Stability, Full Tunnel and recovery |
| [Profiles and credentials](docs/profiles.md) | Import, edit, move and export personal configs |
| [Link selection and testing](docs/testing.md) | Data usage, failover, relay diagnostics, timelines and JSON exports |
| [Wi-Fi hotspot](docs/windows.md#share-a-full-tunnel-over-wi-fi) | Share a Full Tunnel, view device usage and check forwarding |
| [Linux relay setup](docs/server.md) | Install a restricted relay and issue the first profile |
| [LinkFusion Admin](docs/admin.md) | Manage users, connection limits, usage, expiry and revocation |

Only relay administrators need `LinkFusion-Admin.cmd` and a management key. The current relay supports one active session per transport.
