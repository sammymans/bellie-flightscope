#!/bin/bash
# Run from a laptop clone. Installs Flightscope for the SSH user on the Pi.
set -euo pipefail
setup=0
if [[ ${1:-} == --setup ]]; then setup=1; shift; fi
if [[ $# -gt 1 || ${1:-} == -* ]]; then
    echo "Usage: tools/deploy.sh [--setup] [user@flightscope.local]" >&2
    exit 2
fi
host="${1:-flightscope.local}"
root="$(cd "$(dirname "$0")/.." && pwd)"

if ! ssh -o ConnectTimeout=8 "$host" 'true'; then
    echo "Could not SSH to $host." >&2
    echo "Clone this repo, then pass the username you set in Raspberry Pi Imager:" >&2
    echo "  ./tools/deploy.sh --setup yourname@flightscope.local" >&2
    echo "Enable SSH in Imager and confirm the Pi is on the same network." >&2
    exit 1
fi

remote_user="$(ssh "$host" 'id -un')"
remote_group="$(ssh "$host" 'id -gn')"
remote_home="$(ssh "$host" 'printf %s "$HOME"')"
if [[ -z $remote_user || -z $remote_home ]]; then
    echo "Could not read the Pi username or home directory." >&2
    exit 1
fi

echo "Deploying as $remote_user ($remote_home) on $host."
echo "If sudo asks for a password, use the password from Raspberry Pi Imager."
if ! ssh -t "$host" 'sudo -v'; then
    echo "sudo failed for $remote_user on $host." >&2
    echo "Use the Imager account password, or give that user sudo access." >&2
    exit 1
fi

if [[ $setup == 1 ]]; then
    if ssh "$host" 'grep -q overlayroot=tmpfs /proc/cmdline'; then
        echo "Install dependencies on a writable Pi OS image before enabling overlayroot." >&2
        exit 1
    fi
    ssh -t "$host" 'sudo apt-get update && sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y rsync python3-venv python3-dev build-essential libsdl2-2.0-0 libsdl2-image-2.0-0 libsdl2-ttf-2.0-0 libsdl2-mixer-2.0-0'
    ssh "$host" 'python3 -m venv ~/venv && mkdir -p ~/flightscope/flightscope'
elif ! ssh "$host" 'test -x ~/venv/bin/python'; then
    echo "Missing ~/venv. Run tools/deploy.sh --setup on first install." >&2
    exit 1
else
    ssh "$host" 'mkdir -p ~/flightscope/flightscope'
fi

stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
sed \
    -e "s|^User=.*|User=${remote_user}|" \
    -e "s|^Group=.*|Group=${remote_group}|" \
    -e "s|/home/pi|${remote_home}|g" \
    "$root/provision/flightscope.service" > "$stage/flightscope.service"
cp "$root/provision/flightscope-bootsplash.service" "$stage/flightscope-bootsplash.service"

rsync -az "$root/requirements.txt" "$stage/flightscope.service" \
    "$stage/flightscope-bootsplash.service" "$host:flightscope/"
if [[ $setup == 1 ]]; then
    ssh "$host" '~/venv/bin/python -m pip install -r ~/flightscope/requirements.txt'
fi
rsync -az --delete --exclude '__pycache__' --exclude '.DS_Store' \
    "$root/flightscope/" "$host:flightscope/flightscope/"

ssh -t "$host" bash -s <<'PI'
set -euo pipefail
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
    sudo overlayroot-chroot env HOME="$HOME" sh -ec '
        rsync -a --delete --exclude __pycache__ /run/fs-deploy/ "$HOME/flightscope/flightscope/"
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
