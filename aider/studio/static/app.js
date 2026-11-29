/* Client web BOITIER-CODE — Interface style Visual Studio Code, légère et sans dépendance externe */

let appState = null;
let isSending = false;
let toastTimer = null;
let cachedGithubRepos = [];
let previewInitialized = false;
let lastAppliedStateSeq = 0;
let pendingModeOverride = null;
let lastModeTarget = null;
let keysRevealed = false;

/* État de l'explorateur par dossiers et de l'aperçu mobile */
let explorerTreeMode = true;
let openFolders = new Set();
let lastTreeProjectPath = "";
let previewDevice = "desktop";
let previewLandscape = false;

const VALID_THEMES = ["light", "dark", "vscode-light", "vscode-dark"];
const VALID_FONTS = ["inter", "vscode", "georgia", "sans", "serif"];

const THEME_LABELS = {
  light: "BOITIER-CODE Clair",
  dark: "BOITIER-CODE Sombre",
  "vscode-light": "VS Code Clair",
  "vscode-dark": "VS Code Sombre",
};

const ICON_EYE =
  '<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>';

const ICON_CHEVRON =
  '<svg class="tree-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"></polyline></svg>';

const ICON_FOLDER =
  '<svg class="tree-folder-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path></svg>';

function escapeHtml(text) {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatRichText(text) {
  let safe = escapeHtml(text);
  const codeTokens = [];
  safe = safe.replace(/`([^`\n]+)`/g, function (_, code) {
    const idx = codeTokens.length;
    codeTokens.push('<span class="chip">' + code + "</span>");
    return "\u0000CODE" + idx + "\u0000";
  });
  safe = safe.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  safe = safe.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
  safe = safe.replace(/\u0000CODE(\d+)\u0000/g, function (_, idx) {
    return codeTokens[Number(idx)] || "";
  });
  return safe;
}

function showToast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.style.display = "none";
  }, 2800);
}

async function apiGet(path) {
  const res = await fetch(path, { headers: { Accept: "application/json" } });
  return res.json();
}

async function apiPost(path, payload) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(payload || {}),
  });
  return res.json();
}

const THEME_WINDOW_COLORS = {
  "vscode-dark": "#181818",
  "vscode-light": "#f8f8f8",
  light: "#ffffff",
  dark: "#141720",
};

function applyAppearance(theme, font, persistLocal = true) {
  const html = document.documentElement;
  if (VALID_THEMES.includes(theme)) {
    html.setAttribute("data-theme", theme);
    const metaTheme = document.getElementById("metaThemeColor");
    if (metaTheme) {
      metaTheme.setAttribute("content", THEME_WINDOW_COLORS[theme] || "#181818");
    }
    const modalTheme = document.getElementById("modalThemeSelect");
    if (modalTheme) modalTheme.value = theme;
    const sbTheme = document.getElementById("sbThemeText");
    if (sbTheme) sbTheme.textContent = THEME_LABELS[theme] || "VS Code Sombre";
    if (persistLocal) {
      try {
        localStorage.setItem("boitier_code_theme_v2", theme);
      } catch (e) {}
    }
  }

  if (VALID_FONTS.includes(font)) {
    html.setAttribute("data-font", font);
    const modalFont = document.getElementById("modalFontSelect");
    if (modalFont) modalFont.value = font;
    if (persistLocal) {
      try {
        localStorage.setItem("boitier_code_font_v2", font);
      } catch (e) {}
    }
  }
}

function previewAppearanceFromModal() {
  const theme = document.getElementById("modalThemeSelect").value;
  const font = document.getElementById("modalFontSelect").value;
  applyAppearance(theme, font, false);
}

/* Gestion des panneaux et de la barre d'activité gauche (style VS Code) */
function toggleLeftSidebar() {
  const ws = document.getElementById("workspace");
  const btn = document.getElementById("actBtnFiles");
  if (!ws) return;
  ws.classList.toggle("hide-left");
  if (btn) {
    btn.classList.toggle("active", !ws.classList.contains("hide-left"));
  }
}

function toggleRightPanel() {
  const ws = document.getElementById("workspace");
  if (!ws) return;
  ws.classList.toggle("hide-right");
  if (ws.classList.contains("hide-right")) {
    ws.classList.remove("wide-right");
  }
  syncActivityBarSelection();
}

function toggleWidePreview() {
  const ws = document.getElementById("workspace");
  ws.classList.remove("hide-right");
  ws.classList.toggle("wide-right");
  const btn = document.getElementById("expandPreviewBtn");
  if (btn) {
    btn.textContent = ws.classList.contains("wide-right") ? "Réduire" : "Élargir";
  }
}

function openLivePreviewTab() {
  switchInspectorTab("preview");
  const ws = document.getElementById("workspace");
  if (!ws.classList.contains("wide-right")) {
    ws.classList.add("wide-right");
    const btn = document.getElementById("expandPreviewBtn");
    if (btn) btn.textContent = "Réduire";
  }
}

function syncActivityBarSelection(activeInspectorTab) {
  const ws = document.getElementById("workspace");
  const rightHidden = ws && ws.classList.contains("hide-right");
  const btnPreview = document.getElementById("actBtnPreview");
  const btnDiff = document.getElementById("actBtnDiff");
  const tabPreviewOpen =
    activeInspectorTab === "preview" ||
    (!activeInspectorTab &&
      document.getElementById("tabBtnPreview") &&
      document.getElementById("tabBtnPreview").classList.contains("active"));
  const tabDiffOpen =
    activeInspectorTab === "diff" ||
    (!activeInspectorTab &&
      document.getElementById("tabBtnDiff") &&
      document.getElementById("tabBtnDiff").classList.contains("active"));

  if (btnPreview) btnPreview.classList.toggle("active", !rightHidden && Boolean(tabPreviewOpen));
  if (btnDiff) btnDiff.classList.toggle("active", !rightHidden && Boolean(tabDiffOpen));
}

function switchInspectorTab(tab) {
  document.getElementById("workspace").classList.remove("hide-right");
  document.getElementById("tabDiff").style.display = tab === "diff" ? "flex" : "none";
  document.getElementById("tabPreview").style.display = tab === "preview" ? "flex" : "none";
  document.getElementById("tabHistory").style.display = tab === "history" ? "flex" : "none";
  document.getElementById("tabFile").style.display = tab === "file" ? "flex" : "none";

  document.getElementById("tabBtnDiff").classList.toggle("active", tab === "diff");
  document.getElementById("tabBtnPreview").classList.toggle("active", tab === "preview");
  document.getElementById("tabBtnHistory").classList.toggle("active", tab === "history");
  document.getElementById("tabBtnFile").classList.toggle("active", tab === "file");

  syncActivityBarSelection(tab);

  if (tab === "preview" && !previewInitialized) {
    previewInitialized = true;
    updatePreviewFrame();
  }
}

/* Sélecteur d'écran Ordinateur / Android / iPhone dans l'onglet Aperçu */
function setPreviewDevice(device) {
  if (!["desktop", "android", "iphone"].includes(device)) return;
  previewDevice = device;
  if (device === "desktop") {
    previewLandscape = false;
  } else {
    /* Élargit automatiquement la colonne droite pour accueillir le téléphone confortablement */
    const ws = document.getElementById("workspace");
    if (ws && !ws.classList.contains("wide-right")) {
      ws.classList.add("wide-right");
      const expandBtn = document.getElementById("expandPreviewBtn");
      if (expandBtn) expandBtn.textContent = "Réduire";
    }
  }
  applyPreviewDeviceClasses();
}

function toggleDeviceOrientation() {
  if (previewDevice === "desktop") return;
  previewLandscape = !previewLandscape;
  applyPreviewDeviceClasses();
}

function applyPreviewDeviceClasses() {
  const stage = document.getElementById("previewStage");
  const btnDesk = document.getElementById("devBtnDesktop");
  const btnAnd = document.getElementById("devBtnAndroid");
  const btnIph = document.getElementById("devBtnIphone");
  const rotBtn = document.getElementById("devRotateBtn");
  const sizeLabel = document.getElementById("deviceSizeLabel");
  const note = document.getElementById("mobilePreviewNote");

  if (!stage) return;
  stage.className = "preview-stage device-" + previewDevice + (previewLandscape ? " landscape" : "");

  if (btnDesk) btnDesk.classList.toggle("active", previewDevice === "desktop");
  if (btnAnd) btnAnd.classList.toggle("active", previewDevice === "android");
  if (btnIph) btnIph.classList.toggle("active", previewDevice === "iphone");

  const isMobile = previewDevice !== "desktop";
  if (rotBtn) rotBtn.style.display = isMobile ? "inline-flex" : "none";
  if (note) note.style.display = isMobile ? "block" : "none";

  if (sizeLabel) {
    if (previewDevice === "desktop") {
      sizeLabel.textContent = "Plein écran";
    } else if (previewDevice === "android") {
      sizeLabel.textContent = previewLandscape ? "Android · 740 × 360" : "Android · 360 × 740";
    } else {
      sizeLabel.textContent = previewLandscape ? "iPhone · 780 × 390" : "iPhone · 390 × 780";
    }
  }
}

function renderPreviewControls() {
  if (!appState || !appState.preview) return;
  const sel = document.getElementById("previewFileSelect");
  if (!sel) return;
  const htmlFiles = appState.preview.html_files || [];
  const prevVal = sel.value;
  sel.innerHTML = "";

  if (!htmlFiles.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "index.html (auto)";
    sel.appendChild(opt);
  } else {
    htmlFiles.forEach((f) => {
      const opt = document.createElement("option");
      opt.value = f;
      opt.textContent = f;
      sel.appendChild(opt);
    });
    if (prevVal && htmlFiles.includes(prevVal)) {
      sel.value = prevVal;
    } else if (appState.preview.default_entry) {
      sel.value = appState.preview.default_entry;
    }
  }
}

function computePreviewUrl() {
  const modeSel = document.getElementById("previewModeSelect");
  const fileSel = document.getElementById("previewFileSelect");
  const portInp = document.getElementById("previewPortInput");
  const mode = modeSel ? modeSel.value : "static";

  if (fileSel) fileSel.style.display = mode === "static" ? "inline-block" : "none";
  if (portInp) portInp.style.display = mode === "port" ? "inline-block" : "none";

  if (mode === "port") {
    const port = Number((portInp && portInp.value) || 3000);
    return `/app-proxy/${port}/`;
  }
  const relFile = (fileSel && fileSel.value) || "";
  return relFile ? `/preview/${encodeURI(relFile)}` : "/preview/";
}

function updatePreviewFrame() {
  const url = computePreviewUrl();
  const frame = document.getElementById("livePreviewFrame");
  const extLink = document.getElementById("openPreviewExternal");
  if (extLink) extLink.href = url;
  if (frame) {
    const sep = url.includes("?") ? "&" : "?";
    frame.src = `${url}${sep}_t=${Date.now()}`;
  }
}

function reloadPreviewFrame() {
  previewInitialized = true;
  updatePreviewFrame();
  showToast("Aperçu actualisé");
}

function renderTopBar() {
  if (!appState) return;
  document.getElementById("projectName").textContent = appState.project_name || "Projet";

  const dot = document.getElementById("statusDot");
  const pill = document.getElementById("projectPill");
  if (appState.has_api_key) {
    dot.classList.remove("warn");
    pill.title = "Projet prêt — Cliquez pour gérer les projets et GitHub";
  } else {
    dot.classList.add("warn");
    pill.title = "Configurez une clé d'IA dans Réglages pour démarrer";
  }

  document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.getAttribute("data-mode") === appState.mode);
  });

  const banner = document.getElementById("modeBanner");
  if (appState.mode === "ask") {
    banner.className = "mode-banner mode-ask";
    banner.innerHTML =
      '<span><span class="mode-banner-title">Mode Discuter / Question :</span> <span class="mode-banner-desc">Vous échangez librement en français et explorez vos idées sans jamais modifier vos fichiers.</span></span>';
  } else {
    banner.className = "mode-banner mode-code";
    banner.innerHTML =
      '<span><span class="mode-banner-title">Mode Construire / Modifier :</span> <span class="mode-banner-desc">BOITIER-CODE réfléchit à votre demande, crée ou modifie les fichiers sélectionnés et sauvegarde chaque étape.</span></span>';
  }

  const modelSel = document.getElementById("modelSelect");
  const models = appState.available_models || [];
  const provState = appState.providers || {};
  modelSel.innerHTML = "";
  let foundCurrent = false;
  const groups = new Map();

  models.forEach((m) => {
    const grpName = m.group || "Modèles disponibles";
    if (!groups.has(grpName)) {
      const optgroup = document.createElement("optgroup");
      optgroup.label = grpName;
      groups.set(grpName, optgroup);
      modelSel.appendChild(optgroup);
    }
    const opt = document.createElement("option");
    opt.value = m.id;
    const isReady = provState[m.provider] && provState[m.provider].configured;
    opt.textContent = m.label + (isReady ? " [Actif]" : "");
    if (m.id === appState.model) foundCurrent = true;
    groups.get(grpName).appendChild(opt);
  });

  if (!foundCurrent && appState.model) {
    const customOpt = document.createElement("option");
    customOpt.value = appState.model;
    customOpt.textContent = appState.model;
    modelSel.appendChild(customOpt);
  }
  modelSel.value = appState.model;

  renderGithubSummary();
  renderPreviewControls();
  renderStatusBar();
}

/* Barre d'état informative tout en bas (style Visual Studio Code) */
function setLiveStatus(busy, customLabel) {
  const dot = document.getElementById("sbLiveDot");
  const txt = document.getElementById("sbLiveText");
  if (!dot || !txt) return;
  dot.classList.toggle("busy", Boolean(busy));
  txt.classList.toggle("thinking", Boolean(busy));
  if (customLabel) {
    txt.textContent = customLabel;
  } else if (busy) {
    txt.textContent = "Réflexion de l'IA en cours...";
  } else if (appState && !appState.has_api_key) {
    txt.textContent = "Clé d'IA à configurer";
  } else {
    txt.textContent = "Prêt";
  }
}

function renderStatusBar() {
  if (!appState) return;
  const gh = appState.github || {};
  const remote = gh.remote || {};

  const branchEl = document.getElementById("sbBranchText");
  if (branchEl) {
    branchEl.textContent = appState.branch || gh.branch || "local";
  }

  const syncEl = document.getElementById("sbSyncText");
  if (syncEl) {
    const pending = (gh.ahead || 0) + (gh.unsaved_files || 0);
    if (!remote.has_remote) {
      syncEl.textContent = "Local uniquement";
    } else if (pending > 0) {
      syncEl.textContent = pending + (pending > 1 ? " modifs à envoyer" : " modif à envoyer");
    } else if ((gh.behind || 0) > 0) {
      syncEl.textContent = gh.behind + " mise(s) à jour dispo";
    } else {
      syncEl.textContent = "Synchronisé GitHub";
    }
  }

  const projEl = document.getElementById("sbProjectText");
  if (projEl) {
    projEl.textContent = appState.project_name || "Projet";
  }

  const activeTotal = (appState.editable_count || 0) + (appState.readonly_count || 0);
  const filesEl = document.getElementById("sbFilesText");
  if (filesEl) {
    filesEl.textContent =
      activeTotal + (activeTotal > 1 ? " fichiers cochés" : " fichier coché");
  }

  const modeEl = document.getElementById("sbModeText");
  if (modeEl) {
    modeEl.className = appState.mode === "ask" ? "sb-mode-ask" : "sb-mode-code";
    modeEl.textContent =
      appState.mode === "ask"
        ? "Mode : Discuter / Question"
        : "Mode : Construire / Modifier";
  }

  const modelEl = document.getElementById("sbModelText");
  if (modelEl) {
    const models = appState.available_models || [];
    const match = models.find((m) => m.id === appState.model);
    let shortLabel = match ? match.label.replace(/\s*\(.*?\)\s*/g, "").trim() : appState.model;
    if (shortLabel && shortLabel.length > 34) {
      shortLabel = shortLabel.slice(0, 32) + "...";
    }
    modelEl.textContent = shortLabel || "IA";
  }

  const curTheme = document.documentElement.getAttribute("data-theme") || "vscode-dark";
  const themeEl = document.getElementById("sbThemeText");
  if (themeEl) {
    themeEl.textContent = THEME_LABELS[curTheme] || "VS Code Sombre";
  }

  setLiveStatus(isSending);
}

/* Badges visuels de type de fichier (repères couleurs façon VS Code) */
function getFileBadgeInfo(filePath) {
  const lower = String(filePath || "").toLowerCase();
  const dotIdx = lower.lastIndexOf(".");
  const ext = dotIdx >= 0 ? lower.slice(dotIdx + 1) : "";
  if (ext === "html" || ext === "htm") return { label: "HTML", cls: "ext-web" };
  if (ext === "css" || ext === "scss") return { label: "CSS", cls: "ext-style" };
  if (ext === "js" || ext === "ts" || ext === "jsx" || ext === "tsx") {
    return { label: ext.toUpperCase(), cls: "ext-js" };
  }
  if (ext === "py") return { label: "PY", cls: "ext-py" };
  if (ext === "json" || ext === "yml" || ext === "yaml" || ext === "toml") {
    return { label: "CONF", cls: "ext-conf" };
  }
  if (ext === "md" || ext === "txt") return { label: "DOC", cls: "ext-doc" };
  if (["png", "jpg", "jpeg", "svg", "webp", "gif", "ico"].includes(ext)) {
    return { label: "IMG", cls: "ext-img" };
  }
  if (ext === "bat" || ext === "sh") return { label: "RUN", cls: "ext-py" };
  return { label: "FIC", cls: "ext-conf" };
}

function renderSingleFileRow(item, displayName) {
  const isSelected = item.status === "editable";
  const isReadonly = item.status === "readonly";
  const tag = isSelected ? "Actif" : isReadonly ? "Réf." : "";
  const safePath = escapeHtml(item.path);
  const safeDisplay = escapeHtml(displayName || item.path);
  const badge = getFileBadgeInfo(item.path);
  const jsSafePath = safePath.replace(/'/g, "\\'");

  return `
    <div class="file-item ${isSelected || isReadonly ? "selected" : ""}">
      <label class="file-left" title="${safePath}">
        <input
          type="checkbox"
          ${isSelected ? "checked" : ""}
          onchange="onToggleFile('${jsSafePath}', this.checked)"
        />
        <span class="file-ext-badge ${badge.cls}">${badge.label}</span>
        <span class="file-name">${safeDisplay}</span>
      </label>
      <div class="file-right">
        ${tag ? `<span class="file-tag">${tag}</span>` : ""}
        <button
          class="preview-file-btn"
          title="Consulter ${safePath}"
          onclick="previewFile('${jsSafePath}')"
        >${ICON_EYE}</button>
      </div>
    </div>
  `;
}

function buildFileTree(files) {
  const root = { name: "", fullKey: "", folders: new Map(), files: [], total: 0, activeCount: 0 };

  files.forEach((item) => {
    const parts = item.path.split("/");
    const isActive = item.status === "editable" || item.status === "readonly";
    root.total += 1;
    if (isActive) root.activeCount += 1;

    let node = root;
    let prefix = "";
    for (let i = 0; i < parts.length - 1; i++) {
      const seg = parts[i];
      prefix = prefix ? prefix + "/" + seg : seg;
      if (!node.folders.has(seg)) {
        node.folders.set(seg, {
          name: seg,
          fullKey: prefix,
          folders: new Map(),
          files: [],
          total: 0,
          activeCount: 0,
        });
      }
      node = node.folders.get(seg);
      node.total += 1;
      if (isActive) node.activeCount += 1;
    }
    node.files.push({ ...item, shortName: parts[parts.length - 1] });
  });

  /* Compacte les dossiers qui n'ont qu'un seul sous-dossier et aucun fichier direct (style VS Code) */
  function compactNode(node) {
    const compactedMap = new Map();
    for (const [, child] of node.folders.entries()) {
      let cur = child;
      while (cur.files.length === 0 && cur.folders.size === 1) {
        const nextChild = Array.from(cur.folders.values())[0];
        cur = {
          name: cur.name + "/" + nextChild.name,
          fullKey: nextChild.fullKey,
          folders: nextChild.folders,
          files: nextChild.files,
          total: nextChild.total,
          activeCount: nextChild.activeCount,
        };
      }
      compactNode(cur);
      compactedMap.set(cur.name, cur);
    }
    node.folders = compactedMap;
  }

  compactNode(root);
  return root;
}

function collectAllFolderKeys(node, out = []) {
  for (const [, folder] of node.folders.entries()) {
    out.push(folder.fullKey);
    collectAllFolderKeys(folder, out);
  }
  return out;
}

function toggleFolderOpen(folderKey) {
  if (openFolders.has(folderKey)) {
    openFolders.delete(folderKey);
  } else {
    openFolders.add(folderKey);
  }
  renderFileList();
}

function toggleExplorerViewMode() {
  explorerTreeMode = !explorerTreeMode;
  const btn = document.getElementById("toggleTreeBtn");
  if (btn) btn.classList.toggle("active", explorerTreeMode);
  renderFileList();
  showToast(explorerTreeMode ? "Affichage par dossiers (VS Code)" : "Affichage en liste simple");
}

function toggleAllFolders() {
  if (!appState) return;
  const tree = buildFileTree((appState.files || []).slice(0, 220));
  const allKeys = collectAllFolderKeys(tree);
  if (!allKeys.length) return;
  if (openFolders.size >= allKeys.length) {
    openFolders.clear();
    showToast("Dossiers repliés");
  } else {
    allKeys.forEach((k) => openFolders.add(k));
    showToast("Dossiers dépliés");
  }
  renderFileList();
}

function renderFolderNodeHtml(folder) {
  const isOpen = openFolders.has(folder.fullKey);
  const safeKey = escapeHtml(folder.fullKey).replace(/'/g, "\\'");
  const countClass = folder.activeCount > 0 ? "tree-folder-count has-active" : "tree-folder-count";
  const countLabel =
    folder.activeCount > 0 ? `${folder.activeCount}/${folder.total}` : String(folder.total);

  const subFolders = Array.from(folder.folders.values()).sort((a, b) =>
    a.name.localeCompare(b.name)
  );
  const sortedFiles = folder.files.slice().sort((a, b) => a.shortName.localeCompare(b.shortName));

  const childrenHtml =
    subFolders.map((sf) => renderFolderNodeHtml(sf)).join("") +
    sortedFiles.map((f) => renderSingleFileRow(f, f.shortName)).join("");

  return `
    <div class="tree-folder ${isOpen ? "open" : ""}">
      <div class="tree-folder-header" onclick="toggleFolderOpen('${safeKey}')">
        <div class="tree-folder-left" title="${escapeHtml(folder.fullKey)}">
          ${ICON_CHEVRON}
          ${ICON_FOLDER}
          <span class="tree-folder-name">${escapeHtml(folder.name)}</span>
        </div>
        <span class="${countClass}">${countLabel}</span>
      </div>
      <div class="tree-children">${childrenHtml}</div>
    </div>
  `;
}

function renderFileList() {
  if (!appState) return;
  const query = (document.getElementById("fileSearch").value || "").trim().toLowerCase();
  const container = document.getElementById("fileList");
  const files = appState.files || [];

  const activeTotal = (appState.editable_count || 0) + (appState.readonly_count || 0);
  document.getElementById("selectedCount").textContent =
    activeTotal + (activeTotal > 1 ? " actifs" : " actif");

  const treeBtn = document.getElementById("toggleTreeBtn");
  if (treeBtn) treeBtn.classList.toggle("active", explorerTreeMode);

  const filtered = query
    ? files.filter((f) => f.path.toLowerCase().includes(query))
    : files;

  if (!filtered.length) {
    container.innerHTML =
      '<p style="font-size:12px; color:var(--text-muted); padding:6px;">Aucun fichier correspondant.</p>';
    return;
  }

  /* En cas de recherche texte ou de mode liste simple : affichage direct avec chemin complet */
  if (query || !explorerTreeMode) {
    container.innerHTML = filtered
      .slice(0, 180)
      .map((item) => renderSingleFileRow(item, item.path))
      .join("");
    return;
  }

  const subset = filtered.slice(0, 220);
  const tree = buildFileTree(subset);

  /* Ouverture intelligente au chargement d'un projet : ouvre les dossiers ayant un fichier actif ou les petits projets */
  if (lastTreeProjectPath !== appState.project_path) {
    lastTreeProjectPath = appState.project_path || "";
    openFolders.clear();
    if (tree.folders.size <= 4 && subset.length <= 35) {
      collectAllFolderKeys(tree).forEach((k) => openFolders.add(k));
    }
  }
  /* Toujours ouvrir automatiquement les dossiers contenant un fichier coché */
  function autoExpandActive(node) {
    for (const [, folder] of node.folders.entries()) {
      if (folder.activeCount > 0) {
        openFolders.add(folder.fullKey);
        autoExpandActive(folder);
      }
    }
  }
  autoExpandActive(tree);

  const topFolders = Array.from(tree.folders.values()).sort((a, b) =>
    a.name.localeCompare(b.name)
  );
  const rootFiles = tree.files.slice().sort((a, b) => a.shortName.localeCompare(b.shortName));

  container.innerHTML =
    topFolders.map((f) => renderFolderNodeHtml(f)).join("") +
    rootFiles.map((item) => renderSingleFileRow(item, item.shortName)).join("");
}

function renderMessageAttachmentsHtml(attachments) {
  if (!attachments || !attachments.length) return "";
  const cards = attachments
    .map((att) => {
      const safeName = escapeHtml(att.display_name || att.safe_name || "Fichier");
      const safeUrl = escapeHtml(att.url || "");
      const safeExt = escapeHtml(att.ext || "FIC");
      const dims = att.dimensions ? escapeHtml(att.dimensions) : "";
      const sizeStr = att.size_kb ? `${att.size_kb} Ko` : "";
      const subParts = [dims, sizeStr].filter(Boolean).join(" · ");

      if (att.kind === "image" && safeUrl) {
        return `
          <a class="msg-att-image-card" href="${safeUrl}" target="_blank" rel="noopener noreferrer" title="Ouvrir ${safeName} en taille réelle">
            <img src="${safeUrl}" alt="${safeName}" loading="lazy" />
            <div class="msg-att-caption">
              <span class="msg-att-caption-name">${safeName}</span>
              <span>${subParts || safeExt}</span>
            </div>
          </a>
        `;
      }
      const docNote = att.has_text ? `Texte lu${sizeStr ? " · " + sizeStr : ""}` : sizeStr || safeExt;
      return `
        <a class="msg-att-doc-card" href="${safeUrl || "#"}" target="_blank" rel="noopener noreferrer" title="${safeName}">
          <span class="att-chip-badge">${safeExt}</span>
          <div class="att-chip-meta">
            <span class="att-chip-name">${safeName}</span>
            <span class="att-chip-sub">${docNote}</span>
          </div>
        </a>
      `;
    })
    .join("");
  return `<div class="msg-attachments">${cards}</div>`;
}

function renderPendingUploads() {
  const bar = document.getElementById("attachmentsBar");
  const attachBtn = document.getElementById("btnComposerAttach");
  if (!bar) return;
  const list = (appState && appState.pending_uploads) || [];
  if (attachBtn) {
    attachBtn.classList.toggle("has-files", list.length > 0);
  }
  if (!list.length) {
    bar.innerHTML = "";
    bar.classList.add("hidden");
    return;
  }
  bar.classList.remove("hidden");
  bar.innerHTML = list
    .map((att) => {
      const safeId = escapeHtml(att.id || "").replace(/'/g, "\\'");
      const safeName = escapeHtml(att.display_name || att.safe_name || "Fichier");
      const safeUrl = escapeHtml(att.url || "");
      const safeExt = escapeHtml(att.ext || "FIC");
      const sub =
        att.kind === "image"
          ? [att.dimensions, `${att.size_kb || 1} Ko`].filter(Boolean).join(" · ")
          : att.has_text
            ? `Prêt à lire · ${att.size_kb || 1} Ko`
            : `${att.size_kb || 1} Ko`;
      const visual =
        att.kind === "image" && safeUrl
          ? `<img class="att-chip-thumb" src="${safeUrl}" alt="${safeName}" />`
          : `<span class="att-chip-badge">${safeExt}</span>`;
      return `
        <div class="att-chip" title="${safeName}">
          ${visual}
          <div class="att-chip-meta">
            <span class="att-chip-name">${safeName}</span>
            <span class="att-chip-sub">${escapeHtml(sub)}</span>
          </div>
          <button
            type="button"
            class="att-chip-remove"
            onclick="removePendingUpload('${safeId}')"
            title="Retirer cette pièce jointe"
            aria-label="Retirer ${safeName}"
          >&times;</button>
        </div>
      `;
    })
    .join("");
}

function renderMessages() {
  if (!appState) return;
  const container = document.getElementById("messages");
  const msgs = appState.messages || [];

  container.innerHTML = msgs
    .map((msg) => {
      const role = msg.role || "assistant";
      const author =
        role === "user" ? "Vous" : role === "info" ? "Système" : "BOITIER-CODE";
      const attHtml = renderMessageAttachmentsHtml(msg.attachments);

      let extraHtml = "";
      if (msg.needs_setup === "api_key") {
        extraHtml += `
          <div style="margin-top:10px;">
            <button class="btn-primary" onclick="openSettingsModal()">Configurer mes clés d'IA</button>
          </div>
        `;
      }

      if ((msg.edited_files && msg.edited_files.length) || msg.commit) {
        const filesChips = (msg.edited_files || [])
          .map((f) => `<span class="chip">${escapeHtml(f)}</span>`)
          .join("");
        const commitHash = msg.commit ? escapeHtml(msg.commit.hash) : "";
        const commitShort = msg.commit ? escapeHtml(msg.commit.short_hash) : "";
        extraHtml += `
          <div class="edit-card">
            <div class="edit-card-top">
              <span>Modification enregistrée</span>
              ${commitShort ? `<span style="font-weight:400; font-size:12px;">#${commitShort}</span>` : ""}
            </div>
            ${filesChips ? `<div class="edit-card-files">${filesChips}</div>` : ""}
            <div class="edit-card-actions">
              <button class="btn-small" onclick="switchInspectorTab('diff')">Voir les modifications</button>
              <button class="btn-small" onclick="openLivePreviewTab()">Voir l'aperçu</button>
              ${
                commitHash
                  ? `<button class="btn-small danger" onclick="undoCommit('${commitHash}')">Annuler</button>`
                  : ""
              }
            </div>
          </div>
        `;
      }

      return `
        <div class="msg ${escapeHtml(role)}">
          <span class="msg-author">${author}</span>
          <div class="msg-bubble">${attHtml}${formatRichText(msg.content)}${extraHtml}</div>
        </div>
      `;
    })
    .join("");

  container.scrollTop = container.scrollHeight;
}

function renderDiffPanel() {
  if (!appState) return;
  const container = document.getElementById("tabDiff");
  const diff = appState.diff || { files: [], label: "" };
  const files = diff.files || [];

  if (!files.length) {
    container.innerHTML = `
      <p class="empty-hint">
        Aucune modification en attente d'inspection. Dès qu'un fichier est édité, le comparatif détaillé apparaît ici.
      </p>
    `;
    return;
  }

  const headerNote = `
    <p style="font-size:12.5px; color:var(--text-muted);">
      <strong>${escapeHtml(diff.label)}</strong><br/>
      Lignes supprimées en <span style="color:var(--danger); font-weight:500;">rouge</span>, lignes ajoutées en <span style="color:var(--success); font-weight:500;">vert</span> :
    </p>
  `;

  const boxes = files
    .map((f) => {
      const linesHtml = (f.lines || [])
        .map((ln) => {
          const cls =
            ln.type === "add"
              ? "add"
              : ln.type === "del"
                ? "del"
                : ln.type === "sep"
                  ? "sep"
                  : "";
          return `<div class="diff-line ${cls}">${escapeHtml(ln.text)}</div>`;
        })
        .join("");

      return `
        <div class="diff-box">
          <div class="diff-title">
            <span>${escapeHtml(f.file)}</span>
            <span>
              <strong style="color:var(--success)">+${f.added}</strong> /
              <strong style="color:var(--danger)">-${f.removed}</strong>
            </span>
          </div>
          <div class="diff-lines">${linesHtml}</div>
        </div>
      `;
    })
    .join("");

  container.innerHTML = headerNote + boxes;
}

function renderHistoryPanel() {
  if (!appState) return;
  const commits = appState.commits || [];
  document.getElementById("commitsCount").textContent = String(commits.length);
  const container = document.getElementById("tabHistory");

  if (!commits.length) {
    container.innerHTML =
      '<p class="empty-hint">Aucun historique Git détecté dans ce dossier.</p>';
    return;
  }

  const intro = `
    <div style="display:flex; gap:6px; flex-wrap:wrap; margin-bottom:4px;">
      <button class="btn-primary" style="font-size:12px; padding:6px 10px;" onclick="openGithubModal()">
        Synchroniser avec GitHub
      </button>
    </div>
    <p class="empty-hint" style="font-size:12px;">
      Historique complet des sauvegardes du projet :
    </p>
  `;

  const items = commits
    .map((c) => {
      const undoBtn = c.can_undo
        ? `<button class="btn-small danger" style="align-self:flex-start;" onclick="undoCommit('${escapeHtml(c.hash)}')">Annuler cette étape</button>`
        : "";
      return `
        <div class="history-item">
          <div class="history-meta">
            <span><span class="commit-hash">#${escapeHtml(c.short_hash)}</span> • ${escapeHtml(c.author)}</span>
            <span class="history-date">${escapeHtml(c.date)}</span>
          </div>
          <div>${escapeHtml(c.message)}</div>
          ${undoBtn}
        </div>
      `;
    })
    .join("");

  container.innerHTML = intro + items;
}

function updateUI(newState) {
  if (!newState) return;
  if (newState.state_seq && newState.state_seq < lastAppliedStateSeq) {
    return;
  }
  if (newState.state_seq) {
    lastAppliedStateSeq = newState.state_seq;
  }
  if (pendingModeOverride) {
    newState.mode = pendingModeOverride;
  } else {
    lastModeTarget = newState.mode;
  }
  appState = newState;
  let localTheme = null;
  let localFont = null;
  try {
    localTheme = localStorage.getItem("boitier_code_theme_v2");
    localFont = localStorage.getItem("boitier_code_font_v2");
  } catch (e) {}

  applyAppearance(
    localTheme || appState.theme || "vscode-dark",
    localFont || appState.font || "vscode",
    false
  );
  renderTopBar();
  renderFileList();
  renderPendingUploads();
  renderMessages();
  renderDiffPanel();
  renderHistoryPanel();
  syncActivityBarSelection();
}

async function onToggleFile(path, checked) {
  const res = await apiPost("/api/files/toggle", {
    path,
    status: checked ? "editable" : "inactive",
  });
  if (res.state) updateUI(res.state);
  showToast(checked ? `Fichier sélectionné : ${path}` : `Fichier désélectionné : ${path}`);
}

async function previewFile(path) {
  switchInspectorTab("file");
  const container = document.getElementById("tabFile");
  container.innerHTML = '<p style="color:var(--text-muted);">Chargement du fichier...</p>';
  const res = await apiGet("/api/file-content?path=" + encodeURIComponent(path));
  if (!res.ok) {
    container.innerHTML = `<p style="color:var(--danger);">${escapeHtml(res.error)}</p>`;
    return;
  }
  const jsSafe = escapeHtml(res.path).replace(/'/g, "\\'");
  if (res.is_image && res.image_url) {
    const dims = res.dimensions ? `Dimensions : ${escapeHtml(res.dimensions)}` : "Image";
    const kb = res.size_kb ? `Taille : ${res.size_kb} Ko` : "";
    container.innerHTML = `
      <div class="file-image-viewer">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;">
          <strong>${escapeHtml(res.path)}</strong>
          <a class="btn-small" href="${escapeHtml(res.image_url)}" target="_blank" rel="noopener noreferrer">Ouvrir en grand</a>
        </div>
        <div class="file-image-stage">
          <img src="${escapeHtml(res.image_url)}" alt="${escapeHtml(res.path)}" />
        </div>
        <div class="file-image-meta">
          <span>${dims}</span>
          <span>${kb}</span>
        </div>
      </div>
    `;
    return;
  }
  container.innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
      <strong>${escapeHtml(res.path)}</strong>
      <button class="btn-small" onclick="onToggleFile('${jsSafe}', true)">Sélectionner pour édition</button>
    </div>
    <div class="file-preview-box">${escapeHtml(res.content)}</div>
  `;
}

