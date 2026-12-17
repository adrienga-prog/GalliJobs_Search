"use strict";

// Backoffice de personnalisation : aperçu de la page des réglages + édition des
// couleurs (variables CSS) et des textes (sélecteur CSS -> texte).
// Les valeurs sont enregistrées côté serveur dans data/ui_theme.json par
// ui_theme.save() ; la page des réglages les applique au chargement (app.js).

const $ = (id) => document.getElementById(id);
const FRAME = $("admin-preview");

const state = { colors: {}, texts: {}, defaults: {}, variables: [] };
let dirty = false;
let pickMode = false;

// --------------------------------------------------------------------- outils
function setStatus(text, kind = "") {
  const status = $("admin-status");
  status.textContent = text;
  status.className = `admin-status${kind ? ` ${kind}` : ""}`;
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let data = {};
  try {
    data = await response.json();
  } catch (error) {
    data = {};
  }
  if (!response.ok) {
    const messages = Array.isArray(data.errors)
      ? data.errors
      : ["Erreur inconnue."];
    throw new Error(messages.join("\n"));
  }
  return data;
}

function markDirty() {
  dirty = true;
  setStatus("Modifications non enregistrées", "dirty");
}

function frameDocument() {
  try {
    return FRAME.contentDocument;
  } catch (error) {
    return null;
  }
}

function useServerState(data) {
  state.colors = data.colors || {};
  state.texts = data.texts || {};
  state.defaults = data.defaults || {};
  state.variables = data.variables || [];
  $("admin-file").textContent = data.file ? `Fichier : ${data.file}` : "";
  $("admin-file").title = data.file || "";
  renderColors();
  renderTexts();
  applyStateToFrame();
}

// ---------------------------------------------------------------------- état
async function loadState() {
  try {
    const data = await request("/api/ui");
    useServerState(data);
    dirty = false;
    setStatus(
      data.custom
        ? "Personnalisation active"
        : "Aucune personnalisation enregistrée",
      ""
    );
  } catch (error) {
    setStatus(error.message, "error");
  }
}

// ------------------------------------------------------------------ couleurs
function toHex(value, fallback) {
  const text = String(value || "").trim();
  if (/^#[0-9a-f]{6}$/i.test(text)) {
    return text.toLowerCase();
  }
  if (/^#[0-9a-f]{8}$/i.test(text)) {
    return text.slice(0, 7).toLowerCase();
  }
  if (/^#[0-9a-f]{3}$/i.test(text)) {
    const expanded = text
      .slice(1)
      .split("")
      .map((char) => char + char)
      .join("");
    return `#${expanded}`;
  }
  const match = /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)/i.exec(text);
  if (match) {
    const channels = [match[1], match[2], match[3]].map((part) =>
      Math.max(0, Math.min(255, Math.round(Number(part))))
        .toString(16)
        .padStart(2, "0")
    );
    return `#${channels.join("")}`;
  }
  return /^#[0-9a-f]{6}$/i.test(String(fallback || ""))
    ? fallback.toLowerCase()
    : "#000000";
}

function colorValue(name) {
  return state.colors[name] || state.defaults[name] || "";
}

function renderColors() {
  const container = $("admin-colors");
  container.textContent = "";
  const groups = new Map();
  state.variables.forEach((item) => {
    if (!groups.has(item.group)) {
      groups.set(item.group, []);
    }
    groups.get(item.group).push(item);
  });
  groups.forEach((items, group) => {
    const title = document.createElement("h2");
    title.className = "admin-group-title";
    title.textContent = group;
    container.append(title);
    items.forEach((item) => container.append(buildColorRow(item)));
  });
}

