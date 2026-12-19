"use strict";

// Backoffice de personnalisation : aperçu de la page des réglages + édition des
// couleurs (variables CSS) et des textes (sélecteur CSS -> texte).
// Les valeurs sont enregistrées côté serveur dans data/ui_theme.json par
// ui_theme.save() ; la page des réglages les applique au chargement (app.js).

const $ = (id) => document.getElementById(id);
const FRAME = $("admin-preview");

const state = {
  colors: {},
  colors_light: {},
  texts: {},
  defaults: {},
  defaults_light: {},
  variables: [],
  theme: "dark",
  // Faux si /api/ui ne renvoie pas colors_light (serveur pas relancé).
  serverSupportsLight: true,
};
let dirty = false;
let pickMode = ""; // "" | "text" | "color"
let selectedSelector = "";
let selectedElement = null;

// Le backoffice édite le thème affiché dans l'aperçu : les deux jeux de
// couleurs (sombre et clair) sont indépendants.
function editingColors() {
  return state.theme === "light" ? state.colors_light : state.colors;
}

function variableFor(name) {
  return state.variables.find((entry) => entry.name === name) || null;
}

function defaultFor(item) {
  if (!item) return "";
  const value = state.theme === "light" ? item.default_light : item.default;
  return value || item.default || "";
}

function defaultValue(name) {
  return defaultFor(variableFor(name));
}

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
  // Un serveur pas encore relancé ne connaît pas « colors_light » : il
  // renverrait un état partiel, et l'enregistrement effacerait le thème clair.
  // On garde alors l'état local et on bloque l'enregistrement.
  const lightSupported = data.colors_light !== undefined;
  state.serverSupportsLight = lightSupported;
  state.colors = data.colors || {};
  if (lightSupported) {
    state.colors_light = data.colors_light || {};
  }
  state.texts = data.texts || {};
  state.defaults = data.defaults || {};
  state.defaults_light = data.defaults_light || {};
  state.variables = data.variables || [];
  $("admin-file").textContent = data.file ? `Fichier : ${data.file}` : "";
  $("admin-file").title = data.file || "";
  if (!lightSupported) {
    setStatus(
      "Application pas à jour : relancez-la (icône → Relancer) pour enregistrer les deux thèmes.",
      "error"
    );
  }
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
    if (state.serverSupportsLight) {
      setStatus(
        data.custom
          ? "Personnalisation active"
          : "Aucune personnalisation enregistrée",
        ""
      );
    }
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
  const item = variableFor(name);
  return editingColors()[name] || (item ? defaultFor(item) : "");
}

function renderColors() {
  const container = $("admin-colors");
  container.textContent = "";
  state.variables.forEach((item) => container.append(buildColorRow(item)));
}

function buildColorRow(item) {
  const value = colorValue(item.name);

  const row = document.createElement("div");
  row.className = "color-row";
  row.dataset.name = item.name;
  // Le nom de la variable reste disponible au survol.
  row.title = `${item.name} — ${item.label}`;
  row.classList.toggle("changed", Boolean(editingColors()[item.name]));

  const picker = document.createElement("input");
  picker.type = "color";
  picker.value = toHex(value, defaultFor(item));
  picker.title = `Choisir une couleur pour ${item.name}`;
  picker.setAttribute("aria-label", `Couleur de ${item.label}`);

  const field = document.createElement("input");
  field.type = "text";
  field.className = "color-value";
  field.value = value;
  field.spellcheck = false;
  field.title = `Valeur d'origine (thème ${state.theme === "light" ? "clair" : "sombre"}) : ${defaultFor(item)}`;
  field.setAttribute("aria-label", `Valeur de ${item.name}`);

  const reset = document.createElement("button");
  reset.type = "button";
  reset.className = "color-reset";
  reset.textContent = "↺";
  reset.title = `Revenir à la valeur d'origine (${defaultFor(item)})`;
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
  reset.addEventListener("click", () => setColor(item.name, defaultFor(item)));

  row.append(picker, field, reset);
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
    picker.value = toHex(value, item ? defaultFor(item) : "#000000");
  }
  if (field) {
    field.value = value;
  }
  row.classList.toggle("changed", Boolean(editingColors()[name]));
}

