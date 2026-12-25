# RxHandBD-ML Engine Integration Guide

`rxhandbd-engine` packages the 5-model handwritten medicine OCR ensemble, Bangladesh DGDA/MedEx + NIH/FDA medicine verifier, and optional Gemini full-prescription reader into a single conflict-free package (`rxhandbd`) with zero `src/` namespace collisions.

---

## Option 1: Add to Any Python Project (Recommended)

Install in editable mode into your target project's virtual environment (or copy the `rxhandbd/` folder + `checkpoints/` + `data/bd_medicines.sqlite` into your project):

```powershell
pip install -e "C:\Users\HP\OneDrive\Desktop\model 2.0"
```

### Quick Start

```python
from rxhandbd import RxEngine

# Load once at startup (5-model ensemble + 4-gram LM + BD SQLite medicine catalog)
engine = RxEngine()

# 1. Read a cropped handwritten medicine word (accepts file path, PIL Image, bytes, or base64)
res = engine.read_word("crop.jpg", verify=True, use_lexicon=False)
print(res["prediction"])
print(res["verification"]["status"], res["verification"].get("generic"))

# 2. Verify any medicine name directly
v = engine.verify_medicine("Napa 500")
print(v["brand"], v["generic"])

# 3. Inject your own pharmacy / hospital catalog at runtime
engine.set_lexicon(["CustomBrandA", "CustomBrandB"], replace=False)

# 4. Optional: Read a full prescription photo via Gemini Vision + verify extracted medicines
full = engine.read_prescription("full_rx.jpg", api_key="YOUR_GEMINI_KEY")
print(full["data"]["medications"])
```

### Lightweight Modes & Custom Paths

```python
from pathlib import Path
from rxhandbd import EngineConfig, RxEngine

# Verifier-only mode (fast startup, no PyTorch model loading)
verifier_only = RxEngine(load_ocr=False, load_verifier=True, enable_remote_apis=False)

# Custom checkpoints / database paths (or set RXHANDBD_HOME env var)
cfg = EngineConfig(
    checkpoints_dir=Path("/path/to/checkpoints"),
    db_path=Path("/path/to/bd_medicines.sqlite"),
    enable_remote_apis=True,
)
engine = RxEngine(cfg)
```

Environment variables supported automatically:
- `RXHANDBD_HOME`: Folder containing `checkpoints/` and `data/bd_medicines.sqlite`
- `RXHANDBD_CHECKPOINTS_DIR`: Direct path to `checkpoints/`
- `RXHANDBD_DB_PATH`: Direct path to `bd_medicines.sqlite`
- `GEMINI_API_KEY` (or `GOOGLE_API_KEY`): Optional key for `read_prescription()` and `explain_medicines()`

---

## Option 2: Headless REST API Microservice (React, Next.js, Node.js, Flutter, Java, C#)

Start the CORS-enabled REST server from anywhere:

```powershell
# Using installed entry point:
rxhandbd serve --host 127.0.0.1 --port 8000

# Or via Python module:
python -m rxhandbd serve --host 127.0.0.1 --port 8000
```

### Available Endpoints

- `GET /health` — Server readiness and loaded model count
- `GET /v1/info` — Ensemble weights, lexicon size, and catalog stats
- `POST /v1/read-word` — Accepts `multipart/form-data` (`file`) or JSON (`{"image_base64": "...", "use_lexicon": false, "verify": true}`)
- `POST /v1/verify-medicine` — JSON `{"query": "Napa 500", "use_remote_apis": true}`
- `POST /v1/verify-medicines` — JSON `{"queries": ["Napa", "Seclo 20"]}`
- `POST /v1/read-prescription` — Accepts `multipart/form-data` (`file`, `api_key`) or JSON (`{"image_base64": "...", "api_key": "..."}`)
- `POST /v1/explain-medicines` — JSON `{"medicines": ["Napa", "Seclo"], "api_key": "..."}`
- `POST /v1/lexicon` — JSON `{"words": ["MyBrand"], "replace": false}`

### Example: JavaScript / React / Node.js `fetch`

```javascript
const form = new FormData();
form.append("file", imageFile);

const res = await fetch("http://127.0.0.1:8000/v1/read-word", {
  method: "POST",
  body: form,
});
const data = await res.json();
console.log(data.prediction, data.verification);
```

---

## Option 3: CLI

```powershell
rxhandbd info
rxhandbd predict crop.jpg --lexicon
rxhandbd verify "Napa" "Seclo 20" --no-remote
rxhandbd serve --port 8000
```
