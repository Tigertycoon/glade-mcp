[CmdletBinding()]
param([Parameter(Mandatory)][string]$UnityEditorRoot)
$ErrorActionPreference = 'Stop'
$forkRoot = Split-Path -Parent $PSScriptRoot
$monoRoot = Join-Path $UnityEditorRoot 'Data\MonoBleedingEdge'
$testDir = Join-Path ([IO.Path]::GetTempPath()) ('gladekit-sockets-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testDir | Out-Null
$output = Join-Path $testDir 'Probe.exe'
& (Join-Path $monoRoot 'bin\mono.exe') (Join-Path $monoRoot 'lib\mono\4.5\mcs.exe') ('-out:' + $output) (Join-Path $PSScriptRoot 'Probe-UnityMonoSocket.cs') (Join-Path $forkRoot 'unity-bridge\Editor\Bridge\BridgeSocketLifecycle.cs')
if ($LASTEXITCODE -ne 0) { throw 'Socket probe compilation failed' }
& (Join-Path $monoRoot 'bin\mono.exe') $output
if ($LASTEXITCODE -ne 0) { throw 'Socket probe failed' }
Write-Output "Socket probe passed. Temporary executable: $output"
