[CmdletBinding()]
param(
    [ValidateSet('Proxy','Tun','Full','Check')][string]$Mode = 'Tun',
    [string]$Wheelhouse,
    [string]$SingBox
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $root
$python = Join-Path $root '.venv\Scripts\python.exe'
$runtime = Join-Path $env:LOCALAPPDATA 'LinkFusionRuntime'
$package = 'sing-box-1.14.12-windows-amd64'
$binary = Join-Path $runtime "sing\$package\sing-box.exe"
$expected = 'A6537F3611A5B3859569D4669CC25668D6989D90B2345782E8B94754A7FD168C'
$check = $Mode -eq 'Check'
$ProgressPreference = 'SilentlyContinue'

. (Join-Path $PSScriptRoot 'digest.ps1')

function Test-LinkFusionBinary([string]$File) {
    (Test-Path -LiteralPath $File -PathType Leaf) -and
        (Get-LinkFusionDigest $File) -eq $expected
}

function Install-LinkFusionBinary {
    if (Test-LinkFusionBinary $binary) { return }
    if (Test-Path -LiteralPath $binary) { throw "Unexpected binary at $binary. Check it before retrying." }
    $folder = [IO.Directory]::CreateDirectory((Split-Path $binary -Parent)).FullName
    $stage = Join-Path $folder ([guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($stage)
    $temp = Join-Path $stage 'sing-box.exe'
    $archive = Join-Path $stage 'runtime.zip'
    try {
        if ($SingBox) {
            Copy-Item -LiteralPath $SingBox -Destination $temp
        } else {
            $url = "https://github.com/SagerNet/sing-box/releases/download/v1.14.12/$package.zip"
            Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $archive -TimeoutSec 180
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            $zip = [IO.Compression.ZipFile]::OpenRead($archive)
            try {
                $entry = $zip.GetEntry("$package/sing-box.exe")
                if (!$entry -or $entry.Length -gt 200MB) { throw 'Unexpected sing-box archive' }
                [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,$temp)
            } finally { $zip.Dispose() }
        }
        if (!(Test-LinkFusionBinary $temp)) { throw 'sing-box SHA-256 mismatch.' }
        [IO.File]::Move($temp,$binary)
    } finally {
        foreach ($file in @($archive,$temp)) {
            if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
        }
        [IO.Directory]::Delete($stage)
    }
}

function Find-LinkFusionPython {
    $test = 'import sys, struct, tkinter; assert sys.version_info[:2] == (3,13) and struct.calcsize(''P'') == 8; print(sys.executable)'
    foreach ($name in @('py.exe','python.exe',"$env:LOCALAPPDATA\Programs\Python\Python313\python.exe","$env:ProgramFiles\Python313\python.exe")) {
        $app = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (!$app -or $app.Source -like '*\WindowsApps\python.exe') { continue }
        $options = @()
        if ($name -eq 'py.exe') { $options += '-3.13' }
        $found = & $app.Source @options -I -c $test
        if ($LASTEXITCODE -eq 0 -and $found) { return $found }
    }
}

if (!(Get-Command ssh.exe -ErrorAction SilentlyContinue)) { throw 'Enable OpenSSH Client in Windows Optional Features.' }
if (!(Get-Command curl.exe -ErrorAction SilentlyContinue)) { throw 'Windows curl.exe is required.' }
if (!(Test-Path -LiteralPath $python)) {
    if ($check) { throw 'Run Setup.cmd first.' }
    $base = Find-LinkFusionPython
    if (!$base -and !$Wheelhouse -and (Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        & winget.exe install --id Python.Python.3.13 --exact --source winget --scope user --architecture x64
        $base = Find-LinkFusionPython
    }
    if (!$base) { throw 'Install Python 3.13 x64 with Tk and rerun Setup.cmd.' }
    & $base -I -m venv .venv
    if ($LASTEXITCODE) { throw 'Cannot create .venv.' }
}
& $python -I -c "import sys,struct,tkinter; assert sys.version_info[:2]==(3,13) and struct.calcsize('P')==8 and sys.prefix != sys.base_prefix"
if ($LASTEXITCODE) { throw 'Expected a Python 3.13 x64 virtual environment with Tk.' }
if (!$check) {
    $options = @()
    if ($Wheelhouse) { $options += @('--no-index','--find-links',(Resolve-Path -LiteralPath $Wheelhouse).Path) }
    & $python -I -m pip --isolated --disable-pip-version-check install --only-binary=:all: --require-hashes @options -r requirements.txt
    if ($LASTEXITCODE) { throw 'Dependency installation failed.' }
}
& $python -I -c "from kcp import KCP; from cryptography.hazmat.primitives.ciphers.aead import AESGCM; import tkinter, segno.helpers; print('UDP proxy dependencies ready')"
if ($LASTEXITCODE) { throw 'Dependency check failed.' }
if ($Mode -in 'Tun','Full') { Install-LinkFusionBinary }
if ($Mode -ne 'Proxy') {
    if (!(Test-LinkFusionBinary $binary)) { throw 'Run Setup.cmd to install sing-box.' }
    Write-Output 'TUN binary verified'
}
if ($Mode -eq 'Full' -or $check) {
    & (Join-Path $root 'Setup-WSL.ps1') -CheckOnly:$check
}
Write-Output 'Open LinkFusion.cmd to import a personal config.'
if ($Mode -eq 'Tun') { Write-Output 'For MPTCP, enable WSL 2 and run Setup.cmd -Mode Full.' }
