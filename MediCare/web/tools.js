(() => {
  // --- Quick First-Aid & Emergency Guides ---
  const FIRSTAID_GUIDES = [
    {
      id: "bleeding",
      title: "Severe Bleeding",
      severity: "urgent",
      keywords: "cut wound blood hemorrhage bandage pressure",
      doSteps: [
        "Apply firm, direct pressure on the wound using a clean cloth or sterile gauze.",
        "Keep pressing continuously for at least 10 minutes without lifting to peek.",
        "If blood soaks through, add another cloth on top rather than removing the first layer.",
        "Help the person lie down and keep them warm while waiting for medical care.",
      ],
      dontSteps: [
        "Do not remove embedded objects (glass, metal, wood) — press around them instead.",
        "Do not apply turmeric, ash, soil, or unverified powders to open wounds.",
      ],
      redFlags: "Bleeding does not stop after 10 minutes of firm pressure, spurts bright red blood, or the person feels dizzy/faint.",
    },
    {
      id: "choking",
      title: "Choking (Conscious Adult / Older Child)",
      severity: "urgent",
      keywords: "airway food stuck cough heimlich breathing",
      doSteps: [
        "If they can cough forcefully, encourage them to keep coughing — do not interrupt.",
        "If they cannot speak, cough, or breathe: stand behind and give 5 firm back blows between the shoulder blades with the heel of your hand.",
        "If still blocked, give 5 abdominal thrusts (hands clasped just above the navel, pulling inward and upward).",
        "Alternate 5 back blows and 5 abdominal thrusts until the airway clears or help arrives.",
      ],
      dontSteps: [
        "Do not slap the back while the person is still coughing effectively.",
        "Do not blindly sweep the mouth with fingers if you cannot see the object.",
        "For infants under 1 year, never use abdominal thrusts (use infant back blows and chest thrusts, and call emergency immediately).",
      ],
      redFlags: "Person cannot breathe, lips turn blue, or becomes unresponsive.",
    },
    {
      id: "burns",
      title: "Burns & Scalds",
      severity: "caution",
      keywords: "fire hot water oil scald blister skin burn",
      doSteps: [
        "Cool the burn immediately under cool or lukewarm running tap water for 20 minutes.",
        "Gently remove rings, watches, or loose clothing near the burn before swelling starts.",
        "Cover loosely with clean non-stick dressing or clean plastic cling wrap.",
      ],
      dontSteps: [
        "Do NOT apply toothpaste, butter, egg white, oil, or ice directly to a burn.",
        "Do NOT pop blisters or peel stuck clothing off burned skin.",
      ],
      redFlags: "Burn is on the face, hands, feet, groin, or joints; larger than the person's palm; caused by electricity/chemicals; or on a child.",
    },
    {
      id: "fever",
      title: "High Fever (Adult & Child)",
      severity: "caution",
      keywords: "temperature chills infection paracetamol dehydration",
      doSteps: [
        "Offer frequent sips of water, ORS, or clear fluids to prevent dehydration.",
        "Dress in a single light layer and keep the room comfortably ventilated.",
        "Use a lukewarm (not ice-cold) sponge wipe on forehead/body if uncomfortable.",
        "Only give fever medicine prescribed or weight-verified by a doctor or pharmacist.",
      ],
      dontSteps: [
        "Do NOT use ice-cold water, alcohol rubs, or heavy blankets to 'sweat out' a fever.",
        "Do NOT give aspirin to children or teenagers under 18.",
      ],
      redFlags: "Baby under 3 months with fever ≥ 38°C (100.4°F), seizures, stiff neck, severe headache, breathing trouble, or non-blanching rash.",
    },
    {
      id: "dehydration",
      title: "Dehydration & Diarrhea (ORS)",
      severity: "caution",
      keywords: "ors saline diarrhea vomiting loose motion cholera",
      doSteps: [
        "Mix 1 packet of standard Oral Rehydration Salts (ORS) in the exact volume of clean drinking water stated on the packet (usually 500 ml or 1 liter).",
        "Give small, frequent sips (a spoonful every 1–2 minutes if vomiting).",
        "Continue normal light meals and breastfeeding for infants alongside ORS.",
      ],
      dontSteps: [
        "Do NOT boil ORS after mixing, and do not mix it with milk, juice, or extra sugar/salt.",
        "Do NOT give anti-diarrhea adult drugs to young children without a doctor's advice.",
      ],
      redFlags: "Sunken eyes, dry mouth, no tears when crying, no urine for 6+ hours, blood in stool, or inability to keep fluids down.",
    },
    {
      id: "hypoglycemia",
      title: "Low Blood Sugar (Conscious Person)",
      severity: "urgent",
      keywords: "diabetes glucose insulin shaking sweat dizzy",
      doSteps: [
        "If conscious and able to swallow safely, give 15g of fast-acting sugar immediately (e.g., 3–4 glucose tablets, ½ glass fruit juice, or 1 tablespoon sugar dissolved in water).",
        "Wait 15 minutes and re-check blood sugar if a glucometer is available.",
        "Once recovered, follow up with a light meal or snack.",
      ],
      dontSteps: [
        "NEVER put food, liquid, or sugar into the mouth of someone who is drowsy, seizing, or unconscious — call emergency immediately.",
      ],
      redFlags: "Confusion, seizures, loss of consciousness, or blood sugar stays below 70 mg/dL (3.9 mmol/L).",
    },
    {
      id: "heart_attack",
      title: "Heart Attack Warning Signs",
      severity: "urgent",
      keywords: "chest pain cardiac pressure jaw arm sweat breath",
      doSteps: [
        "Call emergency services (999) or arrange immediate hospital transport right away — do not wait to see if it passes.",
        "Have the person sit down, rest calmly, and loosen tight collar/clothing.",
        "Only if already prescribed by their doctor for heart pain (e.g. nitroglycerin), help them take their prescribed dose.",
      ],
      dontSteps: [
        "Do NOT let the person drive themselves or walk long distances.",
        "Do NOT dismiss chest tightness as 'just gas/acidity' when accompanied by sweating, nausea, or jaw/arm pain.",
      ],
      redFlags: "Central chest pressure/tightness lasting > 5 minutes, pain spreading to arm/jaw/back, cold sweat, or shortness of breath.",
    },
    {
      id: "stroke",
      title: "Stroke Warning Signs (F.A.S.T.)",
      severity: "urgent",
      keywords: "face arm speech paralysis slurred brain",
      doSteps: [
        "Check F.A.S.T.: Face drooping on one side? Arm weakness when raising both? Speech slurred or strange? Time to call 999 immediately.",
        "Note the exact time symptoms started — hospital stroke treatments depend on this timing.",
        "Keep the person resting safely on their side if drowsy or nauseated.",
      ],
      dontSteps: [
        "Do NOT give food, water, or unprescribed aspirin/medication while waiting (swallowing may be unsafe).",
      ],
      redFlags: "Any sudden facial droop, one-sided arm/leg weakness, slurred speech, sudden vision loss, or severe sudden headache.",
    },
  ];

  const firstaidGrid = document.getElementById("firstaidGrid");
  const firstaidSearch = document.getElementById("firstaidSearch");
  let activeSpeechId = null;

  function speakGuide(guide, btn) {
    if (!("speechSynthesis" in window)) return;
    if (activeSpeechId === guide.id) {
      window.speechSynthesis.cancel();
      activeSpeechId = null;
      btn.textContent = "Read Aloud";
      return;
    }
    window.speechSynthesis.cancel();
    document.querySelectorAll(".speak-guide-btn").forEach((b) => {
      b.textContent = "Read Aloud";
    });
    const text =
      `${guide.title}. Steps to do immediately: ` +
      guide.doSteps.join(". ") +
      `. Do not do: ` +
      guide.dontSteps.join(". ") +
      `. Call emergency if: ${guide.redFlags}`;
    const utter = new SpeechSynthesisUtterance(text);
    utter.rate = 0.95;
    utter.onend = () => {
      activeSpeechId = null;
      btn.textContent = "Read Aloud";
    };
    activeSpeechId = guide.id;
    btn.textContent = "Stop Audio";
    window.speechSynthesis.speak(utter);
  }

  let activeSeverity = "all";
  const firstaidSeverityChips = document.getElementById("firstaidSeverityChips");

  function renderFirstAid(filterText = "") {
    if (!firstaidGrid) return;
    const q = filterText.trim().toLowerCase();
    const list = FIRSTAID_GUIDES.filter((g) => {
      if (activeSeverity !== "all" && g.severity !== activeSeverity) return false;
      if (!q) return true;
      return (
        g.title.toLowerCase().includes(q) ||
        g.keywords.toLowerCase().includes(q) ||
        g.doSteps.some((s) => s.toLowerCase().includes(q))
      );
    });

    firstaidGrid.innerHTML = "";
    if (!list.length) {
      firstaidGrid.innerHTML = '<div class="empty-note">No matching first-aid guide found.</div>';
      return;
    }

    list.forEach((guide) => {
      const card = document.createElement("article");
      card.className = `firstaid-card severity-${guide.severity}`;

      const head = document.createElement("div");
      head.className = "firstaid-card-head";

      const titleWrap = document.createElement("div");
      const badge = document.createElement("span");
      badge.className = `badge ${guide.severity === "urgent" ? "badge-bad" : "badge-warn"}`;
      badge.textContent = guide.severity === "urgent" ? "Urgent" : "Care";
      const h3 = document.createElement("h3");
      h3.textContent = guide.title;
      titleWrap.appendChild(badge);
      titleWrap.appendChild(h3);

      head.appendChild(titleWrap);

      if ("speechSynthesis" in window) {
        const speakBtn = document.createElement("button");
        speakBtn.type = "button";
        speakBtn.className = "btn-secondary btn-sm speak-guide-btn";
        speakBtn.textContent = activeSpeechId === guide.id ? "Stop Audio" : "Read Aloud";
        speakBtn.addEventListener("click", () => speakGuide(guide, speakBtn));
        head.appendChild(speakBtn);
      }

      const doLabel = document.createElement("div");
      doLabel.className = "firstaid-sublabel ok";
      doLabel.textContent = "Do Immediately";
      const doList = document.createElement("ol");
      doList.className = "firstaid-list";
      guide.doSteps.forEach((step) => {
        const li = document.createElement("li");
        li.textContent = step;
        doList.appendChild(li);
      });

      const dontLabel = document.createElement("div");
      dontLabel.className = "firstaid-sublabel warn";
      dontLabel.textContent = "Do NOT Do";
      const dontList = document.createElement("ul");
      dontList.className = "firstaid-list";
      guide.dontSteps.forEach((step) => {
        const li = document.createElement("li");
        li.textContent = step;
        dontList.appendChild(li);
      });

      const redBox = document.createElement("div");
      redBox.className = "firstaid-redflag";
      const rfStrong = document.createElement("strong");
      rfStrong.textContent = "Call Emergency / Doctor If: ";
      redBox.appendChild(rfStrong);
      redBox.appendChild(document.createTextNode(guide.redFlags));

      card.appendChild(head);
      card.appendChild(doLabel);
      card.appendChild(doList);
      card.appendChild(dontLabel);
      card.appendChild(dontList);
      card.appendChild(redBox);
      firstaidGrid.appendChild(card);
    });
  }

  if (firstaidSearch) {
    firstaidSearch.addEventListener("input", () => renderFirstAid(firstaidSearch.value));
  }
  if (firstaidSeverityChips) {
    firstaidSeverityChips.querySelectorAll("[data-severity]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeSeverity = btn.dataset.severity || "all";
        firstaidSeverityChips.querySelectorAll("[data-severity]").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        renderFirstAid(firstaidSearch ? firstaidSearch.value : "");
      });
    });
  }
  renderFirstAid();

  // --- Feature 5: Everyday Health Calculators ---
  function showCalcResult(el, titleOrText, badgeText = "", badgeCls = "badge-neutral", detailText = "") {
    if (!el) return;
    el.innerHTML = "";
    if (!badgeText) {
      el.textContent = titleOrText;
      el.classList.remove("hidden");
      return;
    }
    const head = document.createElement("div");
    head.className = "calc-result-head";
    const strong = document.createElement("strong");
    strong.textContent = titleOrText;
    const badge = document.createElement("span");
    badge.className = `badge ${badgeCls}`;
    badge.textContent = badgeText;
    head.appendChild(strong);
    head.appendChild(badge);
    el.appendChild(head);

    if (detailText) {
      const sub = document.createElement("div");
      sub.className = "muted";
      sub.style.marginTop = "4px";
      sub.style.fontSize = "12.5px";
      sub.textContent = detailText;
      el.appendChild(sub);
    }
    el.classList.remove("hidden");
  }

  // 1. BMI
  const bmiWeight = document.getElementById("bmiWeight");
  const bmiHeight = document.getElementById("bmiHeight");
  const calcBmiBtn = document.getElementById("calcBmiBtn");
  const bmiResult = document.getElementById("bmiResult");

  if (calcBmiBtn) {
    const runBmi = () => {
      const w = parseFloat(bmiWeight.value);
      const hCm = parseFloat(bmiHeight.value);
      if (!Number.isFinite(w) || !Number.isFinite(hCm) || w <= 0 || hCm <= 0) {
        showCalcResult(bmiResult, "Enter valid positive weight (kg) and height (cm).");
        return;
      }
      const hM = hCm / 100.0;
      const bmi = w / (hM * hM);
      let whoCat = "Normal";
      let badgeCls = "badge-ok";
      if (bmi < 18.5) {
        whoCat = "Underweight";
        badgeCls = "badge-warn";
      } else if (bmi < 25) {
        whoCat = bmi >= 23 ? "Normal WHO · Overweight South Asian" : "Normal Weight";
        badgeCls = bmi >= 23 ? "badge-warn" : "badge-ok";
      } else if (bmi < 30) {
        whoCat = "Overweight (WHO)";
        badgeCls = "badge-warn";
      } else {
        whoCat = "Obesity Range";
        badgeCls = "badge-bad";
      }

      const minHealthy = (18.5 * hM * hM).toFixed(1);
      const maxHealthy = (24.9 * hM * hM).toFixed(1);
      const saMax = (22.9 * hM * hM).toFixed(1);
      showCalcResult(
        bmiResult,
        `BMI ${bmi.toFixed(1)}`,
        whoCat,
        badgeCls,
        `Healthy WHO weight for ${hCm} cm: ${minHealthy}–${maxHealthy} kg (South Asian target: up to ${saMax} kg).`
      );
    };
    calcBmiBtn.addEventListener("click", runBmi);
    [bmiWeight, bmiHeight].forEach((inp) => {
      if (inp) inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); runBmi(); } });
    });
  }

  // 2. HbA1c <-> eAG (ADAG formula)
  const hba1cInput = document.getElementById("hba1cInput");
  const eagInput = document.getElementById("eagInput");
  const calcFromHba1cBtn = document.getElementById("calcFromHba1cBtn");
  const calcFromEagBtn = document.getElementById("calcFromEagBtn");
  const hba1cResult = document.getElementById("hba1cResult");

  function a1cCategory(a1c) {
    if (a1c < 5.7) return { label: "Normal (<5.7%)", cls: "badge-ok" };
    if (a1c < 6.5) return { label: "Prediabetes Range", cls: "badge-warn" };
    return { label: "Diabetes Range (≥6.5%)", cls: "badge-bad" };
  }

  if (calcFromHba1cBtn) {
    const runHba1c = () => {
      const a1c = parseFloat(hba1cInput.value);
      if (!Number.isFinite(a1c) || a1c < 3.5 || a1c > 20) {
        showCalcResult(hba1cResult, "Enter an HbA1c % between 3.5 and 20.");
        return;
      }
      const mgdl = 28.7 * a1c - 46.7;
      const mmol = mgdl / 18.016;
      eagInput.value = Math.round(mgdl);
      const cat = a1cCategory(a1c);
      showCalcResult(
        hba1cResult,
        `HbA1c ${a1c.toFixed(1)}% ≈ ${Math.round(mgdl)} mg/dL`,
        cat.label,
        cat.cls,
        `Equivalent 3-month average glucose: ${mmol.toFixed(1)} mmol/L (ADAG formula).`
      );
    };
    calcFromHba1cBtn.addEventListener("click", runHba1c);
    if (hba1cInput) hba1cInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); runHba1c(); } });
  }

  if (calcFromEagBtn) {
    const runEag = () => {
      const mgdl = parseFloat(eagInput.value);
      if (!Number.isFinite(mgdl) || mgdl < 40 || mgdl > 600) {
        showCalcResult(hba1cResult, "Enter an average glucose between 40 and 600 mg/dL.");
        return;
      }
      const a1c = (mgdl + 46.7) / 28.7;
      const mmol = mgdl / 18.016;
      hba1cInput.value = a1c.toFixed(1);
      const cat = a1cCategory(a1c);
      showCalcResult(
        hba1cResult,
        `${Math.round(mgdl)} mg/dL ≈ HbA1c ${a1c.toFixed(1)}%`,
        cat.label,
        cat.cls,
        `Equivalent glucose: ${mmol.toFixed(1)} mmol/L. Confirm lab testing with your physician.`
      );
    };
    calcFromEagBtn.addEventListener("click", runEag);
    if (eagInput) eagInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); runEag(); } });
  }

  // 3. Pregnancy Due Date (Naegele's rule)
  const lmpDateInput = document.getElementById("lmpDateInput");
  const calcEddBtn = document.getElementById("calcEddBtn");
  const eddResult = document.getElementById("eddResult");

  if (calcEddBtn) {
    calcEddBtn.addEventListener("click", () => {
      if (!lmpDateInput.value) {
        showCalcResult(eddResult, "Select the first day of your last menstrual period (LMP).");
        return;
      }
      const [y, m, d] = lmpDateInput.value.split("-").map(Number);
      const lmp = new Date(y, m - 1, d);
      const edd = new Date(lmp.getTime() + 280 * 86400000);
      const today = new Date();
      today.setHours(0, 0, 0, 0);
      const diffDays = Math.floor((today.getTime() - lmp.getTime()) / 86400000);

      if (diffDays < 0 || diffDays > 310) {
        showCalcResult(
          eddResult,
          `EDD: ${edd.toDateString()}`,
          "Date Out of Window",
          "badge-warn",
          "Check that your LMP date is within the current pregnancy window."
        );
        return;
      }

      const weeks = Math.floor(diffDays / 7);
      const remDays = diffDays % 7;
      let trimester = "1st Trimester";
      if (weeks >= 28) trimester = "3rd Trimester";
      else if (weeks >= 14) trimester = "2nd Trimester";

      showCalcResult(
        eddResult,
        `Due: ${edd.toDateString()}`,
        `${weeks}w ${remDays}d · ${trimester}`,
        "badge-ok",
        "Naegele's rule estimate (LMP + 280 days). Confirm gestational age by ultrasound."
      );
    });
  }
})();
