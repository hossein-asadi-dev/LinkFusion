# Run once after restarting Windows to finish the staged LinkFusion WSL install.
[CmdletBinding()]
param(
    [ValidateSet(1,2)][int]$Version,
    [ValidatePattern('^[0-9a-fA-F]{64}$')][string]$ArchiveSha256
)

$ErrorActionPreference = 'Stop'
$runtime = Join-Path $env:LOCALAPPDATA 'LinkFusion\runtime'
$archive = Join-Path $runtime 'LinkFusionLab.tar'
$wsl = Join-Path $env:ProgramFiles 'WSL\wsl.exe'
$destination = Join-Path $runtime 'LinkFusionLab'
$registered = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss\*' -ErrorAction SilentlyContinue |
    Where-Object DistributionName -eq 'LinkFusionLab'

if (-not (Test-Path -LiteralPath $wsl)) { throw 'Install Microsoft WSL first.' }
if (-not $registered) {
    if (Test-Path -LiteralPath $destination) { throw 'Existing LinkFusionLab folder. No files were changed.' }
    if (-not $ArchiveSha256) { throw 'Supply -ArchiveSha256 from a trusted image manifest.' }
    if ((Get-FileHash -LiteralPath $archive).Hash -ne $ArchiveSha256) {
        throw 'This is not the staged LinkFusionLab image.'
    }
    if (-not $Version) {
        $Version = if ((Get-CimInstance Win32_ComputerSystem).HypervisorPresent) { 2 } else { 1 }
    }
    & $wsl --import LinkFusionLab $destination $archive --version $Version
    if ($LASTEXITCODE) { throw 'WSL import failed. Restart Windows if the optional components are still pending.' }
}
$marker = & $wsl -d LinkFusionLab -u root --exec /bin/cat /etc/linkfusion-image
if ($LASTEXITCODE -or $marker -ne 'LinkFusionLab-1') { throw 'An unrelated distribution already uses the name LinkFusionLab.' }
# Keep the base image's matching BusyBox shell and libc. Use only the
# signed local packages, without pulling optional packages from online indexes.
$setup = @'
set -eu
cd /opt/linkfusion/offline
set --
for package in ./*.apk; do
    case "$package" in ./busybox-*|./musl-[0-9]*) continue ;; esac
    set -- "$@" "$package"
done
apk add --no-network --repositories-file /dev/null "$@"
test -s /boot/vmlinuz-virt
test -s /root/linkfusion.img
/usr/bin/python3 -V
/usr/bin/qemu-system-x86_64 --version
'@
& $wsl -d LinkFusionLab -u root --exec /bin/sh -ec ($setup.Replace("`r", ""))
if ($LASTEXITCODE) { throw 'Guest preparation failed. Check the package output above.' }
Write-Output 'LinkFusionLab ready. Installed distributions and WSL versions follow.'
& $wsl --list --verbose | ForEach-Object { $_ -replace '\x00', '' }
Write-Output 'Launch client/LinkFusion.pyw with --profile NAME --wsl to use this guest.'
