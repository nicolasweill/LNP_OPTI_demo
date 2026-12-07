#!/usr/bin/env sh
# LNP-OPTI launcher for Linux (and macOS): double-click or run ./lancer.sh
# Lanceur Linux : double-clic (ou ./lancer.sh).
#
# First launch: installs a PRIVATE Python 3.12 and the libraries in the "runtime" folder next to this
# file (about 300 MB, internet needed, 3-5 minutes). Nothing is installed on the system, no root needed.
# To uninstall: delete the "runtime" folder.
# Premier lancement : installe un Python PRIVE et les bibliotheques dans "runtime". Desinstaller = supprimer "runtime".

set -eu

RACINE="$(cd "$(dirname "$0")" && pwd)"
RT="$RACINE/runtime"
UV="$RT/uv/uv"
VENV="$RT/venv"
PY="$VENV/bin/python"
MARQUE="$RT/bibliotheques.sha256"
PYTHON_VERSION="3.12"

export UV_PYTHON_INSTALL_DIR="$RT/python"
export UV_CACHE_DIR="$RT/cache"
export UV_PYTHON_PREFERENCE="only-managed"
export UV_PYTHON_DOWNLOADS="automatic"

erreur() {
    echo ""
    echo "ERROR / ERREUR : $1"
    echo "Check your internet connection (github.com and pypi.org must be reachable), then start again."
    echo "Verifiez votre connexion internet (github.com et pypi.org doivent etre accessibles), puis relancez."
    # when started by double-click the terminal would close at once: keep it open
    if [ ! -t 0 ] || [ -n "${LNPOPTI_PAUSE:-}" ]; then sleep 30; else printf "Press Enter / Appuyez sur Entree..."; read -r _ || true; fi
    exit 1
}

telecharger() {  # url destination
    if command -v curl >/dev/null 2>&1; then
        curl -fL --retry 3 -o "$2" "$1"
    elif command -v wget >/dev/null 2>&1; then
        wget -q -O "$2" "$1"
    else
        erreur "Neither curl nor wget is installed. Install one of them (sudo apt install curl)."
    fi
}

somme() {  # file -> sha256 hex
    if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
    elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1
    else echo ""; fi
}

installer_uv() {
    echo "[1/3] Downloading the installer tool (uv) / Telechargement de l'outil d'installation..."
    os="$(uname -s)"; machine="$(uname -m)"
    case "$machine" in
        x86_64|amd64) arch="x86_64" ;;
        aarch64|arm64) arch="aarch64" ;;
        *) erreur "Unsupported processor: $machine" ;;
    esac
    case "$os" in
        Linux) cible="$arch-unknown-linux-musl" ;;
        Darwin) cible="$arch-apple-darwin" ;;
        *) erreur "Unsupported system: $os" ;;
    esac
    nom="uv-$cible.tar.gz"
    url="https://github.com/astral-sh/uv/releases/latest/download/$nom"
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    telecharger "$url" "$tmp/$nom" || erreur "Download failed: $url"
    if telecharger "$url.sha256" "$tmp/$nom.sha256" 2>/dev/null; then
        attendu="$(cut -d' ' -f1 < "$tmp/$nom.sha256" | tr 'A-F' 'a-f')"
        obtenu="$(somme "$tmp/$nom")"
        if [ -n "$obtenu" ] && [ "$attendu" != "$obtenu" ]; then erreur "Checksum mismatch for $nom (corrupted download)."; fi
    fi
    mkdir -p "$tmp/x" "$RT/uv"
    tar -xzf "$tmp/$nom" -C "$tmp/x"
    exe="$(find "$tmp/x" -type f -name uv | head -n 1)"
    [ -n "$exe" ] || erreur "uv not found in the downloaded archive."
    cp "$exe" "$UV"
    chmod +x "$UV"
}

cd "$RACINE"
mkdir -p "$RT"

[ -x "$UV" ] || installer_uv

if [ ! -x "$PY" ]; then
    echo "[2/3] Installing a private Python $PYTHON_VERSION / Installation d'un Python prive $PYTHON_VERSION..."
    rm -rf "$VENV"
    "$UV" venv "$VENV" --python "$PYTHON_VERSION" || erreur "Python installation failed."
fi

hash="$(somme "$RACINE/requirements.txt")"
deja=""
[ -f "$MARQUE" ] && deja="$(cat "$MARQUE")"
if [ "$hash" != "$deja" ]; then
    echo "[3/3] Installing the libraries (numpy, pandas, scikit-learn...) / Installation des bibliotheques..."
    echo "      First launch only, a few minutes / Premier lancement seulement, quelques minutes."
    "$UV" pip install --python "$PY" -r "$RACINE/requirements.txt" || erreur "Library installation failed."
    printf '%s' "$hash" > "$MARQUE"
fi

echo ""
echo "LNP-OPTI is starting. Your browser will open by itself."
echo "Close this window to stop the application. / Fermez cette fenetre pour arreter l'application."
echo ""
exec "$PY" "$RACINE/lancer.py" "$@"
