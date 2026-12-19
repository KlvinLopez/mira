<#
Mira's installer for Windows. One line in PowerShell, no administrator:

    irm https://raw.githubusercontent.com/KlvinLopez/mira/main/install.ps1 | iex

1. Finds a 64-bit Python 3.12 or newer. If there is none, it offers to install it with winget.
2. Downloads Mira from its GitHub release and checks the file's SHA-256 against the release's SHA256SUMS
   before installing anything.
3. Puts Mira in %LOCALAPPDATA%\Programs\Mira, in a Python environment of its own, and adds it to the
   Start menu and to Settings > Apps.
4. Opens the setup wizard: language, eye tracker, screens, presenter.

Run it again to update. To uninstall: Settings > Apps > Mira, "Uninstall Mira" in the Start menu, or

    & ([scriptblock]::Create((irm https://raw.githubusercontent.com/KlvinLopez/mira/main/install.ps1))) -Uninstall

Your settings (%USERPROFILE%\.config\mira) stay unless you also pass -Purge.
#>
param(
    [string]$Version = "0.1.0a1",
    [string]$Wheel = "",          # install this local wheel instead of downloading one (for testing)
    [string]$From = "",           # download from this address instead of the GitHub release (a mirror, a test)
    [string]$InstallDir = "",     # default: %LOCALAPPDATA%\Programs\Mira
    [string]$ShortcutDir = "",    # default: Start menu\Programs\Mira
    [switch]$NoWizard,
    [switch]$NoAppsEntry,         # do not add Mira to Settings > Apps
    [switch]$Yes,                 # install Python with winget without asking, if it is missing
    [switch]$Uninstall,
    [switch]$Purge                # with -Uninstall: also delete your settings and screen maps
)

# Everything runs in its own scope: with "irm | iex" nothing is left behind in your PowerShell window.
& {
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is much faster without its progress bar
$Repo = "KlvinLopez/mira"
$AppsKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Mira"
$Es = (Get-UICulture).TwoLetterISOLanguageName -eq "es"
# This file is plain ASCII, so that every PowerShell reads it alike (irm | iex, or -File in Windows
# PowerShell 5.1, which reads a file without a BOM as ANSI): Spanish accents are written ~a ~e ~i ~o ~u ~n ~?
$Accents = [ordered]@{ "~a" = 0xE1; "~e" = 0xE9; "~i" = 0xED; "~o" = 0xF3; "~u" = 0xFA; "~n" = 0xF1; "~?" = 0xBF }
function T([string]$es, [string]$en) {
    if (-not $Es) { return $en }
    foreach ($k in $Accents.Keys) { $es = $es.Replace($k, [string][char]$Accents[$k]) }
    return $es
}
function Say([string]$text) { Write-Host ("  " + $text) }
function Step([string]$text) { Write-Host ""; Write-Host ("  " + $text) -ForegroundColor Cyan }
function Ok([string]$text) { Write-Host "    OK  " -ForegroundColor Green -NoNewline; Write-Host $text }
function Fail([string]$text) {
    Write-Host ""
    Write-Host ("  " + $text) -ForegroundColor Red
    Write-Host ""
    throw "Mira: $text"
}
# Native programs: their stderr must not stop the script (Windows PowerShell 5.1 turns it into errors).
function Native([string]$Exe, [string[]]$Arguments, [switch]$Quiet) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if ($Quiet) { $out = & $Exe @Arguments 2>$null } else { $out = & $Exe @Arguments }
        return @{ Code = $LASTEXITCODE; Out = $out }
    } catch {
        return @{ Code = 1; Out = $null }
    } finally {
        $ErrorActionPreference = $old
    }
}

if (-not $InstallDir) { $InstallDir = Join-Path $env:LOCALAPPDATA "Programs\Mira" }
if (-not $ShortcutDir) { $ShortcutDir = Join-Path ([Environment]::GetFolderPath("Programs")) "Mira" }
$ConfigDir = Join-Path $HOME ".config\mira"

function Stop-IfMiraRuns {
    $running = Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($InstallDir, [StringComparison]::OrdinalIgnoreCase) }
    if ($running) {
        Fail (T "Mira est~a abierto. Ci~erralo (Ctrl+C en su ventana, o cierra el asistente) y vuelve a correr esto." `
                "Mira is running. Close it (Ctrl+C in its window, or close the wizard) and run this again.")
    }
}

if ($Uninstall) {
    Step (T "Desinstalando Mira" "Uninstalling Mira")
    Stop-IfMiraRuns
    foreach ($p in @($ShortcutDir, $InstallDir)) {
        if (Test-Path $p) { Remove-Item -Recurse -Force $p; Ok $p }
    }
    if (Test-Path $AppsKey) {
        $loc = (Get-ItemProperty $AppsKey -ErrorAction SilentlyContinue).InstallLocation
        if ($loc -eq $InstallDir) { Remove-Item $AppsKey -Recurse -Force; Ok (T "Configuraci~on > Aplicaciones" "Settings > Apps") }
    }
    if ($Purge -and (Test-Path $ConfigDir)) {
        Remove-Item -Recurse -Force $ConfigDir; Ok $ConfigDir
    } elseif (Test-Path $ConfigDir) {
        Say (T "Tus ajustes y mapas siguen en $ConfigDir (b~orralos t~u, o usa -Purge)." `
               "Your settings and maps stay in $ConfigDir (delete them yourself, or use -Purge).")
    }
    Write-Host ""
    Write-Host ("  " + (T "Mira se desinstal~o." "Mira is uninstalled.")) -ForegroundColor Green
    return
}

Write-Host ""
Write-Host "  Mira " -ForegroundColor White -NoNewline
Write-Host (T "- tu mirada apunta, un presentador hace clic" "- your gaze points, a presenter clicks") -ForegroundColor DarkGray

if ([Environment]::OSVersion.Version.Major -lt 10) {
    Fail (T "Mira necesita Windows 10 u 11." "Mira needs Windows 10 or 11.")
}
if (-not [Environment]::Is64BitOperatingSystem) {
    Fail (T "Mira necesita Windows de 64 bits (Tobii tambi~en)." "Mira needs 64-bit Windows (so does Tobii).")
}
Stop-IfMiraRuns

# -- 1. Python ---------------------------------------------------------------------------------
Step (T "1/4  Python 3.12 o m~as nuevo, de 64 bits" "1/4  Python 3.12 or newer, 64-bit")

$Probe = "import sys; print(sys.version_info >= (3, 12) and sys.maxsize > 2**32, sys.executable)"
function Test-Python([string]$Exe, [string[]]$Pre) {
    $r = Native $Exe ($Pre + @("-c", $Probe)) -Quiet
    if ($r.Code -eq 0 -and "$($r.Out)" -match "^True (.+)$") { return $Matches[1].Trim() }
    return $null
}

function Find-Python {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in @("-3.12", "-3.13", "-3.14", "-3")) {
            $p = Test-Python "py" @($v)
            if ($p) { return $p }
        }
    }
    foreach ($c in @(Get-Command python -All -CommandType Application -ErrorAction SilentlyContinue)) {
        if ($c.Source -like "*\WindowsApps\*") { continue }   # the Store's stand-in, not a Python
        $p = Test-Python $c.Source @()
        if ($p) { return $p }
    }
    $dirs = @(Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*", "$env:ProgramFiles\Python3*" -Directory `
        -ErrorAction SilentlyContinue | Sort-Object Name)
    foreach ($d in $dirs) {
        $p = Test-Python (Join-Path $d.FullName "python.exe") @()
        if ($p) { return $p }
    }
    return $null
}

