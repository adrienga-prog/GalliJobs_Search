"use strict";

// Backoffice de personnalisation : aperçu de la page des réglages + édition des
// couleurs (variables CSS) et des textes (sélecteur CSS -> texte).
// Les valeurs sont enregistrées côté serveur dans data/ui_theme.json par
// ui_theme.save() ; la page des réglages les applique au chargement (app.js).

const $ = (id) => document.getElementById(id);
const FRAME = $("admin-preview");

const state = { colors: {}, texts: {}, defaults: {}, variables: [] };
let dirty = false;
let pickMode = ""; // "" | "text" | "color"
let selectedSelector = "";
let selectedElement = null;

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


// ------------------------------------------------------- couleurs calculées
// Un élément sentinelle du backoffice convertit n'importe quelle valeur CSS
// (nom, #hex, rgb(), hsl()) en canaux comparables : c'est ce qui permet de
// retrouver la variable du thème appliquée à une zone cliquée dans l'aperçu.
const colorProbe = document.createElement("span");
colorProbe.style.display = "none";
document.body.append(colorProbe);

function parseColor(value) {
  const text = String(value || "").trim();
  if (!text) {
    return null;
  }
  colorProbe.style.color = "";
  colorProbe.style.color = text;
  if (!colorProbe.style.color) {
    return null;
  }
  const computed = window.getComputedStyle(colorProbe).color || "";
  const match = /^rgba?\(([^)]+)\)$/i.exec(computed.trim());
  if (!match) {
    return null;
  }
  const parts = match[1].split(",").map((part) => Number.parseFloat(part));
  if (parts.length < 3 || parts.slice(0, 3).some((part) => Number.isNaN(part))) {
    return null;
  }
  return {
    r: parts[0],
    g: parts[1],
    b: parts[2],
    a: parts.length > 3 ? parts[3] : 1,
  };
}

function formatColor(color) {
  const channel = (value) =>
    Math.max(0, Math.min(255, Math.round(value)))
      .toString(16)
      .padStart(2, "0");
  if (color.a >= 1) {
    return `#${channel(color.r)}${channel(color.g)}${channel(color.b)}`;
  }
  const alpha = Math.round(color.a * 100) / 100;
  return (
    `rgba(${Math.round(color.r)}, ${Math.round(color.g)}, ` +
    `${Math.round(color.b)}, ${alpha})`
  );
}

function sameColor(one, other) {
  return (
    Boolean(one) &&
    Boolean(other) &&
    Math.abs(one.r - other.r) <= 1 &&
    Math.abs(one.g - other.g) <= 1 &&
    Math.abs(one.b - other.b) <= 1 &&
    Math.abs(one.a - other.a) <= 0.01
  );
}

// Couleurs effectives des variables du thème, telles que l'aperçu les rend
// (personnalisations en cours comprises).
function variableColorEntries() {
  const doc = frameDocument();
  if (!doc) {
    return [];
  }
  const styles = doc.defaultView.getComputedStyle(doc.documentElement);
  return state.variables
    .map((item) => {
      const raw = (styles.getPropertyValue(item.name) || "").trim();
      const color = parseColor(raw);
      return color ? { item, raw, color } : null;
    })
    .filter(Boolean);
}

function matchingVariables(color, entries) {
  return entries.filter((entry) => sameColor(entry.color, color));
}

// Couleurs visibles d'un élément (fond, dégradé, texte, bordure, contour).
function elementColorEntries(element) {
  const doc = frameDocument();
  if (!doc || !element) {
    return [];
  }
  const styles = doc.defaultView.getComputedStyle(element);
  const entries = [];
  const seen = new Set();
  const add = (label, value) => {
    const color = parseColor(value);
    if (!color || color.a === 0) {
      return;
    }
    const key = formatColor(color);
    if (seen.has(key)) {
      return;
    }
    seen.add(key);
    entries.push({ label, value, color });
  };
  add("Fond", styles.backgroundColor);
  // Les cartes utilisent un dégradé : la couleur est dans background-image,
  // pas dans background-color (qui reste transparent).
  const image = styles.backgroundImage || "none";
  if (image !== "none") {
    const stops = image.match(/rgba?\([^)]+\)/g) || [];
    stops.forEach((stop) => add("Fond (dégradé)", stop));
  }
  add("Texte", styles.color);
  const borderWidth = Number.parseFloat(styles.borderTopWidth || "0");
  if (borderWidth > 0 && styles.borderTopStyle !== "none") {
    add("Bordure", styles.borderTopColor);
  }
  const outlineWidth = Number.parseFloat(styles.outlineWidth || "0");
  if (outlineWidth > 0 && styles.outlineStyle !== "none") {
    add("Contour", styles.outlineColor);
  }
  return entries;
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
    showSelection(selector);
    $("admin-selection-text").hidden = false;
    $("admin-selection-colors").hidden = true;
    $("admin-selection-value").value = state.texts[selector] || "";
    selectTab("texts");
    $("admin-selection-value").focus();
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