function setColor(name, value) {
  const original = defaultValue(name);
  const cleaned = String(value || "").trim();
  if (!cleaned) {
    return;
  }
  const target = editingColors();
  if (original && cleaned.toLowerCase() === original.toLowerCase()) {
    delete target[name];
  } else {
    target[name] = cleaned;
  }
  applyColorsToFrame();
  syncColorRow(name);
  markDirty();
}


// ------------------------------------------------------- couleurs calculées
// Deux convertisseurs : un élément sentinelle valide la valeur CSS saisie (une
// valeur invalide laisse `style.color` vide), et un canvas 1x1 donne les canaux
// réels. Indispensable : le navigateur renvoie les couleurs issues de
// `color-mix()` sous la forme `color(srgb 0.12 0.15 0.22)`, pas `rgb(...)`.
const colorProbe = document.createElement("span");
colorProbe.style.display = "none";
document.body.append(colorProbe);

const colorCanvas = document.createElement("canvas");
colorCanvas.width = 1;
colorCanvas.height = 1;
const colorContext = colorCanvas.getContext("2d", { willReadFrequently: true });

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
  if (!colorContext) {
    return null;
  }
  colorContext.clearRect(0, 0, 1, 1);
  colorContext.globalCompositeOperation = "copy";
  colorContext.fillStyle = text;
  colorContext.fillRect(0, 0, 1, 1);
  const data = colorContext.getImageData(0, 0, 1, 1).data;
  return {
    r: data[0],
    g: data[1],
    b: data[2],
    a: Math.round((data[3] / 255) * 1000) / 1000,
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
  // Égalité stricte : deux variables de teintes voisines (un niveau d'écart)
  // restent distinctes, sinon une modification en toucherait une autre.
  return (
    Boolean(one) &&
    Boolean(other) &&
    Math.round(one.r) === Math.round(other.r) &&
    Math.round(one.g) === Math.round(other.g) &&
    Math.round(one.b) === Math.round(other.b) &&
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

// Spécificité approximative d'un sélecteur (ids > classes > éléments) : elle
// départage `button` et `button.danger` quand les deux définissent une couleur.
function selectorSpecificity(selector) {
  const text = String(selector || "");
  const classPattern = /\.[\w-]+|\[[^\]]*\]|:(?!:)[\w-]+(?:\([^)]*\))?/g;
  const ids = (text.match(/#[\w-]+/g) || []).length;
  const withoutIds = text.replace(/#[\w-]+/g, " ");
  const classes = (withoutIds.match(classPattern) || []).length;
  const withoutClasses = withoutIds.replace(classPattern, " ");
  const elements = (withoutClasses.match(/(^|[\s>+~])([a-zA-Z][\w-]*)/g) || [])
    .length;
  const pseudoElements = (text.match(/::[\w-]+/g) || []).length;
  return ids * 1000000 + classes * 1000 + elements + pseudoElements;
}

// Source brute de style.css : le navigateur normalise les raccourcis contenant
// var() (`background: var(--x)` devient des longhands vides) dans le CSSOM.
// Le texte d'origine est donc la seule source fiable pour ces déclarations.
let stylesheetSource = "";

async function loadStylesheetSource() {
  try {
    const response = await fetch("/style.css", { cache: "no-store" });
    if (response.ok) {
      // Les commentaires collés à un sélecteur cassent l'analyse :
      // « /* … --warning … */ #bouton { … } » n'est pas un sélecteur valide.
      stylesheetSource = (await response.text()).replace(
        /\/\*[\s\S]*?\*\//g,
        ""
      );
    }
  } catch (error) {
    stylesheetSource = "";
  }
  if (selectedElement) {
    renderElementColors();
  }
}

function sourceColorVariables(element, matchProperty, hoverState = false) {
  if (!stylesheetSource || !element) {
    return [];
  }
  const scores = new Map();
  const remember = (name, score) => {
    if (!scores.has(name) || (scores.get(name) || 0) < score) {
      scores.set(name, score);
    }
  };
  const rule = /([^{}]+)\{([^{}]*)\}/g;
  let match;
  let order = 0;
  // Meilleure règle (spécificité puis ordre) qui définit la propriété, avec ou
  // sans variable : si elle fixe une couleur en dur, les variables des règles
  // moins spécifiques ne s'appliquent pas.
  let bestAny = -1;
  while ((match = rule.exec(stylesheetSource)) !== null) {
    const selectorGroup = match[1].trim();
    const body = match[2];
    if (!selectorGroup || selectorGroup.startsWith("@") || !body.includes("var(--")) {
      continue;
    }
    let score = 0;
    selectorGroup.split(",").forEach((part) => {
      const candidate = part.trim();
      if (!candidate) {
        return;
      }
      // État normal : les règles de survol sont écartées (le curseur peut
      // rester sur l'élément après le clic de sélection). État survol : toutes
      // les règles s'appliquent, la cascade départage (ordre + spécificité).
      const withHover = candidate.includes(":hover");
      if (!hoverState && withHover) {
        return;
      }
      const testable = withHover ? candidate.replace(/:hover/g, "") : candidate;
      try {
        if (element.matches(testable)) {
          // Même score = spécificité puis ordre dans la feuille (cascade).
          score = Math.max(score, selectorSpecificity(testable));
        }
      } catch (error) {
        // Sélecteur non applicable : ignoré.
      }
    });
    order += 1;
    if (!score) {
      continue;
    }
    body.split(";").forEach((declaration) => {
      const separator = declaration.indexOf(":");
      if (separator < 0) {
        return;
      }
      const property = declaration.slice(0, separator).trim().toLowerCase();
      if (matchProperty && !matchProperty(property)) {
        return;
      }
      const value = declaration.slice(separator + 1);
      const declarationScore = score * 1000000 + order;
      bestAny = Math.max(bestAny, declarationScore);
      for (const item of value.matchAll(/var\(\s*(--[a-z0-9-]+)/gi)) {
        remember(item[1], declarationScore);
      }
    });
  }
  const best = Math.max(0, ...scores.values());
  if (!best || best < bestAny) {
    return [];
  }
  return Array.from(scores)
    .filter(([, value]) => value === best)
    .map(([name]) => name);
}

function bestScoreNames(scores) {
  const best = Math.max(0, ...scores.values());
  if (!best) {
    return [];
  }
  return Array.from(scores)
    .filter(([, score]) => score === best)
    .map(([name]) => name);
}

// Variables du thème lues dans les règles CSS qui s'appliquent à l'élément
// (`background: var(--info-bg)`). Indépendant de la couleur calculée : une
// teinte arrondie, un color-mix ou un thème différent n'empêchent plus de
// retrouver la variable à modifier. Seules les variables de la règle la plus
// spécifique sont retenues : le fond d'un bouton rouge ne touche pas la
// variable générale des boutons.
function declaredColorVariables(doc, element, matchProperty, hoverState = false) {
  if (!doc || !element) {
    return [];
  }
  const scores = new Map();
  let order = 0;
  const remember = (name, score) => {
    if (!scores.has(name) || (scores.get(name) || 0) < score) {
      scores.set(name, score);
    }
  };
  const visit = (rules) => {
    rules.forEach((rule) => {
      if (!rule) {
        return;
      }
      if (rule.cssRules && !rule.selectorText) {
        visit(Array.from(rule.cssRules));
        return;
      }
      if (!rule.selectorText) {
        return;
      }
      let score = 0;
      String(rule.selectorText)
        .split(",")
        .forEach((part) => {
          const candidate = part.trim();
          if (!candidate) {
            return;
          }
          const withHover = candidate.includes(":hover");
          if (!hoverState && withHover) {
            return;
          }
          const testable = withHover ? candidate.replace(/:hover/g, "") : candidate;
          try {
            if (element.matches(testable)) {
              score = Math.max(score, selectorSpecificity(testable));
            }
          } catch (error) {
            // Sélecteur non applicable : ignoré.
          }
        });
      if (!score) {
        return;
      }
      order += 1;
      const style = rule.style;
      if (!style) {
        return;
      }
      // `getPropertyValue` ET `style.cssText` perdent la valeur d'un raccourci
      // qui contient var() (pending-substitution) : le texte complet de la
      // règle, lui, garde « background: var(--x) ».
      const ruleText = String(rule.cssText || "");
      const open = ruleText.indexOf("{");
      const close = ruleText.lastIndexOf("}");
      const body =
        open >= 0 && close > open ? ruleText.slice(open + 1, close) : "";
      body.split(";").forEach((declaration) => {
        const separator = declaration.indexOf(":");
        if (separator < 0) {
          return;
        }
        const property = declaration.slice(0, separator).trim().toLowerCase();
        if (matchProperty && !matchProperty(property)) {
          return;
        }
        const value = declaration.slice(separator + 1);
        for (const match of value.matchAll(/var\(\s*(--[a-z0-9-]+)/gi)) {
          remember(match[1], score * 1000000 + order);
        }
      });
    });
  };
  Array.from(doc.styleSheets || []).forEach((sheet) => {
    try {
      visit(Array.from(sheet.cssRules || []));
    } catch (error) {
      // Feuille inaccessible (origine différente) : ignorée.
    }
  });
  // La feuille source fait foi (raccourcis avec var() perdus dans le CSSOM).
  const fromSource = sourceColorVariables(element, matchProperty, hoverState);
  if (fromSource.length) {
    return fromSource;
  }
  return bestScoreNames(scores);
}

// Vrai si la variable du thème contient une couleur exploitable.
function isColorVariable(doc, name) {
  if (!doc || !name) {
    return false;
  }
  const root = doc.defaultView.getComputedStyle(doc.documentElement);
  return Boolean(parseColor((root.getPropertyValue(name) || "").trim()));
}

// Couleurs visibles d'un élément (fond, dégradé, texte, bordure, contour).
// `owner` retient l'élément qui porte réellement la couleur : pour un texte
// posé sur un bloc coloré, le fond vient du parent.
function elementColorEntries(element) {
  const doc = frameDocument();
  if (!doc || !element) {
    return [];
  }
  const view = doc.defaultView;
  const entries = [];
  const seen = new Set();
  const add = (label, value, owner, property) => {
    const color = parseColor(value);
    if (!color || color.a === 0) {
      return;
    }
    const key = formatColor(color);
    if (seen.has(key)) {
      return;
    }
    seen.add(key);
    entries.push({ label, value, color, owner: owner || element, property });
  };

  // Fond : si l'élément cliqué n'en a pas (texte dans un encadré), on remonte
  // ses parents pour trouver celui qui peint le bloc.
  let owner = element;
  let background = view.getComputedStyle(owner).backgroundColor;
  for (let depth = 0; depth < 5; depth += 1) {
    const parsed = parseColor(background);
    if (parsed && parsed.a > 0) {
      break;
    }
    if (!owner.parentElement) {
      break;
    }
    owner = owner.parentElement;
    background = view.getComputedStyle(owner).backgroundColor;
  }
  add(owner === element ? "Fond" : "Fond (bloc)", background, owner, (prop) =>
    prop.startsWith("background")
  );

  // Les cartes utilisent un dégradé : la couleur est dans background-image,
  // pas dans background-color (qui reste transparent).
  const image = view.getComputedStyle(owner).backgroundImage || "none";
  if (image !== "none") {
    const stops = image.match(/rgba?\([^)]+\)|color\([^)]+\)/g) || [];
    stops.forEach((stop) =>
      add("Fond (dégradé)", stop, owner, (prop) => prop.startsWith("background"))
    );
  }

  const styles = view.getComputedStyle(element);
  add("Texte", styles.color, element, (prop) => prop === "color");
  const borderWidth = Number.parseFloat(styles.borderTopWidth || "0");
  if (borderWidth > 0 && styles.borderTopStyle !== "none") {
    add("Bordure", styles.borderTopColor, element, (prop) =>
      prop.startsWith("border")
    );
  }
  const outlineWidth = Number.parseFloat(styles.outlineWidth || "0");
  if (outlineWidth > 0 && styles.outlineStyle !== "none") {
    add("Contour", styles.outlineColor, element, (prop) =>
      prop.startsWith("outline")
    );
  }
  return entries;
}

// ---------------------------------------------------- application à l'aperçu
function cssColorDeclarations(colors) {
  if (!colors || typeof colors !== "object") return "";
  return Object.keys(colors)
    .filter((name) => {
      const value = colors[name];
      return (
        name.startsWith("--") && typeof value === "string" && value.trim()
      );
    })
    .map((name) => `  ${name}: ${colors[name].trim()};`)
    .join("\n");
}

function applyColorsToFrame() {
  const doc = frameDocument();
  if (!doc) {
    return;
  }
  // Deux blocs indépendants : le style en ligne sur « :root » écraserait le
  // thème clair, d'où la feuille générée dans l'aperçu. Les sélecteurs sont
  // volontairement plus spécifiques que ceux de la page (app.js) : sa feuille
  // arrive après coup, une fois /api/ui chargé, et reprendrait la main.
  const dark = cssColorDeclarations(state.colors);
  const light = cssColorDeclarations(state.colors_light);
  const css = [
    dark ? `:root:root {\n${dark}\n}` : "",
    light ? `:root:root[data-theme="light"] {\n${light}\n}` : "",
  ]
    .filter(Boolean)
    .join("\n");
  let style = doc.getElementById("admin-ui-colors");
  if (!css) {
    if (style) style.remove();
    return;
  }
  if (!style) {
    style = doc.createElement("style");
    style.id = "admin-ui-colors";
    doc.head.appendChild(style);
  }
  style.textContent = css;
  // Remise en dernier : à spécificité égale, c'est la dernière qui gagne.
  doc.head.appendChild(style);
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
  const doc = frameDocument();
  // Variables déjà affichées par les couleurs « normales » : un survol qui
  // pointe la même variable n'apporte rien (ex. `button:hover` éclaircit
  // `--button-bg`).
  const used = new Set();
  entries.forEach((entry) => {
    if (!Array.isArray(entry.names)) {
      entry.names = declaredColorVariables(
        doc,
        entry.owner,
        entry.property
      ).filter((name) => isColorVariable(doc, name));
    }
    entry.names.forEach((name) => used.add(name));
  });
  // États de survol/sélection : la couleur de survol est une variable à part
  // (`--danger-button-hover`). On l'affiche même sans survoler, à partir de la
  // valeur calculée de la variable.
  const hoverGroups = [
    {
      label: "Fond (survol)",
      match: (property) => property.startsWith("background"),
    },
    { label: "Texte (survol)", match: (property) => property === "color" },
    {
      label: "Bordure (survol)",
      match: (property) => property.startsWith("border"),
    },
  ];
  hoverGroups.forEach((group) => {
    const names = declaredColorVariables(
      doc,
      selectedElement,
      group.match,
      true
    ).filter((name) => isColorVariable(doc, name));
    if (!names.length || used.has(names[0])) {
      return;
    }
    const raw = String(
      doc.defaultView
        .getComputedStyle(doc.documentElement)
        .getPropertyValue(names[0]) || ""
    ).trim();
    const color = parseColor(raw);
    if (!color) {
      return;
    }
    entries.push({
      label: group.label,
      value: raw,
      color,
      owner: selectedElement,
      names,
    });
  });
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

  // Retrouve la ou les variables du thème qui produisent cette couleur : ce sont
  // elles que l'on modifie. La couleur n'est jamais posée sur l'élément cliqué,
  // donc toutes ses utilisations suivent au même moment. Si aucune couleur ne
  // correspond (thème, arrondi, color-mix), les règles CSS donnent la variable.
  // 1. Variables déjà connues pour cette entrée (états de survol), sinon les
  // règles CSS de la règle la plus spécifique, sinon la même teinte.
  const doc = frameDocument();
  let names =
    Array.isArray(entry.names) && entry.names.length
      ? entry.names
      : declaredColorVariables(doc, entry.owner, entry.property).filter((name) =>
          isColorVariable(doc, name)
        );
  // 2. Repli : même teinte qu'une variable connue (couleur codée en dur…).
  if (!names.length) {
    names = matchingVariables(entry.color, variables).map(
      (match) => match.item.name
    );
  }
  if (!names.length) {
    const note = document.createElement("span");
    note.className = "element-color-note";
    note.textContent =
      "Couleur fixe (style.css) ou variable inconnue : recharger la page (F5) après une mise à jour de l'application.";
    const reload = document.createElement("button");
    reload.type = "button";
    reload.className = "element-color-reload";
    reload.textContent = "Recharger";
    reload.title = "Recharger le backoffice et l'aperçu (F5)";
    reload.addEventListener("click", () => window.location.reload());
    meta.append(note);
    controls.append(reload);
    row.append(swatch, meta, controls);
    return row;
  }
  const picker = document.createElement("input");
  picker.type = "color";
  picker.className = "element-color-picker";
  picker.value = toHex(entry.value, defaultValue(names[0]) || "#000000");
  picker.title = "Changer cette couleur";

  const text = document.createElement("input");
  text.type = "text";
  text.className = "element-color-input";
  text.value = entry.value;
  text.spellcheck = false;
  text.setAttribute("aria-label", `Valeur de ${names.join(", ")}`);

  const show = (color) => {
    swatch.style.background = color;
    const parsed = parseColor(color);
    value.textContent = parsed ? formatColor(parsed) : color;
  };

  // Une seule valeur pour toutes les variables qui produisent cette couleur :
  // elles portent la même instance, la changer les met toutes à jour.
  const apply = (candidate) => {
    const cleaned = String(candidate || "").trim();
    if (!cleaned) {
      return;
    }
    names.forEach((name) => setColor(name, cleaned));
    show(cleaned);
    picker.value = toHex(cleaned, picker.value);
    text.value = cleaned;
  };

  picker.addEventListener("input", () => apply(picker.value));
  text.addEventListener("change", () => {
    const candidate = text.value.trim();
    const supported =
      window.CSS && window.CSS.supports
        ? window.CSS.supports("color", candidate)
        : Boolean(candidate);
    if (!candidate || !supported) {
      setStatus(`Couleur invalide : « ${candidate} »`, "error");
      text.value = value.textContent;
      return;
    }
    apply(candidate);
  });

  const vars = document.createElement("span");
  vars.className = "element-color-vars";
  vars.textContent = names.join(" · ");
  vars.title = `Modifier ${names.join(", ")} met à jour toutes ses utilisations`;

  controls.append(picker, text);
  row.append(swatch, meta, controls, vars);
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
  if (!state.serverSupportsLight) {
    // Enregistrer avec un serveur ancien effacerait le thème clair (il ignore
    // « colors_light ») : on refuse plutôt que de perdre la personnalisation.
    setStatus(
      "Enregistrement bloqué : relancez l'application (icône → Relancer) pour éviter d'effacer un thème.",
      "error"
    );
    return;
  }
  $("admin-save").disabled = true;
  setStatus("Enregistrement…", "");
  try {
    const data = await request("/api/ui", {
      method: "POST",
      body: JSON.stringify({
        colors: state.colors,
        colors_light: state.colors_light,
        texts: state.texts,
      }),
    });
    useServerState(data);
    dirty = false;
    setStatus(
      `Enregistré : ${Object.keys(state.colors).length} couleur(s) sombres, ` +
        `${Object.keys(state.colors_light).length} claires, ` +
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
  state.theme = theme;
  try {
    window.localStorage.setItem("galliJobsTheme", theme);
  } catch (error) {
    // Stockage local indisponible : seul l'aperçu change.
  }
  const doc = frameDocument();
  if (doc) {
    doc.documentElement.dataset.theme = theme;
  }
  // Les champs de couleur affichent les valeurs du thème choisi.
  renderColors();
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
  const stored =
    window.localStorage.getItem("galliJobsTheme") === "light" ? "light" : "dark";
  $("admin-theme").value = stored;
  state.theme = stored;
} catch (error) {
  $("admin-theme").value = "dark";
  state.theme = "dark";
}

loadState();
// La feuille brute sert à retrouver les variables des raccourcis (background…).
void loadStylesheetSource();

