(() => {
  const TOKEN_KEY = "medicare_auth_token";
  const PROFILE_KEY = "rxhandbd_profile_id";

  const PAGE_IDS = [
    "home",
    "features",
    "about",
    "contact",
    "login",
    "register",
    "scanner",
    "medicines",
    "vitals",
    "vault",
    "healthcare",
    "tools",
  ];

  const pageEls = {};
  PAGE_IDS.forEach((id) => {
    pageEls[id] = document.getElementById(`page-${id}`);
  });

  const navLinks = document.querySelectorAll("[data-nav-page]");
  const portalBtns = document.querySelectorAll(".portal-nav-btn[data-page]");
  const mobileBottomBtns = document.querySelectorAll(".mobile-bottom-btn[data-nav-page]");
  const mobileToolCards = document.querySelectorAll(".mobile-tool-card[data-nav-page]");
  const mobileToolsBtn = document.getElementById("mobileToolsBtn");
  const mobileToolsSheet = document.getElementById("mobileToolsSheet");
  const mobileToolsBackdrop = document.getElementById("mobileToolsBackdrop");
  const closeMobileToolsBtn = document.getElementById("closeMobileToolsBtn");
  const workspaceShell = document.getElementById("workspaceShell");
  const sidebarToggleBtn = document.getElementById("sidebarToggleBtn");
  const themeToggleBtn = document.getElementById("themeToggleBtn");
  const headerPageCrumb = document.getElementById("headerPageCrumb");
  let themeRunCounter = 0;
  let themeSwapTimer = null;
  let themeFxRaf = null;
  let themeFxCanvas = null;

  function syncThemeUI() {
    const isDark = document.documentElement.classList.contains("theme-dark");
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", isDark ? "#0b1311" : "#f7f8f5");
    if (themeToggleBtn) {
      themeToggleBtn.setAttribute("aria-pressed", isDark ? "true" : "false");
      themeToggleBtn.setAttribute("aria-label", isDark ? "Pull chain to switch to Light Mode" : "Pull chain to switch to Dark Mode");
      themeToggleBtn.setAttribute("title", isDark ? "Pull chain to switch to Light Mode (/)" : "Pull chain to switch to Dark Mode (/dark)");
    }
  }

  function ensureLampCanvas() {
    if (!themeFxCanvas) {
      themeFxCanvas = document.createElement("canvas");
      themeFxCanvas.id = "themeLampCanvas";
      themeFxCanvas.setAttribute("aria-hidden", "true");
      themeFxCanvas.style.cssText =
        "position:fixed;inset:0;width:100vw;height:100vh;pointer-events:none;z-index:9999;display:none;";
      document.body.appendChild(themeFxCanvas);
    }
    return themeFxCanvas;
  }

  function applyThemeState(nextDark) {
    document.documentElement.classList.toggle("theme-dark", nextDark);
    const nextPath = nextDark ? "/dark" : "/";
    const hash = window.location.hash || "";
    if (window.location.pathname !== nextPath) {
      history.replaceState(null, "", `${nextPath}${hash}`);
    }
    syncThemeUI();
    window.dispatchEvent(new CustomEvent("medicare:theme-changed", { detail: { dark: nextDark } }));
  }

  if (themeToggleBtn) {
    syncThemeUI();
    themeToggleBtn.addEventListener("click", (e) => {
      themeRunCounter += 1;
      const myRun = themeRunCounter;
      if (themeSwapTimer) {
        clearTimeout(themeSwapTimer);
        themeSwapTimer = null;
      }
      if (themeFxRaf) {
        cancelAnimationFrame(themeFxRaf);
        themeFxRaf = null;
      }

      const nextDark = !document.documentElement.classList.contains("theme-dark");
      if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        themeToggleBtn.classList.remove("yanked");
        if (themeFxCanvas) themeFxCanvas.style.display = "none";
        applyThemeState(nextDark);
        return;
      }

      const rect = themeToggleBtn.getBoundingClientRect();
      const ox = e.clientX > 0 ? e.clientX : rect.left + rect.width / 2;
      const oy = rect.top + Math.min(rect.height * 0.72, 34);

      themeToggleBtn.classList.add("yanked");
      themeSwapTimer = setTimeout(() => {
        if (myRun !== themeRunCounter) return;
        themeSwapTimer = null;
        applyThemeState(nextDark);
        requestAnimationFrame(() => {
          if (myRun === themeRunCounter) themeToggleBtn.classList.remove("yanked");
        });

        const canvas = ensureLampCanvas();
        const w = window.innerWidth;
        const h = window.innerHeight;
        canvas.width = w;
        canvas.height = h;
        canvas.style.display = "block";
        const ctx = canvas.getContext("2d");
        const maxR = Math.hypot(Math.max(ox, w - ox), Math.max(oy, h - oy));
        const start = performance.now();
        const dur = 420;

        const drawBeam = (now) => {
          if (myRun !== themeRunCounter) return;
          const p = Math.min(1, (now - start) / dur);
          ctx.clearRect(0, 0, w, h);
          const alpha = (1 - p) * (nextDark ? 0.34 : 0.42);
          const grad = ctx.createRadialGradient(ox, oy, 6, ox, oy + 140, maxR);
          grad.addColorStop(0, nextDark ? `rgba(11,19,17,${alpha})` : `rgba(251,191,36,${alpha})`);
          grad.addColorStop(0.55, nextDark ? `rgba(11,19,17,${alpha * 0.4})` : `rgba(253,230,138,${alpha * 0.3})`);
          grad.addColorStop(1, "rgba(0,0,0,0)");
          ctx.fillStyle = grad;
          ctx.fillRect(0, 0, w, h);

          if (p < 1) {
            themeFxRaf = requestAnimationFrame(drawBeam);
          } else {
            themeFxRaf = null;
            canvas.style.display = "none";
          }
        };
        themeFxRaf = requestAnimationFrame(drawBeam);
      }, 120);
    });
  }
  const mobileMenuBtn = document.getElementById("mobileMenuBtn");
  const mobileDrawer = document.getElementById("mobileDrawer");

  const PAGE_LABELS = {
    home: "Home",
    features: "Features",
    about: "About",
    contact: "Contact",
    login: "Login",
    register: "Get Started",
    scanner: "Prescription Scanner",
    medicines: "Medicine Explorer",
    vitals: "Health Tracker",
    vault: "Health Records",
    healthcare: "Find Healthcare",
    tools: "Health Tools",
  };

  const SIDEBAR_STORAGE_KEY = "medicare_sidebar_collapsed";
  if (workspaceShell && sidebarToggleBtn) {
    const savedCollapsed = localStorage.getItem(SIDEBAR_STORAGE_KEY) === "1";
    workspaceShell.classList.toggle("sidebar-collapsed", savedCollapsed);
    sidebarToggleBtn.setAttribute("aria-expanded", savedCollapsed ? "false" : "true");
    sidebarToggleBtn.addEventListener("click", () => {
      const collapsed = workspaceShell.classList.toggle("sidebar-collapsed");
      sidebarToggleBtn.setAttribute("aria-expanded", collapsed ? "false" : "true");
      localStorage.setItem(SIDEBAR_STORAGE_KEY, collapsed ? "1" : "0");
      setTimeout(() => window.dispatchEvent(new Event("resize")), 180);
    });
  }

  function setToolsSheetOpen(open) {
    if (!mobileToolsSheet || !mobileToolsBackdrop || !mobileToolsBtn) return;
    mobileToolsSheet.classList.toggle("hidden", !open);
    mobileToolsBackdrop.classList.toggle("hidden", !open);
    mobileToolsBtn.setAttribute("aria-expanded", open ? "true" : "false");
  }

  if (mobileToolsBtn) {
    mobileToolsBtn.addEventListener("click", () => {
      const isOpen = mobileToolsSheet && !mobileToolsSheet.classList.contains("hidden");
      setDrawerOpen(false);
      setToolsSheetOpen(!isOpen);
    });
  }
  if (closeMobileToolsBtn) {
    closeMobileToolsBtn.addEventListener("click", () => setToolsSheetOpen(false));
  }
  if (mobileToolsBackdrop) {
    mobileToolsBackdrop.addEventListener("click", () => setToolsSheetOpen(false));
  }

  const authGuestActions = document.getElementById("authGuestActions");
  const authUserActions = document.getElementById("authUserActions");
  const navUserLabel = document.getElementById("navUserLabel");
  const navLogoutBtn = document.getElementById("navLogoutBtn");

  function setDrawerOpen(open) {
    if (!mobileDrawer || !mobileMenuBtn) return;
    mobileDrawer.classList.toggle("hidden", !open);
    mobileMenuBtn.setAttribute("aria-expanded", open ? "true" : "false");
  }

  function navigateTo(pageId, pushHash = true) {
    const target = PAGE_IDS.includes(pageId) ? pageId : "home";
    PAGE_IDS.forEach((id) => {
      if (pageEls[id]) pageEls[id].classList.toggle("hidden", id !== target);
    });

    document.querySelectorAll(".nav-link[data-nav-page]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.navPage === target);
    });
    portalBtns.forEach((btn) => {
      const isOn = btn.dataset.page === target;
      btn.classList.toggle("active", isOn);
      if (isOn) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    mobileBottomBtns.forEach((btn) => {
      const isOn = btn.dataset.navPage === target;
      btn.classList.toggle("active", isOn);
      if (isOn) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    mobileToolCards.forEach((btn) => {
      const isOn = btn.dataset.navPage === target;
      btn.classList.toggle("active", isOn);
      if (isOn) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    if (mobileToolsBtn) {
      mobileToolsBtn.classList.toggle("active", target === "healthcare" || target === "tools");
    }
    if (headerPageCrumb) {
      headerPageCrumb.textContent = PAGE_LABELS[target] || "Home";
    }

    setDrawerOpen(false);
    setToolsSheetOpen(false);
    if (pushHash && window.location.hash !== `#${target}`) {
      history.replaceState(null, "", `#${target}`);
    }
    window.scrollTo({ top: 0, behavior: "auto" });
  }

  navLinks.forEach((el) => {
    el.addEventListener("click", (e) => {
      const target = el.dataset.navPage;
      if (!target) return;
      if (el.tagName === "A") e.preventDefault();
      navigateTo(target);
    });
  });

  portalBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.page) navigateTo(btn.dataset.page);
    });
  });

  document.querySelectorAll("[data-scroll-target]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.scrollTarget;
      navigateTo("home");
      setTimeout(() => {
        const el = document.getElementById(id);
        if (el) el.scrollIntoView({ behavior: "smooth" });
      }, 40);
    });
  });

  if (mobileMenuBtn) {
    mobileMenuBtn.addEventListener("click", () => {
      const isOpen = mobileDrawer && !mobileDrawer.classList.contains("hidden");
      setDrawerOpen(!isOpen);
    });
  }

  // Health Tools Sub-tabs
  const toolTabBtns = document.querySelectorAll("[data-tool-tab]");
  const toolPanels = {
    calculators: document.getElementById("tool-panel-calculators"),
    firstaid: document.getElementById("tool-panel-firstaid"),
    labprep: document.getElementById("tool-panel-labprep"),
  };

  toolTabBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.toolTab;
      toolTabBtns.forEach((b) => b.classList.toggle("active", b.dataset.toolTab === key));
      Object.entries(toolPanels).forEach(([k, panel]) => {
        if (panel) panel.classList.toggle("hidden", k !== key);
      });
    });
  });

  // Auth State Management
  function setLoggedInUser(user, token) {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    const prevProfileId = localStorage.getItem(PROFILE_KEY) || "";
    if (user && user.profile_id) {
      localStorage.setItem(PROFILE_KEY, user.profile_id);
    } else if (!user && prevProfileId.startsWith("u_")) {
      localStorage.removeItem(PROFILE_KEY);
    }
    const nextProfileId = localStorage.getItem(PROFILE_KEY) || "";
    if (prevProfileId !== nextProfileId) {
      window.dispatchEvent(new CustomEvent("medicare:profile-changed", { detail: { profileId: nextProfileId } }));
    }
    if (authGuestActions) authGuestActions.classList.toggle("hidden", !!user);
    if (authUserActions) authUserActions.classList.toggle("hidden", !user);
    if (navUserLabel && user) {
      const roleCap = user.role ? user.role.charAt(0).toUpperCase() + user.role.slice(1) : "User";
      navUserLabel.textContent = `${user.full_name} · ${roleCap}`;
    }
  }

  async function restoreSession() {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) {
      setLoggedInUser(null, null);
      return;
    }
    try {
      const resp = await fetch("/api/auth/me", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!resp.ok) {
        localStorage.removeItem(TOKEN_KEY);
        setLoggedInUser(null, null);
        return;
      }
      const data = await resp.json();
      setLoggedInUser(data.user, token);
    } catch {
      setLoggedInUser(null, null);
    }
  }

  if (navLogoutBtn) {
    navLogoutBtn.addEventListener("click", async () => {
      const token = localStorage.getItem(TOKEN_KEY) || "";
      try {
        await fetch("/api/auth/logout", {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
          body: JSON.stringify({ token }),
        });
      } catch {}
      localStorage.removeItem(TOKEN_KEY);
      setLoggedInUser(null, null);
      navigateTo("home");
    });
  }

  // Login Form
  const loginForm = document.getElementById("loginForm");
  const loginEmail = document.getElementById("loginEmail");
  const loginPassword = document.getElementById("loginPassword");
  const loginSubmitBtn = document.getElementById("loginSubmitBtn");
  const loginError = document.getElementById("loginError");

  function setBanner(el, msg) {
    if (!el) return;
    el.textContent = msg || "";
    el.classList.toggle("hidden", !msg);
  }

  if (loginForm) {
    loginForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      setBanner(loginError, "");
      const email = (loginEmail.value || "").trim();
      const password = loginPassword.value || "";
      if (!email || !password) {
        setBanner(loginError, "Please enter both your email and password.");
        return;
      }
      loginSubmitBtn.disabled = true;
      loginSubmitBtn.textContent = "Signing in...";
      try {
        const resp = await fetch("/api/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email, password }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Sign in failed.");
        setLoggedInUser(data.user, data.token);
        loginForm.reset();
        navigateTo("scanner");
      } catch (err) {
        setBanner(loginError, err.message);
      } finally {
        loginSubmitBtn.disabled = false;
        loginSubmitBtn.textContent = "Sign In to MediCare";
      }
    });
  }

  // Registration Form
  const registerForm = document.getElementById("registerForm");
  const registerRoleSelector = document.getElementById("registerRoleSelector");
  const registerRole = document.getElementById("registerRole");
  const registerName = document.getElementById("registerName");
  const registerEmail = document.getElementById("registerEmail");
  const registerPassword = document.getElementById("registerPassword");
  const registerSubmitBtn = document.getElementById("registerSubmitBtn");
  const registerError = document.getElementById("registerError");

  if (registerRoleSelector && registerRole) {
    registerRoleSelector.querySelectorAll(".role-option").forEach((btn) => {
      btn.addEventListener("click", () => {
        registerRole.value = btn.dataset.role || "patient";
        registerRoleSelector.querySelectorAll(".role-option").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
      });
    });
  }

  if (registerForm) {
    registerForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      setBanner(registerError, "");
      const full_name = (registerName.value || "").trim();
      const email = (registerEmail.value || "").trim();
      const password = registerPassword.value || "";
      const role = (registerRole && registerRole.value) || "patient";

      if (full_name.length < 2) {
        setBanner(registerError, "Full name must be at least 2 characters.");
        return;
      }
      if (!email.includes("@")) {
        setBanner(registerError, "Enter a valid email address.");
        return;
      }
      if (password.length < 6) {
        setBanner(registerError, "Password must be at least 6 characters.");
        return;
      }

      registerSubmitBtn.disabled = true;
      registerSubmitBtn.textContent = "Creating account...";
      try {
        const resp = await fetch("/api/auth/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ full_name, email, password, role }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Registration failed.");
        setLoggedInUser(data.user, data.token);
        registerForm.reset();
        navigateTo("vault");
      } catch (err) {
        setBanner(registerError, err.message);
      } finally {
        registerSubmitBtn.disabled = false;
        registerSubmitBtn.textContent = "Create Account";
      }
    });
  }

  // Contact Form
  const contactForm = document.getElementById("contactForm");
  const contactName = document.getElementById("contactName");
  const contactEmail = document.getElementById("contactEmail");
  const contactTopic = document.getElementById("contactTopic");
  const contactMessage = document.getElementById("contactMessage");
  const contactSubmitBtn = document.getElementById("contactSubmitBtn");
  const contactError = document.getElementById("contactError");
  const contactSuccess = document.getElementById("contactSuccess");

  if (contactForm) {
    contactForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      setBanner(contactError, "");
      setBanner(contactSuccess, "");
      const name = (contactName.value || "").trim();
      const email = (contactEmail.value || "").trim();
      const topic = (contactTopic && contactTopic.value) || "general";
      const message = (contactMessage.value || "").trim();

      if (name.length < 2 || !email.includes("@") || message.length < 10) {
        setBanner(contactError, "Please provide a valid name, email, and message (at least 10 characters).");
        return;
      }

      contactSubmitBtn.disabled = true;
      contactSubmitBtn.textContent = "Sending...";
      try {
        const resp = await fetch("/api/contact", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, email, topic, message }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Failed to send message.");
        setBanner(contactSuccess, "Thank you. Your inquiry has been recorded by MediCare support.");
        contactForm.reset();
      } catch (err) {
        setBanner(contactError, err.message);
      } finally {
        contactSubmitBtn.disabled = false;
        contactSubmitBtn.textContent = "Send Message";
      }
    });
  }

  // Legal Modal
  const legalModal = document.getElementById("legalModal");
  const legalModalTitle = document.getElementById("legalModalTitle");
  const legalModalBody = document.getElementById("legalModalBody");
  const closeLegalModalBtn = document.getElementById("closeLegalModalBtn");

  const LEGAL_CONTENT = {
    privacy: {
      title: "Privacy Policy",
      body: "MediCare stores your personal health vault, vitals readings, and account credentials in your local server SQLite database. API keys for optional remote services remain on the server environment or in your explicit browser session only—never embedded in client source code.",
    },
    terms: {
      title: "Terms and Conditions",
      body: "MediCare is provided as an assistive healthcare information and record-organization platform. Users remain responsible for confirming medicine names, dosages, and treatment instructions against original physician prescriptions and licensed pharmacy labels.",
    },
    disclaimer: {
      title: "Medical Disclaimer",
      body: "MediCare does not provide medical diagnoses, prescriptions, or clinical treatment advice. Handwriting OCR predictions, clinical range badges, and calculators are informational references only. In an emergency, call 999 or visit the nearest hospital immediately.",
    },
  };

  document.querySelectorAll("[data-legal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const info = LEGAL_CONTENT[btn.dataset.legal];
      if (!info || !legalModal) return;
      legalModalTitle.textContent = info.title;
      legalModalBody.textContent = info.body;
      legalModal.classList.remove("hidden");
    });
  });

  if (closeLegalModalBtn && legalModal) {
    closeLegalModalBtn.addEventListener("click", () => legalModal.classList.add("hidden"));
    legalModal.addEventListener("click", (e) => {
      if (e.target === legalModal) legalModal.classList.add("hidden");
    });
  }

  // Initial route from URL hash
  const initialHash = (window.location.hash || "").replace(/^#/, "");
  navigateTo(PAGE_IDS.includes(initialHash) ? initialHash : "home", false);
  window.addEventListener("hashchange", () => {
    const h = (window.location.hash || "").replace(/^#/, "");
    if (PAGE_IDS.includes(h)) navigateTo(h, false);
  });

  restoreSession();
})();
