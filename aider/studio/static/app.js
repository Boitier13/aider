/* Client web BOITIER-CODE — Interface professionnelle, légère et sans dépendance externe */

let appState = null;
let isSending = false;
let toastTimer = null;
let cachedGithubRepos = [];
let previewInitialized = false;

const ICON_SUN =
  '<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"></circle><line x1="12" y1="1" x2="12" y2="3"></line><line x1="12" y1="21" x2="12" y2="23"></line><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"></line><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"></line><line x1="1" y1="12" x2="3" y2="12"></line><line x1="21" y1="12" x2="23" y2="12"></line><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"></line><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"></line></svg>';

const ICON_MOON =
  '<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"></path></svg>';

const ICON_EYE =
  '<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>';

function escapeHtml(text) {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatRichText(text) {
  let safe = escapeHtml(text);
  safe = safe.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  safe = safe.replace(/`([^`]+)`/g, '<span class="chip">$1</span>');
  return safe;
}

function formatCostFr(amount) {
  const num = Number(amount || 0);
  return num.toFixed(2).replace(".", ",") + " $";
}

function showToast(msg) {
  const el = document.getElementById("toast");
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

function applyAppearance(theme, font, persistLocal = true) {
  const html = document.documentElement;
  if (theme === "light" || theme === "dark") {
    html.setAttribute("data-theme", theme);
    const modalTheme = document.getElementById("modalThemeSelect");
    if (modalTheme) modalTheme.value = theme;
    if (persistLocal) {
      try {
        localStorage.setItem("boitier_code_theme", theme);
      } catch (e) {}
    }
  }

  if (font === "inter" || font === "georgia" || font === "sans" || font === "serif") {
    html.setAttribute("data-font", font);
    const modalFont = document.getElementById("modalFontSelect");
    if (modalFont) modalFont.value = font;
    if (persistLocal) {
      try {
        localStorage.setItem("boitier_code_font", font);
      } catch (e) {}
    }
  }
}

function previewAppearanceFromModal() {
  const theme = document.getElementById("modalThemeSelect").value;
  const font = document.getElementById("modalFontSelect").value;
  applyAppearance(theme, font, false);
}

function toggleRightPanel() {
  const ws = document.getElementById("workspace");
  ws.classList.toggle("hide-right");
  if (ws.classList.contains("hide-right")) {
    ws.classList.remove("wide-right");
  }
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

  if (tab === "preview" && !previewInitialized) {
    previewInitialized = true;
    updatePreviewFrame();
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
    banner.innerHTML =
      "<span><strong>Mode Discuter / Question :</strong> Vous échangez librement en français et explorez vos idées sans jamais modifier vos fichiers.</span>";
  } else {
    banner.innerHTML =
      "<span><strong>Mode Construire / Modifier :</strong> BOITIER-CODE réfléchit à votre demande, crée ou modifie les fichiers sélectionnés et sauvegarde chaque étape.</span>";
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
}

function renderFileList() {
  if (!appState) return;
  const query = (document.getElementById("fileSearch").value || "").trim().toLowerCase();
  const container = document.getElementById("fileList");
  const files = appState.files || [];

  const activeTotal = (appState.editable_count || 0) + (appState.readonly_count || 0);
  document.getElementById("selectedCount").textContent =
    activeTotal + (activeTotal > 1 ? " actifs" : " actif");

  const filtered = query
    ? files.filter((f) => f.path.toLowerCase().includes(query))
    : files;

  if (!filtered.length) {
    container.innerHTML =
      '<p style="font-size:12.5px; color:var(--text-muted); padding:6px;">Aucun fichier correspondant.</p>';
    return;
  }

  container.innerHTML = filtered
    .slice(0, 150)
    .map((item) => {
      const isSelected = item.status === "editable";
      const isReadonly = item.status === "readonly";
      const tag = isSelected ? "Modifiable" : isReadonly ? "Référence" : "Inactif";
      const safePath = escapeHtml(item.path);
      return `
        <div class="file-item ${isSelected || isReadonly ? "selected" : ""}">
          <label class="file-left" title="${safePath}">
            <input
              type="checkbox"
              ${isSelected ? "checked" : ""}
              onchange="onToggleFile('${safePath.replace(/'/g, "\\'")}', this.checked)"
            />
            <span class="file-name">${safePath}</span>
          </label>
          <div class="file-right">
            <span class="file-tag">${tag}</span>
            <button
              class="preview-file-btn"
              title="Consulter ce fichier"
              onclick="previewFile('${safePath.replace(/'/g, "\\'")}')"
            >${ICON_EYE}</button>
          </div>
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
          <div class="msg-bubble">${formatRichText(msg.content)}${extraHtml}</div>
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
      <p style="font-size:13px; color:var(--text-muted);">
        Aucune modification en attente d'inspection. Dès qu'un fichier est édité, le comparatif détaillé apparaît ici.
      </p>
    `;
    return;
  }

  const headerNote = `
    <p style="font-size:12.5px; color:var(--text-muted);">
      <strong>${escapeHtml(diff.label)}</strong><br/>
      Lignes supprimées en <span style="color:var(--danger); font-weight:700;">rouge</span>, lignes ajoutées en <span style="color:var(--success); font-weight:700;">vert</span> :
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
      '<p style="font-size:13px; color:var(--text-muted);">Aucun historique Git détecté dans ce dossier.</p>';
    return;
  }

  const intro = `
    <div style="display:flex; gap:6px; flex-wrap:wrap; margin-bottom:4px;">
      <button class="btn-primary" style="font-size:12px; padding:6px 10px;" onclick="openGithubModal()">
        Synchroniser avec GitHub
      </button>
    </div>
    <p style="font-size:12.5px; color:var(--text-muted);">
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
            <span><strong>#${escapeHtml(c.short_hash)}</strong> • ${escapeHtml(c.author)}</span>
            <span>${escapeHtml(c.date)}</span>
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
  appState = newState;
  let localTheme = null;
  let localFont = null;
  try {
    localTheme = localStorage.getItem("boitier_code_theme");
    localFont = localStorage.getItem("boitier_code_font");
  } catch (e) {}

  applyAppearance(
    localTheme || appState.theme || "light",
    localFont || appState.font || "inter",
    false
  );
  renderTopBar();
  renderFileList();
  renderMessages();
  renderDiffPanel();
  renderHistoryPanel();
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
  container.innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
      <strong>${escapeHtml(res.path)}</strong>
      <button class="btn-small" onclick="onToggleFile('${escapeHtml(res.path).replace(/'/g, "\\'")}', true)">Sélectionner pour édition</button>
    </div>
    <div class="file-preview-box">${escapeHtml(res.content)}</div>
  `;
}