// --------------------------------------------------------------- mode de clic
const PICK_STYLE_ID = "admin-pick-style";

function setPickMode(mode) {
  pickMode = pickMode === mode ? "" : mode;
  $("admin-pick-text").setAttribute("aria-pressed", String(pickMode === "text"));
  $("admin-pick-color").setAttribute("aria-pressed", String(pickMode === "color"));
  updateFrameCursor();
  if (pickMode === "color") {
    setStatus("Cliquez sur une zone de l'aperçu pour voir ses couleurs.", "dirty");
  } else if (pickMode === "text") {
    setStatus("Cliquez sur un texte de l'aperçu pour le modifier.", "dirty");
  } else {
    setStatus("", "");
  }
}

// Le curseur et le liseré de survol changent selon le mode choisi.
function updateFrameCursor() {
  const doc = frameDocument();
  if (!doc) {
    return;
  }
  const style = doc.getElementById(PICK_STYLE_ID);
  if (!style) {
    return;
  }
  if (!pickMode) {
    style.textContent = "";
    return;
  }
  const color = pickMode === "color" ? "#ff9f43" : "#4f8cff";
  style.textContent =
    `.admin-pick-hover{outline:2px dashed ${color} !important;` +
    "outline-offset:2px !important;cursor:crosshair !important;}";
}