function buildColorRow(item) {
  const value = colorValue(item.name);

  const row = document.createElement("div");
  row.className = "color-row";
  row.dataset.name = item.name;
  row.classList.toggle("changed", Boolean(state.colors[item.name]));

  const picker = document.createElement("input");
  picker.type = "color";
  picker.value = toHex(value, item.default);
  picker.title = `Choisir une couleur pour ${item.name}`;
  picker.setAttribute("aria-label", `Couleur de ${item.label}`);

  const name = document.createElement("div");
  name.className = "color-name";
  const code = document.createElement("code");
  code.textContent = item.name;
  const label = document.createElement("span");
  label.textContent = item.label;
  name.append(code, label);

  const field = document.createElement("input");
  field.type = "text";
  field.className = "color-value";
  field.value = value;
  field.spellcheck = false;
  field.title = `Valeur d'origine : ${item.default}`;
  field.setAttribute("aria-label", `Valeur de ${item.name}`);

  const reset = document.createElement("button");
  reset.type = "button";
  reset.className = "color-reset";
  reset.textContent = "↺";
  reset.title = `Revenir à la valeur d'origine (${item.default})`;
  reset.setAttribute("aria-label", `Réinitialiser ${item.name}`);

  picker.addEventListener("input", () => setColor(item.name, picker.value));
  field.addEventListener("change", () => {
    const candidate = field.value.trim();
    const supported =
      window.CSS && window.CSS.supports
        ? window.CSS.supports("color", candidate)
        : Boolean(candidate);
    if (!candidate || !supported) {
      setStatus(`Couleur invalide : « ${candidate} »`, "error");
      field.value = colorValue(item.name);
      return;
    }
    setColor(item.name, candidate);
  });
  reset.addEventListener("click", () => setColor(item.name, item.default));

  row.append(picker, name, field, reset);
  return row;
}

function syncColorRow(name) {
  const row = document.querySelector(`.color-row[data-name="${name}"]`);
  if (!row) {
    return;
  }
  const item = state.variables.find((entry) => entry.name === name);
  const value = colorValue(name);
  const picker = row.querySelector('input[type="color"]');
  const field = row.querySelector(".color-value");
  if (picker) {
    picker.value = toHex(value, item ? item.default : "#000000");
  }
  if (field) {
    field.value = value;
  }
  row.classList.toggle("changed", Boolean(state.colors[name]));
}

function setColor(name, value) {
  const original = state.defaults[name] || "";
  const cleaned = String(value || "").trim();
  if (!cleaned) {
    return;
  }
  if (cleaned.toLowerCase() === original.toLowerCase()) {
    delete state.colors[name];
  } else {
    state.colors[name] = cleaned;
  }
  applyColorsToFrame();
  syncColorRow(name);
  markDirty();
}


// ---------------------------------------------------- application à l'aperçu
function applyColorsToFrame() {
  const doc = frameDocument();
  if (!doc) {
    return;
  }
  const root = doc.documentElement;
  state.variables.forEach((item) => {
    const value = state.colors[item.name];
    if (value) {
      root.style.setProperty(item.name, value);
    } else {
      root.style.removeProperty(item.name);
    }
  });
}

function applyTextsToFrame() {
  const doc = frameDocument();
  if (!doc) {
    return;
  }
  Object.entries(state.texts).forEach(([selector, text]) => {
    try {
      doc.querySelectorAll(selector).forEach((element) => {
        element.textContent = text;
      });
    } catch (error) {
      // Sélecteur inapplicable : ignoré.
    }
  });
}

function applyStateToFrame() {
  applyColorsToFrame();
  applyTextsToFrame();
}

function reloadFrame() {
  try {
    FRAME.contentWindow.location.reload();
  } catch (error) {
    FRAME.src = FRAME.src;
  }
}

// -------------------------------------------------------------------- textes
function renderTexts() {
  const container = $("admin-texts");
  container.textContent = "";
  const entries = Object.entries(state.texts);
  $("admin-texts-count").textContent = String(entries.length);
  if (!entries.length) {
    const empty = document.createElement("p");
    empty.className = "admin-empty";
    empty.textContent = "Aucun texte personnalisé pour l'instant.";
    container.append(empty);
    return;
  }
  entries.forEach(([selector, text]) =>
    container.append(buildTextRow(selector, text))
  );
}

