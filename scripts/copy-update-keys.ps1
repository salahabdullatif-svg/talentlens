# Helper for adding the update keys through the GitHub website, without the GitHub CLI.
# Run on the owner's Windows computer:
#   irm https://raw.githubusercontent.com/salahabdullatif-svg/talentlens/main/scripts/copy-update-keys.ps1 | iex
#
# It uses the key in %USERPROFILE%\TalentLens-update-key (made by setup-updates.ps1, or made
# here if missing), then for each of the three values: opens the GitHub page, puts the name
# and then the value on the clipboard, and waits while you paste them. The clipboard is
# cleared at the end. Nothing is printed except names.

$ErrorActionPreference = 'Stop'
$Repo = 'salahabdullatif-svg/talentlens'
$KeyDir = Join-Path $env:USERPROFILE 'TalentLens-update-key'
$KeyFile = Join-Path $KeyDir 'talentlens-update.key'
$PubFile = "$KeyFile.pub"
$PwFile = Join-Path $KeyDir 'password.txt'

function Say($text, $color = 'White') { Write-Host $text -ForegroundColor $color }
function Wait-Enter($text) { Read-Host "    $text, then press Enter here" | Out-Null }

if (-not ((Test-Path $KeyFile) -and (Test-Path $PubFile) -and (Test-Path $PwFile))) {
    if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
        Say 'Installing Node.js (needed once to create the key)...' Cyan
        winget install --id OpenJS.NodeJS.LTS -e --source winget --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    }
    New-Item -ItemType Directory -Force -Path $KeyDir | Out-Null
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $pw = ([Convert]::ToBase64String($bytes)) -replace '[+/=]', ''
    npx --yes @tauri-apps/cli@2 signer generate --ci -f -p $pw -w $KeyFile | Out-Null
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $PubFile)) { throw 'Could not create the signing key.' }
    Set-Content -Path $PwFile -Value $pw -NoNewline
    Say "Key created in $KeyDir" Green
} else {
    Say "Using the key in $KeyDir" Green
}

$items = @(
    @{ Kind = 'variable'; Page = "https://github.com/$Repo/settings/variables/actions/new"; Name = 'TAURI_UPDATER_PUBKEY'; File = $PubFile; Button = 'Add variable' },
    @{ Kind = 'secret';   Page = "https://github.com/$Repo/settings/secrets/actions/new";   Name = 'TAURI_SIGNING_PRIVATE_KEY'; File = $KeyFile; Button = 'Add secret' },
    @{ Kind = 'secret';   Page = "https://github.com/$Repo/settings/secrets/actions/new";   Name = 'TAURI_SIGNING_PRIVATE_KEY_PASSWORD'; File = $PwFile; Button = 'Add secret' }
)

Say "`nThree short rounds. Your browser must be signed in to GitHub as the repository owner." Cyan
$n = 0
foreach ($it in $items) {
    $n++
    Say "`n[$n/3] $($it.Name)" Yellow
    Start-Process $it.Page
    Set-Clipboard -Value $it.Name
    Wait-Enter 'In the page that opened, click the Name box and press Ctrl+V'
    Set-Clipboard -Value ((Get-Content -Raw $it.File).Trim())
    Wait-Enter "Click the big Value box, press Ctrl+V, then click '$($it.Button)'"
}
Set-Clipboard -Value ' '

Say "`nDONE. Clipboard cleared." Green
Say "Check: https://github.com/$Repo/settings/secrets/actions should list 2 secrets,"
Say "and https://github.com/$Repo/settings/variables/actions should list 1 variable."
Say "IMPORTANT: copy the folder $KeyDir to a USB stick or another safe place."
