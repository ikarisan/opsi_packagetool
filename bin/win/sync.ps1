# =====================================================================
# sync.ps1 - startet die Steuerungsoberflaeche.
#
# Die eigentliche Arbeit macht opsi_panel.py. Diese Datei gibt es nur,
# damit der vertraute Aufruf weiter funktioniert und damit man das
# Panel per Doppelklick bzw. aus einer Verknuepfung starten kann.
#
#   .\bin\win\sync.ps1                 Oberflaeche
#   .\bin\win\sync.ps1 -Cli @('--products','7zip','--all-steps')
# =====================================================================
param(
    [string[]] $Cli = @()
)

$ErrorActionPreference = 'Stop'
$panel = Join-Path $PSScriptRoot 'opsi_panel.py'

$python = (Get-Command py -ErrorAction SilentlyContinue)
if ($null -eq $python) { $python = (Get-Command python -ErrorAction SilentlyContinue) }
if ($null -eq $python) {
    Write-Host 'Python wurde nicht gefunden. Benoetigt wird Python 3.11 oder neuer.'
    exit 1
}

if ($Cli.Count -gt 0) {
    & $python.Source $panel '--cli' @Cli
} else {
    & $python.Source $panel
}
exit $LASTEXITCODE