async function changeMode(mode) {
  const res = await apiPost("/api/mode", { mode });
  if (res.state) updateUI(res.state);
  const names = {
    code: "Mode Construire / Modifier activé",
    ask: "Mode Discuter / Question activé",
  };
  showToast(names[mode] || "Mode mis à jour");
}

async function changeModel(model) {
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
  const text = (input.value || "").trim();
  if (!text) return;

  input.value = "";
  isSending = true;
  const btn = document.getElementById("sendBtn");
  btn.disabled = true;
  btn.textContent = "Traitement...";

  if (appState && appState.messages) {
    appState.messages.push({ role: "user", content: text });
    renderMessages();
  }

  try {
    const res = await apiPost("/api/chat", { message: text });
    if (res.state) updateUI(res.state);
    if (previewInitialized) {
      updatePreviewFrame();
    }
  } catch (err) {
    showToast("Erreur de communication avec le serveur local");
  } finally {
    isSending = false;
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

/* Joindre une image */
function triggerImageUpload() {
  document.getElementById("hiddenImageInput").click();
}

function handleImageSelected(event) {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = async function (ev) {
    const res = await apiPost("/api/image", {
      filename: file.name,
      data_url: ev.target.result,
    });
    if (res.state) updateUI(res.state);
    if (res.ok) {
      showToast("Image jointe : " + file.name);
    } else {
      showToast(res.error || "Format d'image non pris en charge");
    }
    event.target.value = "";
  };
  reader.readAsDataURL(file);
}

/* Fenêtre des Réglages */
let appearanceBeforeModal = null;

function openSettingsModal() {
  appearanceBeforeModal = {
    theme: document.documentElement.getAttribute("data-theme") || "light",
    font: document.documentElement.getAttribute("data-font") || "inter",
  };
  if (appState) {
    const curTheme =
      document.documentElement.getAttribute("data-theme") || appState.theme || "light";
    const curFont =
      document.documentElement.getAttribute("data-font") || appState.font || "inter";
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
  const theme = document.getElementById("modalThemeSelect").value;
  const font = document.getElementById("modalFontSelect").value;
  const chat_language = document.getElementById("modalLangSelect").value;
  const dpSel = document.getElementById("modalDeepPlanning");
  const deep_planning = dpSel ? dpSel.value : "auto";
  const fbBox = document.getElementById("modalAutoFallback");
  const auto_fallback = fbBox ? fbBox.checked : true;

  applyAppearance(theme, font, true);

  const payload = {
    theme,
    font,
    chat_language,
    deep_planning,
    auto_fallback,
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

  if (topLabel) {
    topLabel.textContent = acc.connected && acc.login ? `GitHub · @${acc.login}` : "GitHub";
  }

  const pendingCount = (gh.ahead || 0) + (gh.unsaved_files || 0);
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
    opt.textContent =
      visibility + r.slug + (r.description ? " — " + r.description.slice(0, 45) : "");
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

async function pullFromGithub() {
  const btn = document.getElementById("ghPullBtn");
  btn.disabled = true;
  btn.textContent = "Récupération...";
  try {
    const res = await apiPost("/api/github/pull", {});
    if (res.state) updateUI(res.state);
    if (res.ok && previewInitialized) updatePreviewFrame();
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
    const initial = await apiGet("/api/state");
    updateUI(initial);
  } catch (err) {
    showToast("Impossible de charger l'état initial du projet");
  }
})();
