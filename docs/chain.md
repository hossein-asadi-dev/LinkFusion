# Chained UDP profiles

Windows connects to the entry relay with one to eight adapters. A Linux
client on the entry opens a separate single-path LinkFusion UDP session to
the exit. The two processes communicate over a private Unix socket. The
entry checks literal IPv4 addresses. For destinations outside the direct list
the exit resolves DNS, checks the resolved address and opens TCP
connections to public IPv4 destinations on ports 80 and 443.

Set `"full_tunnel": true` on the entry route and `LINKFUSION_FULL=1` in
the dedicated exit launcher to allow public TCP and UDP destinations.
Reconnect both hops after changing these settings. Full Tunnel sends DNS
through the chain. IPv6 requires IPv6 connectivity at the exit. Direct
IPv4 routes apply to TCP connections and UDP peers. If the exit goes down,
DNS through that exit is unavailable even for names with direct routes.

Use this for a dedicated, trusted operator. It does not implement managed
per-key quotas, MPTCP or relay benchmarks. Use one active entry session
per port. Reserve a separate exit
UDP port or instance if direct users also need the exit concurrently.

## Example with Joker as entry and Blue as exit

1. On the entry, run `sudo sh server/install-chain.sh` from the project root.
   This requires the existing LinkFusion Linux virtual environment, a
   linkfusion service user, OpenSSH and systemd. The chain uses its own
   code directory. The installer does not start a service or change SSH keys.
2. Issue a dedicated UDP-only profile on Blue using a restricted SSH key.
   Export a plain LinkFusion profile with its pinned host key and install it
   securely as `/etc/linkfusion-chain/profiles/blue.json`, owned by
   linkfusion with permissions 0600. The file contains a private key.
   Keep it off Windows clients of the chain and out of version control.
3. Create `/etc/linkfusion-chain/joker-blue.json` owned by root, group
   linkfusion, mode 0640. Use lowercase route names and a free entry port.

   ```json
   {
     "profile": "blue",
     "protocol": "udp",
     "udp_port": 42003,
     "fallback_direct": false
   }
   ```

4. Allow the chosen UDP port for the intended clients. Start the upstream
   with `sudo systemctl enable --now linkfusion-chain@joker-blue`.
   Check for `ready` in `journalctl -u linkfusion-chain@joker-blue`.
   Restart this instance after changing its route or exit credentials.
5. Use a new entry SSH key pair. Have the entry operator add its public
   key to the linkfusion account with this forced command prefix, keeping
   direct keys separate. Replace the placeholder with the full public key.

   ```text
   restrict,command="/opt/linkfusion/venv/bin/python -Bu /opt/linkfusion-chain/chain.py entry joker-blue" <public-key>
   ```

   Do not use the same key for the direct profile. Managed allowlist
   regeneration may overwrite manual additions. Revoking a key prevents
   new sessions. Stop its active entry process separately for immediate revocation.
6. In Windows create a restricted profile named `joker-blue` with Joker's
   IPv4, SSH port, verified host key, the new entry private key and UDP
   port 42003. Choose UDP proxy mode, disable relay tests and connect.
   Check the external IP via the local proxy against Blue before using OBS.
   Stop the upstream service and verify new CONNECT requests fail, then
   restart the service. Existing streams need to reconnect after an outage.

## Optional direct IPv4 routes

Add these fields to the entry route JSON to enable the included Iranian
IPv4 snapshot and optionally add more IPv4 addresses or CIDRs.

```json
{
  "direct_routes": [],
  "direct_routes_file": "iran-ipv4.txt"
}
```

The file lives beside the route JSON in /etc/linkfusion-chain. Use one
IPv4 address or aligned prefix per line. A # starts a comment. Keep both
files root-owned and readable by the linkfusion group. Replace them
atomically. New CONNECT requests reload changes, existing streams keep
their path. Invalid lists block new requests. The Windows client has no
override. Omit both fields for exit-only behavior.

With a list enabled the entry also queries its local DNS for hostnames.
The first permitted matching A record is dialed directly by numeric IP.
If none matches or local DNS fails, the exit resolves the original name.
An exit outage blocks those requests but direct routes stay available.
DNS responses may differ between the two networks. Registration country
does not guarantee physical location or domestic billing.

Run `python tools/iran_routes.py server/iran-ipv4.txt` to refresh from
RIPEstat, review the diff, then install the reviewed file on the entry.
The installer preserves existing lists. On Joker-Blue, LinkFusion Admin
can edit manual routes and refresh the dedicated Iran file separately.
Enable the optional daily check with `systemctl enable --now linkfusion-iran.timer`.
The updater rejects changes in total address count above 10% for manual review.
The routing preview evaluates the saved policy and does not verify connectivity.

## Split DNS for Full Tunnel

The optional entry setting below applies to UDP DNS requests sent to
`1.1.1.1:53` by the tunnel. It matches complete suffix labels including
the apex. Choose a trusted public resolver reachable from the entry.

```json
"split_dns": {"resolver": "217.218.127.127", "suffixes": ["ir", "aparat.com"]}
```

Other names use the exit and return SERVFAIL on upstream failure. Cached
answers can outlive a failure. IP routing still follows the direct CIDRs.
This policy does not classify sites by ownership or intercept application
DNS over HTTPS. The Windows Full Tunnel profile named `joker-blue` checks
Aparat if its Cloudflare health check fails.

## Local checks

Run `python -m unittest discover -s tests`. For the Linux integration test,
copy `tests/chain_smoke.py` next to the installed chain modules in a temporary
directory and run it with the relay Python environment. It uses loopback,
throwaway credentials, a simulated SSH launch and an echo destination.
It does not verify production SSH permissions, firewall rules or throughput.