async function changeMode(mode) {
  if (lastModeTarget === mode && appState && appState.mode === mode) {
    return;
  }
  lastModeTarget = mode;
  pendingModeOverride = mode;

  if (appState) {
    appState.mode = mode;
    renderTopBar();
  } else {
    document.querySelectorAll(".mode-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.mode === mode);
    });
  }

  const names = {
    code: "Mode Construire / Modifier activé",
    ask: "Mode Discuter / Question activé",
  };
  showToast(names[mode] || "Mode mis à jour");

  try {
    const res = await apiPost("/api/mode", { mode });
    if (pendingModeOverride === mode) {
      pendingModeOverride = null;
      if (res && res.state) updateUI(res.state);
    }
  } catch (err) {
    if (pendingModeOverride === mode) {
      pendingModeOverride = null;
    }
    showToast("Erreur lors du changement de mode");
  }
}

async function changeModel(model) {
  if (appState) {
    appState.model = model;
    renderTopBar();
  }
  const res = await apiPost("/api/model", { model });
  if (res.state) updateUI(res.state);
  showToast("Modèle actif mis à jour");
}

function fillPrompt(text) {
  const inp = document.getElementById("chatInput");
  inp.value = text;
  inp.focus();
}

function handleComposerKey(e) {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendChat();
  }
}

