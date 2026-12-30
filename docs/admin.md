# Relay administration

[Windows client](../README.md) · [Fresh Linux installation](server.md) · [LinkFusion Admin](#linkfusion-admin) · [Command-line access management](#manage-individual-access-on-a-restricted-relay)

For a new host, follow the [restricted relay guide](server.md) through the first client connection. Use the procedures below to manage an existing installation. Run repository commands from the project root unless a different directory is specified.

## LinkFusion Admin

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

### Administrator setup for another installation

Prepare the [restricted relay](server.md) first. Install `relay_admin.py`,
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

## Manage individual access on a restricted relay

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

## Relay setup

For a restricted account, use `server/start-restricted.sh` as a root-owned
forced command with `restrict` on its authorized key. Keep `udp.py`,
`dual.py` and `bench.py` in `/opt/linkfusion`. Match the configured
UDP and MPTCP ports to the launcher and service. The examples use UDP 42002 for KCP and
TCP and UDP 42001 for the MPTCP service.

## Full Tunnel support

For a compatible relay, install `client/full_transport.py` next to the
updated `dual.py` on Linux with Python 3.11 or later. Set
`LINKFUSION_FULL=1` in the restricted launcher and in the updated MPTCP
service environment. The UDP relay then supports public TCP destinations
on all ports and UDP associations. No extra public listener is required.

## Provision a standard relay

To generate a client identity, set `LINKFUSION_RELAY` to the intended config
name and run `tools/provision.py`. Server provisioning with `--server`
generates the server key on Linux. Exchange only the public certificates.
Use **Edit config…** to load the resulting client files.

For a diagnostic check on an idle relay, set `LINKFUSION_RELAY` to a saved
config name, then run `tools/check_relay.py` for MPTCP or
`tools/relay_test.py udp Wi-Fi` for a compatible UDP session.
The MPTCP check opens the sole authenticated client session.

- The Linux service is called `linkfusion-mpt-link`. It listens on TCP
  and UDP 42001, runs the MPTCP side in a network namespace and uses sing-box from
  the service user's `.local/linkfusion-mpt` directory. Only one active client is supported.
  Before deploying it, populate `/etc/linkfusion-mpt-link/service.env` from the example
  and install the matching service unit and Python file together.
- Certificate provisioning for a
  fresh pair uses `tools/provision.py`. Keep private keys outside Git. Store only
  the server key, server certificate and client certificate in `/etc/linkfusion-mpt-link/`.
  Keep only the client key and both certificates on the client after provisioning.

## Installing the system launcher

Use `server/install-relay.sh` only on a fresh host. For the restricted launcher, follow the [Linux server guide](server.md) instead.
It expects a verified Linux sing-box executable named lf-sing-box, a compatible
KCP wheel, the public client certificate, provision.py, udp.py, dual.py and the
server files in /root/lf-stage. It takes the public IPv4 address as its argument.
It creates a dedicated user and persistent files but the unit under /run is
temporary. It requires Python 3.12 with cryptography and venv, systemd, iproute2,
TUN and an MPTCP-capable kernel. Check port availability before deployment.

For the separate command-line throughput benchmark, run server/bench.py as the limited account
on loopback port 19841. Set LINKFUSION_BENCH=1 in the MPTCP service environment
and set /etc/linkfusion-mpt-link/benchmark to 1 for the UDP launcher. Restart only
the dedicated relay for environment changes. Run tools/relay_test.py from
Windows with mptcp or udp followed by quoted adapter names. It uses local proxy
port 18766, sends three 1 MB uploads and three 2 MB downloads, and excludes
connection setup. It measures the relay path, not Internet egress. Disable both
benchmark flags, restart the relay and stop the benchmark listener after testing.
