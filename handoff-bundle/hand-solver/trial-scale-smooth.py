"""Review thumb-under shake: polish the latest QP trajectory with dense nonlinear guarding."""
import importlib.util
from pathlib import Path

HERE=Path(__file__).resolve().parent


if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('guarded_scale',HERE/'trial-windows.py')
    trial=importlib.util.module_from_spec(spec);spec.loader.exec_module(trial)
    trial.core.two_tier=trial.qp.two_tier
    trial.core.backtrack=trial.dense_backtrack
    trial.core.main(['scale-thumb-under'],5,HERE/'out-scale-smooth-review',
        'Thumb-under shake review: temporal QP polish from latest full-run source with 480Hz nonlinear line-search guard; visual approval pending',
        HERE/'out-trajectory-qp-v6-all',revision='scale-smooth-review-0.1')
