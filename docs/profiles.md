# Profiles and credentials

[Quick start](../README.md#connect) · [Create a config](#create-a-config) · [Move a config](#move-a-standard-connection-to-another-windows-pc) · [Relay administration](admin.md)

The server list starts empty. LinkFusion remembers the last selection and
never falls back to another server. Names are labels. Only the config
determines the address, ports, username, launcher, supported transports
and speed test provider. Import, edit or delete while connected without
changing the active session until you click **Apply**.

## Connect with one personal config

Choose **Profiles → Import config…** for the single JSON file or **Import
text…** for a `linkfusion://` line. Select the links and click **Connect**. The default personal config includes both UDP and MPTCP credentials.
It requires no password or activation file. Keep the file and text private.
Anyone with a copy can use the tunnel until the identity is revoked.

The restricted relay enforces access on the server. Its SSH key can launch
the UDP relay only. Editing client settings cannot grant a shell or change
the server's destination restrictions.

## Optional separate activation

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

## Move a standard connection to another Windows PC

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

## Create a config

Choose **Profiles → New config…** or **Profiles → Edit config…**. Enter the connection settings supplied by the relay operator, browse for the required client files and click **Save config**.

![New config with the connection settings on the left and credential file selectors on the right](screenshots/profile-editor.png)

*The example uses a documentation address. Replace it with your relay address.*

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
- [home.json](../profiles/home.json) and [office.json](../profiles/office.json)
  are templates with documentation addresses. Use **Edit config…** to add
  credentials before connecting. Old name-only aliases need a new config.
  Existing names cannot be overwritten by imports.
- The command-line selection overrides `LINKFUSION_RELAY` and the remembered
  choice. Drag a config onto `LinkFusion.cmd` or supply its path or saved name. Run the following examples from the project root.

```powershell
.\LinkFusion.cmd .\home.linkfusion.json
.\LinkFusion.cmd home
.venv\Scripts\python client\LinkFusion.pyw --profile home --wsl
```
