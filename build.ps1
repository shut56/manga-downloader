$ErrorActionPreference = 'Stop'
$isGitHubActions = $env:GITHUB_ACTIONS -eq 'true'
if (!$isGitHubActions) {
    $timestamp = [DateTime]::Now.ToString('yyyyMMddHHmmss', [Globalization.CultureInfo]::InvariantCulture)
}

function Invoke-BuildPython {
    & $python -B @args
    if ($LASTEXITCODE -ne 0) { throw "Python failed with exit code $LASTEXITCODE" }
}

Push-Location $PSScriptRoot
try {
    $version = (Get-Content -Raw VERSION).Trim()
    if ($version -notmatch '^(0|[1-9][0-9]{0,4})(\.(0|[1-9][0-9]{0,4})){2}$' -or
        ($version.Split('.') | Where-Object { [int]$_ -gt 65535 })) {
        throw 'Invalid VERSION. Expected MAJOR.MINOR.PATCH with components up to 65535.'
    }
    if ($env:GITHUB_REF_TYPE -eq 'tag' -and $env:GITHUB_REF_NAME -cne "v$version") {
        throw "Expected tag v$version"
    }

    $file = "Manga_downloader-$version.exe"
    $outputName = if ($isGitHubActions) { $file } else { "Manga_downloader-$version-$timestamp.exe" }
    $destination = Join-Path $PSScriptRoot "dist\$outputName"
    if (!$isGitHubActions -and (Test-Path -LiteralPath $destination)) {
        throw "Build output already exists: $destination"
    }

    $checkPython = "import sys; sys.exit(0 if sys.version_info[:3] == (3, 10, 6) and sys.maxsize > 2**32 else 'Python 3.10.6 x64 required')"
    $venv = '.venv-build'
    if (!(Test-Path "$venv\Scripts\python.exe")) {
        $python = 'python'
        Invoke-BuildPython -I -c $checkPython
        Invoke-BuildPython -I -m venv $venv
    }
    $python = Join-Path $PSScriptRoot "$venv\Scripts\python.exe"
    Invoke-BuildPython -I -c $checkPython
    Invoke-BuildPython -I -m pip install --disable-pip-version-check --only-binary=:all: -r requirements-build.txt
    Invoke-BuildPython -I -m pip check

    # Test the source tree used by the spec without installing the project.
    Push-Location src
    try {
        Invoke-BuildPython -E -s -m unittest discover -s ..\tests -t ..
    }
    finally {
        Pop-Location
    }

    Invoke-BuildPython -I -m PyInstaller --clean --noconfirm --distpath build\output Manga_downloader.spec
    $info = (Get-Item "build\output\$file").VersionInfo
    if ($info.FileVersion -ne $version -or $info.ProductVersion -ne $version) {
        throw 'Invalid EXE version'
    }
    New-Item -ItemType Directory -Force dist | Out-Null
    if ($isGitHubActions) {
        Invoke-BuildPython -I -c 'import os, sys; os.replace(*sys.argv[1:])' "build\output\$file" $destination
    } else {
        # On Windows, os.rename also refuses a destination created during the build.
        Invoke-BuildPython -I -c 'import os, sys; os.rename(*sys.argv[1:])' "build\output\$file" $destination
    }
    Write-Host "Built $destination"
}
finally {
    Pop-Location
}
