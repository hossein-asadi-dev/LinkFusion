function Get-LinkFusionDigest([string]$File) {
    $stream = [IO.File]::OpenRead($File)
    try {
        $hash = [Security.Cryptography.SHA256]::Create()
        try { [BitConverter]::ToString($hash.ComputeHash($stream)).Replace('-','') }
        finally { $hash.Dispose() }
    } finally { $stream.Dispose() }
}
