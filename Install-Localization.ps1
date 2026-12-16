# Creates the localized Mabinogi G22 client + server from your original (Chinese) files.
# Your originals are never changed: everything is copied to a new folder and patched there.
param(
    [string]$ClientDir,
    [string]$ServerDir,
    [string]$OutDir,
    [switch]$NoShortcut,
    [switch]$NoSqlSetup,
    [switch]$DetectOnly
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $here 'overlay\python\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "Bundled Python runtime not found: $python" }

function Pick-Folder([string]$title) {
    $d = New-Object System.Windows.Forms.FolderBrowserDialog
    $d.Description = $title
    $d.ShowNewFolderButton = $true
    if ($d.ShowDialog() -ne 'OK') { throw 'Cancelled.' }
    return $d.SelectedPath
}

# Look for the originals next to this package, so it can simply be dropped into the folder that holds them.
function Find-Folders([string]$base, [string]$marker) {
    $found = @(); $level = @($base)
    $depth = if ([IO.Path]::GetPathRoot($base) -eq $base) { 2 } else { 3 }
    for ($i = 0; $i -le $depth -and $level.Count; $i++) {
        $next = @()
        foreach ($d in $level) {
            if (Test-Path -LiteralPath (Join-Path $d 'G22-localization-install.json')) { continue }  # an earlier localized copy
            if ((Split-Path -Leaf $d) -eq 'MabiG22-Localized') { continue }
            if (Test-Path -LiteralPath (Join-Path $d $marker)) { $found += $d; continue }
            $next += @(Get-ChildItem -LiteralPath $d -Directory -Force -ErrorAction SilentlyContinue |
                Where-Object { -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -and @('overlay', 'payload', 'installer', '$RECYCLE.BIN', 'Windows') -notcontains $_.Name } |
                ForEach-Object { $_.FullName })
        }
        $level = $next
    }
    return $found
}

$auto = $null
if (-not $ClientDir -and -not $ServerDir) {
    foreach ($base in @($here, (Split-Path -Parent $here))) {
        if (-not $base) { continue }
        $c = @(Find-Folders $base 'Client.exe'); $s = @(Find-Folders $base 'GameServer64_ch1')
        if ($c.Count -eq 1 -and $s.Count -eq 1) { $ClientDir = $c[0]; $ServerDir = $s[0]; $auto = $base; break }
        if ($c.Count -gt 1 -or $s.Count -gt 1) { Write-Host 'More than one client or server folder was found nearby; please choose them.'; break }
    }
}

if (-not $ClientDir) { $ClientDir = Pick-Folder 'Select your ORIGINAL client folder (the folder that contains Client.exe, usually named Mabinogi)' }
if (-not (Test-Path -LiteralPath (Join-Path $ClientDir 'Client.exe'))) { throw "No Client.exe in $ClientDir" }
if (-not $ServerDir) { $ServerDir = Pick-Folder 'Select your ORIGINAL server folder (the folder that contains GameServer64_ch1, usually named server)' }
if (-not (Test-Path -LiteralPath (Join-Path $ServerDir 'GameServer64_ch1'))) { throw "No GameServer64_ch1 folder in $ServerDir" }
if (-not $OutDir) {
    if ($auto) {
        $OutDir = Join-Path $auto 'MabiG22-Localized'
        if (-not $DetectOnly) {
            Write-Host "Found client: $ClientDir"
            Write-Host "Found server: $ServerDir"
            $answer = Read-Host "Press Enter to create the localized copy in $OutDir, or type another folder"
            if ($answer) { $OutDir = $answer.Trim('"') }
        }
    } else {
        $parent = Pick-Folder 'Select where the localized copy should be created (needs about 30 GB free). A folder named MabiG22-Localized will be created inside it.'
        $OutDir = Join-Path $parent 'MabiG22-Localized'
    }
}
$OutDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir)
if ($OutDir -match '[^\x20-\x7E]' -or $OutDir -match '[\[\]]') {
    throw "The game server cannot run from a path with accented or non-English characters or square brackets: $OutDir`nRun again and type a plain folder such as C:\MabiG22."
}
foreach ($original in @($ClientDir, $ServerDir)) {
    $full = (Resolve-Path -LiteralPath $original).ProviderPath.TrimEnd('\') + '\'
    if (($OutDir.TrimEnd('\') + '\').StartsWith($full, [StringComparison]::OrdinalIgnoreCase)) { throw "The output folder must not be inside $original" }
}
if ($DetectOnly) { "CLIENT=$ClientDir"; "SERVER=$ServerDir"; "OUT=$OutDir"; exit 0 }
if ((Test-Path -LiteralPath $OutDir) -and (Get-ChildItem -LiteralPath $OutDir -Force | Select-Object -First 1)) { throw "$OutDir already exists and is not empty." }

Write-Host ''
Write-Host "Client : $ClientDir"
Write-Host "Server : $ServerDir"
Write-Host "Output : $OutDir"
Write-Host ''
& $python -I (Join-Path $here 'installer\apply_localization.py') --client $ClientDir --server $ServerDir --out $OutDir --payload (Join-Path $here 'payload') --overlay (Join-Path $here 'overlay')
if ($LASTEXITCODE -ne 0) { throw "The patcher stopped with exit code $LASTEXITCODE (see messages above). Nothing in your original folders was changed." }

# The leaked server configs carry the original operator's SQL password; point them at this machine's SQL Server.
if (-not $NoSqlSetup) {
    Write-Host ''
    Write-Host 'The servers log in to SQL Server as user "sa" on this computer.'
    $sec = Read-Host 'Enter your SQL Server "sa" password (press Enter to skip and edit server\DB_XMLServer\Config.xml and server\Authenticator\Config.xml yourself)' -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    try { $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    if ($plain) {
        $env:G22_SQL_PASSWORD = $plain
        & $python -I (Join-Path $here 'installer\set_sql_password.py') (Join-Path $OutDir 'server')
        Remove-Item Env:\G22_SQL_PASSWORD -ErrorAction SilentlyContinue
    }
}

if (-not $NoShortcut) {
    $shell = New-Object -ComObject WScript.Shell
    $desktop = [Environment]::GetFolderPath('Desktop')
    foreach ($dir in @($desktop, $OutDir)) {
        $lnk = $shell.CreateShortcut((Join-Path $dir 'Mabinogi G22 (Localized).lnk'))
        $lnk.TargetPath = Join-Path $OutDir 'Start-Mabinogi-Localized.cmd'
        $lnk.WorkingDirectory = $OutDir
        $lnk.IconLocation = (Join-Path $OutDir 'Mabinogi\Client.exe') + ',0'
        $lnk.Description = 'Start all server instances, then launch the localized Mabinogi G22 client'
        $lnk.Save()
    }
    Write-Host "Shortcut created on your desktop and in $OutDir"
}
Write-Host ''
Write-Host 'Finished. Use the "Mabinogi G22 (Localized)" shortcut to play.'
