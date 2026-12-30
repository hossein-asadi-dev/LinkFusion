#!/bin/sh
# Run only inside the dedicated Alpine distribution created by Setup-WSL.ps1.
set -eu
set -o pipefail
[ "$(cat /etc/linkfusion-image)" = LinkFusionLab-1 ]
[ "$(id -u)" = 0 ]
if ! apk info -e qemu-system-x86_64 linux-virt python3 iproute2 iproute2-ss lddtree cpio gzip >/dev/null; then
    apk add --no-cache qemu-system-x86_64 linux-virt python3 iproute2 iproute2-ss lddtree cpio gzip
fi
test -s /boot/vmlinuz-virt
set -- /lib/modules/*-virt
[ "$#" -eq 1 ] && [ -d "$1" ] || { echo 'Expected one linux-virt kernel'; exit 1; }
modules=$1
stage=$(mktemp -d /root/linkfusion-build.XXXXXX)
trap 'rm -rf "$stage"' EXIT
root=$stage/root
mkdir -p "$root"/bin "$root"/sbin "$root"/dev "$root"/proc "$root"/sys "$root"/tmp \
    "$root"/etc "$root"/run "$root"/root "$root"/usr/bin "$root"/usr/lib "$root"/usr/sbin
cp init guest.py "$root"/
chmod 755 "$root/init"
mknod -m 600 "$root/dev/console" c 5 1
mknod -m 666 "$root/dev/null" c 1 3
cp -L /bin/busybox "$root/bin/busybox"
ln -s busybox "$root/bin/sh"
cp -L /sbin/ip /sbin/ss "$root/sbin/"
cp -L /usr/bin/python3 "$root/usr/bin/python3"
stdlib=$(python3 -I -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')
mkdir -p "$root$stdlib"
(cd "$stdlib" && tar --exclude=site-packages --exclude=__pycache__ -cf - .) | tar -C "$root$stdlib" -xf -
lddtree -l /bin/busybox /sbin/ip /sbin/ss /usr/bin/python3 "$stdlib"/lib-dynload/*.so > "$stage/deps"
sort -u "$stage/deps" | while read -r lib; do
    case "$lib" in
        /lib/*.so*|/usr/lib/lib*.so*)
            mkdir -p "$root$(dirname "$lib")"
            cp -L "$lib" "$root$lib" ;;
    esac
done
for module in failover net_failover virtio_net inet_diag tcp_diag mptcp_diag; do
    src=$(find "$modules/kernel" -name "$module.ko.gz" -print -quit)
    gzip -dc "$src" > "$root/$module.ko"
done
chroot "$root" /usr/bin/python3 -B -c 'import socket,threading,select,subprocess'
(cd "$root" && find . -print | cpio -o -H newc > "$stage/initramfs")
gzip -1c "$stage/initramfs" > "$stage/image"
mv "$stage/image" /root/linkfusion.img
