(() => {
  const hotlinesRow = document.getElementById("hotlinesRow");
  const medDirInput = document.getElementById("medDirInput");
  const medDirSearchBtn = document.getElementById("medDirSearchBtn");
  const medDirResults = document.getElementById("medDirResults");
  const medDetailPanel = document.getElementById("medDetailPanel");
  const medQuickChips = document.getElementById("medQuickChips");
  const medResultsCount = document.getElementById("medResultsCount");

  const useMyLocBtn = document.getElementById("useMyLocBtn");
  const placeQueryInput = document.getElementById("placeQueryInput");
  const searchPlaceBtn = document.getElementById("searchPlaceBtn");
  const placeQuickChips = document.getElementById("placeQuickChips");
  const currentLocationPill = document.getElementById("currentLocationPill");
  const nearbyFilterChips = document.getElementById("nearbyFilterChips");
  const nearbyKindSelect = document.getElementById("nearbyKindSelect");
  const findNearbyBtn = document.getElementById("findNearbyBtn");
  const nearbyStatusLabel = document.getElementById("nearbyStatusLabel");
  const nearbyResults = document.getElementById("nearbyResults");
  const healthcareMapEl = document.getElementById("healthcareMap");

  let leafletMap = null;
  let leafletMarkersLayer = null;
  let placeMarkerRefs = [];
  let hasAutoLoadedMap = false;

  const labTestSearch = document.getElementById("labTestSearch");
  const labTestsGrid = document.getElementById("labTestsGrid");

  let allLabTests = [];
  let customCoords = null;
  let geoRequestToken = 0;

  function renderHotlines(hotlines) {
    if (!hotlinesRow) return;
    hotlinesRow.innerHTML = "";
    hotlines.forEach((h) => {
      const card = document.createElement("div");
      card.className = "hotline-card";

      const info = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = `${h.title} · ${h.scope}`;
      const desc = document.createElement("div");
      desc.className = "muted";
      desc.textContent = h.details;
      info.appendChild(title);
      info.appendChild(desc);

      const callLink = document.createElement("a");
      callLink.className = "btn-emergency";
      callLink.href = `tel:${h.number}`;
      callLink.textContent = `Call ${h.number}`;

      card.appendChild(info);
      card.appendChild(callLink);
      hotlinesRow.appendChild(card);
    });
  }

  function renderLabTests(filterText = "") {
    if (!labTestsGrid) return;
    const q = filterText.trim().toLowerCase();
    const list = q
      ? allLabTests.filter(
          (t) =>
            t.name.toLowerCase().includes(q) ||
            t.sample.toLowerCase().includes(q) ||
            t.purpose.toLowerCase().includes(q) ||
            t.prep.toLowerCase().includes(q)
        )
      : allLabTests;

    labTestsGrid.innerHTML = "";
    if (!list.length) {
      labTestsGrid.innerHTML = '<div class="empty-note">No matching diagnostic test found.</div>';
      return;
    }

    list.forEach((t) => {
      const card = document.createElement("div");
      card.className = "lab-test-card";

      const head = document.createElement("div");
      head.className = "lab-test-head";
      const nameEl = document.createElement("strong");
      nameEl.textContent = t.name;
      const sampleBadge = document.createElement("span");
      sampleBadge.className = "badge badge-neutral";
      sampleBadge.textContent = t.sample;
      head.appendChild(nameEl);
      head.appendChild(sampleBadge);

      const prepEl = document.createElement("div");
      prepEl.className = "lab-test-prep";
      prepEl.textContent = `Prep: ${t.prep}`;

      const purposeEl = document.createElement("div");
      purposeEl.className = "lab-test-purpose";
      purposeEl.textContent = t.purpose;

      const noteEl = document.createElement("div");
      noteEl.className = "muted";
      noteEl.style.fontSize = "11.5px";
      noteEl.textContent = t.note;

      card.appendChild(head);
      card.appendChild(prepEl);
      card.appendChild(purposeEl);
      card.appendChild(noteEl);
      labTestsGrid.appendChild(card);
    });
  }

  async function loadOverview() {
    try {
      const resp = await fetch("/api/directory/overview");
      const data = await resp.json();
      if (!resp.ok) return;
      renderHotlines(data.hotlines || []);
      allLabTests = data.lab_tests || [];
      renderLabTests();
    } catch (_) {
      // ignore initial offline error
    }
  }

  let activeDetailReqId = 0;

  function renderMedicineDetail(m, verifiedData = null, loading = false, errorMsg = "") {
    if (!medDetailPanel) return;
    medDetailPanel.innerHTML = "";

    const header = document.createElement("div");
    header.className = "med-detail-header";

    const titleWrap = document.createElement("div");
    const h3 = document.createElement("h3");
    h3.textContent = `${m.brand_name}${m.strength ? " · " + m.strength : ""}`;
    const genSub = document.createElement("div");
    genSub.className = "med-detail-generic";
    genSub.textContent = m.generic_name || (verifiedData && verifiedData.generic && verifiedData.generic.name) || "Generic info pending";
    titleWrap.appendChild(h3);
    titleWrap.appendChild(genSub);

    const formBadge = document.createElement("span");
    formBadge.className = "pill pill-accent";
    formBadge.textContent = m.dosage_form || m.source || "BD";
    header.appendChild(titleWrap);
    header.appendChild(formBadge);
    medDetailPanel.appendChild(header);

    const statsGrid = document.createElement("div");
    statsGrid.className = "verify-grid";
    const stats = [
      { label: "Dosage Form", val: m.dosage_form || "—" },
      { label: "Strength", val: m.strength || "—" },
      { label: "Manufacturer", val: m.manufacturer || "—" },
      { label: "Price (BDT)", val: m.price_info || "Check pharmacy" },
    ];
    stats.forEach((s) => {
      const box = document.createElement("div");
      box.className = "verify-box";
      const l = document.createElement("div");
      l.className = "verify-box-label";
      l.textContent = s.label;
      const v = document.createElement("div");
      v.className = "verify-box-main";
      v.style.fontSize = "13.5px";
      v.textContent = s.val;
      box.appendChild(l);
      box.appendChild(v);
      statsGrid.appendChild(box);
    });
    medDetailPanel.appendChild(statsGrid);

    if (loading) {
      const loadBox = document.createElement("div");
      loadBox.className = "empty-note";
      loadBox.textContent = "Loading uses, drug class, safety warnings & official references...";
      medDetailPanel.appendChild(loadBox);
      return;
    }

    if (errorMsg) {
      const errBox = document.createElement("div");
      errBox.className = "warning-banner";
      errBox.textContent = `Could not fetch clinical details (${errorMsg}). Showing local catalog record.`;
      medDetailPanel.appendChild(errBox);
    }

    if (verifiedData) {
      const gen = verifiedData.generic || {};
      const clin = verifiedData.clinical || {};
      const brand = verifiedData.brand || {};
      const classes = Array.isArray(gen.drug_class) ? gen.drug_class : [];

      if (classes.length) {
        const clsWrap = document.createElement("div");
        clsWrap.className = "verify-chips";
        classes.forEach((c) => {
          const chip = document.createElement("span");
          chip.className = "verify-chip";
          chip.textContent = c;
          clsWrap.appendChild(chip);
        });
        medDetailPanel.appendChild(clsWrap);
      }

      const usesBox = document.createElement("div");
      usesBox.className = "med-detail-section";
      const uTitle = document.createElement("strong");
      uTitle.textContent = clin.indications ? "What It Is Used For" : "Clinical Summary";
      const uText = document.createElement("p");
      uText.textContent =
        clin.indications ||
        `${m.brand_name} contains ${m.generic_name || "active pharmaceutical ingredient"} (${m.dosage_form || "formulation"}). Check official MedEx / DailyMed links below or consult a pharmacist for exact indications.`;
      usesBox.appendChild(uTitle);
      usesBox.appendChild(uText);
      medDetailPanel.appendChild(usesBox);

      if (clin.warnings || clin.contraindications || clin.safety_note) {
        const warnBox = document.createElement("div");
        warnBox.className = "verify-warning-row";
        const wStrong = document.createElement("strong");
        wStrong.style.display = "block";
        wStrong.style.marginBottom = "4px";
        wStrong.textContent = "Safety & Warnings";
        const wText = document.createElement("div");
        wText.textContent = [clin.safety_note, clin.contraindications, clin.warnings].filter(Boolean).join(" · ");
        warnBox.appendChild(wStrong);
        warnBox.appendChild(wText);
        medDetailPanel.appendChild(warnBox);
      }

      const variants = Array.isArray(brand.variants) ? brand.variants : [];
      if (variants.length > 1) {
        const varBox = document.createElement("div");
        varBox.className = "med-detail-section";
        const vTitle = document.createElement("strong");
        vTitle.textContent = `Available Forms & Strengths (${variants.length})`;
        const vList = document.createElement("div");
        vList.className = "verify-chips";
        variants.forEach((v) => {
          const chip = document.createElement("span");
          chip.className = "pill pill-neutral";
          chip.textContent = [v.dosage_form, v.strength, v.price].filter(Boolean).join(" · ");
          vList.appendChild(chip);
        });
        varBox.appendChild(vTitle);
        varBox.appendChild(vList);
        medDetailPanel.appendChild(varBox);
      }

      const footer = document.createElement("div");
      footer.className = "verify-footer";
      const linksWrap = document.createElement("div");
      linksWrap.className = "verify-links";

      const links = verifiedData.links || {};
      const linkLabels = {
        medex: "MedEx BD ↗",
        dailymed: "NIH DailyMed ↗",
        pubchem: "PubChem ↗",
      };
      Object.entries(linkLabels).forEach(([k, label]) => {
        if (links[k]) {
          const a = document.createElement("a");
          a.className = "verify-link";
          a.href = links[k];
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = label;
          linksWrap.appendChild(a);
        }
      });
      footer.appendChild(linksWrap);

      const saveRecBtn = document.createElement("button");
      saveRecBtn.type = "button";
      saveRecBtn.className = "btn-secondary btn-sm";
      saveRecBtn.textContent = "Save to Records";
      saveRecBtn.addEventListener("click", () => {
        window.dispatchEvent(
          new CustomEvent("rxhandbd:prefill-vault", {
            detail: {
              type: "prescription",
              title: `Medicine: ${m.brand_name}${m.strength ? " " + m.strength : ""}`,
              facility: m.manufacturer || "",
              summary: [
                m.generic_name ? `Generic: ${m.generic_name}` : "",
                m.dosage_form || "",
                m.price_info ? `Price: ${m.price_info}` : "",
              ]
                .filter(Boolean)
                .join(" · "),
            },
          })
        );
        const navBtn = document.querySelector('[data-nav-page="vault"]');
        if (navBtn) navBtn.click();
      });
      footer.appendChild(saveRecBtn);

      const pharmBtn = document.createElement("button");
      pharmBtn.type = "button";
      pharmBtn.className = "btn-teal btn-sm";
      pharmBtn.textContent = "Find Pharmacy";
      pharmBtn.addEventListener("click", () => {
        setNearbyKind("pharmacy", Boolean(customCoords));
        const navBtn = document.querySelector('[data-nav-page="healthcare"]');
        if (navBtn) navBtn.click();
      });
      footer.appendChild(pharmBtn);

      if (m.generic_name) {
        const altBtn = document.createElement("button");
        altBtn.type = "button";
        altBtn.className = "btn-secondary btn-sm";
        altBtn.textContent = `Other ${m.generic_name} Brands`;
        altBtn.addEventListener("click", () => {
          if (medDirInput) {
            medDirInput.value = m.generic_name;
            searchMedicines(true);
          }
        });
        footer.appendChild(altBtn);
      }
      medDetailPanel.appendChild(footer);
    }
  }

  async function selectMedicine(m, rowEl) {
    if (medDirResults) {
      medDirResults.querySelectorAll(".dir-item-row").forEach((r) => r.classList.remove("selected"));
    }
    if (rowEl) rowEl.classList.add("selected");

    const reqId = ++activeDetailReqId;
    renderMedicineDetail(m, null, true);

    if (window.innerWidth <= 900 && medDetailPanel) {
      medDetailPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    const queryStr = `${m.brand_name}${m.strength ? " " + m.strength : ""}`.trim();
    try {
      const resp = await fetch(`/api/verify_medicine?q=${encodeURIComponent(queryStr)}&remote=1`);
      const data = await resp.json();
      if (reqId !== activeDetailReqId) return;
      if (!resp.ok) throw new Error(data.error || "Verification lookup failed");
      renderMedicineDetail(m, data, false);
    } catch (err) {
      if (reqId !== activeDetailReqId) return;
      renderMedicineDetail(m, null, false, err.message);
    }
  }

  let medSearchTimer = null;

  async function searchMedicines(autoSelectFirst = false) {
    const q = (medDirInput && medDirInput.value ? medDirInput.value : "").trim();
    if (medQuickChips) {
      medQuickChips.querySelectorAll("[data-med-query]").forEach((btn) => {
        btn.classList.toggle("active", (btn.dataset.medQuery || "").toLowerCase() === q.toLowerCase());
      });
    }
    if (q.length < 2) {
      if (medResultsCount) medResultsCount.classList.add("hidden");
      medDirResults.innerHTML = '<div class="empty-note">Enter at least 2 characters to search.</div>';
      return;
    }
    medDirResults.innerHTML = '<div class="empty-note">Searching BD catalog...</div>';
    try {
      const resp = await fetch(`/api/directory/medicines?q=${encodeURIComponent(q)}&limit=25`);
      const data = await resp.json();
      const rows = data.results || [];
      if (medResultsCount) {
        medResultsCount.textContent = `${rows.length} ${rows.length === 1 ? "match" : "matches"}`;
        medResultsCount.classList.remove("hidden");
      }
      medDirResults.innerHTML = "";
      if (!rows.length) {
        medDirResults.innerHTML = '<div class="empty-note">No matching brand or generic found in local BD catalog.</div>';
        return;
      }
      let firstRowEl = null;
      rows.forEach((m, idx) => {
        const row = document.createElement("div");
        row.className = "dir-item-row dir-item-clickable";
        row.setAttribute("role", "button");
        row.setAttribute("tabindex", "0");

        const top = document.createElement("div");
        top.className = "dir-item-top";
        const name = document.createElement("strong");
        name.textContent = `${m.brand_name}${m.strength ? " · " + m.strength : ""}`;
        const form = document.createElement("span");
        form.className = "badge badge-neutral";
        form.textContent = m.dosage_form || m.source;
        top.appendChild(name);
        top.appendChild(form);

        const sub = document.createElement("div");
        sub.className = "dir-item-sub";
        sub.textContent = [
          m.generic_name ? `Generic: ${m.generic_name}` : "",
          m.manufacturer || "",
          m.price_info ? `Price: ${m.price_info}` : "",
        ]
          .filter(Boolean)
          .join(" · ");

        const cta = document.createElement("div");
        cta.className = "dir-item-cta";
        cta.textContent = "Click for uses, warnings & details →";

        row.appendChild(top);
        row.appendChild(sub);
        row.appendChild(cta);

        row.addEventListener("click", () => selectMedicine(m, row));
        row.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            selectMedicine(m, row);
          }
        });

        if (idx === 0) firstRowEl = row;
        medDirResults.appendChild(row);
      });

      if (autoSelectFirst && firstRowEl) {
        selectMedicine(rows[0], firstRowEl);
      }
    } catch (err) {
      medDirResults.innerHTML = `<div class="empty-note">Lookup error: ${err.message}</div>`;
    }
  }

  function renderInteractiveMap(centerLat, centerLon, centerLabel, places = []) {
    if (!healthcareMapEl) return;
    const latN = Number(centerLat);
    const lonN = Number(centerLon);
    if (!Number.isFinite(latN) || !Number.isFinite(lonN)) return;

    placeMarkerRefs = [];

    if (typeof window.L !== "undefined") {
      if (!leafletMap) {
        leafletMap = window.L.map(healthcareMapEl, { zoomControl: true }).setView([latN, lonN], 14);
        const osmStandard = window.L.tileLayer(
          "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
          {
            maxZoom: 19,
            attribution: "&copy; OpenStreetMap contributors",
          }
        );
        const esriStreet = window.L.tileLayer(
          "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
          {
            maxZoom: 19,
            attribution: "Tiles &copy; Esri",
          }
        );
        osmStandard.addTo(leafletMap);
        window.L.control.layers(
          {
            "OpenStreetMap": osmStandard,
            "Esri Street Map": esriStreet,
          },
          null,
          { position: "topright" }
        ).addTo(leafletMap);
        leafletMarkersLayer = window.L.layerGroup().addTo(leafletMap);

        leafletMap.on("click", async (evt) => {
          const cLat = evt.latlng.lat;
          const cLon = evt.latlng.lng;
          const label = await resolvePlaceLabel(cLat, cLon, "Pinned Map Location");
          setCustomLocation(cLat, cLon, label);
          searchNearby(cLat, cLon, label);
        });
      } else {
        leafletMap.setView([latN, lonN], 14);
        leafletMarkersLayer.clearLayers();
      }

      setTimeout(() => {
        if (leafletMap) leafletMap.invalidateSize();
      }, 60);

      const userMarker = window.L.circleMarker([latN, lonN], {
        radius: 9,
        color: "#ffffff",
        weight: 3,
        fillColor: "#123d35",
        fillOpacity: 1,
      }).addTo(leafletMarkersLayer);
      userMarker.bindPopup(`<strong>${centerLabel || "Selected Location"}</strong><br/>${latN.toFixed(4)}, ${lonN.toFixed(4)}`).openPopup();

      const boundsPts = [[latN, lonN]];
      places.forEach((p, idx) => {
        const pLat = Number(p.lat);
        const pLon = Number(p.lon);
        if (!Number.isFinite(pLat) || !Number.isFinite(pLon)) return;
        boundsPts.push([pLat, pLon]);
        const isHospital = p.amenity === "hospital" || p.amenity === "clinic";
        const marker = window.L.circleMarker([pLat, pLon], {
          radius: 8,
          color: "#ffffff",
          weight: 2,
          fillColor: isHospital ? "#b91c1c" : "#0d9488",
          fillOpacity: 0.95,
        }).addTo(leafletMarkersLayer);
        marker.bindPopup(
          `<strong>${p.name}</strong><br/>${p.amenity} · ${p.distance_km} km` +
            (p.address ? `<br/>${p.address}` : "") +
            (p.phone ? `<br/>Tel: ${p.phone}` : "") +
            `<br/><a href="${p.maps_url}" target="_blank" rel="noopener noreferrer">Open in Google Maps ↗</a>`
        );
        placeMarkerRefs[idx] = marker;
      });

      if (boundsPts.length > 1) {
        leafletMap.fitBounds(boundsPts, { padding: [32, 32], maxZoom: 15 });
      }
      return;
    }

    // Fallback interactive SVG radar map if Leaflet CDN is unavailable
    const w = 480;
    const h = 340;
    const cx = w / 2;
    const cy = h / 2;
    const maxKm = Math.max(2.0, ...places.map((p) => Number(p.distance_km) || 0), 3.5);
    const scale = 130 / maxKm;
    const cosLat = Math.cos((latN * Math.PI) / 180) || 1;

    const svgNS = "http://www.w3.org/2000/svg";
    healthcareMapEl.innerHTML = "";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    svg.setAttribute("style", "width:100%;height:100%;display:block;background:#edf2f0;");

    [1, 2, 3].forEach((km) => {
      const r = km * scale;
      if (r < 155) {
        const c = document.createElementNS(svgNS, "circle");
        c.setAttribute("cx", cx);
        c.setAttribute("cy", cy);
        c.setAttribute("r", r.toFixed(1));
        c.setAttribute("fill", "none");
        c.setAttribute("stroke", "#c8d5cd");
        c.setAttribute("stroke-dasharray", "4 4");
        svg.appendChild(c);
      }
    });

    places.forEach((p, idx) => {
      const dxKm = (Number(p.lon) - lonN) * 111.32 * cosLat;
      const dyKm = (latN - Number(p.lat)) * 110.57;
      const px = Math.max(18, Math.min(w - 18, cx + dxKm * scale));
      const py = Math.max(18, Math.min(h - 18, cy + dyKm * scale));
      const isHospital = p.amenity === "hospital" || p.amenity === "clinic";

      const dot = document.createElementNS(svgNS, "circle");
      dot.setAttribute("cx", px.toFixed(1));
      dot.setAttribute("cy", py.toFixed(1));
      dot.setAttribute("r", "7");
      dot.setAttribute("fill", isHospital ? "#b91c1c" : "#0d9488");
      dot.setAttribute("stroke", "#ffffff");
      dot.setAttribute("stroke-width", "2");
      dot.style.cursor = "pointer";
      const titleEl = document.createElementNS(svgNS, "title");
      titleEl.textContent = `${p.name} (${p.distance_km} km)`;
      dot.appendChild(titleEl);
      dot.addEventListener("click", () => {
        const row = nearbyResults && nearbyResults.children[idx];
        if (row) row.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
      svg.appendChild(dot);
    });

    const centerDot = document.createElementNS(svgNS, "circle");
    centerDot.setAttribute("cx", cx);
    centerDot.setAttribute("cy", cy);
    centerDot.setAttribute("r", "9");
    centerDot.setAttribute("fill", "#123d35");
    centerDot.setAttribute("stroke", "#ffffff");
    centerDot.setAttribute("stroke-width", "3");
    svg.appendChild(centerDot);
    healthcareMapEl.appendChild(svg);
  }

  async function searchNearby(lat, lon, label) {
    const kind = nearbyKindSelect ? nearbyKindSelect.value : "all";
    renderInteractiveMap(lat, lon, label, []);
    if (nearbyStatusLabel) nearbyStatusLabel.textContent = `Searching nearby ${kind} around ${label}...`;
    if (nearbyResults) nearbyResults.innerHTML = '<div class="empty-note">Querying nearby facilities...</div>';

    try {
      const resp = await fetch(
        `/api/directory/nearby?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}&kind=${encodeURIComponent(kind)}&radius=3500`
      );
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Nearby lookup failed");

      const places = data.places || [];
      if (data.error) {
        if (nearbyStatusLabel) nearbyStatusLabel.textContent = data.error;
        nearbyResults.innerHTML = "";
        if (data.fallback_maps_url) {
          const a = document.createElement("a");
          a.className = "verify-link";
          a.href = data.fallback_maps_url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = "Search Nearby on Google Maps ↗";
          nearbyResults.appendChild(a);
        }
        return;
      }

      renderInteractiveMap(lat, lon, label, places);

      if (nearbyStatusLabel) {
        nearbyStatusLabel.textContent = `Found ${places.length} facilities near ${label} (${data.source})`;
      }
      nearbyResults.innerHTML = "";
      if (!places.length) {
        nearbyResults.innerHTML = '<div class="empty-note">No tagged facilities found within 3.5 km on OpenStreetMap.</div>';
        return;
      }

      places.forEach((p, idx) => {
        const row = document.createElement("div");
        row.className = "dir-item-row dir-item-clickable";

        const top = document.createElement("div");
        top.className = "dir-item-top";
        const title = document.createElement("strong");
        title.textContent = p.name;
        const dist = document.createElement("span");
        dist.className = "badge badge-ok";
        dist.textContent = `${p.distance_km} km · ${p.amenity}`;
        top.appendChild(title);
        top.appendChild(dist);

        const sub = document.createElement("div");
        sub.className = "dir-item-sub";
        sub.textContent = [p.address, p.phone ? `Tel: ${p.phone}` : "", p.opening_hours ? `Hours: ${p.opening_hours}` : ""]
          .filter(Boolean)
          .join(" · ");

        const links = document.createElement("div");
        links.className = "dir-item-links";
        const gLink = document.createElement("a");
        gLink.className = "verify-link";
        gLink.href = p.maps_url;
        gLink.target = "_blank";
        gLink.rel = "noopener noreferrer";
        gLink.textContent = "Google Maps ↗";
        const oLink = document.createElement("a");
        oLink.className = "verify-link";
        oLink.href = p.osm_url;
        oLink.target = "_blank";
        oLink.rel = "noopener noreferrer";
        oLink.textContent = "OpenStreetMap ↗";
        links.appendChild(gLink);
        links.appendChild(oLink);

        row.appendChild(top);
        if (sub.textContent) row.appendChild(sub);
        row.appendChild(links);

        row.addEventListener("click", (e) => {
          if (e.target.closest("a")) return;
          nearbyResults.querySelectorAll(".dir-item-row").forEach((r) => r.classList.remove("selected"));
          row.classList.add("selected");
          if (leafletMap && placeMarkerRefs[idx]) {
            leafletMap.setView([p.lat, p.lon], 16);
            placeMarkerRefs[idx].openPopup();
          }
        });

        nearbyResults.appendChild(row);
      });
    } catch (err) {
      if (nearbyStatusLabel) nearbyStatusLabel.textContent = err.message;
      nearbyResults.innerHTML = "";
    }
  }

  if (medDirSearchBtn) {
    medDirSearchBtn.addEventListener("click", () => searchMedicines(true));
  }
  if (medDirInput) {
    medDirInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        clearTimeout(medSearchTimer);
        searchMedicines(true);
      }
    });
    medDirInput.addEventListener("input", () => {
      clearTimeout(medSearchTimer);
      if ((medDirInput.value || "").trim().length >= 2) {
        medSearchTimer = setTimeout(() => searchMedicines(false), 260);
      }
    });
  }
  if (medQuickChips) {
    medQuickChips.querySelectorAll("[data-med-query]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (medDirInput) medDirInput.value = btn.dataset.medQuery || "";
        searchMedicines(true);
      });
    });
  }

  function setCustomLocation(lat, lon, label) {
    customCoords = { lat, lon, label };
    if (currentLocationPill) {
      currentLocationPill.textContent = `Your Location: ${label}`;
    }
  }

  async function resolvePlaceLabel(lat, lon, fallbackLabel) {
    try {
      const resp = await fetch(`/api/directory/reverse?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`);
      const data = await resp.json();
      if (data && data.found && data.label) return data.label;
    } catch {
      // ignore
    }
    return fallbackLabel;
  }

  async function detectApproximateIpLocation(reasonMsg = "", reqToken = geoRequestToken) {
    if (reqToken !== geoRequestToken) return false;
    if (nearbyStatusLabel) {
      nearbyStatusLabel.textContent = reasonMsg
        ? `${reasonMsg} Detecting approximate area via network...`
        : "Detecting your approximate location...";
    }
    try {
      const resp = await fetch("/api/directory/locate");
      const data = await resp.json();
      if (reqToken !== geoRequestToken) return false;
      if (data && data.found) {
        const lbl = `${data.label} (approx.)`;
        setCustomLocation(data.lat, data.lon, lbl);
        searchNearby(data.lat, data.lon, lbl);
        return true;
      }
    } catch {
      // try client-side fallback below
    }

    const clientGeoProviders = [
      "https://get.geojs.io/v1/ip/geo.json",
      "https://ipapi.co/json/",
    ];
    for (const url of clientGeoProviders) {
      try {
        const r = await fetch(url);
        if (!r.ok) continue;
        const d = await r.json();
        if (reqToken !== geoRequestToken) return false;
        const lat = Number(d.latitude ?? d.lat);
        const lon = Number(d.longitude ?? d.lon);
        if (Number.isFinite(lat) && Number.isFinite(lon)) {
          const label = [d.city, d.region, d.country_name || d.country].filter(Boolean).join(", ") || "Approximate Location";
          const lbl = `${label} (approx.)`;
          setCustomLocation(lat, lon, lbl);
          searchNearby(lat, lon, lbl);
          return true;
        }
      } catch {
        // try next
      }
    }

    if (reqToken === geoRequestToken && nearbyStatusLabel) {
      nearbyStatusLabel.textContent = "Could not auto-detect your location. Type your area/city above or click on the map.";
    }
    return false;
  }

  async function searchAreaByName() {
    const q = (placeQueryInput && placeQueryInput.value ? placeQueryInput.value : "").trim();
    if (q.length < 2) {
      if (nearbyStatusLabel) nearbyStatusLabel.textContent = "Enter an area, street, or city name (at least 2 characters).";
      return;
    }
    const reqToken = ++geoRequestToken;
    if (nearbyStatusLabel) nearbyStatusLabel.textContent = `Finding "${q}" on OpenStreetMap...`;
    try {
      const resp = await fetch(`/api/directory/geocode?q=${encodeURIComponent(q)}`);
      const data = await resp.json();
      if (reqToken !== geoRequestToken) return;
      if (!resp.ok || !data.found) {
        throw new Error(data.error || `Could not find "${q}"`);
      }
      const shortLabel = String(data.label || q).split(",").slice(0, 2).join(", ");
      setCustomLocation(data.lat, data.lon, shortLabel);
      searchNearby(data.lat, data.lon, shortLabel);
    } catch (err) {
      if (reqToken === geoRequestToken && nearbyStatusLabel) nearbyStatusLabel.textContent = err.message;
    }
  }

  if (searchPlaceBtn) {
    searchPlaceBtn.addEventListener("click", searchAreaByName);
  }
  if (placeQueryInput) {
    placeQueryInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        searchAreaByName();
      }
    });
  }

  if (findNearbyBtn) {
    findNearbyBtn.addEventListener("click", () => {
      if (customCoords) {
        searchNearby(customCoords.lat, customCoords.lon, customCoords.label || "Your Location");
        return;
      }
      detectUserLocation();
    });
  }

  function setNearbyKind(kind, triggerSearch = true) {
    if (nearbyKindSelect) nearbyKindSelect.value = kind;
    if (nearbyFilterChips) {
      nearbyFilterChips.querySelectorAll("[data-kind]").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.kind === kind);
      });
    }
    if (triggerSearch) {
      if (customCoords) {
        searchNearby(customCoords.lat, customCoords.lon, customCoords.label || "Your Location");
      } else {
        detectUserLocation();
      }
    }
  }

  if (nearbyFilterChips) {
    nearbyFilterChips.querySelectorAll("[data-kind]").forEach((btn) => {
      btn.addEventListener("click", () => setNearbyKind(btn.dataset.kind || "all", true));
    });
  }

  if (placeQuickChips) {
    placeQuickChips.querySelectorAll("[data-place-query]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (placeQueryInput) placeQueryInput.value = btn.dataset.placeQuery || "";
        searchAreaByName();
      });
    });
  }

  window.addEventListener("rxhandbd:explore-medicine", (ev) => {
    const q = (ev.detail && ev.detail.query ? String(ev.detail.query) : "").trim();
    if (!q || !medDirInput) return;
    medDirInput.value = q;
    const navBtn = document.querySelector('[data-nav-page="medicines"]');
    if (navBtn) navBtn.click();
    searchMedicines(true);
  });

  if (nearbyKindSelect) {
    nearbyKindSelect.addEventListener("change", () => setNearbyKind(nearbyKindSelect.value, true));
  }

  function detectUserLocation() {
    const reqToken = ++geoRequestToken;
    if (currentLocationPill) currentLocationPill.textContent = "Detecting your location...";
    if (!navigator.geolocation) {
      detectApproximateIpLocation("Browser GPS unavailable.", reqToken);
      return;
    }
    if (nearbyStatusLabel) nearbyStatusLabel.textContent = "Detecting your location...";
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        if (reqToken !== geoRequestToken) return;
        const gLat = pos.coords.latitude;
        const gLon = pos.coords.longitude;
        const label = await resolvePlaceLabel(gLat, gLon, "Your Location");
        if (reqToken !== geoRequestToken) return;
        setCustomLocation(gLat, gLon, label);
        searchNearby(gLat, gLon, label);
      },
      () => {
        detectApproximateIpLocation("Browser GPS denied or timed out.", reqToken);
      },
      { enableHighAccuracy: true, timeout: 6500, maximumAge: 60000 }
    );
  }

  if (useMyLocBtn) {
    useMyLocBtn.addEventListener("click", detectUserLocation);
  }

  function ensureHealthcareMapReady() {
    if (leafletMap) {
      setTimeout(() => leafletMap.invalidateSize(), 80);
    }
    if (!hasAutoLoadedMap) {
      hasAutoLoadedMap = true;
      detectUserLocation();
    }
  }

  document.querySelectorAll('[data-nav-page="healthcare"], [data-page="healthcare"]').forEach((btn) => {
    btn.addEventListener("click", () => {
      setTimeout(ensureHealthcareMapReady, 60);
    });
  });
  window.addEventListener("hashchange", () => {
    if (window.location.hash === "#healthcare") {
      setTimeout(ensureHealthcareMapReady, 60);
    }
  });
  if (window.location.hash === "#healthcare") {
    setTimeout(ensureHealthcareMapReady, 120);
  }

  if (labTestSearch) {
    labTestSearch.addEventListener("input", () => renderLabTests(labTestSearch.value));
  }

  loadOverview();
})();
