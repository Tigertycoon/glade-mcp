[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$UnityProject,
    [Parameter(Mandatory)][string]$UnityEditorRoot
)
$ErrorActionPreference = 'Stop'
$forkRoot = Split-Path -Parent $PSScriptRoot
$responseFiles = @(Get-ChildItem -LiteralPath (Join-Path $UnityProject 'Library\Bee\artifacts') -Filter 'GladeKit.Bridge.rsp' -Recurse)
if ($responseFiles.Count -ne 1) { throw 'Expected exactly one current GladeKit.Bridge.rsp' }
$outputDir = Join-Path ([IO.Path]::GetTempPath()) ('gladekit-compile-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $outputDir | Out-Null
$argsOut = [Collections.Generic.List[string]]::new()
foreach ($line in (Get-Content -LiteralPath $responseFiles[0].FullName)) {
    if ($line -match '^[-/](out|refout):') { continue }
    if ($line -match '^"?Library/PackageCache/com\.gladekit\.mcp-bridge@[^/]+/(.+\.cs)"?$') {
        $argsOut.Add('"' + (Join-Path $forkRoot ('unity-bridge/' + $Matches[1])) + '"')
    } else { $argsOut.Add($line) }
}
$newSource = Join-Path $forkRoot 'unity-bridge/Editor/Bridge/BridgeSocketLifecycle.cs'
if (-not $argsOut.Contains('"' + $newSource + '"')) { $argsOut.Add('"' + $newSource + '"') }
$argsOut.Add('-out:"' + (Join-Path $outputDir 'GladeKit.Bridge.dll') + '"')
$rspOut = Join-Path $outputDir 'compile.rsp'
# Generated compiler response file; the project's input response file is read-only.
[IO.File]::WriteAllLines($rspOut, $argsOut)
$compiler = @(Get-ChildItem -LiteralPath (Join-Path $UnityEditorRoot 'Data\DotNetSdk\sdk') -Filter csc.dll -Recurse)[0].FullName
Push-Location -LiteralPath $UnityProject
try {
    & (Join-Path $UnityEditorRoot 'Data\DotNetSdk\dotnet.exe') $compiler ('@' + $rspOut)
    if ($LASTEXITCODE -ne 0) { throw "Bridge compile failed: $LASTEXITCODE" }
} finally { Pop-Location }
Write-Output "Compiled fork against the project's Unity references: $outputDir"
