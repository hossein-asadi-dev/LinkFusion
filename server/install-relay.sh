#!/bin/sh
set -eu
cd /root/lf-stage
test "$#" -eq 1
python3 -c 'import ipaddress,sys; ipaddress.IPv4Address(sys.argv[1])' "$1"
test ! -e /run/systemd/system/linkfusion-mpt-link.service
test ! -e /etc/linkfusion-mpt-link
test ! -e /etc/systemd/system/linkfusion-mpt-link.service
test ! -e /usr/local/lib/linkfusion-mpt-link.py
useradd --system --home-dir /opt/linkfusion --no-create-home --shell /usr/sbin/nologin linkfusion
install -d -m700 /etc/linkfusion-mpt-link
python3 provision.py --server
install -m600 linkfusion-client.pem /etc/linkfusion-mpt-link/
printf 'LINKFUSION_USER=linkfusion\nLINKFUSION_SERVER=%s\n' "$1" > /etc/linkfusion-mpt-link/service.env
echo 0 > /etc/linkfusion-mpt-link/benchmark
install -Dm755 lf-sing-box /opt/linkfusion/.local/linkfusion-mpt/sing-box
python3 -m venv --system-site-packages /opt/linkfusion/venv
/opt/linkfusion/venv/bin/pip install --no-index --no-deps kcp-*.whl
install -m644 dual.py udp.py game.py bench.py /opt/linkfusion/
install -m755 start-udp /opt/linkfusion/
install -m644 linkfusion-mpt-link.py /usr/local/lib/
install -m644 linkfusion-mpt-link.service /run/systemd/system/
systemctl daemon-reload
systemctl start linkfusion-mpt-link