async function sendChat() {
  if (isSending) return;
  const input = document.getElementById("chatInput");
  const rawText = (input.value || "").trim();
  const pending = (appState && appState.pending_uploads) ? [...appState.pending_uploads] : [];
  if (!rawText && !pending.length) return;

  const displayPrompt =
    rawText || "Analyse ce fichier joint et décris-moi simplement son contenu.";

  input.value = "";
  isSending = true;
  setLiveStatus(true);
  const btn = document.getElementById("sendBtn");
  btn.disabled = true;
  btn.textContent = "Traitement...";

  if (appState) {
    appState.pending_uploads = [];
    renderPendingUploads();
    if (appState.messages) {
      const userMsg = { role: "user", content: displayPrompt };
      if (pending.length) {
        userMsg.attachments = pending;
      }
      appState.messages.push(userMsg);
      renderMessages();
    }
  }

  try {
    const res = await apiPost("/api/chat", { message: rawText });
    if (res.state) updateUI(res.state);
    if (previewInitialized) {
      updatePreviewFrame();
    }
  } catch (err) {
    showToast("Erreur de communication avec le serveur local");
  } finally {
    isSending = false;
    setLiveStatus(false);
    btn.disabled = false;
    btn.textContent = "Envoyer";
  }
}

async function undoCommit(commitHash) {
  const res = await apiPost("/api/undo", { commit_hash: commitHash });
  if (res.state) updateUI(res.state);
  if (res.ok) {
    if (previewInitialized) updatePreviewFrame();
    showToast("Modification annulée");
  } else if (res.error) {
    showToast(res.error);
  }
}

