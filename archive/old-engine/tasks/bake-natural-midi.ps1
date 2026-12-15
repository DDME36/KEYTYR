param(
    [Parameter(Mandatory)][string] $Midi,
    [Parameter(Mandatory)][ValidatePattern('^[a-zA-Z0-9_-]+$')][string] $Name,
    [string] $PlanMode = ''
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$sourceMidi = (Resolve-Path -LiteralPath $Midi).Path
$project = Split-Path -Parent $PSScriptRoot
$python = Join-Path $project '.venv-gpu/Scripts/python.exe'
$export = Join-Path $project "external/runs/$Name-handthesia.json"
$folder = Join-Path $project 'handoff-bundle/hand-solver/runs-generator/out-hthesia'
$source = "$Name-v8-source"
$natural = "$Name-v8-natural"

Push-Location $project
try {
    $env:PYTHONUTF8 = '1'
    $env:SDL_VIDEODRIVER = 'dummy'
    $env:SDL_AUDIODRIVER = 'dummy'
    if ($PlanMode) { $env:NATURAL_HAND_PLAN_MODE = $PlanMode }
    $env:REFINE_CHUNK = '1350'
    $env:OMP_NUM_THREADS = '2'
    $env:OPENBLAS_NUM_THREADS = '1'
    uv run --offline --no-project --python 3.12 --with pygame --with pretty-midi python external/3D-piano-animator/export3d.py $sourceMidi $export --fps 60 --start 0
    if ($LASTEXITCODE) { throw 'Hand-thesia export failed' }
    & $python tasks/bake-natural-source.py $export $source
    if ($LASTEXITCODE) { throw 'Landmark fit failed' }
    $end = & $python -c "import sys,json; d=json.load(open(sys.argv[1],encoding='utf-8')); print((d['frames']-1)/d['fps'])" $export
    if ($LASTEXITCODE) { throw 'Invalid frame grid' }
    & $python tasks/trial-finger-anatomy.py $source 0 $end --trial-only --out-name $natural --rig v8 --focused-holds --conflict-fingers --articulate-repeats --calm-arm --natural-hand --iters 200 --no-mesh-audit --verbose
    if ($LASTEXITCODE) { throw 'Natural refinement failed' }
    & $python tasks/restore-natural-score.py $sourceMidi (Join-Path $folder "$natural.motion.json")
    if ($LASTEXITCODE) { throw 'MIDI verification failed' }
    & $python tasks/refine-natural-travel.py $natural --out "$natural-travel"
    if ($LASTEXITCODE) { throw 'Travel refinement failed' }
    & $python tasks/refine-natural-contacts.py "$natural-travel" "$natural-weighted"
    if ($LASTEXITCODE) { throw 'Contact refinement failed' }
    $stages = Join-Path $project "handoff-bundle/hand-solver/runs-generator/refine/$Name"
    [void][System.IO.Directory]::CreateDirectory($stages)
    foreach ($stage in @($source, "$natural-travel")) {
        foreach ($suffix in @('motion', 'report')) {
            $file = "$stage.$suffix.json"
            Move-Item -LiteralPath (Join-Path $folder $file) -Destination (Join-Path $stages $file) -Force
        }
    }
    Write-Output "http://127.0.0.1:8000/handoff-bundle/hand-solver/viewer.html?out=runs-generator/out-hthesia&fixture=$natural-weighted&rig=v8&speed=1"
} finally {
    Pop-Location
}
