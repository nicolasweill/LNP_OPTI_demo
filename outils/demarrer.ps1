# Starts LNP-OPTI on Windows. Called by lancer.bat (double-click); not meant to be run by hand.
# Demarre LNP-OPTI sous Windows. Appele par lancer.bat (double-clic).
#
# First launch: installs a PRIVATE Python 3.12 and the libraries in the "runtime" folder next to
# this one (about 300 MB, internet needed, 3-5 minutes). Nothing is installed on the system and
# no administrator rights are needed. Later launches start in a few seconds.
# To uninstall: delete the "runtime" folder.
#
# Premier lancement : installe un Python PRIVE et les bibliotheques dans le dossier "runtime"
# (environ 300 Mo, connexion internet requise, 3 a 5 minutes). Rien n'est installe sur le systeme.
# Pour desinstaller : supprimer le dossier "runtime".

param([Parameter(ValueFromRemainingArguments = $true)] $Arguments)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'          # Invoke-WebRequest is much faster without its progress bar
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
try { [Net.WebRequest]::DefaultWebProxy.Credentials = [Net.CredentialCache]::DefaultNetworkCredentials } catch { }

$PythonVersion = '3.12'
$Racine = Split-Path -Parent $PSScriptRoot
$Rt = Join-Path $Racine 'runtime'
$Uv = Join-Path $Rt 'uv\uv.exe'
$Venv = Join-Path $Rt 'venv'
$Py = Join-Path $Venv 'Scripts\python.exe'
$Marque = Join-Path $Rt 'bibliotheques.sha256'

# everything uv downloads or caches stays inside "runtime"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Rt 'python'
$env:UV_CACHE_DIR = Join-Path $Rt 'cache'
$env:UV_PYTHON_PREFERENCE = 'only-managed'
$env:UV_PYTHON_DOWNLOADS = 'automatic'

function Dire($texte) { Write-Host $texte }

function Telecharger($url, $dest) {
    Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing
}

function Installer-Uv {
    Dire '[1/3] Downloading the installer tool (uv) / Telechargement de l''outil d''installation...'
    $arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'aarch64' } else { 'x86_64' }
    $nom = "uv-$arch-pc-windows-msvc.zip"
    $url = "https://github.com/astral-sh/uv/releases/latest/download/$nom"
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ('lnpopti-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        $zip = Join-Path $tmp $nom
        Telecharger $url $zip
        # integrity check against the checksum published next to the download
        Telecharger "$url.sha256" "$zip.sha256"
        $attendu = ((Get-Content "$zip.sha256" -Raw).Trim() -split '\s+')[0].ToLower()
        $obtenu = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
        if ($attendu -ne $obtenu) { throw "Checksum mismatch for $nom (corrupted download). Retry." }
        Expand-Archive -Path $zip -DestinationPath (Join-Path $tmp 'x') -Force
        $exe = Get-ChildItem -Path (Join-Path $tmp 'x') -Filter 'uv.exe' -Recurse | Select-Object -First 1
        if (-not $exe) { throw "uv.exe not found in the downloaded archive." }
        New-Item -ItemType Directory -Path (Split-Path $Uv) -Force | Out-Null
        Copy-Item $exe.FullName $Uv -Force
    } finally {
        Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    }
}

function Executer($exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed (code $LASTEXITCODE): $exe $($arguments -join ' ')" }
}

try {
    Set-Location $Racine
    New-Item -ItemType Directory -Path $Rt -Force | Out-Null

    if (-not (Test-Path $Uv)) { Installer-Uv }

    if (-not (Test-Path $Py)) {
        Dire "[2/3] Installing a private Python $PythonVersion / Installation d'un Python prive $PythonVersion..."
        if (Test-Path $Venv) { Remove-Item -Recurse -Force $Venv }
        Executer $Uv @('venv', $Venv, '--python', $PythonVersion)
    }

    $req = Join-Path $Racine 'requirements.txt'
    $hash = (Get-FileHash $req -Algorithm SHA256).Hash
    $deja = if (Test-Path $Marque) { (Get-Content $Marque -Raw).Trim() } else { '' }
    if ($hash -ne $deja) {
        Dire '[3/3] Installing the libraries (numpy, pandas, scikit-learn...) / Installation des bibliotheques...'
        Dire '      First launch only, a few minutes / Premier lancement seulement, quelques minutes.'
        Executer $Uv @('pip', 'install', '--python', $Py, '-r', $req)
        Set-Content -Path $Marque -Value $hash -Encoding ascii
    }

    Dire ''
    Dire 'LNP-OPTI is starting. Your browser will open by itself.'
    Dire 'Close this window to stop the application. / Fermez cette fenetre pour arreter l''application.'
    Dire ''
    & $Py (Join-Path $Racine 'lancer.py') @Arguments
    exit $LASTEXITCODE
} catch {
    Write-Host ''
    Write-Host "ERROR / ERREUR : $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'Check your internet connection (github.com and pypi.org must be reachable), then double-click lancer.bat again.'
    Write-Host 'Verifiez votre connexion internet (github.com et pypi.org doivent etre accessibles), puis relancez lancer.bat.'
    exit 1
}