async function resetConversation() {
  const res = await apiPost("/api/clear", {});
  if (res.state) updateUI(res.state);
  showToast("Nouvelle session initialisée");
}

async function runProjectCheck() {
  showToast("Analyse syntaxique en cours...");
  const res = await apiPost("/api/check", {});
  if (res.state) updateUI(res.state);
  showToast(res.has_errors ? "Anomalies signalées dans la conversation" : "Aucune erreur détectée");
}

/* Importer une page web */
function openWebModal() {
  document.getElementById("webUrlInput").value = "";
  document.getElementById("webModal").classList.add("open");
  document.getElementById("webUrlInput").focus();
}

function closeWebModal() {
  document.getElementById("webModal").classList.remove("open");
}

async function submitWebUrl() {
  const url = document.getElementById("webUrlInput").value.trim();
  if (!url) return;
  const btn = document.getElementById("webSubmitBtn");
  btn.disabled = true;
  btn.textContent = "Importation...";
  try {
    const res = await apiPost("/api/web", { url });
    if (res.state) updateUI(res.state);
    if (res.ok) {
      closeWebModal();
      showToast("Page web importée");
    } else {
      showToast(res.error || "Impossible de lire cette adresse");
    }
  } finally {
    btn.disabled = false;
    btn.textContent = "Importer";
  }
}

