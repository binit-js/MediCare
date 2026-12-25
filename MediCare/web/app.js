(() => {
  const state = {
    mode: "full", // "full" (Gemini Vision) | "word" (Local RxHandBD-ML)
    hasGeminiEnvKey: false,
    activeTab: "upload",
    uploadDataUrl: null,
    croppedDataUrl: null,
    cropRect: null,
    isCropping: false,
    cropStart: null,
    uploadFilename: "",
    selectedSample: null,
    samples: [],
    history: [],
    isPredicting: false,
    pendingPredict: false,
    latestRequestId: 0,
    lastWordQuery: "",
    lastFullRxResp: null,
    drawTimer: null,
    gtTimer: null,
    strokes: [],
    currentStroke: null,
  };

  // Elements
  const serverStatus = document.getElementById("serverStatus");
  const tabBtns = document.querySelectorAll(".tab-btn");
  const tabPanes = {
    upload: document.getElementById("tab-upload"),
    draw: document.getElementById("tab-draw"),
    samples: document.getElementById("tab-samples"),
  };

  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("fileInput");
  const cameraCaptureInput = document.getElementById("cameraCaptureInput");
  const browseBtn = document.getElementById("browseBtn");
  const cameraBtn = document.getElementById("cameraBtn");
  const cameraRetakeBtn = document.getElementById("cameraRetakeBtn");
  const cameraStage = document.getElementById("cameraStage");
  const cameraVideo = document.getElementById("cameraVideo");
  const capturePhotoBtn = document.getElementById("capturePhotoBtn");
  const switchCameraBtn = document.getElementById("switchCameraBtn");
  const closeCameraBtn = document.getElementById("closeCameraBtn");
  const dropzoneEmpty = document.getElementById("dropzoneEmpty");
  const dropzonePreview = document.getElementById("dropzonePreview");
  const uploadPreviewImg = document.getElementById("uploadPreviewImg");
  const cropStage = document.getElementById("cropStage");
  const cropBox = document.getElementById("cropBox");
  const resetCropBtn = document.getElementById("resetCropBtn");
  const uploadFileName = document.getElementById("uploadFileName");
  const clearUploadBtn = document.getElementById("clearUploadBtn");

  const drawCanvas = document.getElementById("drawCanvas");
  const ctx = drawCanvas.getContext("2d");
  const penSize = document.getElementById("penSize");
  const penSizeVal = document.getElementById("penSizeVal");
  const undoDrawBtn = document.getElementById("undoDrawBtn");
  const clearDrawBtn = document.getElementById("clearDrawBtn");

  const sampleSearch = document.getElementById("sampleSearch");
  const randomSampleBtn = document.getElementById("randomSampleBtn");
  const samplesGrid = document.getElementById("samplesGrid");

  const modeFullBtn = document.getElementById("modeFullBtn");
  const modeWordBtn = document.getElementById("modeWordBtn");
  const geminiControls = document.getElementById("geminiControls");
  const wordControls = document.getElementById("wordControls");
  const geminiApiKey = document.getElementById("geminiApiKey");
  const envKeyHint = document.getElementById("envKeyHint");
  const toggleKeyVisBtn = document.getElementById("toggleKeyVisBtn");
  const rememberKeyToggle = document.getElementById("rememberKeyToggle");
  const geminiModelSelect = document.getElementById("geminiModelSelect");

  const groundTruthInput = document.getElementById("groundTruthInput");
  const clearGtBtn = document.getElementById("clearGtBtn");
  const autoPredictToggle = document.getElementById("autoPredictToggle");
  const autoGoogleSearchToggle = document.getElementById("autoGoogleSearchToggle");
  const verifyMedicineToggle = document.getElementById("verifyMedicineToggle");
  const autoGeminiWordSearchToggle = document.getElementById("autoGeminiWordSearchToggle");
  const useLexiconToggle = document.getElementById("useLexiconToggle");
  const lexiconScoreRow = document.getElementById("lexiconScoreRow");
  const minLexiconScore = document.getElementById("minLexiconScore");
  const minLexiconScoreVal = document.getElementById("minLexiconScoreVal");
  const beamWidthSelect = document.getElementById("beamWidthSelect");
  const predictBtn = document.getElementById("predictBtn");
  const errorBanner = document.getElementById("errorBanner");

  const timingLabel = document.getElementById("timingLabel");
  const emptyResult = document.getElementById("emptyResult");
  const fullRxResult = document.getElementById("fullRxResult");
  const rxHeroBadges = document.getElementById("rxHeroBadges");
  const copyRxBtn = document.getElementById("copyRxBtn");
  const saveFullRxVaultBtn = document.getElementById("saveFullRxVaultBtn");
  const rxRawText = document.getElementById("rxRawText");
  const rxMedsSection = document.getElementById("rxMedsSection");
  const searchAllRxUsesBtn = document.getElementById("searchAllRxUsesBtn");
  const rxMedsList = document.getElementById("rxMedsList");
  const rxGoogleSources = document.getElementById("rxGoogleSources");
  const rxDetailsGrid = document.getElementById("rxDetailsGrid");
  const rxAdviceSection = document.getElementById("rxAdviceSection");
  const rxAdviceList = document.getElementById("rxAdviceList");
  const rxUnclearBanner = document.getElementById("rxUnclearBanner");

  const resultContent = document.getElementById("resultContent");
  const pageWarning = document.getElementById("pageWarning");
  const heroBadges = document.getElementById("heroBadges");
  const finalPrediction = document.getElementById("finalPrediction");
  const copyPredBtn = document.getElementById("copyPredBtn");
  const explorePredBtn = document.getElementById("explorePredBtn");
  const saveWordVaultBtn = document.getElementById("saveWordVaultBtn");
  const checkCard = document.getElementById("checkCard");
  const checkStatus = document.getElementById("checkStatus");
  const checkMetrics = document.getElementById("checkMetrics");
  const verifyCard = document.getElementById("verifyCard");
  const verifyBadge = document.getElementById("verifyBadge");
  const verifyConfidence = document.getElementById("verifyConfidence");
  const verifySources = document.getElementById("verifySources");
  const verifyBody = document.getElementById("verifyBody");
  const geminiWordBox = document.getElementById("geminiWordBox");
  const verifyLinks = document.getElementById("verifyLinks");
  const geminiSearchWordBtn = document.getElementById("geminiSearchWordBtn");
  const resultInputImg = document.getElementById("resultInputImg");
  const resultPrepImg = document.getElementById("resultPrepImg");
  const origDims = document.getElementById("origDims");
  const prepDims = document.getElementById("prepDims");
  const stageOpenVocab = document.getElementById("stageOpenVocab");
  const stageBeam = document.getElementById("stageBeam");
  const stageGreedy = document.getElementById("stageGreedy");
  const stageLexicon = document.getElementById("stageLexicon");
  const candidatesList = document.getElementById("candidatesList");
  const historyList = document.getElementById("historyList");
  const clearHistoryBtn = document.getElementById("clearHistoryBtn");

  function hasReadyInput() {
    if (state.activeTab === "upload") return Boolean(state.uploadDataUrl);
    if (state.activeTab === "draw") return state.strokes.length > 0;
    if (state.activeTab === "samples") return Boolean(state.selectedSample);
    return false;
  }

  function switchMode(newMode) {
    state.mode = newMode === "word" ? "word" : "full";
    modeFullBtn.classList.toggle("active", state.mode === "full");
    modeWordBtn.classList.toggle("active", state.mode === "word");
    geminiControls.classList.toggle("hidden", state.mode !== "full");
    wordControls.classList.toggle("hidden", state.mode !== "word");
    predictBtn.querySelector(".btn-label").textContent =
      state.mode === "full" ? "Analyze Prescription" : "Recognize Medicine";
  }

  modeFullBtn.addEventListener("click", () => {
    switchMode("full");
    triggerAutoPredict();
  });
  modeWordBtn.addEventListener("click", () => {
    switchMode("word");
    triggerAutoPredict();
  });

  toggleKeyVisBtn.addEventListener("click", () => {
    const isHidden = geminiApiKey.type === "password";
    geminiApiKey.type = isHidden ? "text" : "password";
    toggleKeyVisBtn.textContent = isHidden ? "Hide" : "Show";
  });

  const STORAGE_KEY = "rxhandbd_gemini_key";
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved) {
      geminiApiKey.value = saved;
      rememberKeyToggle.checked = true;
    }
  } catch {
    // ignore storage restrictions
  }

  function syncStoredKey() {
    try {
      if (rememberKeyToggle.checked && geminiApiKey.value.trim()) {
        localStorage.setItem(STORAGE_KEY, geminiApiKey.value.trim());
      } else if (!rememberKeyToggle.checked) {
        localStorage.removeItem(STORAGE_KEY);
      }
    } catch {
      // ignore
    }
  }

  geminiApiKey.addEventListener("input", syncStoredKey);
  rememberKeyToggle.addEventListener("change", syncStoredKey);

  function triggerAutoPredict() {
    if (!autoPredictToggle || !autoPredictToggle.checked || !hasReadyInput()) return;
    runPrediction();
  }

  function scheduleDrawPredict() {
    clearTimeout(state.drawTimer);
    if (!autoPredictToggle || !autoPredictToggle.checked || state.strokes.length === 0) return;
    timingLabel.textContent = "Waiting for stroke...";
    state.drawTimer = setTimeout(() => {
      runPrediction();
    }, 650);
  }

  // --- Tabs ---
  function switchTab(name) {
    if (name !== "upload") stopCamera();
    state.activeTab = name;
    tabBtns.forEach((btn) => {
      const active = btn.dataset.tab === name;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    Object.entries(tabPanes).forEach(([key, pane]) => {
      pane.classList.toggle("active", key === name);
    });
  }

  tabBtns.forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // --- Upload / Paste ---
  function setUploadedFile(file) {
    if (!file || !file.type.startsWith("image/")) {
      showError("Please select a valid image file (PNG, JPG, BMP, WEBP).");
      return;
    }
    hideError();
    const reader = new FileReader();
    reader.onload = () => {
      state.uploadDataUrl = reader.result;
      state.croppedDataUrl = null;
      state.cropRect = null;
      cropBox.classList.add("hidden");
      resetCropBtn.classList.add("hidden");
      state.uploadFilename = file.name || "pasted-image.png";
      uploadPreviewImg.src = state.uploadDataUrl;
      uploadFileName.textContent = state.uploadFilename;
      dropzoneEmpty.classList.add("hidden");
      dropzonePreview.classList.remove("hidden");
      switchTab("upload");
      triggerAutoPredict();
    };
    reader.readAsDataURL(file);
  }

  browseBtn.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", (e) => {
    if (e.target.files && e.target.files[0]) {
      setUploadedFile(e.target.files[0]);
    }
  });

  // --- Camera Capture ---
  let cameraStream = null;
  let cameraFacing = "environment";

  function stopCamera() {
    if (cameraStream) {
      cameraStream.getTracks().forEach((t) => t.stop());
      cameraStream = null;
    }
    if (cameraVideo) cameraVideo.srcObject = null;
    if (cameraStage) cameraStage.classList.add("hidden");
    if (!state.uploadDataUrl && dropzoneEmpty) {
      dropzoneEmpty.classList.remove("hidden");
    } else if (state.uploadDataUrl && dropzonePreview) {
      dropzonePreview.classList.remove("hidden");
    }
  }

  async function startCamera() {
    hideError();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      if (cameraCaptureInput) cameraCaptureInput.click();
      return;
    }
    stopCamera();
    try {
      cameraStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: cameraFacing } },
        audio: false,
      });
      if (cameraVideo) cameraVideo.srcObject = cameraStream;
      if (dropzoneEmpty) dropzoneEmpty.classList.add("hidden");
      if (dropzonePreview) dropzonePreview.classList.add("hidden");
      if (cameraStage) cameraStage.classList.remove("hidden");
    } catch (err) {
      if (cameraCaptureInput && err && err.name === "NotFoundError") {
        cameraCaptureInput.click();
        return;
      }
      showError(
        "Camera access was unavailable or denied. Allow camera permission or upload an image file."
      );
      stopCamera();
    }
  }

  if (cameraBtn) cameraBtn.addEventListener("click", startCamera);
  if (cameraRetakeBtn) cameraRetakeBtn.addEventListener("click", startCamera);
  if (closeCameraBtn) closeCameraBtn.addEventListener("click", stopCamera);

  if (switchCameraBtn) {
    switchCameraBtn.addEventListener("click", () => {
      cameraFacing = cameraFacing === "environment" ? "user" : "environment";
      startCamera();
    });
  }

  if (capturePhotoBtn) {
    capturePhotoBtn.addEventListener("click", () => {
      if (!cameraVideo || !cameraVideo.videoWidth || !cameraVideo.videoHeight) {
        showError("Camera is still initializing. Please wait a moment and try again.");
        return;
      }
      const snapCanvas = document.createElement("canvas");
      snapCanvas.width = cameraVideo.videoWidth;
      snapCanvas.height = cameraVideo.videoHeight;
      const snapCtx = snapCanvas.getContext("2d");
      snapCtx.drawImage(cameraVideo, 0, 0, snapCanvas.width, snapCanvas.height);
      snapCanvas.toBlob(
        (blob) => {
          stopCamera();
          if (!blob) {
            showError("Failed to capture photo from camera.");
            return;
          }
          const file = new File([blob], `camera-rx-${Date.now()}.jpg`, {
            type: "image/jpeg",
          });
          setUploadedFile(file);
        },
        "image/jpeg",
        0.92
      );
    });
  }

  if (cameraCaptureInput) {
    cameraCaptureInput.addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) {
        setUploadedFile(e.target.files[0]);
      }
    });
  }

  clearUploadBtn.addEventListener("click", () => {
    state.uploadDataUrl = null;
    state.croppedDataUrl = null;
    state.cropRect = null;
    cropBox.classList.add("hidden");
    resetCropBtn.classList.add("hidden");
    state.uploadFilename = "";
    fileInput.value = "";
    dropzoneEmpty.classList.remove("hidden");
    dropzonePreview.classList.add("hidden");
  });

  function clearCropSelection(runAfter = false) {
    state.croppedDataUrl = null;
    state.cropRect = null;
    cropBox.classList.add("hidden");
    resetCropBtn.classList.add("hidden");
    if (runAfter) triggerAutoPredict();
  }

  resetCropBtn.addEventListener("click", () => clearCropSelection(true));

  function stageRelativePoint(evt) {
    const rect = uploadPreviewImg.getBoundingClientRect();
    const x = Math.max(0, Math.min(rect.width, evt.clientX - rect.left));
    const y = Math.max(0, Math.min(rect.height, evt.clientY - rect.top));
    return { x, y, w: rect.width, h: rect.height };
  }

  cropStage.addEventListener("pointerdown", (e) => {
    if (!state.uploadDataUrl) return;
    e.preventDefault();
    cropStage.setPointerCapture(e.pointerId);
    state.isCropping = true;
    state.cropStart = stageRelativePoint(e);
    cropBox.style.left = `${state.cropStart.x}px`;
    cropBox.style.top = `${state.cropStart.y}px`;
    cropBox.style.width = "0px";
    cropBox.style.height = "0px";
    cropBox.classList.remove("hidden");
  });

  cropStage.addEventListener("pointermove", (e) => {
    if (!state.isCropping || !state.cropStart) return;
    const cur = stageRelativePoint(e);
    const left = Math.min(state.cropStart.x, cur.x);
    const top = Math.min(state.cropStart.y, cur.y);
    const width = Math.abs(cur.x - state.cropStart.x);
    const height = Math.abs(cur.y - state.cropStart.y);
    cropBox.style.left = `${left}px`;
    cropBox.style.top = `${top}px`;
    cropBox.style.width = `${width}px`;
    cropBox.style.height = `${height}px`;
    state.cropRect = { left, top, width, height, stageW: cur.w, stageH: cur.h };
  });

  function finishCrop() {
    if (!state.isCropping) return;
    state.isCropping = false;
    const r = state.cropRect;
    if (!r || r.width < 12 || r.height < 10 || !uploadPreviewImg.naturalWidth) {
      clearCropSelection(false);
      return;
    }
    const scaleX = uploadPreviewImg.naturalWidth / r.stageW;
    const scaleY = uploadPreviewImg.naturalHeight / r.stageH;
    const sx = Math.round(r.left * scaleX);
    const sy = Math.round(r.top * scaleY);
    const sw = Math.max(8, Math.round(r.width * scaleX));
    const sh = Math.max(8, Math.round(r.height * scaleY));

    const off = document.createElement("canvas");
    off.width = sw;
    off.height = sh;
    off.getContext("2d").drawImage(uploadPreviewImg, sx, sy, sw, sh, 0, 0, sw, sh);
    state.croppedDataUrl = off.toDataURL("image/png");
    resetCropBtn.classList.remove("hidden");
    triggerAutoPredict();
  }

  cropStage.addEventListener("pointerup", finishCrop);
  cropStage.addEventListener("pointercancel", finishCrop);

  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => {
    dropzone.classList.remove("dragover");
  });
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      setUploadedFile(e.dataTransfer.files[0]);
    }
  });

  window.addEventListener("paste", (e) => {
    const items = e.clipboardData && e.clipboardData.items;
    if (!items) return;
    for (const item of items) {
      if (item.type.startsWith("image/")) {
        const file = item.getAsFile();
        if (file) {
          setUploadedFile(file);
          break;
        }
      }
    }
  });

  // --- Drawing Canvas ---
  function redrawCanvas() {
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, drawCanvas.width, drawCanvas.height);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.strokeStyle = "#111827";

    const allStrokes = state.currentStroke
      ? [...state.strokes, state.currentStroke]
      : state.strokes;

    for (const stroke of allStrokes) {
      if (stroke.points.length === 0) continue;
      ctx.lineWidth = stroke.size;
      ctx.beginPath();
      ctx.moveTo(stroke.points[0].x, stroke.points[0].y);
      if (stroke.points.length === 1) {
        ctx.lineTo(stroke.points[0].x + 0.1, stroke.points[0].y + 0.1);
      } else {
        for (let i = 1; i < stroke.points.length; i++) {
          ctx.lineTo(stroke.points[i].x, stroke.points[i].y);
        }
      }
      ctx.stroke();
    }
  }

  function canvasPoint(evt) {
    const rect = drawCanvas.getBoundingClientRect();
    const scaleX = drawCanvas.width / rect.width;
    const scaleY = drawCanvas.height / rect.height;
    return {
      x: (evt.clientX - rect.left) * scaleX,
      y: (evt.clientY - rect.top) * scaleY,
    };
  }

  drawCanvas.addEventListener("pointerdown", (e) => {
    clearTimeout(state.drawTimer);
    drawCanvas.setPointerCapture(e.pointerId);
    state.currentStroke = {
      size: Number(penSize.value),
      points: [canvasPoint(e)],
    };
    redrawCanvas();
  });

  drawCanvas.addEventListener("pointermove", (e) => {
    if (!state.currentStroke) return;
    state.currentStroke.points.push(canvasPoint(e));
    redrawCanvas();
  });

  function endStroke() {
    if (!state.currentStroke) return;
    state.strokes.push(state.currentStroke);
    state.currentStroke = null;
    redrawCanvas();
    scheduleDrawPredict();
  }

  drawCanvas.addEventListener("pointerup", endStroke);
  drawCanvas.addEventListener("pointercancel", endStroke);

  penSize.addEventListener("input", () => {
    penSizeVal.textContent = `${penSize.value}px`;
  });

  undoDrawBtn.addEventListener("click", () => {
    state.strokes.pop();
    redrawCanvas();
    if (state.strokes.length > 0) {
      scheduleDrawPredict();
    } else {
      clearTimeout(state.drawTimer);
    }
  });

  clearDrawBtn.addEventListener("click", () => {
    clearTimeout(state.drawTimer);
    state.strokes = [];
    state.currentStroke = null;
    redrawCanvas();
  });

  redrawCanvas();

  // --- Samples Picker ---
  function renderSamples(samples) {
    if (!samples.length) {
      samplesGrid.innerHTML = '<div class="empty-note">No matching test samples found.</div>';
      return;
    }
    samplesGrid.innerHTML = "";
    for (const s of samples) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sample-card";
      if (state.selectedSample && state.selectedSample.name === s.name) {
        btn.classList.add("selected");
      }

      const img = document.createElement("img");
      img.loading = "lazy";
      img.src = `/api/sample?name=${encodeURIComponent(s.name)}`;
      img.alt = s.name;

      const meta = document.createElement("div");
      meta.className = "sample-meta";
      const nameSpan = document.createElement("span");
      nameSpan.className = "sample-name";
      nameSpan.textContent = s.name.replace(/\.jpg$/i, "");

      const gtSpan = document.createElement("span");
      gtSpan.className = "sample-gt";
      gtSpan.textContent = s.ground_truth || "";
      gtSpan.title = s.ground_truth || "";

      meta.appendChild(nameSpan);
      meta.appendChild(gtSpan);
      btn.appendChild(img);
      btn.appendChild(meta);

      btn.addEventListener("click", () => {
        state.selectedSample = s;
        if (s.ground_truth) {
          groundTruthInput.value = s.ground_truth;
        }
        if (state.mode !== "word") {
          switchMode("word");
        }
        renderSamples(samples);
        runPrediction();
      });

      samplesGrid.appendChild(btn);
    }
  }

  let searchTimer = null;
  sampleSearch.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => {
      const q = sampleSearch.value.trim();
      const resp = await fetch(`/api/samples?q=${encodeURIComponent(q)}&limit=60`);
      const data = await resp.json();
      renderSamples(data.samples || []);
    }, 180);
  });

  randomSampleBtn.addEventListener("click", () => {
    if (!state.samples.length) return;
    const pick = state.samples[Math.floor(Math.random() * state.samples.length)];
    state.selectedSample = pick;
    if (pick.ground_truth) {
      groundTruthInput.value = pick.ground_truth;
    }
    if (state.mode !== "word") {
      switchMode("word");
    }
    renderSamples(state.samples);
    runPrediction();
  });

  // --- Controls ---
  function syncLexiconSliderState() {
    lexiconScoreRow.classList.toggle("disabled", !useLexiconToggle.checked);
  }
  if (verifyMedicineToggle) {
    verifyMedicineToggle.addEventListener("change", () => {
      triggerAutoPredict();
    });
  }
  useLexiconToggle.addEventListener("change", () => {
    syncLexiconSliderState();
    triggerAutoPredict();
  });
  minLexiconScore.addEventListener("input", () => {
    minLexiconScoreVal.textContent = minLexiconScore.value;
  });
  minLexiconScore.addEventListener("change", () => {
    triggerAutoPredict();
  });
  beamWidthSelect.addEventListener("change", () => {
    triggerAutoPredict();
  });
  groundTruthInput.addEventListener("input", () => {
    clearTimeout(state.gtTimer);
    state.gtTimer = setTimeout(() => {
      triggerAutoPredict();
    }, 300);
  });
  clearGtBtn.addEventListener("click", () => {
    groundTruthInput.value = "";
    triggerAutoPredict();
  });
  syncLexiconSliderState();

  function showError(msg) {
    errorBanner.textContent = msg;
    errorBanner.classList.remove("hidden");
  }

  function hideError() {
    errorBanner.classList.add("hidden");
  }

  // --- Prediction ---
  async function runPrediction() {
    if (state.isPredicting) {
      state.pendingPredict = true;
      return;
    }
    hideError();

    const isFullMode = state.mode === "full";
    const body = isFullMode
      ? {
          api_key: geminiApiKey.value.trim(),
          gemini_model: geminiModelSelect.value,
          verify_medicines: true,
        }
      : {
          beam_width: Number(beamWidthSelect.value),
          use_lexicon: useLexiconToggle.checked,
          min_lexicon_score: Number(minLexiconScore.value),
          ground_truth: groundTruthInput.value.trim(),
          verify_medicine: verifyMedicineToggle ? verifyMedicineToggle.checked : true,
        };

    let inputPreviewSrc = "";

    if (state.activeTab === "upload") {
      if (!state.uploadDataUrl) {
        showError("Upload or paste an image first.");
        return;
      }
      const activeImgUrl = state.croppedDataUrl || state.uploadDataUrl;
      body.image_base64 = activeImgUrl;
      body.filename = state.croppedDataUrl
        ? `${state.uploadFilename || "uploaded"} (crop)`
        : state.uploadFilename || "uploaded.png";
      inputPreviewSrc = activeImgUrl;
    } else if (state.activeTab === "draw") {
      if (state.strokes.length === 0) {
        showError("Draw a medicine word on the canvas first.");
        return;
      }
      const dataUrl = drawCanvas.toDataURL("image/png");
      body.image_base64 = dataUrl;
      body.filename = "canvas_drawing.png";
      inputPreviewSrc = dataUrl;
    } else if (state.activeTab === "samples") {
      if (!state.selectedSample) {
        showError("Click a test sample from the grid first.");
        return;
      }
      body.sample_name = state.selectedSample.name;
      inputPreviewSrc = `/api/sample?name=${encodeURIComponent(state.selectedSample.name)}`;
    }

    const endpoint = isFullMode ? "/api/read_prescription" : "/api/predict";
    const reqId = ++state.latestRequestId;
    state.isPredicting = true;
    state.pendingPredict = false;
    predictBtn.disabled = true;
    predictBtn.querySelector(".btn-label").textContent = isFullMode
      ? "Analyzing Prescription..."
      : "Recognizing Medicine...";
    timingLabel.textContent = isFullMode ? "Analyzing whole prescription..." : "Inferring...";

    try {
      const resp = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await resp.json();
      if (!resp.ok) {
        throw new Error(data.error || `Server error (${resp.status})`);
      }
      if (reqId === state.latestRequestId) {
        if (data.mode === "gemini_full_prescription" || data.mode === "local_full_prescription") {
          state.lastFullRxResp = data;
          renderFullRxResult(data, inputPreviewSrc);
          if (autoGoogleSearchToggle && autoGoogleSearchToggle.checked && (state.hasGeminiEnvKey || geminiApiKey.value.trim())) {
            runGeminiSearchForFullRx(data);
          }
        } else {
          renderResult(data, inputPreviewSrc);
        }
        pushHistory(data, inputPreviewSrc);
        window.dispatchEvent(new CustomEvent("rxhandbd:result", { detail: data }));
      }
    } catch (err) {
      showError(err.message || "Prediction failed.");
      timingLabel.textContent = "Error";
    } finally {
      state.isPredicting = false;
      predictBtn.disabled = false;
      predictBtn.querySelector(".btn-label").textContent =
        state.mode === "full" ? "Analyze Prescription" : "Recognize Medicine";
      if (state.pendingPredict) {
        state.pendingPredict = false;
        runPrediction();
      }
    }
  }

  predictBtn.addEventListener("click", runPrediction);
  window.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      runPrediction();
    }
  });

  function renderFullRxResult(resp, inputPreviewSrc) {
    emptyResult.classList.add("hidden");
    resultContent.classList.add("hidden");
    fullRxResult.classList.remove("hidden");

    const d = resp.data || {};
    timingLabel.textContent = `${resp.elapsed_ms} ms · ${resp.model}`;

    rxHeroBadges.innerHTML = "";
    const modelPill = document.createElement("span");
    modelPill.className = "pill pill-accent";
    modelPill.textContent = resp.model;
    rxHeroBadges.appendChild(modelPill);

    rxRawText.textContent = d.raw_transcription || "(No transcription returned)";

    // Medications
    const meds = Array.isArray(d.medications)
      ? d.medications.filter((m) => m && (m.name || m.instructions || m.dosage_or_frequency))
      : [];
    rxMedsList.innerHTML = "";
    rxGoogleSources.innerHTML = "";
    rxGoogleSources.classList.add("hidden");
    if (meds.length) {
      rxMedsSection.classList.remove("hidden");
      meds.forEach((m, idx) => {
        const card = document.createElement("div");
        card.className = "rx-med-card";
        card.dataset.medIdx = String(idx);

        const top = document.createElement("div");
        top.className = "rx-med-top";
        const nameEl = document.createElement("span");
        nameEl.className = "rx-med-name";
        nameEl.textContent = [m.name, m.strength_or_form].filter(Boolean).join(" · ") || "Unnamed item";
        top.appendChild(nameEl);

        if (m.verification && m.verification.status && m.verification.status !== "not_applicable") {
          const v = m.verification;
          const vPill = document.createElement("span");
          if (v.status === "verified") {
            vPill.className = "pill pill-ok";
            vPill.textContent = `✓ Verified (${v.confidence}%)`;
          } else if (v.status === "fuzzy_match") {
            vPill.className = "pill pill-warn";
            const matchedLabel = (v.brand && v.brand.name) || (v.generic && v.generic.name) || "Match";
            vPill.textContent = `~ ${matchedLabel} (${v.confidence}%)`;
          } else {
            vPill.className = "pill pill-bad";
            vPill.textContent = "? Unverified";
          }
          top.appendChild(vPill);
        } else if (m.rxhand_vocab_match) {
          const vPill = document.createElement("span");
          vPill.className = "pill pill-ok";
          vPill.textContent = `RxHandBD: ${m.rxhand_vocab_match} (${m.rxhand_vocab_score}%)`;
          top.appendChild(vPill);
        }

        const meta = document.createElement("div");
        meta.className = "rx-med-meta";
        meta.textContent = [m.dosage_or_frequency, m.duration, m.instructions]
          .filter(Boolean)
          .join(" · ") || "No extra dosage text";

        card.appendChild(top);
        card.appendChild(meta);

        // Prefer plain-English simple uses from Gemini first, falling back to openFDA / BD notes
        const v = m.verification;
        const clin = (v && v.clinical) || {};
        const directUses = m.used_for || clin.indications || clin.safety_note || "";
        if (directUses) {
          const usesBox = document.createElement("div");
          usesBox.className = "rx-med-uses";
          const uStrong = document.createElement("strong");
          uStrong.textContent = "Uses: ";
          usesBox.appendChild(uStrong);
          usesBox.appendChild(document.createTextNode(directUses));
          card.appendChild(usesBox);
        } else if (m.generic_name) {
          const genBox = document.createElement("div");
          genBox.className = "rx-med-uses";
          const gStrong = document.createElement("strong");
          gStrong.textContent = "Generic: ";
          genBox.appendChild(gStrong);
          genBox.appendChild(document.createTextNode(m.generic_name));
          card.appendChild(genBox);
        }

        if (v && (v.status === "verified" || v.status === "fuzzy_match")) {
          const vBox = document.createElement("div");
          vBox.className = "rx-med-verify";

          const line = document.createElement("div");
          line.className = "rx-med-verify-line";
          const gen = (v.generic && v.generic.name) || m.generic_name || "";
          const cls = (v.generic && Array.isArray(v.generic.drug_class) && v.generic.drug_class[0]) || "";
          const rxcui = (v.generic && v.generic.rxcui) || "";
          const b = v.brand;

          const summaryParts = [];
          if (gen) summaryParts.push(`Generic: ${gen}`);
          if (cls) summaryParts.push(`Class: ${cls}`);
          if (rxcui) summaryParts.push(`RxCUI: ${rxcui}`);
          if (b) {
            const bDesc = [b.dosage_form, b.strength, b.price, b.manufacturer].filter(Boolean).join(" · ");
            if (bDesc) summaryParts.push(bDesc);
          }
          const sumSpan = document.createElement("span");
          sumSpan.textContent = summaryParts.join(" · ");
          line.appendChild(sumSpan);
          vBox.appendChild(line);

          if (clin.warnings) {
            const wEl = document.createElement("div");
            wEl.className = "rx-med-verify-clinical";
            wEl.textContent = `Warning: ${clin.warnings}`;
            vBox.appendChild(wEl);
          }

          const links = v.links || {};
          const linkEntries = [
            ["MedEx", links.medex],
            ["DailyMed", links.dailymed],
          ].filter(([, href]) => Boolean(href));
          if (linkEntries.length) {
            const lRow = document.createElement("div");
            lRow.className = "verify-links";
            linkEntries.forEach(([label, href]) => {
              const a = document.createElement("a");
              a.className = "verify-link";
              a.href = href;
              a.target = "_blank";
              a.rel = "noopener noreferrer";
              a.textContent = `${label} ↗`;
              lRow.appendChild(a);
            });
            vBox.appendChild(lRow);
          }
          card.appendChild(vBox);
        }

        const googleSlot = document.createElement("div");
        googleSlot.className = "rx-med-google-box hidden";
        googleSlot.dataset.googleSlot = String(idx);
        card.appendChild(googleSlot);

        rxMedsList.appendChild(card);
      });
    } else {
      rxMedsSection.classList.add("hidden");
    }

    // Patient & Clinical Details
    const p = d.patient_info || {};
    const c = d.clinical_notes || {};
    const pairs = [
      ["Patient", [p.name, p.age_sex].filter(Boolean).join(" ")],
      ["Date / ID", [p.date, p.id_number].filter(Boolean).join(" · ")],
      ["Clinic / Hospital", p.clinic_or_hospital],
      ["Complaints (C/o)", c.complaints],
      ["Diagnosis / Impression", c.diagnosis_or_impression],
      ["Vitals / O/E", c.vitals_or_exam],
    ].filter(([, val]) => val && String(val).trim());

    rxDetailsGrid.innerHTML = "";
    if (pairs.length) {
      rxDetailsSection.classList.remove("hidden");
      pairs.forEach(([label, val]) => {
        const box = document.createElement("div");
        box.className = "rx-detail-item";
        const l = document.createElement("span");
        l.className = "rx-detail-label";
        l.textContent = label;
        const v = document.createElement("span");
        v.className = "rx-detail-val";
        v.textContent = val;
        box.appendChild(l);
        box.appendChild(v);
        rxDetailsGrid.appendChild(box);
      });
    } else {
      rxDetailsSection.classList.add("hidden");
    }

    // Advice
    const adv = Array.isArray(d.advice) ? d.advice.filter((a) => a && String(a).trim()) : [];
    rxAdviceList.innerHTML = "";
    if (adv.length) {
      rxAdviceSection.classList.remove("hidden");
      adv.forEach((line) => {
        const li = document.createElement("li");
        li.textContent = line;
        rxAdviceList.appendChild(li);
      });
    } else {
      rxAdviceSection.classList.add("hidden");
    }

    // Unclear parts & optional cloud fallback notice
    const unclear = Array.isArray(d.unclear_parts)
      ? d.unclear_parts.filter((u) => u && String(u).trim())
      : [];
    const notices = [];
    if (resp.cloud_fallback_note) notices.push(resp.cloud_fallback_note);
    if (unclear.length) notices.push(`Unclear / uncertain parts: ${unclear.join("; ")}`);
    if (notices.length) {
      rxUnclearBanner.textContent = notices.join(" · ");
      rxUnclearBanner.classList.remove("hidden");
    } else {
      rxUnclearBanner.classList.add("hidden");
    }
  }

  copyRxBtn.addEventListener("click", async () => {
    const txt = rxRawText.textContent;
    if (!txt) return;
    try {
      await navigator.clipboard.writeText(txt);
      copyRxBtn.textContent = "Copied!";
      setTimeout(() => (copyRxBtn.textContent = "Copy Transcription"), 1200);
    } catch {
      // ignore
    }
  });

  function renderResult(data, inputPreviewSrc) {
    emptyResult.classList.add("hidden");
    fullRxResult.classList.add("hidden");
    resultContent.classList.remove("hidden");

    if (data.warning) {
      pageWarning.textContent = data.warning;
      pageWarning.classList.remove("hidden");
    } else {
      pageWarning.classList.add("hidden");
    }

    timingLabel.textContent = `${data.elapsed_ms} ms · ${data.models_used} models`;
    finalPrediction.textContent = data.prediction || "(empty)";
    state.lastWordQuery = data.prediction || "";

    heroBadges.innerHTML = "";
    const vocabPill = document.createElement("span");
    vocabPill.className = `pill ${data.in_lexicon ? "pill-ok" : "pill-neutral"}`;
    vocabPill.textContent = data.in_lexicon ? "Known Vocab Word" : "Open-Vocab Word";
    heroBadges.appendChild(vocabPill);

    if (data.lexicon_match !== undefined) {
      const lexPill = document.createElement("span");
      lexPill.className = "pill pill-accent";
      lexPill.textContent = `Lexicon: ${data.lexicon_score}%`;
      heroBadges.appendChild(lexPill);
    }

    // Ground truth check
    if (data.check) {
      checkCard.classList.remove("hidden", "match-exact", "match-ci", "match-miss");
      const c = data.check;
      if (c.exact_match) {
        checkCard.classList.add("match-exact");
        checkStatus.textContent = `✓ EXACT MATCH ("${c.ground_truth}")`;
      } else if (c.case_insensitive_match) {
        checkCard.classList.add("match-ci");
        checkStatus.textContent = `~ CASE DIFFERENCE (Expected "${c.ground_truth}")`;
      } else {
        checkCard.classList.add("match-miss");
        checkStatus.textContent = `✕ MISMATCH (Expected "${c.ground_truth}")`;
      }
      checkMetrics.innerHTML = `
        <span>Similarity: <strong>${c.similarity}%</strong></span>
        <span>CER: <strong>${(c.cer * 100).toFixed(1)}%</strong></span>
        <span>Edits: <strong>${c.edit_distance}</strong></span>
      `;
    } else {
      checkCard.classList.add("hidden");
    }

    // Medicine verification card
    renderVerificationCard(data.verification);
    if (
      autoGeminiWordSearchToggle &&
      autoGeminiWordSearchToggle.checked &&
      state.lastWordQuery &&
      (state.hasGeminiEnvKey || geminiApiKey.value.trim()) &&
      (!data.verification || data.verification.status !== "not_applicable")
    ) {
      runGeminiSearchForWord(state.lastWordQuery, data.verification);
    }

    // Visual compare
    resultInputImg.src = inputPreviewSrc;
    resultPrepImg.src = data.preprocessed_image || "";
    if (data.input_size) {
      origDims.textContent = `${data.input_size.width}×${data.input_size.height}`;
    }
    if (data.preprocessed_size) {
      prepDims.textContent = `${data.preprocessed_size.height}×${data.preprocessed_size.width}`;
    }

    // Stage breakdown
    stageOpenVocab.textContent = data.open_vocab || data.prediction || "—";
    stageBeam.textContent = data.beam || "—";
    stageGreedy.textContent = data.greedy || "—";
    stageLexicon.textContent =
      data.lexicon_match !== undefined
        ? `${data.lexicon_match} (${data.lexicon_score}%)`
        : "Disabled";

    // Top-N fused hypotheses
    const cands = data.top_candidates || [];
    candidatesList.innerHTML = "";
    if (!cands.length) {
      candidatesList.innerHTML = '<div class="empty-note">No beam candidates returned.</div>';
    } else {
      const maxScore = Math.max(...cands.map((c) => c.score));
      const minScore = Math.min(...cands.map((c) => c.score));
      const span = Math.max(0.001, maxScore - minScore);

      cands.forEach((cand, idx) => {
        const row = document.createElement("div");
        row.className = "cand-row clickable";
        row.title = "Click to verify this candidate against Medicine APIs";
        const pct = cands.length === 1 ? 100 : Math.round(((cand.score - minScore) / span) * 85 + 15);
        row.innerHTML = `
          <span class="cand-rank">#${idx + 1}</span>
          <span class="cand-text"></span>
          <div class="cand-bar-wrap"><div class="cand-bar" style="width:${pct}%"></div></div>
          <span class="cand-score">${cand.score.toFixed(2)}</span>
        `;
        row.querySelector(".cand-text").textContent = cand.text || "(blank)";
        row.addEventListener("click", async () => {
          if (!cand.text) return;
          state.lastWordQuery = cand.text;
          verifyConfidence.textContent = "Verifying...";
          try {
            const resp = await fetch("/api/verify_medicine", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ query: cand.text, use_remote_apis: true }),
            });
            const ver = await resp.json();
            if (resp.ok) {
              renderVerificationCard(ver);
              if (
                autoGeminiWordSearchToggle &&
                autoGeminiWordSearchToggle.checked &&
                (state.hasGeminiEnvKey || geminiApiKey.value.trim())
              ) {
                runGeminiSearchForWord(cand.text, ver);
              }
            }
          } catch {
            // ignore transient failure
          }
        });
        candidatesList.appendChild(row);
      });
    }
  }

  function renderVerificationCard(ver) {
    if (!ver) {
      verifyCard.classList.add("hidden");
      return;
    }
    verifyCard.classList.remove("hidden", "verify-verified", "verify-fuzzy", "verify-unverified");
    verifySources.innerHTML = "";
    verifyBody.innerHTML = "";
    verifyLinks.innerHTML = "";
    geminiWordBox.innerHTML = "";
    geminiWordBox.classList.add("hidden");
    if (geminiSearchWordBtn) {
      geminiSearchWordBtn.classList.remove("hidden");
      geminiSearchWordBtn.disabled = false;
      geminiSearchWordBtn.textContent = "Search Uses on Google (Gemini)";
    }

    const status = ver.status || "unverified";
    if (status === "verified") {
      verifyCard.classList.add("verify-verified");
      verifyBadge.textContent = "✓ Verified Medicine";
      verifyConfidence.textContent = `${ver.confidence}% match`;
    } else if (status === "fuzzy_match") {
      verifyCard.classList.add("verify-fuzzy");
      const targetName = (ver.brand && ver.brand.name) || (ver.generic && ver.generic.name) || ver.cleaned_query;
      verifyBadge.textContent = `~ Closest Medicine: ${targetName}`;
      verifyConfidence.textContent = `${ver.confidence}% similarity`;
    } else if (status === "not_applicable") {
      verifyBadge.textContent = "• Non-Medicine / Dosage Term";
      verifyConfidence.textContent = ver.cleaned_query || ver.query || "";
      const note = document.createElement("div");
      note.className = "empty-note";
      note.textContent = "Skipped medicine verification (not a medicine brand or generic name).";
      verifyBody.appendChild(note);
      if (geminiSearchWordBtn) geminiSearchWordBtn.classList.add("hidden");
      return;
    } else {
      verifyCard.classList.add("verify-unverified");
      verifyBadge.textContent = "? Unverified Medicine Name";
      verifyConfidence.textContent = ver.cleaned_query ? `Searched: "${ver.cleaned_query}"` : "";
      const note = document.createElement("div");
      note.className = "empty-note";
      note.textContent =
        "No exact match found in offline BD Catalog, RxNorm, openFDA, or PubChem. You can still search Google via Gemini below or click a beam candidate.";
      verifyBody.appendChild(note);
      return;
    }

    const clin = ver.clinical || {};
    const srcs = Array.isArray(clin.sources) ? clin.sources : [];
    srcs.forEach((s) => {
      const tag = document.createElement("span");
      tag.className = "verify-source-tag";
      tag.textContent = s;
      verifySources.appendChild(tag);
    });

    const grid = document.createElement("div");
    grid.className = "verify-grid";

    // Brand box
    if (ver.brand) {
      const b = ver.brand;
      const box = document.createElement("div");
      box.className = "verify-box";
      const lbl = document.createElement("span");
      lbl.className = "verify-box-label";
      lbl.textContent = "Bangladesh Brand";
      const main = document.createElement("span");
      main.className = "verify-box-main";
      main.textContent = [b.name, b.dosage_form, b.strength].filter(Boolean).join(" · ");
      const sub = document.createElement("span");
      sub.className = "verify-box-sub";
      sub.textContent = [b.manufacturer, b.price].filter(Boolean).join(" · ");
      box.appendChild(lbl);
      box.appendChild(main);
      if (sub.textContent) box.appendChild(sub);

      if (Array.isArray(b.variants) && b.variants.length > 1) {
        const chips = document.createElement("div");
        chips.className = "verify-chips";
        b.variants.slice(0, 4).forEach((v) => {
          const ch = document.createElement("span");
          ch.className = "verify-chip";
          ch.textContent = [v.dosage_form, v.strength, v.price].filter(Boolean).join(" ");
          chips.appendChild(ch);
        });
        box.appendChild(chips);
      }
      grid.appendChild(box);
    }

    // Generic & Class box
    if (ver.generic && ver.generic.name) {
      const g = ver.generic;
      const box = document.createElement("div");
      box.className = "verify-box";
      const lbl = document.createElement("span");
      lbl.className = "verify-box-label";
      lbl.textContent = "Generic / Active Ingredient";
      const main = document.createElement("span");
      main.className = "verify-box-main";
      main.textContent = g.name;
      const subParts = [];
      if (g.normalized_name && g.normalized_name.toLowerCase() !== g.name.toLowerCase()) {
        subParts.push(`USAN: ${g.normalized_name}`);
      }
      if (g.rxcui) subParts.push(`RxCUI: ${g.rxcui}`);
      if (g.pubchem_cid) subParts.push(`PubChem CID: ${g.pubchem_cid}`);
      const sub = document.createElement("span");
      sub.className = "verify-box-sub";
      sub.textContent = subParts.join(" · ");
      box.appendChild(lbl);
      box.appendChild(main);
      if (sub.textContent) box.appendChild(sub);

      if (Array.isArray(g.drug_class) && g.drug_class.length) {
        const chips = document.createElement("div");
        chips.className = "verify-chips";
        g.drug_class.forEach((clsName) => {
          const ch = document.createElement("span");
          ch.className = "verify-chip";
          ch.textContent = clsName;
          chips.appendChild(ch);
        });
        box.appendChild(chips);
      }
      grid.appendChild(box);
    }

    if (grid.children.length) {
      verifyBody.appendChild(grid);
    }

    if (clin.indications || clin.warnings || clin.safety_note) {
      const clinWrap = document.createElement("div");
      clinWrap.className = "verify-clinical";
      if (clin.indications) {
        const row = document.createElement("div");
        row.className = "verify-clinical-row";
        const strong = document.createElement("strong");
        strong.textContent = "Uses: ";
        row.appendChild(strong);
        row.appendChild(document.createTextNode(clin.indications));
        clinWrap.appendChild(row);
      }
      const warnMsg = clin.warnings || clin.safety_note;
      if (warnMsg) {
        const row = document.createElement("div");
        row.className = "verify-warning-row";
        const strong = document.createElement("strong");
        strong.textContent = "Safety / Warnings: ";
        row.appendChild(strong);
        row.appendChild(document.createTextNode(warnMsg));
        clinWrap.appendChild(row);
      }
      verifyBody.appendChild(clinWrap);
    }

    const links = ver.links || {};
    [
      ["MedEx BD", links.medex],
      ["DailyMed Label", links.dailymed],
      ["RxNorm JSON", links.rxnorm],
      ["PubChem", links.pubchem],
    ]
      .filter(([, href]) => Boolean(href))
      .forEach(([label, href]) => {
        const a = document.createElement("a");
        a.className = "verify-link";
        a.href = href;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = `${label} ↗`;
        verifyLinks.appendChild(a);
      });
  }

  async function callGeminiMedicineSearch(medicines) {
    const resp = await fetch("/api/gemini_medicine_search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        medicines,
        api_key: geminiApiKey ? geminiApiKey.value.trim() : "",
        gemini_model: geminiModelSelect ? geminiModelSelect.value : "gemini-3.5-flash",
      }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.error || `Google Search lookup failed (${resp.status})`);
    }
    return data;
  }

  async function runGeminiSearchForWord(word, verObj) {
    if (!word || !geminiWordBox) return;
    if (!state.hasGeminiEnvKey && !(geminiApiKey && geminiApiKey.value.trim())) {
      geminiWordBox.classList.remove("hidden");
      geminiWordBox.innerHTML = "";
      const note = document.createElement("div");
      note.className = "empty-note";
      note.textContent =
        "Paste your Gemini API Key in Full Prescription mode (or set GEMINI_API_KEY) to search Google for what this medicine is used for.";
      geminiWordBox.appendChild(note);
      return;
    }

    const queryLabel =
      verObj && verObj.generic && verObj.generic.name && verObj.brand && verObj.brand.name
        ? `${verObj.brand.name} (${verObj.generic.name})`
        : word;

    if (geminiSearchWordBtn) {
      geminiSearchWordBtn.disabled = true;
      geminiSearchWordBtn.textContent = "Searching Google...";
    }
    geminiWordBox.classList.remove("hidden");
    geminiWordBox.innerHTML = '<div class="empty-note">Searching Google via Gemini...</div>';

    try {
      const data = await callGeminiMedicineSearch([queryLabel]);
      const item = (data.results && data.results[0]) || {};
      geminiWordBox.innerHTML = "";

      const head = document.createElement("div");
      head.className = "gemini-search-head";
      const title = document.createElement("span");
      title.className = "gemini-search-title";
      title.textContent =
        data.search_mode === "google_search"
          ? "What It Is Used For · Google Search (Gemini)"
          : "What It Is Used For · Clinical DB + Gemini";
      const meta = document.createElement("span");
      meta.className = "gemini-search-meta";
      meta.textContent = `${data.model} · ${data.elapsed_ms} ms`;
      head.appendChild(title);
      head.appendChild(meta);
      geminiWordBox.appendChild(head);

      if (item.confirmed_name || item.generic_name || item.drug_class) {
        const idLine = document.createElement("div");
        const parts = [
          item.confirmed_name,
          item.generic_name ? `Generic: ${item.generic_name}` : "",
          item.drug_class ? `Class: ${item.drug_class}` : "",
        ].filter(Boolean);
        idLine.textContent = parts.join(" · ");
        idLine.style.fontWeight = "600";
        geminiWordBox.appendChild(idLine);
      }

      const usedEl = document.createElement("div");
      usedEl.textContent = item.used_for || "No usage description returned.";
      geminiWordBox.appendChild(usedEl);

      if (item.key_warnings) {
        const warnEl = document.createElement("div");
        warnEl.className = "verify-warning-row";
        const strong = document.createElement("strong");
        strong.textContent = "Precaution: ";
        warnEl.appendChild(strong);
        warnEl.appendChild(document.createTextNode(item.key_warnings));
        geminiWordBox.appendChild(warnEl);
      }

      if (Array.isArray(data.web_sources) && data.web_sources.length) {
        const linksRow = document.createElement("div");
        linksRow.className = "verify-links";
        data.web_sources.slice(0, 4).forEach((src) => {
          const a = document.createElement("a");
          a.className = "verify-link";
          a.href = src.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = `${src.title || "Source"} ↗`;
          linksRow.appendChild(a);
        });
        geminiWordBox.appendChild(linksRow);
      }
    } catch (err) {
      geminiWordBox.innerHTML = "";
      const errEl = document.createElement("div");
      errEl.className = "empty-note";
      errEl.textContent = err.message || "Google Search lookup failed.";
      geminiWordBox.appendChild(errEl);
    } finally {
      if (geminiSearchWordBtn) {
        geminiSearchWordBtn.disabled = false;
        geminiSearchWordBtn.textContent = "Search Uses on Google (Gemini)";
      }
    }
  }

  async function runGeminiSearchForFullRx(resp) {
    const meds =
      resp && resp.data && Array.isArray(resp.data.medications)
        ? resp.data.medications.filter((m) => m && (m.name || m.instructions || m.dosage_or_frequency))
        : [];
    if (!meds.length) return;

    const queries = meds.map((m) => {
      const base = [m.name, m.strength_or_form].filter(Boolean).join(" ").trim();
      const gen = m.verification && m.verification.generic && m.verification.generic.name;
      return gen ? `${base} (${gen})` : base;
    });

    if (searchAllRxUsesBtn) {
      searchAllRxUsesBtn.disabled = true;
      searchAllRxUsesBtn.textContent = "Searching Google...";
    }

    try {
      const data = await callGeminiMedicineSearch(queries);
      const results = Array.isArray(data.results) ? data.results : [];
      meds.forEach((m, idx) => {
        const slot = rxMedsList.querySelector(`[data-google-slot="${idx}"]`);
        if (!slot) return;
        const item = results[idx] || results.find((r) =>
          (r.query || "").toLowerCase().includes((m.name || "").toLowerCase())
        );
        if (!item) return;

        slot.innerHTML = "";
        slot.classList.remove("hidden");

        const usedRow = document.createElement("div");
        const uLabel = document.createElement("strong");
        uLabel.textContent = "What it's used for (Google Search): ";
        usedRow.appendChild(uLabel);
        usedRow.appendChild(document.createTextNode(item.used_for || "No summary returned."));
        slot.appendChild(usedRow);

        const extra = [
          item.generic_name ? `Generic: ${item.generic_name}` : "",
          item.drug_class ? `Class: ${item.drug_class}` : "",
          item.key_warnings ? `Precaution: ${item.key_warnings}` : "",
        ]
          .filter(Boolean)
          .join(" · ");
        if (extra) {
          const exRow = document.createElement("div");
          exRow.className = "rx-med-verify-clinical";
          exRow.textContent = extra;
          slot.appendChild(exRow);
        }
      });

      if (Array.isArray(data.web_sources) && data.web_sources.length && rxGoogleSources) {
        rxGoogleSources.innerHTML = "";
        rxGoogleSources.classList.remove("hidden");
        const lbl = document.createElement("span");
        lbl.className = "gemini-search-meta";
        lbl.textContent = `Google Sources (${data.model}):`;
        rxGoogleSources.appendChild(lbl);
        data.web_sources.slice(0, 5).forEach((src) => {
          const a = document.createElement("a");
          a.className = "verify-link";
          a.href = src.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = `${src.title || "Source"} ↗`;
          rxGoogleSources.appendChild(a);
        });
      }
    } catch (err) {
      if (rxGoogleSources) {
        rxGoogleSources.classList.remove("hidden");
        rxGoogleSources.innerHTML = "";
        const errSpan = document.createElement("span");
        errSpan.className = "empty-note";
        errSpan.textContent = `Google Search lookup error: ${err.message}`;
        rxGoogleSources.appendChild(errSpan);
      }
    } finally {
      if (searchAllRxUsesBtn) {
        searchAllRxUsesBtn.disabled = false;
        searchAllRxUsesBtn.textContent = "Search Uses on Google (Gemini)";
      }
    }
  }

  if (geminiSearchWordBtn) {
    geminiSearchWordBtn.addEventListener("click", () => {
      if (state.lastWordQuery) {
        runGeminiSearchForWord(state.lastWordQuery, null);
      }
    });
  }

  if (searchAllRxUsesBtn) {
    searchAllRxUsesBtn.addEventListener("click", () => {
      if (state.lastFullRxResp) {
        runGeminiSearchForFullRx(state.lastFullRxResp);
      }
    });
  }

  // Copy button
  copyPredBtn.addEventListener("click", async () => {
    const txt = finalPrediction.textContent;
    if (!txt || txt === "—") return;
    try {
      await navigator.clipboard.writeText(txt);
      copyPredBtn.textContent = "Copied!";
      setTimeout(() => (copyPredBtn.textContent = "Copy"), 1200);
    } catch {
      // Clipboard fallback ignored
    }
  });

  // Session History
  function pushHistory(data, inputPreviewSrc) {
    state.history.unshift({ data, inputPreviewSrc });
    if (state.history.length > 20) state.history.pop();
    renderHistory();
  }

  function renderHistory() {
    if (!state.history.length) {
      historyList.innerHTML = '<div class="empty-note">Checks run in this session will appear here.</div>';
      return;
    }
    historyList.innerHTML = "";
    state.history.forEach((entry) => {
      const { data, inputPreviewSrc } = entry;
      const item = document.createElement("div");
      item.className = "history-item";

      const left = document.createElement("div");
      left.className = "history-left";

      const img = document.createElement("img");
      img.className = "history-thumb";
      img.src = inputPreviewSrc;
      img.alt = data.image;

      const info = document.createElement("div");
      const predEl = document.createElement("div");
      predEl.className = "history-pred";
      const isFull = data.mode === "gemini_full_prescription" || data.mode === "local_full_prescription";
      predEl.textContent = isFull
        ? (data.data && data.data.raw_transcription
            ? data.data.raw_transcription.split("\n")[0].slice(0, 40)
            : "Full Prescription")
        : data.prediction || "(empty)";

      const subEl = document.createElement("div");
      subEl.className = "history-sub";
      subEl.textContent = `${data.image} · ${data.elapsed_ms} ms`;

      info.appendChild(predEl);
      info.appendChild(subEl);
      left.appendChild(img);
      left.appendChild(info);

      const badge = document.createElement("span");
      if (isFull) {
        badge.className = "pill pill-accent";
        badge.textContent = "Full Rx";
      } else if (data.check) {
        if (data.check.exact_match) {
          badge.className = "pill pill-ok";
          badge.textContent = "Match";
        } else if (data.check.case_insensitive_match) {
          badge.className = "pill pill-warn";
          badge.textContent = "Case";
        } else {
          badge.className = "pill pill-bad";
          badge.textContent = `GT: ${data.check.ground_truth}`;
        }
      } else {
        badge.className = "pill pill-neutral";
        badge.textContent = data.in_lexicon ? "Vocab" : "Open";
      }

      item.appendChild(left);
      item.appendChild(badge);
      item.addEventListener("click", () =>
        isFull ? renderFullRxResult(data, inputPreviewSrc) : renderResult(data, inputPreviewSrc)
      );
      historyList.appendChild(item);
    });
  }

  clearHistoryBtn.addEventListener("click", () => {
    state.history = [];
    renderHistory();
  });

  if (explorePredBtn) {
    explorePredBtn.addEventListener("click", () => {
      const q = (finalPrediction && finalPrediction.textContent ? finalPrediction.textContent : "").trim();
      if (!q || q === "—") return;
      window.dispatchEvent(new CustomEvent("rxhandbd:explore-medicine", { detail: { query: q } }));
    });
  }

  if (saveWordVaultBtn) {
    saveWordVaultBtn.addEventListener("click", () => {
      const med = (finalPrediction && finalPrediction.textContent ? finalPrediction.textContent : "").trim();
      if (!med || med === "—") return;
      window.dispatchEvent(
        new CustomEvent("rxhandbd:prefill-vault", {
          detail: {
            type: "prescription",
            title: `Scanned Medicine: ${med}`,
            summary: med,
          },
        })
      );
      const navBtn = document.querySelector('[data-nav-page="vault"]');
      if (navBtn) navBtn.click();
    });
  }

  if (saveFullRxVaultBtn) {
    saveFullRxVaultBtn.addEventListener("click", () => {
      const raw = (rxRawText && rxRawText.textContent ? rxRawText.textContent : "").trim();
      const firstLine = raw.split("\n").find((l) => l.trim()) || "Scanned Prescription";
      window.dispatchEvent(
        new CustomEvent("rxhandbd:prefill-vault", {
          detail: {
            type: "prescription",
            title: `Rx · ${firstLine.slice(0, 60)}`,
            summary: raw.slice(0, 1200),
          },
        })
      );
      const navBtn = document.querySelector('[data-nav-page="vault"]');
      if (navBtn) navBtn.click();
    });
  }

  // --- Bootstrap ---
  async function init() {
    try {
      const resp = await fetch("/api/info");
      const info = await resp.json();
      const bdCount = info.verifier && info.verifier.total_products
        ? info.verifier.total_products.toLocaleString()
        : "0";
      if (serverStatus) {
        serverStatus.innerHTML = `
          <span class="pill pill-ok">● Scanner Ready</span>
          <span class="pill pill-accent">${bdCount} Medicines</span>
        `;
      }
      state.hasGeminiEnvKey = Boolean(info.has_gemini_env_key);
      if (state.hasGeminiEnvKey) {
        envKeyHint.textContent = "(configured on server — ready to use)";
      }
      state.samples = info.samples || [];
      renderSamples(state.samples);
      switchMode("full");
    } catch (err) {
      if (serverStatus) {
        serverStatus.innerHTML = '<span class="pill pill-bad">Backend Offline</span>';
      }
      showError("Could not connect to backend /api/info.");
    }
  }

  init();
})();
