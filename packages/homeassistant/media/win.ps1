# Forced SSH command to launch a configured game via game.cmd in the active Windows session.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$raw = $env:SSH_ORIGINAL_COMMAND
if ($null -eq $raw) {
    [Console]::Error.WriteLine("Expected 'ping' or 'start <game>'.")
    exit 1
}

$cmd = $raw.Trim()
if ($cmd -eq "ping") {
    [Console]::WriteLine("ok")
    exit 0
}

if ($cmd -notmatch '^start\s+([A-Za-z0-9._-]+)$') {
    [Console]::Error.WriteLine("Expected 'ping' or 'start <game>'.")
    exit 1
}

$game = $Matches[1]
$repo = "C:\Users\broliang\git\setup_windows"
$gameCmd = Join-Path $repo "game.cmd"
if (-not (Test-Path -LiteralPath $gameCmd)) {
    [Console]::Error.WriteLine("game.cmd not found at $gameCmd.")
    exit 1
}

try {
    $user = whoami
    $taskName = "HaMediaLaunchGame"
    $action = New-ScheduledTaskAction -Execute $gameCmd -Argument $game -WorkingDirectory $repo
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings -Force | Out-Null
    Start-ScheduledTask -TaskName $taskName
    [Console]::WriteLine("started $game")
} catch {
    [Console]::Error.WriteLine("Failed to launch game: " + $_.Exception.Message)
    exit 1
}
