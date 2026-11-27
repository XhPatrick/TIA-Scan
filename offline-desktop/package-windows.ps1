[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $OutputDirectory,
    [string] $PythonExecutable,
    [string] $DotNetExecutable = 'dotnet',
    [string] $InnoCompiler
)

$ErrorActionPreference = 'Stop'
$output = [IO.Directory]::CreateDirectory($OutputDirectory).FullName
$tempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
$stage = Join-Path $tempRoot ('MingcedarBuild-' + [Guid]::NewGuid().ToString('N'))
$package = Join-Path $PSScriptRoot 'Packaging'
$reader = Join-Path (Split-Path -Parent $PSScriptRoot) 'offline-db/ssdb.csproj'
$version = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'scan_ui/VERSION') -Raw).Trim()

try {
    $pythonArgs = @()
    if (-not $PythonExecutable) {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $null = & py -3.14 -c 'import sys'
            if ($LASTEXITCODE -eq 0) {
                $PythonExecutable = 'py'
                $pythonArgs = @('-3.14')
            }
        }
        if (-not $PythonExecutable) { $PythonExecutable = 'python' }
    }
    & $PythonExecutable @pythonArgs -c 'import sys, sysconfig; sys.exit(0 if sys.version_info[:2] == (3, 14) and sysconfig.get_platform() == sys.argv[1] else 1)' win-amd64
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.14 x64 is required.' }
    & $PythonExecutable @pythonArgs -m venv (Join-Path $stage '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Creating the build environment failed.' }
    $python = Join-Path $stage '.venv/Scripts/python.exe'
    & $python -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt') PyInstaller==6.22.3 Cython==3.3.1 setuptools==84.2.1
    if ($LASTEXITCODE -ne 0) { throw 'Installing the Qt build dependencies failed.' }

    $dist = Join-Path $stage 'dist'
    $work = Join-Path $stage 'work'
    & $python (Join-Path $package 'build_native_ui.py') (Join-Path $work 'native-ui')
    if ($LASTEXITCODE -ne 0) { throw 'Compiling the desktop modules failed.' }
    & $python -m PyInstaller --noconfirm --distpath $dist --workpath $work (Join-Path $package 'Mingcedar.Scan.spec')
    if ($LASTEXITCODE -ne 0) { throw 'Building the Qt application failed.' }
    $app = Join-Path $dist 'Mingcedar.Scan'

    $engine = Join-Path $stage 'engine'
    & $DotNetExecutable publish $reader -c Release -r win-x64 -p:PublishAot=true "-p:Version=$version" --artifacts-path (Join-Path $stage 'build') -o $engine
    if ($LASTEXITCODE -ne 0) { throw 'Building the offline reader failed.' }
    $pythonHome = & $python -c 'import sys; print(sys.base_prefix)'
    $setupArgs = @()
    if ($InnoCompiler) { $setupArgs = @('--inno-compiler', $InnoCompiler) }
    & $python (Join-Path $package 'archive_windows.py') --app $app --engine $engine --python-license (Join-Path $pythonHome 'LICENSE.txt') --output $output @setupArgs
    if ($LASTEXITCODE -ne 0) { throw 'Packaging Mingcedar Scan failed.' }
}
finally {
    if (Test-Path -LiteralPath $stage) {
        $builtAt = (Resolve-Path -LiteralPath $stage).ProviderPath
        if ([IO.Path]::GetDirectoryName($builtAt) -ne $tempRoot -or [IO.Path]::GetFileName($builtAt) -notmatch '^MingcedarBuild-[a-f0-9]{32}$') {
            throw "Unexpected build directory: $builtAt"
        }
        Remove-Item -LiteralPath $builtAt -Recurse -Force
    }
}
