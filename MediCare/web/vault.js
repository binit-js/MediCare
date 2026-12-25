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

  let lastScanData = null;
  let cachedRecords = [];
  let savedProfileSnapshot = {};

  const vpForm = document.getElementById("vaultProfileForm");
  const vpName = document.getElementById("vpName");
  const vpAgeDob = document.getElementById("vpAgeDob");
  const vpBloodGroup = document.getElementById("vpBloodGroup");
  const vpEmergName = document.getElementById("vpEmergName");
  const vpEmergPhone = document.getElementById("vpEmergPhone");
  const vpAllergies = document.getElementById("vpAllergies");
  const vpAllergyChips = document.getElementById("vpAllergyChips");
  const vpDraftBadge = document.getElementById("vpDraftBadge");
  const vpConditions = document.getElementById("vpConditions");
  const vpMeds = document.getElementById("vpMeds");
  const vaultProfileError = document.getElementById("vaultProfileError");
  const vaultProfileSaved = document.getElementById("vaultProfileSaved");

  const ecName = document.getElementById("ecName");
  const ecAgeDob = document.getElementById("ecAgeDob");
  const ecBloodGroup = document.getElementById("ecBloodGroup");
  const ecAllergies = document.getElementById("ecAllergies");
  const ecConditions = document.getElementById("ecConditions");
  const ecMeds = document.getElementById("ecMeds");
  const ecContact = document.getElementById("ecContact");
  const vaultCopyCardBtn = document.getElementById("vaultCopyCardBtn");
  const vaultPrintCardBtn = document.getElementById("vaultPrintCardBtn");

  const vrForm = document.getElementById("vaultRecordForm");
  const vrType = document.getElementById("vrType");
  const vrDate = document.getElementById("vrDate");
  const vrTitle = document.getElementById("vrTitle");
  const vrFacility = document.getElementById("vrFacility");
  const vrSummary = document.getElementById("vrSummary");
  const vaultRecordError = document.getElementById("vaultRecordError");
  const vaultRecordSaved = document.getElementById("vaultRecordSaved");
  const vrFilterType = document.getElementById("vrFilterType");
  const vrSearchInput = document.getElementById("vrSearchInput");
  const vrCountBadge = document.getElementById("vrCountBadge");
  const vrExportJsonBtn = document.getElementById("vrExportJsonBtn");
  const vaultRecordsList = document.getElementById("vaultRecordsList");
  const vaultImportScanBtn = document.getElementById("vaultImportScanBtn");

  if (vrDate) {
    vrDate.value = new Date().toISOString().slice(0, 10);
  }

  function showErr(el, msg) {
    if (!el) return;
    if (!msg) {
      el.classList.add("hidden");
      el.textContent = "";
      return;
    }
    el.textContent = msg;
    el.classList.remove("hidden");
  }

  function renderEmergencyCard(p) {
    if (ecName) ecName.textContent = p.full_name || "Patient Name Not Set";
    if (ecAgeDob) ecAgeDob.textContent = p.age_or_dob || "Age / DOB not set";
    if (ecBloodGroup) ecBloodGroup.textContent = p.blood_group || "Unknown";
    if (ecAllergies) ecAllergies.textContent = p.allergies || "None recorded";
    if (ecConditions) ecConditions.textContent = p.chronic_conditions || "None recorded";
    if (ecMeds) ecMeds.textContent = p.current_medications || "None recorded";
    const contact = [p.emergency_contact_name, p.emergency_contact_phone].filter(Boolean).join(" · ");
    if (ecContact) ecContact.textContent = contact || "Not set";
  }

  function readFormProfile() {
    return {
      full_name: vpName ? vpName.value.trim() : "",
      age_or_dob: vpAgeDob ? vpAgeDob.value.trim() : "",
      blood_group: vpBloodGroup ? vpBloodGroup.value : "Unknown",
      allergies: vpAllergies ? vpAllergies.value.trim() : "",
      chronic_conditions: vpConditions ? vpConditions.value.trim() : "",
      current_medications: vpMeds ? vpMeds.value.trim() : "",
      emergency_contact_name: vpEmergName ? vpEmergName.value.trim() : "",
      emergency_contact_phone: vpEmergPhone ? vpEmergPhone.value.trim() : "",
    };
  }

  function syncAllergyChips() {
    if (!vpAllergyChips || !vpAllergies) return;
    const raw = vpAllergies.value.toLowerCase();
    vpAllergyChips.querySelectorAll("[data-allergy]").forEach((btn) => {
      const a = btn.dataset.allergy || "";
      btn.classList.toggle("active", raw.includes(a.toLowerCase()));
    });
  }

  function updateDraftState() {
    const draft = readFormProfile();
    renderEmergencyCard(draft);
    syncAllergyChips();
    if (vpDraftBadge) {
      const dirty = Object.keys(draft).some((k) => (draft[k] || "") !== (savedProfileSnapshot[k] || ""));
      vpDraftBadge.classList.toggle("hidden", !dirty);
    }
  }

  function fillProfileForm(p) {
    savedProfileSnapshot = {
      full_name: p.full_name || "",
      age_or_dob: p.age_or_dob || "",
      blood_group: p.blood_group || "Unknown",
      emergency_contact_name: p.emergency_contact_name || "",
      emergency_contact_phone: p.emergency_contact_phone || "",
      allergies: p.allergies || "",
      chronic_conditions: p.chronic_conditions || "",
      current_medications: p.current_medications || "",
    };
    if (vpName) vpName.value = savedProfileSnapshot.full_name;
    if (vpAgeDob) vpAgeDob.value = savedProfileSnapshot.age_or_dob;
    if (vpBloodGroup) vpBloodGroup.value = savedProfileSnapshot.blood_group;
    if (vpEmergName) vpEmergName.value = savedProfileSnapshot.emergency_contact_name;
    if (vpEmergPhone) vpEmergPhone.value = savedProfileSnapshot.emergency_contact_phone;
    if (vpAllergies) vpAllergies.value = savedProfileSnapshot.allergies;
    if (vpConditions) vpConditions.value = savedProfileSnapshot.chronic_conditions;
    if (vpMeds) vpMeds.value = savedProfileSnapshot.current_medications;
    renderEmergencyCard(savedProfileSnapshot);
    syncAllergyChips();
    if (vpDraftBadge) vpDraftBadge.classList.add("hidden");
  }

  async function loadProfile() {
    try {
      const resp = await fetch(`/api/vault/profile?profile_id=${encodeURIComponent(getProfileId())}`);
      const data = await resp.json();
      if (resp.ok && data.profile) {
        fillProfileForm(data.profile);
      }
    } catch (_) {
      // ignore initial load failure
    }
  }

  async function loadRecords() {
    try {
      const rtype = vrFilterType ? vrFilterType.value : "";
      const url = `/api/vault/records?profile_id=${encodeURIComponent(getProfileId())}${
        rtype ? `&type=${encodeURIComponent(rtype)}` : ""
      }`;
      const resp = await fetch(url);
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Failed to load records");
      cachedRecords = data.records || [];
      renderRecords(cachedRecords);
    } catch (err) {
      showErr(vaultRecordError, err.message);
    }
  }

  function renderRecords(records) {
    if (!vaultRecordsList) return;
    const q = (vrSearchInput && vrSearchInput.value ? vrSearchInput.value : "").trim().toLowerCase();
    const visible = q
      ? records.filter((r) =>
          [r.title, r.facility_or_doctor, r.summary, r.record_type, r.record_date]
            .filter(Boolean)
            .join(" ")
            .toLowerCase()
            .includes(q)
        )
      : records;

    if (vrCountBadge) {
      vrCountBadge.textContent = q ? `${visible.length}/${records.length}` : String(records.length);
    }

    vaultRecordsList.innerHTML = "";
    if (!visible.length) {
      vaultRecordsList.innerHTML = q
        ? '<div class="empty-note">No saved records match your filter.</div>'
        : '<div class="empty-note">No records saved in your vault yet.</div>';
      return;
    }
    const labels = {
      prescription: "Prescription",
      lab_report: "Lab Report",
      vaccination: "Vaccination",
      discharge: "Hospital / Discharge",
      other: "Other",
    };

    visible.forEach((r) => {
      const row = document.createElement("div");
      row.className = "vital-row";

      const main = document.createElement("div");
      main.className = "vital-row-main";

      const top = document.createElement("div");
      top.className = "vital-top-line";
      const title = document.createElement("strong");
      title.textContent = r.title;
      const badge = document.createElement("span");
      badge.className = "badge badge-neutral";
      badge.textContent = labels[r.record_type] || r.record_type;
      top.appendChild(title);
      top.appendChild(badge);

      const meta = document.createElement("div");
      meta.className = "vital-meta";
      meta.textContent = [r.record_date, r.facility_or_doctor].filter(Boolean).join(" · ");

      main.appendChild(top);
      if (meta.textContent) main.appendChild(meta);
      if (r.summary) {
        const sumEl = document.createElement("div");
        sumEl.className = "vault-record-summary";
        sumEl.textContent = r.summary;
        main.appendChild(sumEl);
      }

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn-ghost btn-sm";
      delBtn.textContent = "Delete";
      delBtn.addEventListener("click", async () => {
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
        try {
          const resp = await fetch(
            `/api/vault/records?id=${encodeURIComponent(r.id)}&profile_id=${encodeURIComponent(getProfileId())}`,
            { method: "DELETE" }
          );
          if (resp.ok) loadRecords();
        } catch (_) {}
      });

      row.appendChild(main);
      row.appendChild(delBtn);
      vaultRecordsList.appendChild(row);
    });
  }

  if (vpForm) {
    vpForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      showErr(vaultProfileError, "");
      if (vaultProfileSaved) vaultProfileSaved.classList.add("hidden");

      try {
        const resp = await fetch("/api/vault/profile", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            profile_id: getProfileId(),
            full_name: vpName.value.trim(),
            age_or_dob: vpAgeDob.value.trim(),
            blood_group: vpBloodGroup.value,
            allergies: vpAllergies.value.trim(),
            chronic_conditions: vpConditions.value.trim(),
            current_medications: vpMeds.value.trim(),
            emergency_contact_name: vpEmergName.value.trim(),
            emergency_contact_phone: vpEmergPhone.value.trim(),
          }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Failed to save profile");
        fillProfileForm(data.profile);
        if (vaultProfileSaved) {
          vaultProfileSaved.textContent = "Emergency profile saved.";
          vaultProfileSaved.classList.remove("hidden");
        }
      } catch (err) {
        showErr(vaultProfileError, err.message);
      }
    });
  }

  if (vrForm) {
    vrForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      showErr(vaultRecordError, "");
      const title = vrTitle.value.trim();
      if (!title) {
        showErr(vaultRecordError, "Enter a record title.");
        return;
      }
      try {
        const resp = await fetch("/api/vault/records", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            profile_id: getProfileId(),
            record_type: vrType.value,
            record_date: vrDate.value,
            title,
            facility_or_doctor: vrFacility.value.trim(),
            summary: vrSummary.value.trim(),
          }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Failed to save record");
        vrTitle.value = "";
        vrFacility.value = "";
        vrSummary.value = "";
        if (vaultRecordSaved) {
          vaultRecordSaved.textContent = "Saved to your Health Records vault.";
          vaultRecordSaved.classList.remove("hidden");
          setTimeout(() => vaultRecordSaved.classList.add("hidden"), 2800);
        }
        loadRecords();
      } catch (err) {
        showErr(vaultRecordError, err.message);
      }
    });
  }

  if (vpForm) {
    vpForm.querySelectorAll("input, select").forEach((el) => {
      el.addEventListener("input", updateDraftState);
      el.addEventListener("change", updateDraftState);
    });
  }

  if (vpAllergyChips && vpAllergies) {
    vpAllergyChips.querySelectorAll("[data-allergy]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const val = btn.dataset.allergy || "";
        if (val === "None") {
          vpAllergies.value = vpAllergies.value.trim().toLowerCase() === "none" ? "" : "None";
        } else {
          const parts = vpAllergies.value
            .split(",")
            .map((s) => s.trim())
            .filter((s) => s && s.toLowerCase() !== "none");
          const existsIdx = parts.findIndex((s) => s.toLowerCase() === val.toLowerCase());
          if (existsIdx >= 0) parts.splice(existsIdx, 1);
          else parts.push(val);
          vpAllergies.value = parts.join(", ");
        }
        updateDraftState();
      });
    });
  }

  if (vrSearchInput) {
    vrSearchInput.addEventListener("input", () => renderRecords(cachedRecords));
  }

  if (vrExportJsonBtn) {
    vrExportJsonBtn.addEventListener("click", () => {
      const payload = {
        exported_at: new Date().toISOString(),
        emergency_profile: readFormProfile(),
        records: cachedRecords,
      };
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "medicare_health_vault.json";
      a.click();
      URL.revokeObjectURL(url);
    });
  }

  window.addEventListener("rxhandbd:prefill-vault", (ev) => {
    const d = ev.detail || {};
    if (vrType && d.type) vrType.value = d.type;
    if (vrTitle && d.title) vrTitle.value = d.title;
    if (vrFacility && d.facility !== undefined) vrFacility.value = d.facility;
    if (vrSummary && d.summary !== undefined) vrSummary.value = d.summary;
    if (vrTitle) vrTitle.focus();
  });

  if (vrFilterType) {
    vrFilterType.addEventListener("change", loadRecords);
  }

  if (vaultPrintCardBtn) {
    vaultPrintCardBtn.addEventListener("click", () => window.print());
  }

  if (vaultCopyCardBtn) {
    vaultCopyCardBtn.addEventListener("click", async () => {
      const text = [
        `EMERGENCY MEDICAL CARD`,
        `Name: ${ecName ? ecName.textContent : ""}`,
        `Age/DOB: ${ecAgeDob ? ecAgeDob.textContent : ""}`,
        `Blood Group: ${ecBloodGroup ? ecBloodGroup.textContent : ""}`,
        `Allergies: ${ecAllergies ? ecAllergies.textContent : ""}`,
        `Conditions: ${ecConditions ? ecConditions.textContent : ""}`,
        `Medications: ${ecMeds ? ecMeds.textContent : ""}`,
        `Emergency Contact: ${ecContact ? ecContact.textContent : ""}`,
      ].join("\n");
      try {
        await navigator.clipboard.writeText(text);
        vaultCopyCardBtn.textContent = "Copied!";
        setTimeout(() => {
          vaultCopyCardBtn.textContent = "Copy Emergency Summary";
        }, 1500);
      } catch (_) {}
    });
  }

  window.addEventListener("rxhandbd:result", (ev) => {
    lastScanData = ev.detail;
    if (vaultImportScanBtn) vaultImportScanBtn.classList.remove("hidden");
  });

  if (vaultImportScanBtn) {
    vaultImportScanBtn.addEventListener("click", () => {
      if (!lastScanData) return;
      if (vrType) vrType.value = "prescription";
      if (lastScanData.mode === "gemini_full_prescription") {
        const d = lastScanData.data || {};
        const pi = d.patient_info || {};
        const meds = Array.isArray(d.medications) ? d.medications : [];
        if (vrTitle) vrTitle.value = pi.clinic_or_hospital ? `Rx · ${pi.clinic_or_hospital}` : "Scanned Prescription";
        if (vrFacility) vrFacility.value = pi.clinic_or_hospital || "";
        if (vrSummary) {
          vrSummary.value = meds
            .map((m) => [m.name, m.strength_or_form, m.dosage_or_frequency, m.duration].filter(Boolean).join(" "))
            .filter(Boolean)
            .join(" | ");
        }
      } else {
        if (vrTitle) vrTitle.value = `Scanned Medicine: ${lastScanData.prediction || ""}`;
        const ver = lastScanData.verification || {};
        const gen = (ver.generic && ver.generic.name) || "";
        if (vrSummary) {
          vrSummary.value = gen ? `${lastScanData.prediction} (Generic: ${gen})` : (lastScanData.prediction || "");
        }
      }
    });
  }

  window.addEventListener("medicare:profile-changed", () => {
    loadProfile();
    loadRecords();
  });

  loadProfile();
  loadRecords();
})();
