# One-time setup of signed automatic updates for TalentLens (ADR-051), run on the
# owner's Windows computer:
#   irm https://raw.githubusercontent.com/salahabdullatif-svg/talentlens/main/scripts/setup-updates.ps1 | iex
#
# What it does:
#   1. installs Node.js LTS and the GitHub CLI with winget if they are missing;
#   2. signs in to GitHub in the browser (once);
#   3. creates the update signing key with a random password, in
#      %USERPROFILE%\TalentLens-update-key (kept if it already exists);
#   4. stores the public key as the repository variable TAURI_UPDATER_PUBKEY and the
#      private key and its password as the repository secrets TAURI_SIGNING_PRIVATE_KEY
#      and TAURI_SIGNING_PRIVATE_KEY_PASSWORD.
# The private key and password never leave this computer except to GitHub's encrypted
# secret store, and are never printed.

$ErrorActionPreference = 'Stop'
$Repo = 'salahabdullatif-svg/talentlens'
$KeyDir = Join-Path $env:USERPROFILE 'TalentLens-update-key'
$KeyFile = Join-Path $KeyDir 'talentlens-update.key'
$PubFile = "$KeyFile.pub"
$PwFile = Join-Path $KeyDir 'password.txt'

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Fail($text) { Write-Host "`nERROR: $text" -ForegroundColor Red; throw $text }
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
                [Environment]::GetEnvironmentVariable('Path', 'User')
}
function Ensure-Tool($command, $wingetId, $name) {
    if (Get-Command $command -ErrorAction SilentlyContinue) { return }
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Fail "$name is not installed and winget is missing. Install $name, then run this again."
    }
    Step "Installing $name"
    winget install --id $wingetId -e --source winget --accept-package-agreements --accept-source-agreements
    Refresh-Path
    if (-not (Get-Command $command -ErrorAction SilentlyContinue)) {
        Fail "$name was installed but is not on PATH yet. Close this window, open a new PowerShell and run the command again."
    }
}

Step 'Checking tools'
Ensure-Tool 'node' 'OpenJS.NodeJS.LTS' 'Node.js'
Ensure-Tool 'gh' 'GitHub.cli' 'GitHub CLI'

Step 'Signing in to GitHub'
gh auth status --hostname github.com *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host 'A browser window will open. Copy the one-time code shown here, paste it there and approve.'
    gh auth login --hostname github.com --git-protocol https --web
    if ($LASTEXITCODE -ne 0) { Fail 'GitHub sign-in did not finish.' }
}
$Account = (gh api user --jq .login).Trim()
Write-Host "Signed in to GitHub as: $Account"
$canAdmin = (gh api "repos/$Repo" --jq .permissions.admin).Trim()
if ($LASTEXITCODE -ne 0 -or $canAdmin -ne 'true') {
    Fail "The GitHub account '$Account' cannot change the settings of $Repo. Run: gh auth logout   then run this script again and sign in as the repository owner."
}

Step 'Preparing the update signing key'
New-Item -ItemType Directory -Force -Path $KeyDir | Out-Null
if ((Test-Path $KeyFile) -and (Test-Path $PubFile) -and (Test-Path $PwFile)) {
    Write-Host "Using the existing key in $KeyDir"
    $Password = (Get-Content -Raw $PwFile).Trim()
} else {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $Password = ([Convert]::ToBase64String($bytes)) -replace '[+/=]', ''
    npx --yes @tauri-apps/cli@2 signer generate --ci -f -p $Password -w $KeyFile | Out-Null
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $PubFile)) { Fail 'Could not create the signing key.' }
    Set-Content -Path $PwFile -Value $Password -NoNewline
    Write-Host "Key created in $KeyDir"
}

Step 'Saving the keys in the GitHub repository settings'
$pub = (Get-Content -Raw $PubFile).Trim()
gh variable set TAURI_UPDATER_PUBKEY --repo $Repo --body $pub
if ($LASTEXITCODE -ne 0) { Fail 'Could not save TAURI_UPDATER_PUBKEY.' }
# --body, not a pipe: Windows PowerShell 5.1 appends CR/LF to piped text.
gh secret set TAURI_SIGNING_PRIVATE_KEY --repo $Repo --body (Get-Content -Raw $KeyFile).Trim()
if ($LASTEXITCODE -ne 0) { Fail 'Could not save TAURI_SIGNING_PRIVATE_KEY.' }
gh secret set TAURI_SIGNING_PRIVATE_KEY_PASSWORD --repo $Repo --body $Password
if ($LASTEXITCODE -ne 0) { Fail 'Could not save TAURI_SIGNING_PRIVATE_KEY_PASSWORD.' }

Step 'Checking what GitHub saved'
$secrets = @(gh secret list --repo $Repo --json name --jq '.[].name')
$variables = @(gh variable list --repo $Repo --json name --jq '.[].name')
$missing = @()
foreach ($n in 'TAURI_SIGNING_PRIVATE_KEY', 'TAURI_SIGNING_PRIVATE_KEY_PASSWORD') { if ($secrets -notcontains $n) { $missing += $n } }
if ($variables -notcontains 'TAURI_UPDATER_PUBKEY') { $missing += 'TAURI_UPDATER_PUBKEY' }
if ($missing.Count -gt 0) { Fail ("GitHub did not save: " + ($missing -join ', ')) }
Write-Host 'GitHub has all three: TAURI_UPDATER_PUBKEY, TAURI_SIGNING_PRIVATE_KEY, TAURI_SIGNING_PRIVATE_KEY_PASSWORD'

Write-Host "`nDONE. Automatic updates are set up." -ForegroundColor Green
Write-Host "IMPORTANT: copy the folder $KeyDir to a USB stick or another safe place."
Write-Host 'Without it, future updates cannot be signed. Do not share or upload it.'
