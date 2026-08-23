[CmdletBinding()]
param(
    [uri]$BaseUri = 'http://localhost:8765',
    [string]$ExpectedProjectPath,
    [string]$ExpectedBridgeVersion = '0.7.23-tellurian.2',
    [ValidateRange(1, 120)]
    [int]$TimeoutSec = 15
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Get-BridgeUri {
    param([Parameter(Mandatory)][string]$Path)

    '{0}/{1}' -f $BaseUri.AbsoluteUri.TrimEnd('/'), $Path.TrimStart('/')
}

function Assert-Equal {
    param(
        [Parameter(Mandatory)][string]$Name,
        [AllowNull()]$Actual,
        [AllowNull()]$Expected
    )

    if ($Actual -ne $Expected) {
        throw "$Name mismatch. Expected '$Expected', received '$Actual'."
    }
}

$health = Invoke-RestMethod `
    -Method Get `
    -Uri (Get-BridgeUri '/api/health') `
    -TimeoutSec $TimeoutSec

Assert-Equal -Name 'Health status' -Actual $health.status -Expected 'ok'
Assert-Equal `
    -Name 'Bridge version' `
    -Actual $health.bridgeVersion `
    -Expected $ExpectedBridgeVersion

if ($ExpectedProjectPath) {
    $pathEndCharacters = [char[]]@('\', '/')
    $expectedFullPath = [IO.Path]::GetFullPath($ExpectedProjectPath).TrimEnd($pathEndCharacters)
    $actualFullPath = [IO.Path]::GetFullPath([string]$health.projectPath).TrimEnd($pathEndCharacters)
    Assert-Equal `
        -Name 'Unity project path' `
        -Actual $actualFullPath `
        -Expected $expectedFullPath
}

$tools = Invoke-RestMethod `
    -Method Get `
    -Uri (Get-BridgeUri '/api/tools/list') `
    -TimeoutSec $TimeoutSec

Assert-Equal -Name 'Tool-list success' -Actual ([bool]$tools.success) -Expected $true
if ($tools.toolNames -notcontains 'get_input_system_info') {
    throw "The bridge did not advertise the read-only 'get_input_system_info' tool."
}

$requestBody = @{
    toolName = 'get_input_system_info'
    arguments = '{}'
} | ConvertTo-Json -Compress

$toolResult = Invoke-RestMethod `
    -Method Post `
    -Uri (Get-BridgeUri '/api/tools/execute') `
    -ContentType 'application/json' `
    -Body $requestBody `
    -TimeoutSec $TimeoutSec

Assert-Equal -Name 'Tool execution success' -Actual ([bool]$toolResult.success) -Expected $true

$listener = $null
if ($env:OS -eq 'Windows_NT') {
    $listener = Get-NetTCPConnection -LocalPort $BaseUri.Port -State Listen |
        Sort-Object OwningProcess -Unique |
        Select-Object -First 1
    if (-not $listener) {
        throw "No listening process owns port $($BaseUri.Port)."
    }
}

$process = if ($listener) {
    Get-Process -Id $listener.OwningProcess -ErrorAction Stop
} else {
    $null
}

[pscustomobject]@{
    Status = 'PASS'
    BridgeVersion = [string]$health.bridgeVersion
    UnityVersion = [string]$health.unityVersion
    ProjectName = [string]$health.projectName
    ProjectPath = [string]$health.projectPath
    ToolCount = @($tools.toolNames).Count
    ReadOnlyTool = 'get_input_system_info'
    ListenerPort = $BaseUri.Port
    ListenerPid = if ($listener) { $listener.OwningProcess } else { $null }
    ListenerProcess = if ($process) { $process.ProcessName } else { $null }
}
