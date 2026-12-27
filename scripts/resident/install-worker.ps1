# Run from a trusted, fixed installation as the interactive user.
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')][string]$ProjectRepository,
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9_.-]+$')][string]$Device,
    [Parameter(Mandatory)][string]$StateDir
)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Use a non-elevated PowerShell session.'
}
$root = (Resolve-Path -LiteralPath "$PSScriptRoot\..\..").ProviderPath
$python = (Get-Item -LiteralPath "$root\.venv\Scripts\pythonw.exe").FullName
$state = (Get-Item -LiteralPath $StateDir).FullName.TrimEnd('\')
if ($state -match '["%\r\n]' -or $root -match '["%\r\n]' -or
    -not (Test-Path -LiteralPath "$state\worker-host.sqlite3" -PathType Leaf)) {
    throw 'Use the original private host directory with its existing database.'
}
$null = Get-Command gh.exe -CommandType Application
$name = 'MADK-Worker-' + $Device
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
    throw 'An existing task must be inspected before replacement.'
}
$arguments = '-I -m madk_core.cli worker resident --project-repository "{0}" --device "{1}" --state-dir "{2}"' -f $ProjectRepository,$Device,$state
$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $state
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity.Name
$who = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1)
if ($PSCmdlet.ShouldProcess($name,'Register current-user logon task and start intake only')) {
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $who | Out-Null
    Start-ScheduledTask -TaskName $name
    Get-ScheduledTask -TaskName $name | Select-Object TaskName,State
}
