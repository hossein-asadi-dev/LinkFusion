# Run a restricted LinkFusion relay

This guide is for a **fresh, dedicated Linux host**. It uses a restricted
SSH command for UDP/KCP and a separate systemd service for MPTCP.
The current relay supports one active session per transport. A second
client can conflict with the first. Each profile may use 1 to 8 adapters.

## 1. Check prerequisites

Use Linux with systemd, Python 3.12 or later (including venv and system
`cryptography>=39`), OpenSSH, iproute2 with MPTCP support, and /dev/net/tun.
You need permission to create a network namespace. Install a verified Linux
sing-box build compatible with 1.14.12 for the server architecture.
Keep your existing administrative SSH session open.

Run these checks as root. No firewall or SSH daemon settings are changed
by the commands in this guide.

```sh
python3 -c 'import cryptography, os; assert hasattr(os, "unshare")'
test -c /dev/net/tun
test -x /usr/sbin/ip
ip mptcp limits show
sysctl net.mptcp.enabled
ss -lntup
```

MPTCP must be enabled. Plan the following ports and verify both host and
provider firewalls. The example values are configurable.

| Purpose | Protocol | Example |
| --- | --- | --- |
| Existing SSH service for control | TCP | 22 |
| KCP data while connected | UDP | 42002 |
| MPTCP authentication and data | TCP and UDP | 42001 |

Use an actual public IPv4 address assigned to the host. Do not copy the
documentation address into a working profile. Do not expose the internal
proxy, benchmark, or guest ports.

## 2. Install files and create server credentials

Run from the root of a trusted source tree as root. Put the verified
Linux executable at `/root/lf-sing-box` first. Change the example IP.
Stop if a service, service account, or directory already exists. The
alternative `server/install-relay.sh` uses a different launcher and a
temporary unit. Do not combine the two installation methods.

```sh
set -eu
PUBLIC_IP=192.0.2.1
home=/opt/linkfusion
conf=/etc/linkfusion-mpt-link
python3 -c 'import ipaddress,sys; assert ipaddress.IPv4Address(sys.argv[1]).is_global' "$PUBLIC_IP"
test ! -e "$home"
test ! -e "$conf"
test ! -e /usr/local/lib/linkfusion-mpt-link.py
test ! -e /etc/systemd/system/linkfusion-mpt-link.service
test -s /root/lf-sing-box
useradd --system --user-group --home-dir "$home" --no-create-home --shell /bin/sh linkfusion
install -d -m755 "$home" "$home/.ssh" "$home/.local/linkfusion-mpt"
install -d -m700 "$conf"
install -m755 /root/lf-sing-box "$home/.local/linkfusion-mpt/sing-box"
install -m644 client/udp.py client/game.py client/dual.py client/full_transport.py server/bench.py \
    server/relay_access.py server/relay_admin.py server/relay_policy.py "$home/"
install -m644 server/linkfusion-mpt-link.py /usr/local/lib/
install -m644 server/linkfusion-mpt-link.service /etc/systemd/system/
python3 -m venv --system-site-packages "$home/venv"
"$home/venv/bin/python" -m pip install 'kcp==0.1.6'
"$home/venv/bin/python" -c 'from kcp import KCP; import cryptography'
python3 tools/provision.py --server
install -m644 /dev/null "$home/.ssh/authorized_keys"
install -m644 /dev/null "$home/clients.pem"
(cd "$home" && python3 -B -c 'import relay_admin as a; a.handle({}, bootstrap=True)')
```

Only the restricted command may be used for consumer keys. Keep the
account password disabled and SSH public-key access enabled. Check that
sshd uses `.ssh/authorized_keys` and permits the service account.
Do not add ordinary login keys for that account. The shell executes the
forced command. A nologin shell would also prevent that command.

Configure both transports. These examples enable Full Tunnel support.
For proxy and basic TUN only, set `LINKFUSION_FULL=0` in both places.

