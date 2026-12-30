# Run from a clean source tree. All tools and intermediates stay under build/.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONNOUSERSITE = "1"
$env:QT_QPA_PLATFORM = "offscreen"
Remove-Item Env:PYTHONHOME,Env:PYTHONPATH,Env:QT_PLUGIN_PATH -ErrorAction SilentlyContinue
$expected = "b5bd28026facbca690b9bd546d98e638a1fa9351298de0896f0d31073c4e7a81"
$archive = "build/cpython312.tar.gz"
$url = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-x86_64-pc-windows-msvc-install_only.tar.gz"
New-Item -ItemType Directory -Path build -Force | Out-Null
if (!(Test-Path -LiteralPath $archive)) {
    curl.exe --proto "=https" -fsSL --retry 3 --max-time 300 $url -o "$archive.part"
    if ($LASTEXITCODE -ne 0) { throw "Unable to download CPython" }
    Move-Item -LiteralPath "$archive.part" -Destination $archive
}
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expected) {
    throw "Unexpected CPython archive hash"
}
$runtime = "build/cpython-" + [Guid]::NewGuid().ToString("N").Substring(0,8)
New-Item -ItemType Directory -Path $runtime | Out-Null
tar.exe -xzf $archive -C $runtime
if ($LASTEXITCODE -ne 0) { throw "CPython extraction failed" }
$python = (Resolve-Path "$runtime/python/python.exe").Path
function Invoke-ReleasePython {
    & $python @args
    if ($LASTEXITCODE -ne 0) { throw "Python failed during $args" }
}
Invoke-ReleasePython -m pip --disable-pip-version-check install --require-hashes -r requirements.txt -r packaging/requirements-build.txt
Invoke-ReleasePython -m pip check
Invoke-ReleasePython -m unittest discover -s tests -v
Invoke-ReleasePython packaging/windows.py