/* Joindre un fichier ou une image (bouton trombone, glisser-déposer et Ctrl+V) */
function triggerFileUpload() {
  const inp = document.getElementById("hiddenImageInput");
  if (inp) inp.click();
}

function triggerImageUpload() {
  triggerFileUpload();
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = (ev) => resolve(ev.target.result);
    reader.onerror = () => reject(new Error("Lecture du fichier impossible"));
    reader.readAsDataURL(file);
  });
}

async function uploadSingleFile(file) {
  if (!file) return;
  if (file.size > 10 * 1024 * 1024) {
    showToast(`« ${file.name} » dépasse la limite de 10 Mo`);
    return;
  }
  try {
    const dataUrl = await readFileAsDataUrl(file);
    const res = await apiPost("/api/upload", {
      filename: file.name || "capture.png",
      data_url: dataUrl,
    });
    if (res.state) updateUI(res.state);
    if (res.ok) {
      showToast(res.message || `Pièce jointe prête : ${file.name}`);
      const inp = document.getElementById("chatInput");
      if (inp) inp.focus();
    } else {
      showToast(res.error || "Format de fichier non pris en charge");
    }
  } catch (err) {
    showToast("Impossible d'importer ce fichier");
  }
}

async function uploadFileList(fileList) {
  if (!fileList || !fileList.length) return;
  const arr = Array.from(fileList).slice(0, 6);
  for (const file of arr) {
    await uploadSingleFile(file);
  }
}

