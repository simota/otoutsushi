# Third-party components

Otoutsushi uses the following upstream projects. Resolved JavaScript and Rust versions are recorded in `package-lock.json` and `src-tauri/Cargo.lock`; the tested Python environment is recorded in `requirements-macos-arm64.lock`.

| Component | Role | Upstream |
|---|---|---|
| Basic Pitch 0.4.0 | ONNX note transcription | https://github.com/spotify/basic-pitch (Apache-2.0) |
| Demucs 4.0.1 / htdemucs_6s | Source separation | https://github.com/facebookresearch/demucs (MIT) |
| alphaTab 1.8 | Standard notation and tablature | https://github.com/CoderLine/alphaTab (MPL-2.0) |
| Bravura | Music font | `public/font/Bravura-OFL.txt` (SIL Open Font License) |
| Tauri 2 | Desktop shell | https://github.com/tauri-apps/tauri (MIT / Apache-2.0) |
| React 19 | User interface | https://github.com/facebook/react (MIT) |
| PyTorch / torchaudio 2.10.0 | Separation and guitar inference | https://github.com/pytorch/pytorch |
| piano-transcription-inference 0.0.5 | GAPS architecture and onset/offset decoder | https://github.com/qiuqiangkong/piano_transcription_inference (MIT declared in package metadata) |
| torchlibrosa 0.1.0 | GAPS spectrogram features | https://github.com/qiuqiangkong/torchlibrosa (MIT) |
| matplotlib 3.9.2 | Transitive import of piano-transcription-inference | https://matplotlib.org/stable/project/license.html |
| ONNX Runtime | Note model inference | https://github.com/microsoft/onnxruntime (MIT) |
| librosa 0.11 | Audio features | https://github.com/librosa/librosa (ISC) |
| Numba 0.67 | Compiles librosa's kernels and the chord estimate's sliding median | https://github.com/numba/numba (BSD-2-Clause) |
| Whisper (openai-whisper 20250625, `small` weights) | Lyrics recognition | https://github.com/openai/whisper (MIT, code and weights) |
| tiktoken 0.14 | Whisper tokenizer | https://github.com/openai/tiktoken (MIT) |
| FFmpeg | Audio decoding | https://ffmpeg.org/ |

The local app bundles the FFmpeg executable found on the build machine (the tested Homebrew build reports GPL configuration). The exact codec and library configuration is available by running the bundled `worker/_internal/ffmpeg -version`. This repository does not provide a signed public distribution or a source archive for its bundled third-party binaries. Preserve upstream licenses and prepare corresponding distribution materials before redistributing a build.

The pinned Demucs weight is downloaded from the upstream Meta host:

- File: `5c90dfd2-34c22ccb.th`
- SHA-256: `34c22ccb381c6f9fdbf324f04e1e2fe21aaaf293f5ded163a162697ff9a02ddd`

The optional guitar transcription weight is the GAPS paper checkpoint published by
Xavier Riley at https://huggingface.co/xavriley/midi-transcription-models (model card:
MIT). It is downloaded on request, is not bundled, and is checked before restricted
PyTorch loading. Paper: https://arxiv.org/abs/2408.08653. The application uses the
architecture and decoder from Qiuqiang Kong's `piano-transcription-inference` package;
it does not call that package's automatic downloader or unrestricted checkpoint loader.

- Revision: `b7bec65`
- File: `guitar-gaps-paper-version-12200_iterations.pth`
- SHA-256: `94a7c936ec9fde83686d29007dc256274384e832739cadece39e92cee3b69a7e`
- Published inference defaults: 16 kHz, 100 frames/s, onset 0.3, offset 0.3, frame 0.1.

The Whisper `small` weight is downloaded on request from the upstream OpenAI host and is not bundled:

- File: `whisper-small.pt` (upstream `small.pt`)
- SHA-256: `9ecf779972d90ba49c06d968637d720dd632c55bbf19d441fb42bf17a411e794`

The lead/backing vocal split downloads, on request, the Ultimate Vocal Remover karaoke weight `UVR_MDXNET_KARA_2.onnx` from the community model repository (https://github.com/TRvlvr/model_repo, release `all_public_uvr_models`). No license for this weight could be confirmed: it is used for personal use only, is not bundled, and must not be redistributed until its terms are established. Inference settings follow UVR's published model data (https://github.com/TRvlvr/application_data).

- SHA-256: `bf32e15105a09c0f7dddd2b67346146334d6f3ecb399ed7638eba2ab07cbf5f4`

Higher-quality separation downloads, on request, the BS-RoFormer SW weight `BS-Roformer-SW.ckpt` from the python-audio-separator release `model-configs` (https://github.com/nomadkaraoke/python-audio-separator/releases/tag/model-configs). The weight's author, training data and license could not be confirmed; its origin is a community upload (jarredou/BS-ROFO-SW-Fixed on Hugging Face, no longer publicly readable). It is used for personal use only, is not bundled, and must not be redistributed until its terms are established. The model settings follow the `BS-Roformer-SW.yaml` published beside it.

- SHA-256: `24e7d35ee9c64415673d3fd33e06a67cac2c103c5df6267ba1576459c775916e`

The BS-RoFormer model code in `otoutsushi/vendor/bs_roformer/` is copied from ZFTurbo/Music-Source-Separation-Training (MIT License, Copyright (c) 2024 Roman Solovyev (ZFTurbo); `bs_roformer.py` at commit `e491b540cac3a91ba0d438984adab3cdcaf527e6`, `attend.py` at `733d21684b83c0f9328517cf3ffe63d8188f0db4`), which builds on lucidrains/BS-RoFormer (MIT License, Copyright (c) 2023 Phil Wang). Both license texts are in `otoutsushi/vendor/bs_roformer/LICENSE`. Runtime type checks were removed; the code is otherwise unchanged. It uses rotary-embedding-torch 0.9.1 (MIT License, Copyright (c) 2021 Phil Wang).

Evaluation used the [GuitarSet](https://zenodo.org/records/3371780), [Guitar-TECHS](https://zenodo.org/records/14963133) (CC BY 4.0) and [BabySlakh](https://zenodo.org/records/4603870) (CC BY 4.0) datasets. Dataset audio and annotations are kept in the ignored `.runtime/` directory and are not bundled with the app. Synthetic test audio is generated by the scripts in this repository.
