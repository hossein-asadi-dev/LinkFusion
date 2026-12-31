#!/bin/sh
# Run from a checkout or staging directory containing client/ and server/.
set -eu
cd "$(dirname "$0")/.."
id linkfusion >/dev/null
command -v ssh >/dev/null
/opt/linkfusion/venv/bin/python -c 'import kcp, cryptography'
install -d -o root -g root -m755 /opt/linkfusion-chain
install -d -o root -g linkfusion -m750 /etc/linkfusion-chain /etc/linkfusion-chain/profiles
if [ ! -e /etc/linkfusion-chain/iran-ipv4.txt ]; then
    install -m640 -g linkfusion server/iran-ipv4.txt /etc/linkfusion-chain/
fi
install -m644 client/udp.py client/dual.py client/relay_profiles.py client/config_keys.py \
    client/full_transport.py server/chain.py /opt/linkfusion-chain/
install -m644 server/linkfusion-chain@.service /etc/systemd/system/
systemctl daemon-reload