$Python = Find-Python
if (-not $Python) {
    Say (T "No encontr~e Python 3.12 o m~as nuevo, de 64 bits." "No 64-bit Python 3.12 or newer was found.")
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Fail (T "Instala Python 3.12 desde https://www.python.org/downloads/ y vuelve a correr esto." `
                "Install Python 3.12 from https://www.python.org/downloads/ and run this again.")
    }
    $answer = ""
    if (-not $Yes) {
        $answer = Read-Host ("  " + (T "~?Lo instalo ahora con winget, s~olo para tu usuario? (S/n)" `
                                       "Install it now with winget, for your user only? (Y/n)"))
    }
    if ($answer -and $answer.Trim().ToLower() -notin @("s", "si", ("s" + [char]0xED), "y", "yes")) {
        Fail (T "Sin Python no se puede instalar Mira." "Mira cannot be installed without Python.")
    }
    $null = Native "winget" @("install", "--id", "Python.Python.3.12", "--exact", "--scope", "user", "--silent",
                              "--accept-package-agreements", "--accept-source-agreements")
    $Python = Find-Python
    if (-not $Python) {
        Fail (T "Python se instal~o pero no lo encuentro. Abre una terminal nueva y vuelve a correr esto." `
                "Python was installed but I cannot find it. Open a new terminal and run this again.")
    }
}
Ok $Python
$HasTk = (Native $Python @("-c", "import tkinter") -Quiet).Code -eq 0
if (-not $HasTk) {
    Say (T "Este Python no trae tkinter: el asistente no podr~a abrirse (Mira s~i funciona)." `
           "This Python has no tkinter: the wizard cannot open (Mira itself works).")
}