async function handleFileSelected(event) {
  const files = event.target.files;
  if (files && files.length) {
    await uploadFileList(files);
  }
  event.target.value = "";
}

function handleImageSelected(event) {
  return handleFileSelected(event);
}

async function removePendingUpload(uploadId) {
  const res = await apiPost("/api/upload/remove", { id: uploadId });
  if (res.state) updateUI(res.state);
}

function setupDropAndPasteHandlers() {
  const dropZone = document.getElementById("chatDropZone");
  const overlay = document.getElementById("dropOverlay");
  let dragDepth = 0;

  if (dropZone && overlay) {
    dropZone.addEventListener("dragenter", (e) => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
      e.preventDefault();
      dragDepth += 1;
      overlay.classList.remove("hidden");
    });

    dropZone.addEventListener("dragover", (e) => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
    });

    dropZone.addEventListener("dragleave", (e) => {
      if (dragDepth > 0) dragDepth -= 1;
      if (dragDepth === 0) overlay.classList.add("hidden");
    });

    dropZone.addEventListener("drop", async (e) => {
      dragDepth = 0;
      overlay.classList.add("hidden");
      if (!e.dataTransfer || !e.dataTransfer.files || !e.dataTransfer.files.length) return;
      e.preventDefault();
      await uploadFileList(e.dataTransfer.files);
    });
  }

  const chatInput = document.getElementById("chatInput");
  if (chatInput) {
    chatInput.addEventListener("paste", async (e) => {
      const items = (e.clipboardData && e.clipboardData.items) || [];
      const pastedFiles = [];
      for (let i = 0; i < items.length; i++) {
        const it = items[i];
        if (it.kind === "file") {
          const f = it.getAsFile();
          if (f) {
            const named =
              f.name && f.name !== "image.png"
                ? f
                : new File([f], `capture_${Date.now()}.png`, { type: f.type || "image/png" });
            pastedFiles.push(named);
          }
        }
      }
      if (pastedFiles.length) {
        e.preventDefault();
        await uploadFileList(pastedFiles);
      }
    });
  }
}

/* Fenêtre des Réglages */
let appearanceBeforeModal = null;

function renderKeyHintsFromState(providers) {
  const slugs = [
    "groq",
    "gemini",
    "modelscope",
    "cloudflare",
    "openrouter",
    "nvidia",
    "mistral",
    "codestral",
    "anthropic",
    "openai",
    "deepseek",
  ];
  slugs.forEach((slug) => {
    const el = document.getElementById("hint_" + slug);
    if (!el) return;
    const info = (providers && providers[slug]) || {};
    if (info.warning) {
      el.className = "key-hint warn";
      el.textContent = "— " + info.warning;
    } else if (info.configured) {
      el.className = "key-hint ok";
      el.textContent = "— Enregistrée";
    } else {
      el.className = "key-hint";
      el.textContent = "";
    }
  });
}

function toggleRevealKeys() {
  keysRevealed = !keysRevealed;
  document.querySelectorAll(".secret-key-input").forEach((inp) => {
    inp.classList.toggle("revealed", keysRevealed);
  });
  const btn = document.getElementById("btnToggleRevealKeys");
  if (btn) {
    btn.textContent = keysRevealed ? "Masquer les clés" : "Afficher les clés";
  }
}

function buildSettingsPayload() {
  const dpSel = document.getElementById("modalDeepPlanning");
  const fbBox = document.getElementById("modalAutoFallback");
  return {
    theme: document.getElementById("modalThemeSelect").value,
    font: document.getElementById("modalFontSelect").value,
    chat_language: document.getElementById("modalLangSelect").value,
    deep_planning: dpSel ? dpSel.value : "auto",
    auto_fallback: fbBox ? fbBox.checked : true,
    api_keys: {
      groq: document.getElementById("keyGroq").value.trim(),
      gemini: document.getElementById("keyGemini").value.trim(),
      modelscope: document.getElementById("keyModelscope").value.trim(),
      cloudflare: document.getElementById("keyCloudflare").value.trim(),
      cloudflare_account_id: document.getElementById("keyCloudflareAccountId").value.trim(),
      openrouter: document.getElementById("keyOpenrouter").value.trim(),
      nvidia: document.getElementById("keyNvidia").value.trim(),
      mistral: document.getElementById("keyMistral").value.trim(),
      codestral: document.getElementById("keyCodestral").value.trim(),
      anthropic: document.getElementById("keyAnthropic").value.trim(),
      openai: document.getElementById("keyOpenai").value.trim(),
      deepseek: document.getElementById("keyDeepseek").value.trim(),
    },
  };
}

async function testConfiguredKeys() {
  const btn = document.getElementById("btnTestKeys");
  const box = document.getElementById("keyTestResults");
  if (!btn || !box) return;

  btn.disabled = true;
  btn.textContent = "Vérification en cours...";
  box.classList.remove("hidden");
  box.innerHTML = '<span style="color:var(--text-muted);">Test de connexion vers vos services configurés...</span>';

  try {
    const saved = await apiPost("/api/settings", buildSettingsPayload());
    if (saved.state) {
      updateUI(saved.state);
      renderKeyHintsFromState(saved.state.providers || {});
    }
    const res = await apiPost("/api/test-keys", {});
    const entries = Object.entries(res.results || {});
    if (!entries.length) {
      box.innerHTML =
        '<span style="color:var(--warning);">Aucune clé enregistrée à tester. Collez au moins une clé ci-dessous.</span>';
      return;
    }
    box.innerHTML = entries
      .map(([slug, info]) => {
        const hintEl = document.getElementById("hint_" + slug);
        if (hintEl) {
          hintEl.className = info.ok ? "key-hint ok" : "key-hint err";
          hintEl.textContent = "— " + info.detail;
        }
        const color = info.ok ? "var(--success)" : "var(--danger)";
        return `
          <div class="key-test-row">
            <strong>${escapeHtml(info.label)}</strong>
            <span style="color:${color}; font-weight:500;">${escapeHtml(info.detail)}</span>
          </div>
        `;
      })
      .join("");
    showToast(res.summary || "Vérification terminée");
  } catch (err) {
    box.innerHTML = '<span style="color:var(--danger);">Impossible de contacter le moteur local.</span>';
  } finally {
    btn.disabled = false;
    btn.textContent = "Tester mes clés configurées";
  }
}

function openSettingsModal() {
  appearanceBeforeModal = {
    theme: document.documentElement.getAttribute("data-theme") || "vscode-dark",
    font: document.documentElement.getAttribute("data-font") || "vscode",
  };
  keysRevealed = false;
  document.querySelectorAll(".secret-key-input").forEach((inp) => {
    inp.classList.remove("revealed");
  });
  const revBtn = document.getElementById("btnToggleRevealKeys");
  if (revBtn) revBtn.textContent = "Afficher les clés";
  const testBox = document.getElementById("keyTestResults");
  if (testBox) {
    testBox.innerHTML = "";
    testBox.classList.add("hidden");
  }

  if (appState) {
    const curTheme =
      document.documentElement.getAttribute("data-theme") || appState.theme || "vscode-dark";
    const curFont =
      document.documentElement.getAttribute("data-font") || appState.font || "vscode";
    document.getElementById("modalThemeSelect").value = curTheme;
    document.getElementById("modalFontSelect").value = curFont;
    document.getElementById("modalLangSelect").value = appState.chat_language || "fr";
    const dpSel = document.getElementById("modalDeepPlanning");
    if (dpSel) dpSel.value = appState.deep_planning || "auto";
    const fbBox = document.getElementById("modalAutoFallback");
    if (fbBox) fbBox.checked = appState.auto_fallback !== false;

    const p = appState.providers || {};
    document.getElementById("keyGroq").value = (p.groq && p.groq.masked) || "";
    document.getElementById("keyGemini").value = (p.gemini && p.gemini.masked) || "";
    document.getElementById("keyModelscope").value = (p.modelscope && p.modelscope.masked) || "";
    document.getElementById("keyCloudflare").value = (p.cloudflare && p.cloudflare.masked) || "";
    document.getElementById("keyCloudflareAccountId").value =
      (p.cloudflare_account_id && p.cloudflare_account_id.masked) || "";
    document.getElementById("keyOpenrouter").value = (p.openrouter && p.openrouter.masked) || "";
    document.getElementById("keyNvidia").value = (p.nvidia && p.nvidia.masked) || "";
    document.getElementById("keyMistral").value = (p.mistral && p.mistral.masked) || "";
    document.getElementById("keyCodestral").value = (p.codestral && p.codestral.masked) || "";
    document.getElementById("keyAnthropic").value = (p.anthropic && p.anthropic.masked) || "";
    document.getElementById("keyOpenai").value = (p.openai && p.openai.masked) || "";
    document.getElementById("keyDeepseek").value = (p.deepseek && p.deepseek.masked) || "";
    renderKeyHintsFromState(p);
  }
  document.getElementById("settingsModal").classList.add("open");
}

