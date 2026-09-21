<#
.SYNOPSIS
    Create and decode {crypt} strings as used by the opsi oca-installation-helper
    (--encode-password / --service-password).

.DESCRIPTION
    Algorithm (taken from ocainstallationhelper/utils.py, branch v4.3):
      1. For every character i of the clear text:
           c = char((ord(char) + ord(KEY[i % len(KEY)])) % 256)
      2. Encode the resulting string as UTF-8.
      3. URL-safe Base64 (padding '=' is kept).
      4. Prepend the prefix "{crypt}".

    NOTE: This is obfuscation, NOT encryption. The key is public.
    Treat a {crypt} string like a clear text password.

    Only characters up to U+00FF (ASCII and Latin-1) can be handled,
    because the algorithm works modulo 256. Other characters are rejected.

.PARAMETER Action
    encode   : clear text -> {crypt} string
    decode   : {crypt} string -> clear text
    selftest : run built-in tests

.PARAMETER Value
    Clear text (encode) or {crypt} string (decode).
    If omitted for "encode", the password is requested as hidden input.

.EXAMPLE
    .\oca-crypt.ps1 encode
.EXAMPLE
    .\oca-crypt.ps1 decode '{crypt}w5TDjcOQw5PDjsOr'
.EXAMPLE
    .\oca-crypt.ps1 selftest

.NOTES
    Exit codes: 0 = ok, 1 = error, 2 = selftest failed.
    Written for Windows PowerShell 5.1 and PowerShell 7.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('encode', 'decode', 'selftest')]
    [string]$Action,

    [Parameter(Position = 1)]
    [string]$Value
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$script:Prefix = '{crypt}'
$script:Key = 'ahmaiweepheeVee5Eibieshai4tei7nohhochudae7show0phahmujai9ahk6eif'

# Example from the uib documentation (clear text is "secret").
$script:DocClear = 'secret'
$script:DocCrypt = '{crypt}w5TDjcOQw5PDjsOr'


function ConvertTo-OcaCrypt {
    param([Parameter(Mandatory = $true)][AllowEmptyString()][string]$ClearText)

    $sb = New-Object System.Text.StringBuilder
    for ($i = 0; $i -lt $ClearText.Length; $i++) {
        $code = [int][char]$ClearText[$i]
        if ($code -gt 255) {
            throw ('Password contains a character above U+00FF (U+{0:X4}). The algorithm cannot handle it.' -f $code)
        }
        $keyCode = [int][char]$script:Key[$i % $script:Key.Length]
        [void]$sb.Append([char](($code + $keyCode) % 256))
    }
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($sb.ToString())
    $b64 = [System.Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_')
    return ($script:Prefix + $b64)
}


function ConvertFrom-OcaCrypt {
    param([Parameter(Mandatory = $true)][string]$CryptString)

    $b64 = $CryptString.Trim()
    if ($b64.StartsWith($script:Prefix)) {
        $b64 = $b64.Substring($script:Prefix.Length)
    }
    if (($b64.Length % 4) -ne 0) {
        throw "Not a valid {crypt} string (length is not a multiple of 4; check the trailing '=' padding)."
    }
    $b64 = $b64.Replace('-', '+').Replace('_', '/')
    try {
        $bytes = [System.Convert]::FromBase64String($b64)
    }
    catch {
        throw 'Not a valid {crypt} string (Base64 decoding failed).'
    }

    # Strict UTF-8 decoding: invalid bytes raise an error instead of being replaced.
    $utf8 = New-Object System.Text.UTF8Encoding($false, $true)
    try {
        $cipher = $utf8.GetString($bytes)
    }
    catch {
        throw 'Not a valid {crypt} string (UTF-8 decoding failed).'
    }

    $sb = New-Object System.Text.StringBuilder
    for ($i = 0; $i -lt $cipher.Length; $i++) {
        $code = [int][char]$cipher[$i]
        if ($code -gt 255) {
            throw 'Not a valid {crypt} string (unexpected characters).'
        }
        $keyCode = [int][char]$script:Key[$i % $script:Key.Length]
        [void]$sb.Append([char](($code - $keyCode + 256) % 256))
    }
    return $sb.ToString()
}


function Invoke-OcaSelfTest {
    $ok = $true

    $got = ConvertTo-OcaCrypt -ClearText $script:DocClear
    if ($got -ceq $script:DocCrypt) { Write-Host '[OK] encode doc example' }
    else { Write-Host ('[FAIL] encode doc example: got {0}, expected {1}' -f $got, $script:DocCrypt); $ok = $false }

    $got = ConvertFrom-OcaCrypt -CryptString $script:DocCrypt
    if ($got -ceq $script:DocClear) { Write-Host '[OK] decode doc example' }
    else { Write-Host ('[FAIL] decode doc example: got {0}' -f $got); $ok = $false }

    # Build the Latin-1 test strings from char codes (source file stays pure ASCII).
    $latin1 = -join ((1..255) | ForEach-Object { [char]$_ })
    $umlauts = 'Umlaut-' + (-join ([char]0xE4, [char]0xF6, [char]0xFC, [char]0xDF, [char]0xC4, [char]0xD6, [char]0xDC))
    $samples = @(
        '',
        'a',
        'Test123!',
        'P@ss{word}=_-+/ and space',
        $umlauts,
        ('x' * 200),
        $latin1
    )
    foreach ($sample in $samples) {
        try {
            $back = ConvertFrom-OcaCrypt -CryptString (ConvertTo-OcaCrypt -ClearText $sample)
            if ($back -ceq $sample) { Write-Host ('[OK] round trip len={0}' -f $sample.Length) }
            else { Write-Host ('[FAIL] round trip len={0}' -f $sample.Length); $ok = $false }
        }
        catch {
            Write-Host ('[FAIL] round trip len={0}: {1}' -f $sample.Length, $_.Exception.Message)
            $ok = $false
        }
    }

    try {
        [void](ConvertTo-OcaCrypt -ClearText ('euro ' + [char]0x20AC))
        Write-Host '[FAIL] characters above U+00FF were not rejected'
        $ok = $false
    }
    catch {
        Write-Host '[OK] characters above U+00FF are rejected'
    }

    return $ok
}


try {
    switch ($Action) {
        'encode' {
            if ($PSBoundParameters.ContainsKey('Value')) {
                $plain = $Value
            }
            else {
                $secure = Read-Host -Prompt 'Password' -AsSecureString
                $cred = New-Object System.Management.Automation.PSCredential('x', $secure)
                $plain = $cred.GetNetworkCredential().Password
            }
            Write-Output (ConvertTo-OcaCrypt -ClearText $plain)
        }
        'decode' {
            if (-not $PSBoundParameters.ContainsKey('Value')) {
                throw 'decode needs the {crypt} string as second argument.'
            }
            Write-Output (ConvertFrom-OcaCrypt -CryptString $Value)
        }
        'selftest' {
            if (Invoke-OcaSelfTest) { exit 0 } else { exit 2 }
        }
    }
    exit 0
}
catch {
    [Console]::Error.WriteLine('[FAIL] ' + $_.Exception.Message)
    exit 1
}
