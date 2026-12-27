#!/bin/bash
# Run from the laptop. The Pi service runs as pi and uses /home/pi/venv.
set -euo pipefail
setup=0
if [[ ${1:-} == --setup ]]; then setup=1; shift; fi
if [[ $# -gt 1 || ${1:-} == -* ]]; then
    echo "Usage: tools/deploy.sh [--setup] [pi@flightscope.local]" >&2
    exit 2
fi
host="${1:-pi@flightscope.local}"
root="$(cd "$(dirname "$0")/.." && pwd)"

ssh "$host" bash -se -- "$setup" <<'PI'
if [[ $HOME != /home/pi ]]; then
    echo "Connect as pi. The service uses /home/pi." >&2
    exit 1
fi
if [[ $1 == 1 ]]; then
    if grep -q overlayroot=tmpfs /proc/cmdline; then
        echo "Install dependencies on a writable Pi OS image before enabling overlayroot." >&2
        exit 1
    fi
    sudo -n apt-get update </dev/null
    sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y rsync python3-venv python3-dev build-essential \
        libsdl2-2.0-0 libsdl2-image-2.0-0 libsdl2-ttf-2.0-0 libsdl2-mixer-2.0-0 </dev/null
    python3 -m venv ~/venv
elif [[ ! -x ~/venv/bin/python ]]; then
    echo "Missing ~/venv. Run tools/deploy.sh --setup on first install." >&2
    exit 1
fi
mkdir -p ~/flightscope/flightscope
PI

rsync -az "$root/requirements.txt" "$root/provision/flightscope.service" \
    "$root/provision/flightscope-bootsplash.service" "$host:flightscope/"
if [[ $setup == 1 ]]; then
    ssh "$host" '~/venv/bin/python -m pip install -r ~/flightscope/requirements.txt'
fi
rsync -az --delete --exclude '__pycache__' --exclude '.DS_Store' \
    "$root/flightscope/" "$host:flightscope/flightscope/"

ssh "$host" bash -se <<'PI'
cd ~/flightscope
~/venv/bin/python -c 'import evdev, numpy, pygame, serial, skyfield, smbus2, flightscope.app'
size=$(cat /sys/class/graphics/fb0/virtual_size 2>/dev/null || echo unavailable)
if [[ $size != 800,480 ]]; then
    echo "Display reports $size. If the screen is blank, check docs/raspberry-pi.md." >&2
fi

# Persist updates across reboots on the optional read-only image.
if grep -q overlayroot=tmpfs /proc/cmdline; then
    sudo systemctl stop flightscope
    sudo mkdir -p /run/fs-deploy
    sudo rsync -a --delete --exclude __pycache__ flightscope/ /run/fs-deploy/
    sudo cp flightscope.service flightscope-bootsplash.service /run/
    sudo overlayroot-chroot sh -ec '
        rsync -a --delete --exclude __pycache__ /run/fs-deploy/ /home/pi/flightscope/flightscope/
        install -m644 /run/flightscope.service /run/flightscope-bootsplash.service /etc/systemd/system/
        mkdir -p /etc/systemd/system/sysinit.target.wants
        ln -sf /etc/systemd/system/flightscope-bootsplash.service /etc/systemd/system/sysinit.target.wants/
    '
    sync
    sudo mount -o remount,ro /media/root-ro 2>/dev/null || echo "Check overlay mount after reboot."
fi

sudo install -m644 flightscope.service flightscope-bootsplash.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable flightscope-bootsplash flightscope
sudo systemctl restart flightscope
sleep 3
if ! systemctl is-active flightscope; then
    sudo journalctl -u flightscope -b -n 25 --no-pager
    exit 1
fi
PI