function closeSettingsModal(restoreUnsaved = true) {
  if (restoreUnsaved && appearanceBeforeModal) {
    applyAppearance(appearanceBeforeModal.theme, appearanceBeforeModal.font, false);
  }
  appearanceBeforeModal = null;
  document.getElementById("settingsModal").classList.remove("open");
}

async function saveSettings() {
  const payload = buildSettingsPayload();
  applyAppearance(payload.theme, payload.font, true);

  const res = await apiPost("/api/settings", payload);
  if (res.state) updateUI(res.state);
  closeSettingsModal(false);
  showToast("Réglages enregistrés");
}

/* Connexion GitHub & Gestion des projets */
function renderGithubSummary() {
  if (!appState) return;
  const gh = appState.github || {};
  const remote = gh.remote || {};
  const acc = gh.account || {};
  const topLabel = document.getElementById("githubTopLabel");
  const topBadge = document.getElementById("githubSyncBadge");
  const topDot = document.getElementById("githubTopDot");
  const actBadge = document.getElementById("actGithubBadge");

  if (topLabel) {
    const repoShort = (remote.display_slug || remote.slug || "").split("/").pop();
    if (remote.has_remote && repoShort) {
      topLabel.textContent = `GitHub · ${repoShort}`;
    } else if (acc.connected && acc.login) {
      topLabel.textContent = `GitHub · @${acc.login}`;
    } else {
      topLabel.textContent = "GitHub";
    }
  }

  const pendingCount = (gh.ahead || 0) + (gh.unsaved_files || 0);
  if (topDot) {
    if (!remote.has_remote) {
      topDot.className = "gh-state-dot muted";
    } else if (pendingCount > 0) {
      topDot.className = "gh-state-dot pending";
    } else {
      topDot.className = "gh-state-dot synced";
    }
  }
  if (topBadge) {
    if (pendingCount > 0) {
      topBadge.style.display = "inline-block";
      topBadge.textContent = String(pendingCount);
      topBadge.title =
        pendingCount + " modification(s) ou sauvegarde(s) en attente d'envoi sur GitHub";
    } else {
      topBadge.style.display = "none";
    }
  }
  if (actBadge) {
    if (pendingCount > 0) {
      actBadge.style.display = "inline-block";
      actBadge.textContent = String(pendingCount);
    } else {
      actBadge.style.display = "none";
    }
  }

  const webLink = document.getElementById("ghRepoWebLink");
  if (webLink) {
    if (remote.web_url) {
      webLink.href = remote.web_url;
      webLink.style.display = "inline-flex";
    } else {
      webLink.style.display = "none";
    }
  }

  const infoBox = document.getElementById("ghCurrentRepoInfo");
  if (infoBox) {
    const badges = [];
    if (remote.has_remote) {
      const shownSlug = remote.display_slug || remote.slug || remote.clean_url;
      badges.push(
        `<span class="gh-badge ok">Dépôt relié : <strong>${escapeHtml(shownSlug)}</strong></span>`
      );
    } else {
      badges.push(`<span class="gh-badge warn">Aucun dépôt GitHub relié</span>`);
    }

    if (gh.branch) {
      badges.push(`<span class="gh-badge">Branche : ${escapeHtml(gh.branch)}</span>`);
    }

    if (gh.unsaved_files > 0) {
      badges.push(
        `<span class="gh-badge warn">${gh.unsaved_files} fichier(s) modifié(s) en local</span>`
      );
    }
    if (gh.ahead > 0) {
      badges.push(
        `<span class="gh-badge warn">${gh.ahead} sauvegarde(s) prête(s) à envoyer</span>`
      );
    }
    if (gh.behind > 0) {
      badges.push(
        `<span class="gh-badge warn">${gh.behind} mise(s) à jour disponible(s)</span>`
      );
    }
    if (remote.has_remote && gh.unsaved_files === 0 && gh.ahead === 0 && gh.behind === 0) {
      badges.push(`<span class="gh-badge ok">Synchronisé avec GitHub</span>`);
    }
    infoBox.innerHTML = badges.join("");
  }

  const linkDetails = document.getElementById("ghLinkDetails");
  if (linkDetails && !remote.has_remote) {
    linkDetails.open = true;
  }

  const accBadge = document.getElementById("ghAccountBadge");
  if (accBadge) {
    if (acc.connected && acc.login) {
      accBadge.className = "gh-badge ok";
      accBadge.textContent = "Connecté : @" + acc.login;
    } else if (gh.token_configured) {
      accBadge.className = "gh-badge ok";
      accBadge.textContent = "Jeton enregistré";
    } else {
      accBadge.className = "gh-badge";
      accBadge.textContent = "Non configuré";
    }
  }

  const recentWrap = document.getElementById("recentProjectsSection");
  const recentList = document.getElementById("recentProjectsList");
  const recents = gh.recent_projects || [];
  if (recentWrap && recentList) {
    if (recents.length > 0) {
      recentWrap.style.display = "block";
      recentList.innerHTML = "";
      recents.forEach((item) => {
        const btn = document.createElement("button");
        btn.className = "recent-chip" + (item.active ? " active" : "");
        btn.textContent = item.name;
        btn.title = item.path;
        btn.onclick = () => switchRecentProject(item.path);
        recentList.appendChild(btn);
      });
    } else {
      recentWrap.style.display = "none";
    }
  }
}

async function openGithubModal() {
  if (appState && appState.github) {
    const tokInput = document.getElementById("ghTokenInput");
    if (tokInput && !tokInput.value) {
      tokInput.value = appState.github.token_masked || "";
    }
    renderGithubSummary();
  }
  document.getElementById("githubModal").classList.add("open");
  await refreshGithubAccountAndRepos();
}

function closeGithubModal() {
  document.getElementById("githubModal").classList.remove("open");
}

async function refreshGithubAccountAndRepos() {
  try {
    const res = await apiGet("/api/github/account");
    if (res.state) updateUI(res.state);
    cachedGithubRepos = res.repos || [];
    populateGithubReposSelect(cachedGithubRepos, res.repos_error || "");
  } catch (err) {
    populateGithubReposSelect([], "Impossible de charger la liste des dépôts GitHub.");
  }
}

function populateGithubReposSelect(repos, errorMsg) {
  const sel = document.getElementById("ghUserReposSelect");
  if (!sel) return;
  sel.innerHTML = "";

  if (!repos.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = errorMsg || "Aucun dépôt trouvé (connectez votre compte ci-dessous)";
    sel.appendChild(opt);
    return;
  }

  repos.forEach((r) => {
    const opt = document.createElement("option");
    opt.value = r.slug;
    const visibility = r.private ? "[Privé] " : "[Public] ";
    const shownSlug = r.display_slug || r.slug;
    opt.textContent =
      visibility + shownSlug + (r.description ? " — " + r.description.slice(0, 45) : "");
    sel.appendChild(opt);
  });
}

async function connectGithubToken() {
  const inp = document.getElementById("ghTokenInput");
  const btn = document.getElementById("ghConnectBtn");
  const token = (inp.value || "").trim();

  btn.disabled = true;
  btn.textContent = "Vérification...";
  try {
    const res = await apiPost("/api/github/connect", { token });
    if (res.state) updateUI(res.state);
    if (res.ok) {
      if (res.repos) {
        cachedGithubRepos = res.repos;
        populateGithubReposSelect(res.repos, "");
      }
      if (res.state && res.state.github) {
        inp.value = res.state.github.token_masked || "";
      }
      showToast(res.message || "Compte GitHub connecté");
    } else {
      showToast(res.error || "Clé GitHub non reconnue");
    }
  } finally {
    btn.disabled = false;
    btn.textContent = "Connecter le compte";
  }
}

