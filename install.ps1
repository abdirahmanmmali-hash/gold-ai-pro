# Gold AI Pro: one-command installer for the fast engine on Windows.
# Run in PowerShell:
#   irm https://raw.githubusercontent.com/abdirahmanmmali-hash/gold-ai-pro/main/install.ps1 | iex
# It installs Python if needed, downloads the app to %USERPROFILE%\gold-ai-pro, asks for your Telegram details,
# starts the engine and makes it start with Windows. Your tokens stay on this PC (in the .env file).
$ErrorActionPreference = "Stop"
$Repo = "abdirahmanmmali-hash/gold-ai-pro"
$Dir = Join-Path $env:USERPROFILE "gold-ai-pro"
$Group = "-5478841383"

function Say($t) { Write-Host "`n== $t" -ForegroundColor Yellow }

function Find-Python {
    foreach ($c in @("python", "py")) {
        $cmd = Get-Command $c -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -notlike "*WindowsApps*") { return $cmd.Source }
    }
    $p = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
    if (Test-Path $p) { return $p }
    return $null
}

Say "1/6 Python"
$py = Find-Python
if (-not $py) {
    Write-Host "Installing Python 3.12 (a window may ask for permission: click Yes)..."
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements --silent
    $py = Find-Python
    if (-not $py) { throw "Python install failed. Install Python 3.12 from python.org (tick 'Add python.exe to PATH') and run this again." }
}
Write-Host "Using $py"

Say "2/6 Downloading Gold AI Pro"
$zip = Join-Path $env:TEMP "gold-ai-pro.zip"
Invoke-WebRequest "https://github.com/$Repo/archive/refs/heads/main.zip" -OutFile $zip -UseBasicParsing
$tmp = Join-Path $env:TEMP "gold-ai-pro-src"
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
Expand-Archive $zip -DestinationPath $tmp -Force
$src = Get-ChildItem $tmp | Select-Object -First 1
New-Item -ItemType Directory -Force -Path $Dir | Out-Null
# keep an existing .env and database when updating
robocopy $src.FullName $Dir /E /XF .env /XD data .venv /NFL /NDL /NJH /NJS /NP | Out-Null
Set-Location $Dir

Say "3/6 Installing (2-3 minutes)"
& $py -m venv .venv
& "$Dir\.venv\Scripts\python.exe" -m pip install --upgrade pip -q
& "$Dir\.venv\Scripts\python.exe" -m pip install -r requirements.txt -q
if ($LASTEXITCODE -ne 0) { throw "Package install failed: send a screenshot of this window." }

Say "4/6 Your details (stay on this PC)"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
$envText = Get-Content .env -Raw
function Set-Key([string]$k, [string]$v) {
    if ($script:envText -match "(?m)^$k=") { $script:envText = [regex]::Replace($script:envText, "(?m)^$k=.*$", "$k=$v") }
    else { $script:envText += "`r`n$k=$v" }
}
function Has-Key([string]$k) { return $script:envText -match "(?m)^$k=\S" }
if (-not (Has-Key "TELEGRAM_BOT_TOKEN")) {
    $t = Read-Host "Paste your Telegram BOT TOKEN (from BotFather) and press Enter"
    Set-Key "TELEGRAM_BOT_TOKEN" $t.Trim()
}
if (-not (Has-Key "TELEGRAM_CHAT_ID")) {
    $c = Read-Host "Type your Telegram CHAT ID (the number) and press Enter"
    Set-Key "TELEGRAM_CHAT_ID" $c.Trim()
}
if (-not (Has-Key "GITHUB_TOKEN")) {
    Write-Host "Optional but recommended: a GitHub token lets this PC and the GitHub backup share signals (no double alerts)."
    Write-Host "Make one at github.com > Settings > Developer settings > Fine-grained tokens: repository gold-ai-pro, Contents: Read and write."
    $g = Read-Host "Paste the GitHub token, or just press Enter to skip"
    if ($g.Trim()) { Set-Key "GITHUB_TOKEN" $g.Trim() }
}
Set-Key "GITHUB_REPO" $Repo
Set-Key "DATA_SOURCE" "yahoo"
if (-not (Has-Key "TELEGRAM_GROUP_IDS")) { Set-Key "TELEGRAM_GROUP_IDS" $Group }
Set-Content .env $envText -Encoding UTF8
& "$Dir\.venv\Scripts\python.exe" -m app.migrate | Out-Null

Say "5/6 Start with Windows + no sleep when plugged in"
$startup = [Environment]::GetFolderPath("Startup")
Set-Content (Join-Path $startup "Gold AI Pro.cmd") "@echo off`r`nstart `"Gold AI Pro`" /min cmd /c `"$Dir\start.bat`"" -Encoding ASCII
try { powercfg /change standby-timeout-ac 0 | Out-Null; Write-Host "PC will not sleep while plugged in (screen can still turn off)." }
catch { Write-Host "Could not change sleep settings: set Settings > System > Power > Sleep (plugged in) = Never." }

Say "6/6 Test message + start"
& "$Dir\.venv\Scripts\python.exe" -m app.notify
Start-Process cmd -ArgumentList "/c `"$Dir\start.bat`"" -WindowStyle Minimized
Write-Host "`nDone. Gold AI Pro is running (minimised window 'Gold AI Pro'). Dashboard: http://localhost:8000" -ForegroundColor Green
Write-Host "You should have a Telegram test message. Keep the PC on and awake for real-time alerts."
