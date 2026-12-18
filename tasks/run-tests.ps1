# Fast unit test runner for KEYTYR (Node + Python, no heavy GPU bake).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $pyAudio = Join-Path $root '.venv-audio\Scripts\python.exe'
    $pyGpu = Join-Path $root '.venv-gpu\Scripts\python.exe'
    $failed = 0

    function Invoke-Check([string]$label, [scriptblock]$cmd) {
        Write-Host "`n=== $label ===" -ForegroundColor Cyan
        $global:LASTEXITCODE = 0
        try {
            & $cmd
        } catch {
            Write-Host "ERROR: $_" -ForegroundColor Red
            $script:failed++
            return
        }
        if ($LASTEXITCODE -ne 0) {
            Write-Host "FAILED ($label, exit $LASTEXITCODE)" -ForegroundColor Red
            $script:failed++
        }
    }

    Invoke-Check 'Node unit tests' {
        node --test `
            tasks/test-queue-clock.mjs `
            handoff-bundle/hand-solver/motion-player.test.mjs `
            handoff-bundle/hand-solver/effect-motion.test.mjs `
            handoff-bundle/hand-solver/effect-timeline.test.mjs `
            handoff-bundle/piano-audio/engine.test.mjs
    }

    Invoke-Check 'Offline MP4 muxer self-check' {
        node --input-type=module -e "import { offlineVideoSupported } from './handoff-bundle/hand-solver/keytyr-offline-video.mjs'; if (await offlineVideoSupported(3840,2160,60,true) !== false) throw Error('expected false without WebCodecs'); console.log('offline video self-check ok');"
    }

    Invoke-Check 'Desktop JS syntax' {
        node --check desktop/main.js
        if ($LASTEXITCODE -ne 0) { return }
        node --check desktop/stage.mjs
        if ($LASTEXITCODE -ne 0) { return }
        node --check desktop/selftest.js
        if ($LASTEXITCODE -ne 0) { return }
        node --check handoff-bundle/hand-solver/keytyr-app.mjs
    }

    if (Test-Path $pyAudio) {
        Invoke-Check 'Python queue & server tests (.venv-audio)' {
            & $pyAudio -m unittest tasks/test_rebake_queue.py
        }
        Invoke-Check 'Python MIDI roundtrip tests (.venv-audio)' {
            & $pyAudio tasks/test_analyze_midi_roundtrip.py
        }
        Invoke-Check 'Rebake progress self-check (.venv-audio)' {
            $env:KEYTYR_SELF_CHECK = '1'
            try { & $pyAudio tasks/run-studio-rebake.py } finally { Remove-Item Env:KEYTYR_SELF_CHECK -ErrorAction SilentlyContinue }
        }
    } else {
        Write-Host "`nSKIP: .venv-audio not found at $pyAudio" -ForegroundColor Yellow
    }

    if (Test-Path $pyGpu) {
        Invoke-Check 'Python shared solver unit tests (.venv-gpu)' {
            foreach ($t in @(
                'handoff-bundle/hand-solver/test_hand_expression.py',
                'handoff-bundle/hand-solver/test_travel_shape.py',
                'handoff-bundle/hand-solver/test_own_gen_travel.py',
                'handoff-bundle/hand-solver/test_distal_curl.py',
                'handoff-bundle/hand-solver/test_motion_audit.py',
                'handoff-bundle/hand-solver/test_restrike_engines.py'
            )) {
                & $pyGpu $t
                if ($LASTEXITCODE -ne 0) { return }
            }
        }
        foreach ($pair in @(
            @('classic', 'handoff-bundle/hand-solver/test_engine_classic.py'),
            @('v2',      'handoff-bundle/hand-solver/test_engine_v2.py'),
            @('v3',      'handoff-bundle/hand-solver/test_engine_v3.py'),
            @('v4',      'handoff-bundle/hand-solver/test_engine_v4.py'),
            @('v4.1',    'handoff-bundle/hand-solver/test_engine_v41.py')
        )) {
            $eng = $pair[0]; $script = $pair[1]
            Invoke-Check "Python solver contract ($eng)" {
                $env:KEYTYR_HAND_ENGINE = $eng
                Remove-Item Env:KEYTYR_EXP -ErrorAction SilentlyContinue
                Remove-Item Env:KEYTYR_TOUCH -ErrorAction SilentlyContinue
                try {
                    & $pyGpu $script
                    if ($LASTEXITCODE -ne 0) { return }
                } finally {
                    Remove-Item Env:KEYTYR_HAND_ENGINE -ErrorAction SilentlyContinue
                }
            }
        }
        Invoke-Check 'Python synthetic articulation suite (v3, fast)' {
            $env:KEYTYR_HAND_ENGINE = 'v3'
            try {
                & $pyGpu 'handoff-bundle/hand-solver/test_synthetic_articulation.py'
            } finally {
                Remove-Item Env:KEYTYR_HAND_ENGINE -ErrorAction SilentlyContinue
            }
        }
    } else {
        Write-Host "`nSKIP: .venv-gpu not found at $pyGpu" -ForegroundColor Yellow
    }

    if ($failed -gt 0) {
        Write-Host "`n$failed check(s) failed." -ForegroundColor Red
        exit 1
    }
    Write-Host "`nAll fast checks passed." -ForegroundColor Green
} finally {
    Pop-Location
}