function buildTextRow(selector, text) {
  const row = document.createElement("div");
  row.className = "text-row";

  const main = document.createElement("div");
  main.className = "text-row-main";
  const code = document.createElement("code");
  code.textContent = selector;
  code.title = selector;
  const preview = document.createElement("p");
  preview.textContent = text;
  main.append(code, preview);

  const actions = document.createElement("div");
  actions.className = "text-row-actions";

  const edit = document.createElement("button");
  edit.type = "button";
  edit.textContent = "Modifier";
  edit.title = "Charger ce texte dans le formulaire";
  edit.addEventListener("click", () => {
    $("admin-text-selector").value = selector;
    $("admin-text-value").value = state.texts[selector] || "";
    selectTab("texts");
    $("admin-text-value").focus();
  });

  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "danger";
  remove.textContent = "Supprimer";
  remove.title = "Revenir au texte d'origine";
  remove.addEventListener("click", () => {
    delete state.texts[selector];
    renderTexts();
    markDirty();
    // Le texte d'origine n'est pas mémorisé : l'aperçu est rechargé.
    reloadFrame();
  });

  actions.append(edit, remove);
  row.append(main, actions);
  return row;
}


// ---------------------------------------------------------------- sélection
function cssPath(element) {
  if (!element || element.nodeType !== 1) {
    return "";
  }
  if (element.id) {
    return `#${element.id}`;
  }
  const parts = [];
  let node = element;
  while (node && node.nodeType === 1 && node.tagName.toLowerCase() !== "body") {
    if (node.id) {
      parts.unshift(`#${node.id}`);
      break;
    }
    let part = node.tagName.toLowerCase();
    const parent = node.parentElement;
    if (parent) {
      const siblings = Array.from(parent.children).filter(
        (child) => child.tagName === node.tagName
      );
      if (siblings.length > 1) {
        part += `:nth-of-type(${siblings.indexOf(node) + 1})`;
      }
    }
    parts.unshift(part);
    if (parts.length > 8) {
      break;
    }
    node = parent;
  }
  return parts.join(" ");
}

function deepestTextElement(element) {
  let node = element;
  while (node && node.children.length === 1 && node.firstElementChild) {
    node = node.firstElementChild;
  }
  return node;
}

function installPickListeners(doc) {
  if (!doc || !doc.documentElement) {
    return;
  }
  const root = doc.documentElement;
  if (root.dataset.adminPick === "1") {
    return;
  }
  root.dataset.adminPick = "1";
  const style = doc.createElement("style");
  style.textContent =
    ".admin-pick-hover{outline:2px dashed #4f8cff !important;" +
    "outline-offset:2px !important;cursor:crosshair !important;}";
  doc.head.append(style);
  doc.addEventListener(
    "mouseover",
    (event) => {
      if (pickMode && event.target && event.target.classList) {
        event.target.classList.add("admin-pick-hover");
      }
    },
    true
  );
  doc.addEventListener(
    "mouseout",
    (event) => {
      if (event.target && event.target.classList) {
        event.target.classList.remove("admin-pick-hover");
      }
    },
    true
  );
  doc.addEventListener(
    "click",
    (event) => {
      if (!pickMode) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      if (event.target && event.target.classList) {
        event.target.classList.remove("admin-pick-hover");
      }
      const target = deepestTextElement(event.target);
      if (target) {
        selectElement(target);
      }
    },
    true
  );
}

function selectElement(element) {
  const selector = cssPath(element);
  if (!selector) {
    return;
  }
  $("admin-text-selector").value = selector;
  $("admin-text-value").value = (element.textContent || "").trim();
  $("admin-pick").checked = false;
  pickMode = false;
  selectTab("texts");
  $("admin-text-value").focus();
  if (element.children.length > 0) {
    setStatus(
      `${selector} contient ${element.children.length} élément(s) : ` +
        "le texte saisi remplacera tout son contenu.",
      "error"
    );
  } else {
    setStatus(`Élément sélectionné : ${selector}`, "dirty");
  }
}

// ----------------------------------------------------------------- onglets
function selectTab(name) {
  const colors = name === "colors";
  $("tab-colors").setAttribute("aria-selected", String(colors));
  $("tab-texts").setAttribute("aria-selected", String(!colors));
  $("panel-colors").hidden = !colors;
  $("panel-texts").hidden = colors;
}


