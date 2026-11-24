"""Run the pretrained PianoMotion10M model on our own audio (their infer.py only reads their dataset).

  python run_pm.py <audio.wav 16 kHz> <out.npz> [ddim steps]

Their code (external/PianoMotion10M, Apache-2.0) is imported unchanged. Weights: agnJason/PianoMotion_models (no licence
stated) and facebook/hubert-base-ls960. Trained on PianoMotion10M (CC BY-NC-ND 4.0): local, non-commercial trial only.

Output at 30 fps: right (T, 51) and left (T, 51) = 3 position values + 48 MANO pose values (global rotation + 15 joints,
axis-angle), as their infer.py builds them (pose * pi, position * [1.5, 1.5, 25], Savitzky-Golay 5/2).
The song is run in 8 s windows (the training length) with 2 s overlaps, cross-faded.
"""
import copy
import json
import os
import sys
import time
import types

import numpy as np
import soundfile as sf
import torch
from scipy.signal import savgol_filter

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..', 'external', 'PianoMotion10M'))
EXP = 'logs/diffusion_posiguide_hubertbase_tf2'
WIN_S, OVERLAP_S, FPS, SR = 8, 2, 30, 16000


def load_model(steps):
    # the tf2 checkpoints never build a Mamba layer, but the modules import it at the top (Linux-only package)
    stub = types.ModuleType('mamba_ssm')
    stub.Mamba = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('mamba checkpoint not supported here'))
    sys.modules['mamba_ssm'] = stub
    os.chdir(REPO); sys.path.insert(0, REPO)
    import transformers

    class Feat:                               # hubert-base-ls960 ships no tokenizer, so Wav2Vec2Processor cannot load
        def __call__(self, audio, **kw):      # same result as its feature extractor: zero mean, unit variance
            a = (audio - audio.mean(-1, keepdim=True)) / (audio.std(-1, keepdim=True) + 1e-7)
            return types.SimpleNamespace(input_values=a[None])
    transformers.Wav2Vec2Processor.from_pretrained = staticmethod(lambda *a, **k: Feat())
    from models.piano2posi import Piano2Posi
    from models.denoise_diffusion import GaussianDiffusion1D_piano2pose, Unet1D
    args = types.SimpleNamespace(**json.load(open(EXP + '/args.txt')))
    ap = json.load(open(EXP + '/args_posi.txt')); ap['hidden_type'] = getattr(args, 'hidden_type', 'audio_f')
    ap = types.SimpleNamespace(**ap)
    piano2posi = Piano2Posi(ap)
    cond_dim = 768 if 'base' in ap.wav2vec_path else 1024
    unet = Unet1D(dim=args.unet_dim, dim_mults=(1, 2, 4, 8), channels=args.bs_dim, remap_noise=getattr(args, 'remap_noise', True),
                  condition=True, guide=args.xyz_guide, guide_dim=6 if args.xyz_guide else 0, condition_dim=cond_dim,
                  encoder_type=getattr(args, 'encoder_type', 'none'), num_layer=getattr(args, 'num_layer', None))
    model = GaussianDiffusion1D_piano2pose(unet, piano2posi, seq_length=WIN_S * FPS, timesteps=args.timesteps,
                                           sampling_timesteps=steps, objective='pred_v')
    ck = sorted(f for f in os.listdir(EXP) if 'ckpt' in f)[-1]
    missing = model.load_state_dict(torch.load(EXP + '/' + ck, map_location='cpu')['state_dict'], strict=True)
    print('loaded', ck, missing, flush=True)
    ddim = model.ddim_sample            # their ddim_sample skips the set_xcond() call that p_sample_loop makes

    def ddim_with_cond(shape, cond, guide, **kw):
        model.model.set_xcond(cond)
        return ddim(shape, cond, guide, **kw)
    model.ddim_sample = ddim_with_cond
    return model.to('cuda').eval()


def main(wav, out, steps):
    audio, sr = sf.read(wav, dtype='float32')
    assert sr == SR and audio.ndim == 1, 'need 16 kHz mono'
    model = load_model(steps)
    n_total = int(len(audio) / SR * FPS)
    win, hop = WIN_S * FPS, (WIN_S - OVERLAP_S) * FPS
    acc = np.zeros((n_total, 102)); wsum = np.zeros(n_total)
    scale = torch.tensor([1.5, 1.5, 25.0], device='cuda')
    torch.cuda.reset_peak_memory_stats(); c = time.perf_counter()
    starts = list(range(0, max(1, n_total - win + hop), hop))
    for a in starts:
        a = min(a, max(0, n_total - win))
        seg = audio[int(a / FPS * SR):int(a / FPS * SR) + WIN_S * SR]
        seg = np.pad(seg, (0, WIN_S * SR - len(seg)))
        with torch.no_grad():
            pose, guide = model.sample(torch.tensor(seg, device='cuda')[None], win, 1)
        pose = (pose.permute(0, 2, 1)[0] * np.pi).cpu().numpy()                      # (240, 96): right 48, left 48
        guide = (guide.permute(0, 2, 1) * scale.repeat(2))[0].cpu().numpy()          # (240, 6): right xyz, left xyz
        x = np.concatenate([guide[:, :3], pose[:, :48], guide[:, 3:], pose[:, 48:]], 1)
        w = np.minimum(1.0, np.minimum(np.arange(win) + 1, win - np.arange(win)) / (OVERLAP_S * FPS))   # linear cross-fade
        b = min(n_total, a + win)
        acc[a:b] += x[:b - a] * w[:b - a, None]; wsum[a:b] += w[:b - a]
        print(f'  window {a / FPS:.0f}-{b / FPS:.0f} s done ({time.perf_counter() - c:.0f} s)', flush=True)
    x = acc / wsum[:, None]
    for i in range(x.shape[1]):
        x[:, i] = savgol_filter(x[:, i], 5, 2)
    assert np.isfinite(x).all()
    np.savez(out, right=x[:, :51], left=x[:, 51:], fps=FPS)
    print(f'wrote {out}: {n_total} frames ({n_total / FPS:.1f} s) in {time.perf_counter() - c:.0f} s, ddim steps {steps}, '
          f'peak VRAM {torch.cuda.max_memory_allocated() / 2 ** 30:.2f} GB')
    for nm, h in (('right', x[:, :51]), ('left', x[:, 51:])):
        print(f'  {nm}: position range {np.ptp(h[:, :3], 0).round(3)}, mean {h[:, :3].mean(0).round(3)}; pose abs mean {np.abs(h[:, 3:]).mean():.3f} rad')


if __name__ == '__main__':
    main(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 100)
