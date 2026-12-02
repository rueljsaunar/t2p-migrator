# Builds the Windows app. Run in PowerShell from this folder:   .\build.ps1
# Needs Python 3.10+. Builds the Tosca exporter too when the .NET SDK and Tosca are installed.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path .venv)) { py -3 -m venv .venv }
& .\.venv\Scripts\python -m pip install -q --upgrade pip
& .\.venv\Scripts\python -m pip install -q -r requirements.txt pyinstaller

Write-Host "Checking the conversion engine..."
& .\.venv\Scripts\python app.py --selftest
if ($LASTEXITCODE -ne 0) { throw "Self-test failed" }

& .\.venv\Scripts\pyinstaller t2p.spec --noconfirm
if ($LASTEXITCODE -ne 0) { throw "Build failed" }

# Optional: build the Tosca exporter and ship it next to the program
$tosca = $env:COMMANDER_HOME
foreach ($p in "C:\Program Files (x86)\TRICENTIS\Tosca Testsuite\ToscaCommander",
               "C:\Program Files\TRICENTIS\Tosca Testsuite\ToscaCommander") {
    if (-not $tosca -and (Test-Path "$p\TCAPI.dll")) { $tosca = $p }
}
if ((Get-Command dotnet -ErrorAction SilentlyContinue) -and $tosca) {
    Write-Host "Building the Tosca exporter against $tosca ..."
    dotnet build engine\assets\ToscaIRExporter -c Release "-p:ToscaDir=$tosca" -o "dist\T2P Migrator\exporter"
} else {
    Write-Host "Skipped the exporter (needs the .NET SDK and Tosca Commander). The app can build it later."
}
Write-Host "Done: dist\T2P Migrator\T2P Migrator.exe"