# -- 2. Mira's files ---------------------------------------------------------------------------
Step (T "2/4  Mira $Version" "2/4  Mira $Version")
$Tmp = Join-Path ([IO.Path]::GetTempPath()) ("mira-install-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $Tmp | Out-Null
try {
    if ($Wheel) {
        $WheelPath = (Resolve-Path $Wheel).Path
        Ok (T "archivo local: $WheelPath" "local file: $WheelPath")
    } else {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor `
            [Net.SecurityProtocolType]::Tls12
        $Name = "mira_gaze-$Version-py3-none-any.whl"
        $Base = if ($From) { $From.TrimEnd("/") } else { "https://github.com/$Repo/releases/download/v$Version" }
        $WheelPath = Join-Path $Tmp $Name
        try {
            Invoke-WebRequest "$Base/$Name" -OutFile $WheelPath -UseBasicParsing
            Invoke-WebRequest "$Base/SHA256SUMS" -OutFile (Join-Path $Tmp "SHA256SUMS") -UseBasicParsing
        } catch {
            Fail (T "No pude descargar Mira $Version de GitHub: $($_.Exception.Message)" `
                    "Could not download Mira $Version from GitHub: $($_.Exception.Message)")
        }
        $line = Get-Content (Join-Path $Tmp "SHA256SUMS") | Where-Object { $_ -match [regex]::Escape($Name) } |
            Select-Object -First 1
        $expected = if ($line) { ($line.Trim() -split "\s+")[0].ToLower() } else { "" }
        $actual = (Get-FileHash $WheelPath -Algorithm SHA256).Hash.ToLower()
        if (-not $expected -or $actual -ne $expected) {
            Fail (T "La descarga no coincide con SHA256SUMS: no instal~e nada." `
                    "The download does not match SHA256SUMS: nothing was installed.")
        }
        Ok (T "descargado y verificado (SHA-256 $($actual.Substring(0, 16))...)" `
              "downloaded and verified (SHA-256 $($actual.Substring(0, 16))...)")
    }

    # -- 3. Install ----------------------------------------------------------------------------
    Step (T "3/4  Instalar en $InstallDir" "3/4  Installing into $InstallDir")
    $Venv = Join-Path $InstallDir "venv"
    $VenvPy = Join-Path $Venv "Scripts\python.exe"
    if ((Test-Path $VenvPy) -and (Native $VenvPy @("-c", "pass") -Quiet).Code -ne 0) {
        Remove-Item -Recurse -Force $Venv   # the Python it was made from is gone: start over
    }
    if (-not (Test-Path $VenvPy)) {
        New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
        if ((Native $Python @("-m", "venv", $Venv)).Code -ne 0) {
            Fail (T "No pude crear el entorno de Python en $Venv." "Could not create the Python environment in $Venv.")
        }
    }
    $pip = Native $VenvPy @("-m", "pip", "install", "--disable-pip-version-check", "--no-index", "--no-deps",
                            "--force-reinstall", "--quiet", $WheelPath)
    if ($pip.Code -ne 0) { Fail (T "pip no pudo instalar Mira." "pip could not install Mira.") }
    $Installed = "$((Native $VenvPy @("-c", "import mira; print(mira.__version__)")).Out)".Trim()
    Ok "Mira $Installed"
} finally {
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}

# An uninstaller next to Mira, for the Start menu and Settings > Apps.
$Uninstaller = Join-Path $InstallDir "uninstall.ps1"
function Q([string]$text) { "'" + $text.Replace("'", "''") + "'" }   # a PowerShell string, whatever the path holds
$qInstall, $qStart, $qKey = (Q $InstallDir), (Q $ShortcutDir), (Q $AppsKey)
@"
# Uninstalls Mira: its folder, its Start menu entries and its line in Settings > Apps.
# Your settings stay in $ConfigDir.
`$ErrorActionPreference = "Stop"
`$running = Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'" |
    Where-Object { `$_.ExecutablePath -and `$_.ExecutablePath.StartsWith($qInstall, [StringComparison]::OrdinalIgnoreCase) }