async function saveLocalCheckpoint() {
  const msgInput = document.getElementById("ghCommitMessage");
  const btn = document.getElementById("ghSaveLocalBtn");
  btn.disabled = true;
  try {
    const res = await apiPost("/api/github/save", {
      message: (msgInput.value || "").trim(),
    });
    if (res.state) updateUI(res.state);
    if (res.ok) {
      msgInput.value = "";
      showToast(res.message || "Sauvegarde enregistrée");
    } else {
      showToast(res.error || "Erreur lors de la sauvegarde");
    }
  } finally {
    btn.disabled = false;
  }
}

async function pushToGithub() {
  const msgInput = document.getElementById("ghCommitMessage");
  const btn = document.getElementById("ghPushBtn");
  btn.disabled = true;
  btn.textContent = "Envoi en cours...";
  try {
    const res = await apiPost("/api/github/push", {
      message: (msgInput.value || "").trim(),
      include_unsaved: true,
    });
    if (res.state) updateUI(res.state);
    if (res.ok) {
      msgInput.value = "";
      showToast(res.message || "Modifications envoyées sur GitHub");
    } else {
      showToast(res.error || "Impossible d'envoyer sur GitHub");
    }
  } finally {
    btn.disabled = false;
    btn.textContent = "Envoyer sur GitHub";
  }
}

async function restartBackendEngine() {
  const oldBootId = appState && appState.boot_id ? appState.boot_id : null;
  let restartSupported = false;
  try {
    const r = await apiPost("/api/restart", {});
    restartSupported = Boolean(r && r.restarting);
  } catch (e) {}

  if (!restartSupported) {
    showToast("Mise à jour reçue ! Fermez puis rouvrez BOITIER-CODE une fois pour activer le nouveau moteur.");
    return;
  }

  for (let i = 0; i < 20; i++) {
    await new Promise((r) => setTimeout(r, 550));
    try {
      const check = await apiGet("/api/state");
      if (check && check.project_name && (!oldBootId || check.boot_id !== oldBootId)) {
        window.location.reload();
        return;
      }
    } catch (e) {}
  }
  window.location.reload();
}

async function pullFromGithub() {
  const btn = document.getElementById("ghPullBtn");
  btn.disabled = true;
  btn.textContent = "Récupération...";
  try {
    const res = await apiPost("/api/github/pull", {});
    if (res.state) updateUI(res.state);
    if (res.ok && previewInitialized) updatePreviewFrame();
    if (res.ok && res.restart_recommended) {
      showToast("Mise à jour reçue — relance automatique de BOITIER-CODE...");
      await restartBackendEngine();
      return;
    }
    showToast(res.ok ? res.message || "Projet mis à jour depuis GitHub" : res.error);
  } finally {
    btn.disabled = false;
    btn.textContent = "Récupérer depuis GitHub";
  }
}

async function openNewProjectShortcut() {
  await openGithubModal();
  const inp = document.getElementById("blankProjectNameInput");
  if (inp) inp.focus();
}

async function createBlankProject() {
  const inp = document.getElementById("blankProjectNameInput");
  const btn = document.getElementById("createBlankProjectBtn");
  const name = (inp.value || "").trim();
  if (!name) {
    showToast("Indiquez un nom pour votre nouveau projet");
    if (inp) inp.focus();
    return;
  }

  btn.disabled = true;
  btn.textContent = "Création...";
  try {
    const res = await apiPost("/api/project/create", { name });
    if (res.state) updateUI(res.state);
    if (res.ok) {
      inp.value = "";
      closeGithubModal();
      previewInitialized = false;
      openLivePreviewTab();
      showToast(res.message || "Nouveau projet créé");
    } else {
      showToast(res.error || "Impossible de créer ce projet");
    }
  } finally {
    btn.disabled = false;
    btn.textContent = "Créer le projet";
  }
}

async function cloneSelectedGithubRepo() {
  const sel = document.getElementById("ghUserReposSelect");
  const slug = (sel.value || "").trim();
  if (!slug) {
    showToast("Sélectionnez d'abord un dépôt ou collez une adresse GitHub");
    return;
  }
  const btn = document.getElementById("ghOpenSelectedBtn");
  btn.disabled = true;
  btn.textContent = "Ouverture...";
  try {
    const res = await apiPost("/api/github/clone", { repo: slug });
    if (res.state) updateUI(res.state);
    if (res.ok) {
      if (previewInitialized) updatePreviewFrame();
      showToast(res.message || "Projet GitHub ouvert");
      closeGithubModal();
    } else {
      showToast(res.error || "Impossible d'ouvrir ce projet");
    }
  } finally {
    btn.disabled = false;
    btn.textContent = "Ouvrir";
  }
}

async function cloneCustomGithubUrl() {
  const inp = document.getElementById("ghCloneUrlInput");
  const url = (inp.value || "").trim();
  if (!url) {
    showToast("Veuillez indiquer une adresse GitHub valide");
    return;
  }
  const btn = document.getElementById("ghCloneUrlBtn");
  btn.disabled = true;
  btn.textContent = "Téléchargement...";
  try {
    const res = await apiPost("/api/github/clone", { repo: url });
    if (res.state) updateUI(res.state);
    if (res.ok) {
      inp.value = "";
      if (previewInitialized) updatePreviewFrame();
      showToast(res.message || "Projet téléchargé et ouvert");
      closeGithubModal();
    } else {
      showToast(res.error || "Erreur lors du téléchargement");
    }
  } finally {
    btn.disabled = false;
    btn.textContent = "Télécharger & Ouvrir";
  }
}

async function openLocalProjectFolder() {
  const inp = document.getElementById("localFolderInput");
  const folder = (inp.value || "").trim();
  if (!folder) {
    showToast("Veuillez indiquer le chemin du dossier sur votre ordinateur");
    return;
  }
  const res = await apiPost("/api/project/open", { folder_path: folder });
  if (res.state) updateUI(res.state);
  if (res.ok) {
    inp.value = "";
    if (previewInitialized) updatePreviewFrame();
    showToast(res.message || "Dossier ouvert");
    closeGithubModal();
  } else {
    showToast(res.error || "Dossier introuvable");
  }
}

async function switchRecentProject(folderPath) {
  const res = await apiPost("/api/project/open", { folder_path: folderPath });
  if (res.state) updateUI(res.state);
  if (res.ok) {
    if (previewInitialized) updatePreviewFrame();
    showToast(res.message || "Projet ouvert");
    closeGithubModal();
  } else if (res.error) {
    showToast(res.error);
  }
}

async function linkExistingGithubRepo() {
  const inp = document.getElementById("ghLinkRemoteInput");
  const url = (inp.value || "").trim();
  if (!url) {
    showToast("Indiquez l'adresse du dépôt GitHub à relier");
    return;
  }
  const res = await apiPost("/api/github/link", { remote_url: url });
  if (res.state) updateUI(res.state);
  if (res.ok) {
    inp.value = "";
    showToast(res.message || "Dépôt GitHub relié");
  } else {
    showToast(res.error || "Lien invalide");
  }
}

async function createNewGithubRepo() {
  const nameInp = document.getElementById("ghNewRepoName");
  const visSel = document.getElementById("ghNewRepoVisibility");
  const name = (nameInp.value || "").trim();
  if (!name) {
    showToast("Veuillez donner un nom au nouveau dépôt GitHub");
    return;
  }
  const res = await apiPost("/api/github/link", {
    name,
    private: visSel.value === "private",
  });
  if (res.state) updateUI(res.state);
  if (res.ok) {
    nameInp.value = "";
    showToast(res.message || "Nouveau dépôt créé et relié");
  } else {
    showToast(res.error || "Impossible de créer le dépôt");
  }
}

/* Chargement initial */
(async function init() {
  try {
    const searchInp = document.getElementById("fileSearch");
    if (searchInp) {
      searchInp.value = "";
      setTimeout(() => {
        if (searchInp.hasAttribute("readonly")) {
          searchInp.value = "";
        }
      }, 350);
    }
    applyPreviewDeviceClasses();
    setupDropAndPasteHandlers();
    const initial = await apiGet("/api/state");
    updateUI(initial);
  } catch (err) {
    showToast("Impossible de charger l'état initial du projet");
  }
})();
