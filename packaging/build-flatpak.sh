#!/bin/sh
# Costruisce il Flatpak: sh packaging/build-flatpak.sh  →  build/doggo.flatpak
# La prima volta scarica da Flathub runtime e strumenti (circa 2 GB, solo per l'utente).
set -eu
cd "$(dirname "$0")/.."
ID=io.github.gabrigone01.Doggo
FLATHUB=https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak remote-add --user --if-not-exists flathub "$FLATHUB"
flatpak install --user -y --noninteractive --or-update flathub org.flatpak.Builder
mkdir -p build
flatpak run org.flatpak.Builder --user --install-deps-from=flathub --force-clean --disable-rofiles-fuse \
    --state-dir=build/flatpak-state --repo=build/flatpak-repo build/flatpak-app "packaging/$ID.yml"
flatpak build-bundle --runtime-repo="$FLATHUB" build/flatpak-repo build/doggo.flatpak "$ID"
echo "Pacchetto pronto: build/doggo.flatpak"
