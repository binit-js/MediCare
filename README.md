# MediCare (`RxHandBD-ML`)

![MediCare visual overview — handwritten prescription scanned by a neural network into verified digital medicine cards](docs/images/medicare-banner.jpg)

**MediCare** is an interactive handwritten prescription reader and medicine verification assistant powered by a **5-model multi-resolution PyTorch ensemble** (`RxHandBD-ML`) paired with a **53,107-product Bangladesh DGDA / MedEx medicine database**, optional NIH/FDA verification, and patient tools (vitals, document vault, and nearby healthcare directory).

---

## How It Works

![How MediCare (RxHandBD-ML) works end-to-end](docs/images/pipeline.svg)

1. **Upload / Capture** — Upload a prescription photo or draw a crop box around a single handwritten medicine word in the web UI (or send it to the REST API / CLI).
2. **Preprocess** — Converts to grayscale, removes stray border noise, applies tight ink-margin cropping, and prepares **two tensor resolutions** (`48×224` and `64×256`).
3. **5-Model Multi-Resolution Ensemble** — Runs five specialized CRNN/Transformer models in parallel on CPU:
   - `ResCRNN` (`48×224`, weight `10%`)
   - `SEResCRNN-GRU` (`48×224`, weight `20%`)
   - `SEResCRNN-BiLSTM` (`48×224`, weight `20%`)
   - `Hybrid64CRNN-GRU` + Transformer Self-Attention (`64×256`, weight `26%`)
   - `Hybrid64CRNN-LSTM` + Transformer Self-Attention (`64×256`, weight `24%`)
4. **Decode & Fuse** — Combines N-best CTC prefix beam hypotheses (`beam_width=25`) with a **Character 4-gram Language Model** and optional RapidFuzz lexicon matching.
5. **Verify & Assist** — Matches the predicted word against **53,107 BD medicine records** (`MediCare/data/bd_medicines.sqlite`) plus optional NIH/FDA lookups, alongside built-in patient tools (vitals tracker, vault, pharmacy/hospital directory, and optional Gemini full-prescription reading).

---

## Model Performance

![5-model ensemble accuracy and CER benchmark on 1,115 test images](docs/images/ensemble-accuracy.svg)

| Configuration | Word Accuracy (case-insensitive) | Word Accuracy (exact case) | CER (lower is better) |
| --- | ---: | ---: | ---: |
| Single `Hybrid64` (greedy) | 42.4% | 35.4% | 29.3% |
| 5-Model Ensemble (acoustic) | 50.4% | 41.1% | 26.9% |
| + Open-Vocab Char 4-gram LM | 51.8% | 44.0% | 25.7% |
| + Train Vocab Rescoring | **54.3%** | **45.4%** | **25.3%** |

*Numbers measured on all `1,115` `Test_Set` images from [`MediCare/outputs/test_metrics.json`](MediCare/outputs/test_metrics.json).*

---

## Quick Start

```bash
cd MediCare
pip install -r requirements.txt
python app.py
```

Then open **http://127.0.0.1:7860** in your browser.

### Other Modes

```bash
# Headless REST API (default port 8000)
python -m rxhandbd serve --host 127.0.0.1 --port 8000

# Verify a medicine name from the CLI
python -m rxhandbd verify "Napa 500" "Seclo 20" --no-remote
```

For full Python SDK and API documentation, see [`MediCare/ENGINE_INTEGRATION.md`](MediCare/ENGINE_INTEGRATION.md) and [`MediCare/README.md`](MediCare/README.md).

---

## Deployment Note

The full backend loads PyTorch, `torchvision`, 5 `.pt` model checkpoints (~92 MB total), and writes runtime user data to local SQLite (`patient_tools.sqlite`). For online hosting, deploy `MediCare/` on a container/server host (**Hugging Face Spaces**, **Render**, **Railway**, or **Fly.io**). You can optionally host the static `MediCare/web` frontend separately on Vercel.
