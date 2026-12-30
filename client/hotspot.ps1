# Executed only by the elevated TUN supervisor. Input is a one-session secret
# followed by heartbeats. EOF means the tunnel is closing or the owner died.
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$network=[Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
$api=[Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
try {
    $session=[Windows.Networking.NetworkOperators.NetworkOperatorTetheringSessionAccessPointConfiguration,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
} catch { [Console]::WriteLine('U'); exit 1 }
$resultType=[Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
} | Select-Object -First 1).MakeGenericMethod($resultType)
function Wait-Tether($operation) {
    $task=$asTask.Invoke($null,@($operation))
    return $task.GetAwaiter().GetResult().Status.ToString()
}
function Read-Sharing {
    $ics=New-Object -ComObject HNetCfg.HNetShare
    $connections=$ics.EnumEveryConnection
    if (!$connections) { throw 'Cannot inspect Internet Connection Sharing' }
    foreach($connection in $connections) {
        $config=$ics.INetSharingConfigurationForINetConnection($connection)
        $props=$ics.NetConnectionProps($connection)
        if ($config.SharingEnabled) {
            [pscustomobject]@{ Type=[int]$config.SharingConnectionType; Id=[guid]$props.Guid; Name=$props.Name; Device=$props.DeviceName }
        }
    }
}

function Test-Owned {
    if ($manager.TetheringOperationalState -ne 'On') { return $false }
    $active=$manager.GetCurrentAccessPointConfiguration()
    return $active.Ssid -ceq $config.Ssid -and $active.Passphrase -ceq $config.Passphrase
}
function Get-AccessPoint {
    [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() | Where-Object {
        $_.Description -like 'Microsoft Wi-Fi Direct Virtual Adapter*' -and $_.OperationalStatus -eq 'Up'
    }
}

function Test-Routes {
    # Query source address selection without sending a datagram. Both halves
    # of the public IPv4 space must still use the tunnel.
    foreach ($ip in '1.1.1.1','208.67.222.222') {
        $socket=[Net.Sockets.Socket]::new('InterNetwork','Dgram','Udp')
        try {
            $socket.Connect([Net.IPAddress]::Parse($ip),443)
            if ($socket.LocalEndPoint.Address.IPAddressToString -ne '172.27.243.1') { return $false }
        } finally { $socket.Dispose() }
    }
    return $true
}

function Test-Binding {
    $script:failure='T'
    if ((Get-Tunnel).Id -ne $tun.Id -or $profile.NetworkAdapter.NetworkAdapterId -ne $tunId) { return $false }
    $script:failure='M'
    if (!(Test-Routes)) { return $false }
    $script:failure='N'
    $aps=@(Get-AccessPoint)
    if ($aps.Count -ne 1) { return $false }
    $ap=$aps[0]
    $script:failure='G'
    $gateway=@($ap.GetIPProperties().UnicastAddresses | Where-Object {
        $_.Address.AddressFamily -eq 'InterNetwork' -and $_.Address.IPAddressToString -notlike '169.254.*' })
    if ($gateway.Count -eq 0) { return $false }
    # WinRT selects the public adapter by GUID at creation. Some builds do
    # not expose per-session hotspots to the legacy ICS management API.
    # Reject any explicit conflict. Never reassign an ICS interface here.
    $script:failure='I'
    $shared=@(Read-Sharing)
    if (!$shared.Count) { return $true }
    $source=@($shared | Where-Object Type -eq 0)
    $target=@($shared | Where-Object Type -eq 1)
    $script:failure='M'
    if ($source.Count -ne 1 -or $source[0].Id -ne $tunId) { return $false }
    $script:failure='R'
    return $target.Count -eq 1 -and $target[0].Id -eq [guid]$ap.Id
}
function Get-Tunnel {
    $all=[Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()
    $all | Where-Object { $_.Name -eq 'LinkFusion-TUN' -and $_.OperationalStatus -eq 'Up' -and
        $_.GetIPProperties().UnicastAddresses.Address.IPAddressToString -contains '172.27.243.1' }
}
function Test-ActiveSharing {
    # Preserve the binding check's specific error. A replaced Windows hotspot
    # must not be stopped as if it still belonged to this session.
    $script:failure='L'
    if ($manager.TetheringOperationalState -ne 'On') { return $false }
    $script:failure='K'
    if (!(Test-Owned)) { return $false }
    return Test-Binding
}
function Write-ClientStats {
    # Never include the access point credentials in the control messages.
    try {
        $ap = Get-AccessPoint
        if (!$ap -or $ap.Count -gt 1) { return }
        $stats = $ap.GetIPStatistics()
        $addresses = @($ap.GetIPProperties().UnicastAddresses | Where-Object {
            $_.Address.AddressFamily -eq 'InterNetwork' -and $_.PrefixLength -eq 24 -and
            $_.Address.IPAddressToString -notlike '169.254.*' })
        $gateway = if ($addresses.Count -eq 1) { $addresses[0].Address.IPAddressToString } else { '' }
        $devices = @(
            foreach ($device in $manager.GetTetheringClients()) {
                $ip = $device.HostNames | Where-Object Type -eq 'Ipv4' | Select-Object -First 1
                $name = $device.HostNames | Where-Object Type -eq 'DomainName' | Select-Object -First 1
                [pscustomobject]@{mac=[string]$device.MacAddress;name=[string]$name.DisplayName;ip=[string]$ip.CanonicalName}
            }
        )
        $json = [pscustomobject]@{adapter=$ap.Id; hardware=$ap.GetPhysicalAddress().ToString()
            gateway=$gateway; sent=$stats.BytesSent; received=$stats.BytesReceived; count=[int]$manager.ClientCount
            clients=$devices} | ConvertTo-Json -Compress -Depth 4
        [Console]::WriteLine('@'+[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json)))
    } catch { [Console]::WriteLine('@') }
}
$started=$false
$failure='E'
try {
    $key=[Console]::ReadLine()
    if ($key -cnotmatch '^[a-f0-9]{32}$') { throw 'Invalid session' }
    $failure='T'
    $tun=Get-Tunnel
    if (!$tun) { throw 'No tunnel' }
    $tunId=[guid]$tun.Id
    $profile=$network::GetConnectionProfiles() | Where-Object {
        $_.NetworkAdapter.NetworkAdapterId -eq $tunId -and $_.GetNetworkConnectivityLevel() -ne 'None'
    } | Select-Object -First 1
    if (!$profile) { throw 'Missing tunnel profile' }
    $failure='M'
    if (!(Test-Routes)) { throw 'Full Tunnel routes missing' }
    $failure='U'
    if ($api::GetTetheringCapabilityFromConnectionProfile($profile) -ne 'Enabled') { throw 'Unavailable' }
    $manager=$api::CreateFromConnectionProfile($profile)
    $failure='B'
    if ($manager.TetheringOperationalState -ne 'Off' -or @(Get-AccessPoint).Count) { throw 'Busy' }
    $failure='I'
    $previous=@(Read-Sharing)
    if ($previous.Count) { $failure='B'; throw 'Sharing already active' }
    $config=$session::new()
    $config.Ssid='LinkFusion-'+$key.Substring(0,8)
    $config.Passphrase=$key.Substring(8)
    $config.Band='Auto'
    $config.AuthenticationKind='Wpa2'
    # Recheck ownership and EOF after preflight. Do not start a pending
    # request if the operator has already disconnected.
    [Console]::WriteLine('?')
    if ([Console]::ReadLine() -ne '.') { return }
    $failure='B'
    if ($manager.TetheringOperationalState -ne 'Off' -or @(Get-AccessPoint).Count) { throw 'Busy' }
    $failure='F'
    if ((Wait-Tether ($manager.StartTetheringAsync($config))) -ne 'Success') { throw 'Start failed' }
    $started=$true
    $failure='V'
    $verified=$false
    for ($i=0; $i -lt 10; $i++) {
        if ((Test-Owned) -and (Test-Binding)) { $verified=$true; break }
        if ($failure -in 'I','M','R','T') { break }
        Start-Sleep -Milliseconds 500
    }
    if (!$verified) { throw 'Cannot verify the shared adapter pair' }
    $count=-1
    while (Test-ActiveSharing) {
        $failure='E'
        $current=[int]$manager.ClientCount
        if ($count -ne $current) {
            $count=$current
            [Console]::WriteLine([string][Math]::Min(9,$count))
        }
        Write-ClientStats
        [Console]::WriteLine('?')
        if ([Console]::ReadLine() -ne '.') { return }
    }
    throw 'Sharing session changed'
} catch {
    [Console]::WriteLine($failure)
} finally {
    if ($started) {
        try {
            if (Test-Owned) {
                if ((Wait-Tether ($manager.StopTetheringAsync())) -ne 'Success') { throw 'Stop failed' }
            }
        } catch { [Console]::WriteLine('X'); exit 2 }
    }
}
