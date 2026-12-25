(() => {
  const PROFILE_KEY = "rxhandbd_profile_id";
  function getProfileId() {
    let pid = localStorage.getItem(PROFILE_KEY);
    if (!pid) {
      pid = "p_" + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
      localStorage.setItem(PROFILE_KEY, pid);
    }
    return pid;
  }

  let activeMetric = "bp";
  let currentEntries = [];

  const tabBtns = document.querySelectorAll(".vitals-tab-btn");
  const bpFields = document.getElementById("vitalsBpFields");
  const pulseField = document.getElementById("vitalsPulseField");
  const singleFields = document.getElementById("vitalsSingleFields");
  const singleLabel = document.getElementById("vitalSingleLabel");
  const vitalVal1 = document.getElementById("vitalVal1");
  const vitalUnitWrap = document.getElementById("vitalUnitWrap");
  const vitalUnit = document.getElementById("vitalUnit");
  const vitalSys = document.getElementById("vitalSys");
  const vitalDia = document.getElementById("vitalDia");
  const vitalPulse = document.getElementById("vitalPulse");
  const vitalContext = document.getElementById("vitalContext");
  const vitalRecordedAt = document.getElementById("vitalRecordedAt");
  const vitalNotes = document.getElementById("vitalNotes");
  const vitalsForm = document.getElementById("vitalsForm");
  const vitalsError = document.getElementById("vitalsError");
  const vitalsChart = document.getElementById("vitalsChart");
  const vitalsChartTitle = document.getElementById("vitalsChartTitle");
  const vitalsLatestSummary = document.getElementById("vitalsLatestSummary");
  const vitalsCountLabel = document.getElementById("vitalsCountLabel");
  const vitalsHistoryList = document.getElementById("vitalsHistoryList");
  const exportCsvBtn = document.getElementById("vitalsExportCsvBtn");
  const printBtn = document.getElementById("vitalsPrintBtn");
  const vitalsLiveStatus = document.getElementById("vitalsLiveStatus");
  const vitalsContextChips = document.getElementById("vitalsContextChips");
  const vitalsSaveToast = document.getElementById("vitalsSaveToast");
  const vitalsChartLegend = document.getElementById("vitalsChartLegend");
  const vitalsStatLatest = document.getElementById("vitalsStatLatest");
  const vitalsStatLatestMeta = document.getElementById("vitalsStatLatestMeta");
  const vitalsStatAvg = document.getElementById("vitalsStatAvg");
  const vitalsStatAvgMeta = document.getElementById("vitalsStatAvgMeta");
  const vitalsStatRange = document.getElementById("vitalsStatRange");
  const vitalsStatTarget = document.getElementById("vitalsStatTarget");
  let toastTimer = null;

  const METRIC_CONFIG = {
    bp: {
      title: "Blood Pressure Trend (mmHg)",
      contexts: ["Resting", "Morning", "Evening", "After Medication"],
      units: [],
      targetLabel: "Normal: <120/80 mmHg",
      band: { min: 90, max: 120, label: "Normal Systolic (90–120)" },
    },
    glucose: {
      title: "Blood Sugar Trend",
      label: "Glucose Level",
      placeholder: "105",
      contexts: ["Fasting", "After Meal (PP)", "Random", "Bedtime"],
      units: ["mg/dL", "mmol/L"],
      targetLabel: "Fasting: 70–99 mg/dL",
      band: { min: 70, max: 130, label: "Target (70–130 mg/dL)" },
    },
    temp: {
      title: "Body Temperature Trend",
      label: "Temperature",
      placeholder: "98.6",
      contexts: ["Oral", "Axillary (Armpit)", "Forehead", "Morning", "Evening"],
      units: ["°F", "°C"],
      targetLabel: "Normal: 97.0–99.0 °F",
      band: { min: 97.0, max: 99.0, label: "Normal (97–99 °F)" },
    },
    weight: {
      title: "Weight Trend (kg)",
      label: "Weight (kg)",
      placeholder: "68",
      contexts: ["Morning Fasting", "Evening", "Clinic Visit"],
      units: ["kg"],
      targetLabel: "Steady trend tracking",
      band: null,
    },
  };

  function classifyLiveReading(metric, v1, v2, unit, context) {
    if (metric === "bp") {
      if (v1 >= 180 || v2 >= 120) return { label: "Crisis · Urgent Care", cls: "badge-bad" };
      if (v1 >= 140 || v2 >= 90) return { label: "High · Stage 2", cls: "badge-bad" };
      if (v1 >= 130 || v2 >= 80) return { label: "High · Stage 1", cls: "badge-warn" };
      if (v1 >= 120 && v2 < 80) return { label: "Elevated", cls: "badge-warn" };
      if (v1 < 90 || v2 < 60) return { label: "Low BP", cls: "badge-warn" };
      return { label: "Normal BP", cls: "badge-ok" };
    }
    if (metric === "glucose") {
      const mg = unit === "mmol/L" ? v1 * 18.016 : v1;
      if (mg < 70) return { label: "Low Sugar", cls: "badge-bad" };
      const isFasting = String(context || "").toLowerCase().includes("fasting");
      if (isFasting) {
        if (mg >= 126) return { label: "High (Fasting)", cls: "badge-bad" };
        if (mg >= 100) return { label: "Borderline Fasting", cls: "badge-warn" };
        return { label: "Normal Fasting", cls: "badge-ok" };
      }
      if (mg >= 200) return { label: "High Sugar", cls: "badge-bad" };
      if (mg >= 140) return { label: "Elevated", cls: "badge-warn" };
      return { label: "Normal Range", cls: "badge-ok" };
    }
    if (metric === "temp") {
      const f = unit === "°C" ? (v1 * 9) / 5 + 32 : v1;
      if (f >= 103) return { label: "High Fever", cls: "badge-bad" };
      if (f >= 100.4) return { label: "Fever", cls: "badge-warn" };
      if (f < 95) return { label: "Low Temp", cls: "badge-warn" };
      return { label: "Normal Temp", cls: "badge-ok" };
    }
    return { label: "Ready to Log", cls: "badge-neutral" };
  }

  function updateLiveStatus() {
    if (!vitalsLiveStatus) return;
    let status = null;
    if (activeMetric === "bp") {
      const s = parseFloat(vitalSys && vitalSys.value);
      const d = parseFloat(vitalDia && vitalDia.value);
      if (Number.isFinite(s) && Number.isFinite(d) && s > 0 && d > 0) {
        status = classifyLiveReading("bp", s, d, "mmHg", vitalContext ? vitalContext.value : "");
      }
    } else {
      const v1 = parseFloat(vitalVal1 && vitalVal1.value);
      if (Number.isFinite(v1) && v1 > 0) {
        status = classifyLiveReading(
          activeMetric,
          v1,
          null,
          vitalUnit && vitalUnit.value ? vitalUnit.value : (METRIC_CONFIG[activeMetric].units[0] || ""),
          vitalContext ? vitalContext.value : ""
        );
      }
    }
    if (!status) {
      vitalsLiveStatus.classList.add("hidden");
      vitalsLiveStatus.textContent = "";
      return;
    }
    vitalsLiveStatus.className = `vitals-live-status badge ${status.cls}`;
    vitalsLiveStatus.textContent = status.label;
    vitalsLiveStatus.classList.remove("hidden");
  }

  function setDefaultDateTime() {
    if (!vitalRecordedAt) return;
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    vitalRecordedAt.value = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}`;
  }

  function showError(msg) {
    if (!vitalsError) return;
    if (!msg) {
      vitalsError.classList.add("hidden");
      vitalsError.textContent = "";
      return;
    }
    vitalsError.textContent = msg;
    vitalsError.classList.remove("hidden");
  }

  function updateMetricForm(metric) {
    activeMetric = metric;
    const cfg = METRIC_CONFIG[metric];
    tabBtns.forEach((b) => b.classList.toggle("active", b.dataset.metric === metric));
    if (vitalsChartTitle) vitalsChartTitle.textContent = cfg.title;

    const isBp = metric === "bp";
    if (bpFields) bpFields.classList.toggle("hidden", !isBp);
    if (pulseField) pulseField.classList.toggle("hidden", !isBp);
    if (singleFields) singleFields.classList.toggle("hidden", isBp);

    if (!isBp) {
      if (singleLabel) singleLabel.textContent = cfg.label;
      if (vitalVal1) {
        vitalVal1.value = "";
        vitalVal1.placeholder = cfg.placeholder;
      }
      if (vitalUnit && vitalUnitWrap) {
        vitalUnit.innerHTML = "";
        cfg.units.forEach((u) => {
          const opt = document.createElement("option");
          opt.value = u;
          opt.textContent = u;
          vitalUnit.appendChild(opt);
        });
        vitalUnitWrap.classList.toggle("hidden", cfg.units.length <= 1);
      }
    }

    if (vitalContext) {
      vitalContext.innerHTML = "";
      cfg.contexts.forEach((c) => {
        const opt = document.createElement("option");
        opt.value = c;
        opt.textContent = c;
        vitalContext.appendChild(opt);
      });
    }
    if (vitalsContextChips) {
      vitalsContextChips.innerHTML = "";
      cfg.contexts.forEach((c, idx) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "vitals-chip" + (idx === 0 ? " active" : "");
        chip.textContent = c;
        chip.addEventListener("click", () => {
          if (vitalContext) vitalContext.value = c;
          vitalsContextChips.querySelectorAll(".vitals-chip").forEach((b) => b.classList.remove("active"));
          chip.classList.add("active");
          updateLiveStatus();
        });
        vitalsContextChips.appendChild(chip);
      });
      vitalsContextChips.classList.remove("hidden");
    }
    if (vitalsChartLegend) {
      if (activeMetric === "bp") {
        vitalsChartLegend.innerHTML =
          '<span class="legend-item"><span class="legend-dot sys"></span>Systolic</span>' +
          '<span class="legend-item"><span class="legend-dot dia"></span>Diastolic</span>';
      } else {
        vitalsChartLegend.innerHTML = `<span class="legend-item"><span class="legend-dot sys"></span>${cfg.targetLabel || ""}</span>`;
      }
    }
    updateLiveStatus();
    showError("");
    loadVitals();
  }

  function formatReadingText(entry) {
    if (entry.metric_type === "bp") {
      const p = entry.pulse ? ` · Pulse ${entry.pulse} bpm` : "";
      return `${Math.round(entry.value1)}/${Math.round(entry.value2)} ${entry.unit}${p}`;
    }
    return `${entry.value1} ${entry.unit}`;
  }

  function updateSummaryStats(entries) {
    const cfg = METRIC_CONFIG[activeMetric] || {};
    if (vitalsStatTarget) vitalsStatTarget.textContent = cfg.targetLabel || "Normal band";
    if (!entries.length) {
      if (vitalsStatLatest) vitalsStatLatest.textContent = "—";
      if (vitalsStatLatestMeta) vitalsStatLatestMeta.textContent = "No entries yet";
      if (vitalsStatAvg) vitalsStatAvg.textContent = "—";
      if (vitalsStatAvgMeta) vitalsStatAvgMeta.textContent = "Log readings to see stats";
      if (vitalsStatRange) vitalsStatRange.textContent = "—";
      return;
    }

    const latest = entries[0];
    const lvl = (latest.status && latest.status.level) || "neutral";
    const badgeCls =
      lvl === "ok"
        ? "badge-ok"
        : lvl === "warn"
          ? "badge-warn"
          : lvl === "bad" || lvl === "urgent"
            ? "badge-bad"
            : "badge-neutral";
    if (vitalsStatLatest) {
      vitalsStatLatest.textContent =
        latest.metric_type === "bp"
          ? `${Math.round(latest.value1)}/${Math.round(latest.value2)}`
          : `${latest.value1} ${latest.unit || ""}`;
    }
    if (vitalsStatLatestMeta) {
      vitalsStatLatestMeta.innerHTML = `<span class="badge ${badgeCls}">${(latest.status && latest.status.label) || "Logged"}</span>`;
    }

    const avg1 = entries.reduce((acc, e) => acc + Number(e.value1 || 0), 0) / entries.length;
    if (activeMetric === "bp") {
      const dVals = entries.filter((e) => e.value2 != null).map((e) => Number(e.value2));
      const avg2 = dVals.length ? dVals.reduce((a, b) => a + b, 0) / dVals.length : 0;
      const sVals = entries.map((e) => Number(e.value1));
      if (vitalsStatAvg) vitalsStatAvg.textContent = `${Math.round(avg1)}/${Math.round(avg2)} mmHg`;
      if (vitalsStatRange) vitalsStatRange.textContent = `${Math.round(Math.min(...sVals))}–${Math.round(Math.max(...sVals))} sys`;
    } else {
      const unit = entries[0].unit || "";
      const v1s = entries.map((e) => Number(e.value1));
      if (vitalsStatAvg) vitalsStatAvg.textContent = `${avg1.toFixed(1)} ${unit}`;
      if (vitalsStatRange) vitalsStatRange.textContent = `${Math.min(...v1s)}–${Math.max(...v1s)} ${unit}`;
    }
    if (vitalsStatAvgMeta) {
      vitalsStatAvgMeta.textContent = `${entries.length} reading${entries.length > 1 ? "s" : ""}`;
    }
  }

  function renderChart(entries) {
    if (!vitalsChart) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const wrap = vitalsChart.parentElement;
    vitalsChart.style.width = "100%";
    vitalsChart.style.height = "224px";
    const measuredW = wrap ? wrap.clientWidth - 20 : 0;
    const cssW = Math.max(240, measuredW || 320);
    const cssH = 224;
    vitalsChart.width = Math.round(cssW * dpr);
    vitalsChart.height = Math.round(cssH * dpr);

    const c = vitalsChart.getContext("2d");
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    const w = cssW;
    const h = cssH;
    c.clearRect(0, 0, w, h);

    const isDark = document.documentElement.classList.contains("theme-dark");
    const emptyBg = isDark ? "#111d1a" : "#f8faf9";
    const textMuted = isDark ? "#93aba3" : "#64748b";
    const emptyText = isDark ? "#93aba3" : "#697873";
    const gridStroke = isDark ? "#233832" : "#e2e8f0";
    const bandFill = isDark ? "rgba(74, 222, 128, 0.10)" : "rgba(22, 163, 74, 0.08)";
    const bandText = isDark ? "#4ade80" : "#15803d";
    const pointCenter = isDark ? "#111d1a" : "#ffffff";
    const sysColor = isDark ? "#2dd4bf" : "#0d9488";
    const diaColor = isDark ? "#38bdf8" : "#0284c7";

    const chronological = [...entries].reverse().slice(-20);
    if (!chronological.length) {
      c.fillStyle = emptyBg;
      c.fillRect(0, 0, w, h);
      c.fillStyle = emptyText;
      c.font = "600 13px 'Plus Jakarta Sans', system-ui, sans-serif";
      c.textAlign = "center";
      c.fillText("Log a reading to see", w / 2, h / 2 - 6);
      c.fillText("your clinical trend here", w / 2, h / 2 + 14);
      return;
    }

    const padL = 44;
    const padR = 16;
    const padT = 18;
    const padB = 30;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;

    const vals = [];
    chronological.forEach((e) => {
      vals.push(e.value1);
      if (e.value2 != null) vals.push(e.value2);
    });
    const cfg = METRIC_CONFIG[activeMetric] || {};
    const band = cfg.band;
    if (band) {
      vals.push(band.min, band.max);
    }

    let minV = Math.min(...vals);
    let maxV = Math.max(...vals);
    if (minV === maxV) {
      minV -= 5;
      maxV += 5;
    } else {
      const span = maxV - minV;
      minV -= span * 0.14;
      maxV += span * 0.14;
    }

    const yFor = (val) => padT + plotH - ((val - minV) / (maxV - minV)) * plotH;
    const xFor = (idx) =>
      chronological.length === 1
        ? padL + plotW / 2
        : padL + (idx / (chronological.length - 1)) * plotW;

    // Shaded normal clinical reference band
    if (band) {
      const yBandTop = Math.max(padT, yFor(band.max));
      const yBandBot = Math.min(h - padB, yFor(band.min));
      if (yBandBot > yBandTop) {
        c.fillStyle = bandFill;
        c.fillRect(padL, yBandTop, plotW, yBandBot - yBandTop);
        c.fillStyle = bandText;
        c.font = "600 10px 'Plus Jakarta Sans', system-ui, sans-serif";
        c.textAlign = "right";
        c.fillText(band.label, w - padR - 4, yBandTop + 12);
      }
    }

    // Light dashed gridlines
    c.strokeStyle = gridStroke;
    c.lineWidth = 1;
    c.setLineDash([4, 4]);
    c.font = "500 11px 'JetBrains Mono', ui-monospace, monospace";
    c.fillStyle = textMuted;
    c.textAlign = "right";
    for (let i = 0; i <= 3; i++) {
      const v = minV + ((maxV - minV) * i) / 3;
      const y = yFor(v);
      c.beginPath();
      c.moveTo(padL, y);
      c.lineTo(w - padR, y);
      c.stroke();
      c.fillText(v.toFixed(activeMetric === "bp" ? 0 : 1), padL - 7, y + 4);
    }
    c.setLineDash([]);

    function drawSeries(points, color, fillTop, fillBot) {
      if (!points.length) return;
      if (points.length >= 2 && fillTop) {
        const grad = c.createLinearGradient(0, padT, 0, h - padB);
        grad.addColorStop(0, fillTop);
        grad.addColorStop(1, fillBot);
        c.fillStyle = grad;
        c.beginPath();
        c.moveTo(points[0].x, h - padB);
        points.forEach((pt) => c.lineTo(pt.x, pt.y));
        c.lineTo(points[points.length - 1].x, h - padB);
        c.closePath();
        c.fill();
      }
      if (points.length >= 2) {
        c.strokeStyle = color;
        c.lineWidth = 2.5;
        c.lineJoin = "round";
        c.lineCap = "round";
        c.beginPath();
        points.forEach((pt, idx) => {
          if (idx === 0) c.moveTo(pt.x, pt.y);
          else c.lineTo(pt.x, pt.y);
        });
        c.stroke();
      }

      points.forEach((pt) => {
        c.fillStyle = pointCenter;
        c.beginPath();
        c.arc(pt.x, pt.y, 5, 0, Math.PI * 2);
        c.fill();
        c.strokeStyle = color;
        c.lineWidth = 2.5;
        c.stroke();
      });
    }

    const pts1 = chronological.map((e, i) => ({ x: xFor(i), y: yFor(e.value1) }));
    drawSeries(
      pts1,
      sysColor,
      isDark ? "rgba(45, 212, 191, 0.20)" : "rgba(13, 148, 136, 0.16)",
      isDark ? "rgba(45, 212, 191, 0.01)" : "rgba(13, 148, 136, 0.01)"
    );

    if (activeMetric === "bp") {
      const pts2 = chronological
        .map((e, i) => (e.value2 != null ? { x: xFor(i), y: yFor(e.value2) } : null))
        .filter(Boolean);
      drawSeries(pts2, diaColor, null, null);
    }

    // X-axis date labels (first and last)
    c.fillStyle = textMuted;
    c.font = "500 10.5px 'Plus Jakarta Sans', system-ui, sans-serif";
    c.textAlign = "left";
    c.fillText(chronological[0].recorded_at.slice(5, 16).replace("T", " "), padL, h - 8);
    if (chronological.length > 1) {
      c.textAlign = "right";
      c.fillText(
        chronological[chronological.length - 1].recorded_at.slice(5, 16).replace("T", " "),
        w - padR,
        h - 8
      );
    }
  }

  function renderHistory(entries) {
    if (!vitalsHistoryList) return;
    updateSummaryStats(entries);
    if (vitalsCountLabel) {
      vitalsCountLabel.textContent = `${entries.length} ${entries.length === 1 ? "entry" : "entries"}`;
    }
    if (vitalsLatestSummary) {
      vitalsLatestSummary.textContent = entries.length
        ? `Latest: ${formatReadingText(entries[0])}`
        : "No readings logged yet";
    }

    vitalsHistoryList.innerHTML = "";
    if (!entries.length) {
      vitalsHistoryList.innerHTML = '<div class="empty-note">No readings recorded for this vital yet.</div>';
      return;
    }

    entries.forEach((entry) => {
      const row = document.createElement("div");
      row.className = "vital-row";

      const main = document.createElement("div");
      main.className = "vital-row-main";

      const val = document.createElement("strong");
      val.className = "vital-val";
      val.textContent = formatReadingText(entry);

      const badge = document.createElement("span");
      const lvl = (entry.status && entry.status.level) || "neutral";
      const badgeCls =
        lvl === "ok"
          ? "badge-ok"
          : lvl === "warn"
            ? "badge-warn"
            : lvl === "bad" || lvl === "urgent"
              ? "badge-bad"
              : "badge-neutral";
      badge.className = `badge ${badgeCls}`;
      badge.textContent = (entry.status && entry.status.label) || "Logged";

      const meta = document.createElement("div");
      meta.className = "vital-meta";
      const timeStr = entry.recorded_at.replace("T", " ");
      meta.textContent = [timeStr, entry.context, entry.notes].filter(Boolean).join(" · ");

      const topLine = document.createElement("div");
      topLine.className = "vital-top-line";
      topLine.appendChild(val);
      topLine.appendChild(badge);
      main.appendChild(topLine);
      main.appendChild(meta);

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn-ghost btn-sm";
      delBtn.textContent = "Delete";
      delBtn.addEventListener("click", () => {
        if (delBtn.dataset.confirm !== "1") {
          delBtn.dataset.confirm = "1";
          delBtn.textContent = "Confirm?";
          delBtn.style.color = "var(--bad)";
          setTimeout(() => {
            if (delBtn.isConnected) {
              delBtn.dataset.confirm = "";
              delBtn.textContent = "Delete";
              delBtn.style.color = "";
            }
          }, 3000);
          return;
        }
        deleteVital(entry.id);
      });

      row.appendChild(main);
      row.appendChild(delBtn);
      vitalsHistoryList.appendChild(row);
    });
  }

  async function loadVitals() {
    try {
      const resp = await fetch(
        `/api/vitals?metric=${encodeURIComponent(activeMetric)}&profile_id=${encodeURIComponent(getProfileId())}`
      );
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Failed to load vitals");
      currentEntries = data.entries || [];
      renderChart(currentEntries);
      renderHistory(currentEntries);
    } catch (err) {
      showError(err.message);
    }
  }

  async function deleteVital(id) {
    try {
      const resp = await fetch(
        `/api/vitals?id=${encodeURIComponent(id)}&profile_id=${encodeURIComponent(getProfileId())}`,
        { method: "DELETE" }
      );
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Delete failed");
      loadVitals();
    } catch (err) {
      showError(err.message);
    }
  }

  if (vitalsForm) {
    vitalsForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      showError("");

      const payload = {
        profile_id: getProfileId(),
        metric_type: activeMetric,
        context: vitalContext ? vitalContext.value : "",
        recorded_at: vitalRecordedAt ? vitalRecordedAt.value : "",
        notes: vitalNotes ? vitalNotes.value.trim() : "",
      };

      if (activeMetric === "bp") {
        payload.value1 = parseFloat(vitalSys.value);
        payload.value2 = parseFloat(vitalDia.value);
        if (vitalPulse.value.trim()) payload.pulse = parseInt(vitalPulse.value, 10);
      } else {
        payload.value1 = parseFloat(vitalVal1.value);
        payload.unit = vitalUnit && vitalUnit.value ? vitalUnit.value : METRIC_CONFIG[activeMetric].units[0];
      }

      if (!Number.isFinite(payload.value1) || (activeMetric === "bp" && !Number.isFinite(payload.value2))) {
        showError("Enter valid numeric reading values.");
        return;
      }

      try {
        const resp = await fetch("/api/vitals", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Save failed");

        if (vitalNotes) vitalNotes.value = "";
        if (activeMetric === "bp") {
          vitalSys.value = "";
          vitalDia.value = "";
          vitalPulse.value = "";
        } else {
          vitalVal1.value = "";
        }
        updateLiveStatus();
        if (vitalsSaveToast) {
          vitalsSaveToast.textContent = "Reading saved to your Health Tracker.";
          vitalsSaveToast.classList.remove("hidden");
          clearTimeout(toastTimer);
          toastTimer = setTimeout(() => vitalsSaveToast.classList.add("hidden"), 2800);
        }
        setDefaultDateTime();
        loadVitals();
      } catch (err) {
        showError(err.message);
      }
    });
  }

  tabBtns.forEach((btn) => {
    btn.addEventListener("click", () => updateMetricForm(btn.dataset.metric));
  });

  if (vitalSys) vitalSys.addEventListener("input", updateLiveStatus);
  if (vitalDia) vitalDia.addEventListener("input", updateLiveStatus);
  if (vitalVal1) vitalVal1.addEventListener("input", updateLiveStatus);
  if (vitalUnit) vitalUnit.addEventListener("change", updateLiveStatus);
  if (vitalContext) {
    vitalContext.addEventListener("change", () => {
      if (vitalsContextChips) {
        vitalsContextChips.querySelectorAll(".vitals-chip").forEach((b) => {
          b.classList.toggle("active", b.textContent === vitalContext.value);
        });
      }
      updateLiveStatus();
    });
  }

  window.addEventListener("resize", () => {
    if (vitalsChart && !vitalsChart.closest(".hidden")) {
      renderChart(currentEntries);
    }
  });

  if (exportCsvBtn) {
    exportCsvBtn.addEventListener("click", async () => {
      try {
        const resp = await fetch(`/api/vitals?profile_id=${encodeURIComponent(getProfileId())}&limit=500`);
        const data = await resp.json();
        const rows = data.entries || [];
        if (!rows.length) {
          showError("No vitals logged yet to export.");
          return;
        }
        const esc = (s) => `"${String(s ?? "").replace(/"/g, '""')}"`;
        const header = ["RecordedAt", "Metric", "Value1", "Value2", "Pulse", "Unit", "Context", "Status", "Notes"];
        const lines = [header.join(",")];
        rows.forEach((r) => {
          lines.push(
            [
              r.recorded_at,
              r.metric_type,
              r.value1,
              r.value2 ?? "",
              r.pulse ?? "",
              r.unit,
              r.context,
              (r.status && r.status.label) || "",
              r.notes,
            ]
              .map(esc)
              .join(",")
          );
        });
        const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "vitals_log.csv";
        a.click();
        URL.revokeObjectURL(url);
      } catch (err) {
        showError(err.message);
      }
    });
  }

  if (printBtn) {
    printBtn.addEventListener("click", () => window.print());
  }

  document.querySelectorAll('[data-nav-page="vitals"], [data-page="vitals"]').forEach((el) => {
    el.addEventListener("click", () => setTimeout(() => renderChart(currentEntries), 60));
  });
  window.addEventListener("hashchange", () => {
    if (window.location.hash === "#vitals") setTimeout(() => renderChart(currentEntries), 60);
  });

  window.addEventListener("medicare:profile-changed", () => {
    loadVitals();
  });

  window.addEventListener("medicare:theme-changed", () => {
    renderChart(currentEntries);
  });

  setDefaultDateTime();
  updateMetricForm("bp");
})();
