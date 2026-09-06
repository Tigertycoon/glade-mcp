[CmdletBinding()]
param(
    [uri]$BaseUri = 'http://localhost:8765',
    [string]$ExpectedProjectPath,
    [string]$ExpectedProjectId,
    [string]$ExpectedBridgeVersion = '0.7.24-dev.0',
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

$expectedFullPath = $null
if ($ExpectedProjectPath) {
    $pathEndCharacters = [char[]]@('\', '/')
    $expectedFullPath = [IO.Path]::GetFullPath($ExpectedProjectPath).TrimEnd($pathEndCharacters)

    $localSettingsPath = Join-Path $expectedFullPath 'UserSettings\GladeKitBridge.local.json'
    if (-not (Test-Path -LiteralPath $localSettingsPath -PathType Leaf)) {
        throw "GladeKit local settings not found: $localSettingsPath"
    }
    $localSettings = Get-Content -LiteralPath $localSettingsPath -Raw | ConvertFrom-Json
    if (-not $PSBoundParameters.ContainsKey('BaseUri')) {
        $BaseUri = [uri]("http://localhost:{0}" -f [int]$localSettings.port)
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

if ($expectedFullPath) {
    $actualFullPath = [IO.Path]::GetFullPath([string]$health.projectPath).TrimEnd($pathEndCharacters)
    Assert-Equal `
        -Name 'Unity project path' `
        -Actual $actualFullPath `
        -Expected $expectedFullPath
}

$bindingProjectId = if ($ExpectedProjectId) { $ExpectedProjectId } else { [string]$health.projectId }
if (-not $bindingProjectId) {
    throw 'Bridge health did not report a projectId.'
}
Assert-Equal -Name 'Project id' -Actual ([string]$health.projectId) -Expected $bindingProjectId
Assert-Equal -Name 'Project binding required' -Actual ([bool]$health.projectBindingRequired) -Expected $true
Assert-Equal -Name 'Bridge port' -Actual ([int]$health.bridgePort) -Expected $BaseUri.Port

if (-not $expectedFullPath) {
    $pathEndCharacters = [char[]]@('\', '/')
    $expectedFullPath = [IO.Path]::GetFullPath([string]$health.projectPath).TrimEnd($pathEndCharacters)
    $localSettingsPath = Join-Path $expectedFullPath 'UserSettings\GladeKitBridge.local.json'
    if (-not (Test-Path -LiteralPath $localSettingsPath -PathType Leaf)) {
        throw "GladeKit local settings not found: $localSettingsPath"
    }
    $localSettings = Get-Content -LiteralPath $localSettingsPath -Raw | ConvertFrom-Json
}

if (-not $localSettings.accessToken) {
    throw "GladeKit access token missing from $localSettingsPath"
}
$bindingHeaders = @{
    'X-GladeKit-Project-Id' = $bindingProjectId
    'X-GladeKit-Project-Path' = $expectedFullPath
    Authorization = 'Bearer {0}' -f [string]$localSettings.accessToken
}

$tools = Invoke-RestMethod `
    -Method Get `
    -Uri (Get-BridgeUri '/api/tools/list') `
    -Headers $bindingHeaders `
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
    -Headers $bindingHeaders `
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
    ProjectId = [string]$health.projectId
    ToolCount = @($tools.toolNames).Count
    ReadOnlyTool = 'get_input_system_info'
    ListenerPort = $BaseUri.Port
    ListenerPid = if ($listener) { $listener.OwningProcess } else { $null }
    ListenerProcess = if ($process) { $process.ProcessName } else { $null }
}