```sh
cat > "$conf/service.env" <<EOF
LINKFUSION_USER=linkfusion
LINKFUSION_SERVER=$PUBLIC_IP
LINKFUSION_PORT=42001
LINKFUSION_CLIENTS=/opt/linkfusion/clients.pem
LINKFUSION_MANAGED=1
LINKFUSION_FULL=1
EOF
chmod 600 "$conf/service.env"
sed "2a export LINKFUSION_SERVER=$PUBLIC_IP LINKFUSION_UDP_PORT=42002 LINKFUSION_MANAGED=1 LINKFUSION_FULL=1" \
    server/start-restricted.sh > "$home/start-restricted"
chmod 755 "$home/start-restricted"
sh -n "$home/start-restricted"
systemctl daemon-reload
```

Keep the launcher, scripts, SSH allowlist, policy, trust bundle, and
directories root-owned. Only the pre-created usage counter files need
group write access. Never copy the server private key to Windows.

## 3. Issue the first profile

From a trusted administrative session, obtain the public certificate
`/etc/linkfusion-mpt-link/linkfusion-server.pem` and the SSH server's
public host key. Verify the fingerprints using your provider console or
another independent trusted channel.

```sh
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
openssl x509 -in /etc/linkfusion-mpt-link/linkfusion-server.pem -noout -fingerprint -sha256
```

On Windows, run `Setup.cmd`. Create a private folder named
`LinkFusionPins` under your user profile, outside the project. Put the
verified certificate there. Save the verified SSH host key as
`known_hosts` with a single line of the form
`192.0.2.1 ssh-ed25519 <public-key-base64>`. Use `[address]:port` for
a nonstandard SSH port. Copy `profiles/home.json` into that folder
and edit the copy to match the real IP, ports, and restricted launcher.

From the repo root in PowerShell, generate an identity named `alice`.
The output folder and profile name must be unused.

```powershell
$pins = Join-Path $HOME LinkFusionPins
.\.venv\Scripts\python.exe tools\issue_access.py "$pins\home.json" alice home-alice "$HOME\Downloads" --pins "$pins"
```

Keep `Downloads\home-alice\home-alice.linkfusion.json` private.
It contains client credentials. Only transfer the public registration
file `%LOCALAPPDATA%\LinkFusion\issued\home-alice\grant.json` to
`/root/grant.json` over a trusted admin channel. Verify its origin.
Register it on the new server as root, then start the service.

```sh
python3 -IB /opt/linkfusion/relay_access.py add alice < /root/grant.json
systemctl enable --now linkfusion-mpt-link.service
systemctl is-active linkfusion-mpt-link.service
journalctl -u linkfusion-mpt-link.service -n 30 --no-pager
```

## 4. Verify and administer

On Windows open `LinkFusion.cmd`, import the private config and select
one adapter. Connect with UDP in proxy mode first. While connected, run

```powershell
curl.exe -q -4 --proxy http://127.0.0.1:18765 https://speed.cloudflare.com/cdn-cgi/trace
```

Check the exit IP, disconnect, then repeat with MPTCP after
`Setup.cmd -Mode Full`. For TUN, select **Route Windows traffic**,
approve UAC and run the same check with `--noproxy "*"` instead of
`--proxy http://127.0.0.1:18765`. Disconnect and check normal access again.
Leave Kill Switch off during initial testing.

For more users use [LinkFusion Admin](admin.md#linkfusion-admin)
with a separate existing administrative SSH identity, or follow the
[command-line workflow](admin.md#manage-individual-access-on-a-restricted-relay).
To revoke the example user, run only when intended

```sh
python3 -IB /opt/linkfusion/relay_access.py revoke alice
```

Keep protected backups of the server credentials, service environment,
launcher, SSH allowlist, `users.json`, `clients.pem` and `usage/` together.
Schedule upgrades while idle. To stop the dedicated MPTCP service on
a new host use `systemctl disable --now linkfusion-mpt-link.service`.
UDP uses SSH on demand and is independent of that unit.
