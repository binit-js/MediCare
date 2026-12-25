# RxHandBD-ML Prescription Handwriting Recognition (5-Model Multi-Resolution Ensemble)

End-to-end character-level handwritten prescription word recognizer trained locally on CPU using PyTorch on the **RxHandBD-ML** dataset.

By default, `PrescriptionRecognizer` runs a **5-model multi-resolution ensemble** (`ResCRNN`, `SEResCRNN-GRU`, `SEResCRNN-BiLSTM` at `48x224`, plus `Hybrid64CRNN-GRU` and `Hybrid64CRNN-LSTM` Transformer-Attention at `64x256`) using alignment-invariant N-best CTC beam fusion (`beam_width=25`) and a Character 4-gram Language Model (`checkpoints/lm_stats.json`).

## Project Structure

- `src/config.py`: Paths, default image dimensions, and training hyperparameters.
- `src/charset.py`: Character vocabulary (`68` characters + CTC blank = `69` classes) and label normalization.
- `src/preprocess.py`: Grayscale inversion, border stray-fragment filtering, tight ink-margin cropping, and contrast-normalized resizing.
- `src/dataset.py`: Hybrid seen/unseen validation split, `.npz` preprocessed image caching, and perspective + affine + stroke handwriting augmentations.
- `src/model.py`: `ResCRNN`, `SEResCRNN`, `Hybrid64CRNN` (`gru` / `lstm` + Positional Transformer Self-Attention), and `ModelEMA`.
- `src/decode.py`: Greedy CTC, N-best CTC prefix beam search, `fuse_nbest_hypotheses`, `CharNgramLM` (`cap_bonus=2.0`), and RapidFuzz lexicon matching.
- `src/metrics.py`: CER, WER, case-sensitive and case-insensitive word accuracy, with seen/unseen word breakdown.
- `train.py`: Training pipeline (`AdamW`, `OneCycleLR`, EMA, `--clean-casing`, `--resume`).
- `evaluate.py`: Full `Test_Set` 5-model ensemble evaluation (`outputs/test_predictions.csv`, `outputs/test_metrics.json`).
- `predict.py`: CLI and `PrescriptionRecognizer` (`predict_image()` / `predict_pil()`) for inference.

## Use as a Reusable Engine in Any Project

See [ENGINE_INTEGRATION.md](ENGINE_INTEGRATION.md) for full details. Quick summary:

```powershell
# Install into any Python project's environment
pip install -e "C:\Users\HP\OneDrive\Desktop\model 2.0"
```

```python
from rxhandbd import RxEngine

engine = RxEngine()
res = engine.read_word("crop.jpg", verify=True)
print(res["prediction"], res["verification"]["status"])
```

Or run as a standalone headless REST API for React / Node.js / Flutter / any backend:

```powershell
& "C:\Users\HP\.gemini\antigravity\scratch\rxhandbd-ml\.venv\Scripts\rxhandbd.exe" serve --port 8000
```

## Usage (Local Repo Scripts)

Use the configured Python environment (`C:\Users\HP\.gemini\antigravity\scratch\rxhandbd-ml\.venv\Scripts\python.exe`):

```powershell
# Evaluate 5-model ensemble on Test_Set
& "C:\Users\HP\.gemini\antigravity\scratch\rxhandbd-ml\.venv\Scripts\python.exe" evaluate.py

# Predict on one or more images (5-model open-vocab ensemble + Char 4-gram LM)
& "C:\Users\HP\.gemini\antigravity\scratch\rxhandbd-ml\.venv\Scripts\python.exe" predict.py "C:\Users\HP\.gemini\antigravity\scratch\rxhandbd-ml\data\RxHandBD-ML\Test_Set\P0004.jpg"

# Predict with training-lexicon rescoring enabled
& "C:\Users\HP\.gemini\antigravity\scratch\rxhandbd-ml\.venv\Scripts\python.exe" predict.py --lexicon "C:\Users\HP\.gemini\antigravity\scratch\rxhandbd-ml\data\RxHandBD-ML\Test_Set\P0004.jpg"
```