// ----------------------------------------------------------------- enregistrer
async function saveTheme() {
  $("admin-save").disabled = true;
  setStatus("Enregistrement…", "");
  try {
    const data = await request("/api/ui", {
      method: "POST",
      body: JSON.stringify({ colors: state.colors, texts: state.texts }),
    });
    useServerState(data);
    dirty = false;
    setStatus(
      `Enregistré : ${Object.keys(state.colors).length} couleur(s), ` +
        `${Object.keys(state.texts).length} texte(s).`,
      "saved"
    );
    reloadFrame();
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    $("admin-save").disabled = false;
  }
}

async function resetTheme() {
  const confirmed = window.confirm(
    "Revenir aux couleurs et aux textes d'origine ?\n" +
      "Toutes les personnalisations enregistrées seront supprimées."
  );
  if (!confirmed) {
    return;
  }
  $("admin-reset").disabled = true;
  try {
    const data = await request("/api/ui/reset", { method: "POST", body: "{}" });
    useServerState(data);
    dirty = false;
    setStatus("Personnalisation supprimée.", "saved");
    reloadFrame();
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    $("admin-reset").disabled = false;
  }
}

// ------------------------------------------------------------------ écouteurs
$("tab-colors").addEventListener("click", () => selectTab("colors"));
$("tab-texts").addEventListener("click", () => selectTab("texts"));
$("admin-save").addEventListener("click", () => saveTheme());
$("admin-reset").addEventListener("click", () => resetTheme());
$("admin-reload").addEventListener("click", () => reloadFrame());
$("admin-revert").addEventListener("click", () => {
  if (!dirty) {
    return;
  }
  loadState();
  reloadFrame();
  setStatus("Modifications annulées.", "");
});

$("admin-pick").addEventListener("change", (event) => {
  pickMode = event.target.checked;
  if (pickMode) {
    setStatus("Cliquez sur un élément de l'aperçu.", "dirty");
    installPickListeners(frameDocument());
  } else {
    setStatus("", "");
  }
});

$("admin-theme").addEventListener("change", (event) => {
  const theme = event.target.value === "light" ? "light" : "dark";
  try {
    window.localStorage.setItem("galliJobsTheme", theme);
  } catch (error) {
    // Stockage local indisponible : seul l'aperçu change.
  }
  const doc = frameDocument();
  if (doc) {
    doc.documentElement.dataset.theme = theme;
  }
});

$("admin-text-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const selector = $("admin-text-selector").value.trim();
  const value = $("admin-text-value").value.trim();
  if (!selector) {
    setStatus("Sélecteur CSS manquant.", "error");
    return;
  }
  const doc = frameDocument();
  if (doc) {
    let matches = [];
    try {
      matches = Array.from(doc.querySelectorAll(selector));
    } catch (error) {
      setStatus(`Sélecteur invalide : « ${selector} »`, "error");
      return;
    }
    if (!matches.length) {
      setStatus(`Aucun élément ne correspond à « ${selector} ».`, "error");
      return;
    }
    if (value) {
      matches.forEach((element) => {
        element.textContent = value;
      });
    }
  }
  if (value) {
    state.texts[selector] = value;
  } else {
    delete state.texts[selector];
    reloadFrame();
  }
  renderTexts();
  markDirty();
});

$("admin-text-clear").addEventListener("click", () => {
  $("admin-text-selector").value = "";
  $("admin-text-value").value = "";
});

FRAME.addEventListener("load", () => {
  installPickListeners(frameDocument());
  applyStateToFrame();
});

window.addEventListener("beforeunload", (event) => {
  if (!dirty) {
    return;
  }
  event.preventDefault();
  event.returnValue = "";
});

try {
  $("admin-theme").value =
    window.localStorage.getItem("galliJobsTheme") === "light" ? "light" : "dark";
} catch (error) {
  $("admin-theme").value = "dark";
}

loadState();

