#!/bin/sh
set -e
export PATH=/usr/local/bin:/usr/local/sbin:$PATH
trap 'echo 1 >/dev/cuau1; poweroff' EXIT
echo 'boot_mute="YES"' >>/boot/loader.conf
sysrc sshd_enable=NO growfs_enable=NO
ASSUME_ALWAYS_YES=yes pkg -o PKG_RWHICH_DATABASE=false install -y python311 smartmontools
cat >/etc/rc.local <<'END'
#!/bin/sh
set -e
trap 'echo 125 >/dev/cuau1; poweroff' EXIT
mount -t cd9660 -o ro /dev/cd0 /mnt
export PATH=/usr/local/bin:/usr/local/sbin:$PATH
export PYTHONPATH=/mnt/site:/mnt/app
cd /mnt/app
status=0
python3.11 -B run.py || status=$?
trap - EXIT
echo "$status" >/dev/cuau1
poweroff
END
chmod +x /etc/rc.local
trap - EXIT
echo 0 >/dev/cuau1
poweroff
