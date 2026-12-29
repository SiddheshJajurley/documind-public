# Keep Windows from idle-sleeping while a long DocuMind run works, without changing any setting:
# SetThreadExecutionState asks for the system to stay on for as long as this process runs.
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts/keep_awake.ps1 -Marker var/logs/x
# It stops (and Windows may sleep again) when the marker file is deleted.
param([Parameter(Mandatory = $true)][string]$Marker)

$code = @'
using System.Runtime.InteropServices;
public static class Power {
    [DllImport("kernel32.dll")]
    public static extern uint SetThreadExecutionState(uint flags);
}
'@
Add-Type -TypeDefinition $code
$ES_CONTINUOUS = [uint32]2147483648
$ES_SYSTEM_REQUIRED = [uint32]1
$previous = [Power]::SetThreadExecutionState($ES_CONTINUOUS -bor $ES_SYSTEM_REQUIRED)
if ($previous -eq 0) { Write-Output "keep_awake: request failed"; exit 1 }
Write-Output "keep_awake: holding while $Marker exists"
while (Test-Path $Marker) { Start-Sleep -Seconds 30 }
[void][Power]::SetThreadExecutionState($ES_CONTINUOUS)
Write-Output "keep_awake: released"