if (`$running) { Write-Host $(Q (T "Cierra Mira primero." "Close Mira first.")); Read-Host $(Q (T "Enter para salir" "Enter to quit")); exit 1 }
Set-Location `$env:TEMP
Remove-Item -Recurse -Force $qStart -ErrorAction SilentlyContinue
if ((Get-ItemProperty $qKey -ErrorAction SilentlyContinue).InstallLocation -eq $qInstall) { Remove-Item $qKey -Recurse -Force }
Remove-Item -Recurse -Force $qInstall
Write-Host $(Q ((T "Mira se desinstal~o. Tus ajustes siguen en " "Mira is uninstalled. Your settings stay in ") + $ConfigDir))
Read-Host $(Q (T "Enter para salir" "Enter to quit"))
"@ | Set-Content -Path $Uninstaller -Encoding UTF8

# -- 4. Start menu -----------------------------------------------------------------------------
Step (T "4/4  Men~u Inicio" "4/4  Start menu")
New-Item -ItemType Directory -Force -Path $ShortcutDir | Out-Null
$Shell = New-Object -ComObject WScript.Shell
$Icon = Join-Path $Venv "Lib\site-packages\mira\mira.ico"
function New-Link([string]$Name, [string]$Target, [string]$Arguments, [string]$Description) {
    $link = $Shell.CreateShortcut((Join-Path $ShortcutDir "$Name.lnk"))
    $link.TargetPath = $Target
    $link.Arguments = $Arguments
    $link.WorkingDirectory = $InstallDir
    $link.Description = $Description
    if (Test-Path $Icon) { $link.IconLocation = "$Icon,0" }
    $link.Save()
    Ok $Name
}
Get-ChildItem $ShortcutDir -Filter *.lnk -ErrorAction SilentlyContinue | Remove-Item -Force   # names may change between versions
$PyW = Join-Path $Venv "Scripts\pythonw.exe"
$UninstallCmd = "-NoProfile -ExecutionPolicy Bypass -File `"$Uninstaller`""
New-Link "Mira" $VenvPy "-m mira.launch" (T "Tu mirada apunta, el presentador hace clic" "Your gaze points, the presenter clicks")
New-Link (T "Mira (administrador)" "Mira (administrator)") $VenvPy "-m mira.launch --admin" `
    (T "Mira tambi~en en ventanas de administrador" "Mira in administrator windows too")
New-Link (T "Configurar Mira" "Set up Mira") $PyW "-m mira.setup" (T "Asistente de configuraci~on" "Setup wizard")
New-Link (T "Prueba guiada de Mira" "Mira guided test") $VenvPy "-m mira.launch probar" `
    (T "Botones, calibraci~on de cada pantalla y Mira funcionando" "Buttons, each screen's calibration and Mira at work")
New-Link (T "Desinstalar Mira" "Uninstall Mira") "powershell.exe" $UninstallCmd `
    (T "Quita Mira de esta computadora" "Removes Mira from this computer")

if (-not $NoAppsEntry) {
    New-Item -Path $AppsKey -Force | Out-Null
    $kb = [int]((Get-ChildItem $InstallDir -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum / 1KB)
    $entry = @{
        DisplayName = "Mira"; DisplayVersion = $Installed; Publisher = "Mira (open source)"
        InstallLocation = $InstallDir; DisplayIcon = $Icon; URLInfoAbout = "https://github.com/$Repo"
        UninstallString = "powershell.exe $UninstallCmd"
    }
    foreach ($k in $entry.Keys) { Set-ItemProperty -Path $AppsKey -Name $k -Value $entry[$k] }
    foreach ($k in @("NoModify", "NoRepair")) { Set-ItemProperty -Path $AppsKey -Name $k -Value 1 -Type DWord }
    Set-ItemProperty -Path $AppsKey -Name EstimatedSize -Value $kb -Type DWord
    Ok (T "Configuraci~on > Aplicaciones" "Settings > Apps")
}

if (-not (Test-Path "C:\Program Files\Tobii\Tobii EyeX\tobii_stream_engine.dll")) {
    Write-Host ""
    Write-Host ("  " + (T "Falta Tobii Experience: inst~alalo, configura tu pantalla y calibra." `
                           "Tobii Experience is missing: install it, set up your screen and calibrate.")) -ForegroundColor Yellow
    Say "https://gaming.tobii.com/getstarted/"
}

Write-Host ""
Write-Host ("  " + (T "Mira $Installed est~a instalado." "Mira $Installed is installed.")) -ForegroundColor Green
Say (T "Men~u Inicio > Mira. El asistente vuelve a abrirse con ""Configurar Mira""." `
       "Start menu > Mira. The wizard opens again from ""Set up Mira"".")
if (-not $NoWizard -and $HasTk) {
    Say (T "Abriendo el asistente..." "Opening the wizard...")
    Start-Process -FilePath $PyW -ArgumentList "-m", "mira.setup" -WorkingDirectory $InstallDir
}
Write-Host ""
}