function installPickListeners(doc) {
  if (!doc || !doc.documentElement) {
    return;
  }
  const root = doc.documentElement;
  if (root.dataset.adminPick === "1") {
    updateFrameCursor();
    return;
  }
  root.dataset.adminPick = "1";
  const style = doc.createElement("style");
  style.id = PICK_STYLE_ID;
  doc.head.append(style);
  const highlightable = (target) => {
    if (!target || target.nodeType !== 1 || !target.classList) {
      return false;
    }
    const tag = target.tagName.toLowerCase();
    return tag !== "html" && tag !== "body";
  };
  doc.addEventListener(
    "mouseover",
    (event) => {
      if (pickMode && highlightable(event.target)) {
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
      if (pickMode === "color") {
        selectColorElement(event.target);
      } else {
        selectTextElement(event.target);
      }
    },
    true
  );
  updateFrameCursor();
}

// ------------------------------------------------------ panneau de sélection
function showSelection(selector) {
  selectedSelector = selector;
  $("admin-selection").hidden = false;
  const code = $("admin-selection-selector");
  code.textContent = selector || "";
  code.title = selector || "";
}

function clearSelection() {
  selectedElement = null;
  selectedSelector = "";
  $("admin-selection").hidden = true;
  $("admin-selection-text").hidden = true;
  $("admin-selection-colors").hidden = true;
  $("admin-selection-color-list").textContent = "";
}

function selectTextElement(element) {
  const target = deepestTextElement(element);
  if (!target) {
    return;
  }
  const selector = cssPath(target);
  if (!selector) {
    return;
  }
  selectedElement = target;
  showSelection(selector);
  $("admin-selection-text").hidden = false;
  $("admin-selection-colors").hidden = true;
  $("admin-selection-value").value = (target.textContent || "").trim();
  $("admin-text-selector").value = selector;
  $("admin-text-value").value = state.texts[selector] || "";
  setPickMode("");
  selectTab("texts");
  $("admin-selection-value").focus();
  if (target.children.length > 0) {
    setStatus(
      `${selector} contient ${target.children.length} élément(s) : ` +
        "le texte saisi remplacera tout son contenu.",
      "error"
    );
  } else {
    setStatus(`Texte sélectionné : ${selector}`, "dirty");
  }
}

function selectColorElement(element) {
  if (!element || element.nodeType !== 1) {
    return;
  }
  const selector = cssPath(element);
  if (!selector) {
    return;
  }
  selectedElement = element;
  showSelection(selector);
  $("admin-selection-text").hidden = true;
  $("admin-selection-colors").hidden = false;
  renderElementColors();
  // Le mode reste actif : on peut cliquer d'autres zones à la suite.
  selectTab("colors");
  setStatus(`Zone sélectionnée : ${selector}`, "dirty");
}

// --------------------------------------------- couleurs de l'élément cliqué
function renderElementColors() {
  const list = $("admin-selection-color-list");
  list.textContent = "";
  if (!selectedElement || !selectedElement.isConnected) {
    const lost = document.createElement("p");
    lost.className = "admin-empty";
    lost.textContent =
      "L'aperçu a été rechargé : cliquez à nouveau sur une zone.";
    list.append(lost);
    return;
  }
  const entries = elementColorEntries(selectedElement);
  if (!entries.length) {
    const empty = document.createElement("p");
    empty.className = "admin-empty";
    empty.textContent =
      "Aucune couleur de fond, de texte ou de bordure sur cet élément.";
    list.append(empty);
    return;
  }
  const variables = variableColorEntries();
  entries.forEach((entry) => {
    list.append(buildElementColorRow(entry, variables));
  });
}

function buildElementColorRow(entry, variables) {
  const row = document.createElement("div");
  row.className = "element-color-row";

  const swatch = document.createElement("span");
  swatch.className = "element-color-swatch";
  swatch.style.background = entry.value;
  swatch.title = entry.value;

  const meta = document.createElement("div");
  meta.className = "element-color-meta";
  const label = document.createElement("span");
  label.className = "element-color-label";
  label.textContent = entry.label;
  const value = document.createElement("code");
  value.className = "element-color-value";
  value.textContent = formatColor(entry.color);
  meta.append(label, value);

  const controls = document.createElement("div");
  controls.className = "element-color-controls";

  // Retrouve la ou les variables du thème qui produisent cette couleur : c'est
  // elles que l'on peut modifier, la couleur elle-même vient de style.css.
  const matches = matchingVariables(entry.color, variables);
  if (!matches.length) {
    const note = document.createElement("span");
    note.className = "element-color-note";
    note.textContent =
      "Couleur définie dans style.css, sans variable du thème.";
    controls.append(note);
    row.append(swatch, meta, controls);
    return row;
  }

  const select = document.createElement("select");
  select.className = "element-color-variable";
  select.setAttribute(
    "aria-label",
    `Variable du thème pour « ${entry.label.toLowerCase()} »`
  );
  matches.forEach((match) => {
    const option = document.createElement("option");
    option.value = match.item.name;
    option.textContent = `${match.item.name} — ${match.item.label}`;
    select.append(option);
  });

  const picker = document.createElement("input");
  picker.type = "color";
  picker.className = "element-color-picker";
  const text = document.createElement("input");
  text.type = "text";
  text.className = "element-color-input";
  text.spellcheck = false;

  const sync = () => {
    const name = select.value;
    const current = colorValue(name);
    picker.value = toHex(current, state.defaults[name] || "#000000");
    picker.title = `Changer ${name}`;
    text.value = current;
    text.setAttribute("aria-label", `Valeur de ${name}`);
  };
  sync();

  const show = (color) => {
    swatch.style.background = color;
    const parsed = parseColor(color);
    value.textContent = parsed ? formatColor(parsed) : color;
  };

  picker.addEventListener("input", () => {
    setColor(select.value, picker.value);
    show(picker.value);
    text.value = picker.value;
  });
  text.addEventListener("change", () => {
    const candidate = text.value.trim();
    const supported =
      window.CSS && window.CSS.supports
        ? window.CSS.supports("color", candidate)
        : Boolean(candidate);
    if (!candidate || !supported) {
      setStatus(`Couleur invalide : « ${candidate} »`, "error");
      text.value = colorValue(select.value);
      return;
    }
    setColor(select.value, candidate);
    picker.value = toHex(candidate, state.defaults[select.value] || "#000000");
    show(candidate);
  });
  select.addEventListener("change", sync);

  controls.append(select, picker, text);
  row.append(swatch, meta, controls);
  return row;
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

$("admin-pick-text").addEventListener("click", () => {
  setPickMode("text");
  installPickListeners(frameDocument());
});

$("admin-pick-color").addEventListener("click", () => {
  setPickMode("color");
  installPickListeners(frameDocument());
});

$("admin-selection-close").addEventListener("click", () => clearSelection());

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && pickMode) {
    setPickMode("");
  }
});

$("admin-selection-apply").addEventListener("click", () => {
  if (!selectedSelector) {
    return;
  }
  const value = $("admin-selection-value").value.trim();
  if (value) {
    state.texts[selectedSelector] = value;
  } else {
    delete state.texts[selectedSelector];
  }
  applyTextsToFrame();
  renderTexts();
  markDirty();
  setStatus(`Texte appliqué à ${selectedSelector}.`, "dirty");
});

$("admin-selection-revert").addEventListener("click", () => {
  if (!selectedSelector) {
    return;
  }
  delete state.texts[selectedSelector];
  $("admin-text-value").value = "";
  renderTexts();
  markDirty();
  // Le texte livré n'est pas mémorisé : l'aperçu est rechargé.
  reloadFrame();
  setStatus(`Texte d'origine rétabli pour ${selectedSelector}.`, "");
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
  // L'aperçu recharge ses éléments : la sélection précédente n'existe plus.
  clearSelection();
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

