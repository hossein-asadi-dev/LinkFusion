[CmdletBinding()]
param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'tools\digest.ps1')
$runtime = Join-Path $env:LOCALAPPDATA 'LinkFusionRuntime'
$destination = Join-Path $runtime 'LinkFusionLab'
$name = 'LinkFusionLab'
$wsl = Join-Path $env:SystemRoot 'System32\wsl.exe'
$marker = 'LinkFusionLab-1'
$file = 'alpine-minirootfs-3.23.8-x86_64.tar.gz'
$digest = '56E2810205C17A5DFF78CDD7B2C2AF4CCDEF16F18D765D5BB0F527438B136676'
$archive = Join-Path $runtime $file
$registered = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss\*' -ErrorAction SilentlyContinue |
    Where-Object DistributionName -eq $name

if (!(Test-Path -LiteralPath $wsl)) { throw 'Enable WSL 2 first.' }
if (!$registered) {
    if ($CheckOnly) { throw 'MPTCP is not installed. Run Setup.cmd -Mode Full.' }
    if (Test-Path -LiteralPath $destination) { throw 'Existing LinkFusionLab folder. Check the previous installation.' }
    [void][IO.Directory]::CreateDirectory($runtime)
    if (!(Test-Path -LiteralPath $archive)) {
        $url = "https://dl-cdn.alpinelinux.org/alpine/v3.23/releases/x86_64/$file"
        $download = "$archive.$([guid]::NewGuid().ToString('N'))"
        try {
            Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $download -TimeoutSec 120
            if ((Get-LinkFusionDigest $download) -ne $digest) { throw 'Alpine SHA-256 mismatch.' }
            [IO.File]::Move($download,$archive)
        } finally {
            if (Test-Path -LiteralPath $download) { Remove-Item -LiteralPath $download }
        }
    }
    if ((Get-LinkFusionDigest $archive) -ne $digest) { throw 'Alpine SHA-256 mismatch.' }
    & $wsl --import $name $destination $archive --version 2
    if ($LASTEXITCODE) { throw 'WSL import failed. Enable WSL 2, restart if needed, and retry.' }
    & $wsl -d $name -u root --cd / --exec /bin/sh -ec 'echo LinkFusionLab-1 > /etc/linkfusion-image'
    if ($LASTEXITCODE) { throw 'Cannot mark the new distribution.' }
}
$identity = & $wsl -d $name -u root --cd / --exec /bin/cat /etc/linkfusion-image
if ($LASTEXITCODE -or $identity -ne $marker) { throw 'Unrecognized WSL distribution. Refusing to modify it.' }

if (!$CheckOnly) {
    $guest = Join-Path $PSScriptRoot 'guest'
    & $wsl -d $name -u root --cd $guest --exec /bin/sh ./build.sh
    if ($LASTEXITCODE) { throw 'Guest preparation failed. Check WSL networking and retry.' }
}
& $wsl -d $name -u root --cd / --exec /bin/sh -ec 'test -s /boot/vmlinuz-virt; test -s /root/linkfusion.img; /usr/bin/python3 -V; /usr/bin/qemu-system-x86_64 --version'
if ($LASTEXITCODE) { throw 'Incomplete MPTCP guest.' }
Write-Output 'MPTCP guest ready'
