"use strict";

const $ = (id) => document.getElementById(id);
let profilesState = { profiles: [], current: null, enabled: {} };
// Contrôles du bloc profil, désactivés pendant une collecte.
const PROFILE_CONTROL_IDS = [
  "profile-select",
  "profile-new",
  "profile-rename",
  "profile-favorite",
  "profile-delete",
  "profile-export",
  "profile-import",
  "generate-keywords",
  "generate-scoring",
];
let countriesState = [];
let countrySelection = "";
let runRunning = false;
let runPollTimer = null;
let runLastSignature = "";
let copyResetTimer = null;
let activityHintTimer = null;
let activityHintPending = false;
let activityHintViews = 0;
try {
  const storedHintViews = Number(
    window.localStorage.getItem("galliJobsActivityHintViews")
  );
  activityHintViews =
    Number.isFinite(storedHintViews) && storedHintViews > 0
      ? Math.floor(storedHintViews)
      : 0;
} catch (error) {
  activityHintViews = 0;
}
let activityButtonUnlocked = false;
let activityPanelCollapsed = false;
let serverStopped = false;
const CONTROL_URL = "http://127.0.0.1:8765";
let savedSnapshot = null;
try {
  activityButtonUnlocked =
    window.localStorage.getItem("galliJobsActivityUnlocked") === "1";
} catch (error) {
  activityButtonUnlocked = false;
}
let scheduleBannerState = { schedule: {}, configured: false };
// ---------------------------------------------------------------------------
// Personnalisation enregistrée par le backoffice (/admin) : couleurs des
// variables CSS et textes de remplacement. Le serveur ne renvoie que les
// personnalisations ; une copie locale permet d'appliquer les couleurs avant
// le premier rendu, sans clignotement.
// ---------------------------------------------------------------------------
const UI_THEME_CACHE_KEY = "galliJobsUiTheme";
const UI_COLORS_STYLE_ID = "ui-theme-colors";
let uiAppliedColors = new Set();

function readCachedUiTheme() {
  try {
    const cached = JSON.parse(
      window.localStorage.getItem(UI_THEME_CACHE_KEY) || "null"
    );
    return cached && typeof cached === "object" ? cached : null;
  } catch (error) {
    return null;
  }
}

function uiColorDeclarations(colors) {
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

// Deux jeux indépendants : le sombre s'applique à ":root", le clair à
// ":root[data-theme=light]". Une feuille générée (et non des styles en ligne
// sur :root) est indispensable : un style en ligne écraserait les deux thèmes.
function applyUiColors(theme) {
  const dark = uiColorDeclarations(theme && theme.colors);
  const light = uiColorDeclarations(theme && theme.colors_light);
  const css = [
    dark ? `:root {\n${dark}\n}` : "",
    light ? `:root[data-theme="light"] {\n${light}\n}` : "",
  ]
    .filter(Boolean)
    .join("\n");
  let style = document.getElementById(UI_COLORS_STYLE_ID);
  if (!css) {
    if (style) style.remove();
    return;
  }
  if (!style) {
    style = document.createElement("style");
    style.id = UI_COLORS_STYLE_ID;
    document.head.appendChild(style);
  }
  style.textContent = css;
}

// Retire les couleurs déjà appliquées (cache local ou enregistrement précédent)
// pour qu'une réinitialisation du backoffice soit réellement visible. Les
// variables posées en ligne par les anciennes versions sont nettoyées aussi.
function resetUiColors(theme) {
  const style = document.getElementById(UI_COLORS_STYLE_ID);
  if (style) style.remove();
  const names = new Set();
  Object.keys((theme && theme.colors) || {}).forEach((name) => names.add(name));
  Object.keys((theme && theme.colors_light) || {}).forEach((name) =>
    names.add(name)
  );
  uiAppliedColors.forEach((name) => names.add(name));
  names.forEach((name) => document.documentElement.style.removeProperty(name));
  uiAppliedColors = new Set();
}

function applyUiTexts(texts) {
  if (!texts || typeof texts !== "object") return;
  Object.keys(texts).forEach((selector) => {
    const text = texts[selector];
    if (typeof text !== "string" || !text.trim()) return;
    try {
      document.querySelectorAll(selector).forEach((element) => {
        element.textContent = text;
      });
    } catch (error) {
      // Sélecteur inapplicable : la personnalisation est ignorée.
    }
  });
}

async function applyUiTheme() {
  let theme = null;
  try {
    theme = await api("/api/ui");
  } catch (error) {
    theme = null;
  }
  if (!theme) {
    theme = readCachedUiTheme();
  }
  if (!theme) return;
  // Le cache local a pu être appliqué avant le premier rendu : on repart de
  // l'état enregistré côté serveur pour ne rien laisser « coller ».
  resetUiColors(readCachedUiTheme());
  applyUiColors(theme);
  applyUiTexts(theme.texts);
  // Le backoffice peut remplacer le libellé « Serveur » : on redécoupe les
  // lettres du titre pour que l'animation suive le nouveau texte.
  splitServerTitle();
  try {
    window.localStorage.setItem(
      UI_THEME_CACHE_KEY,
      JSON.stringify({
        colors: theme.colors || {},
        colors_light: theme.colors_light || {},
        texts: theme.texts || {},
      })
    );
  } catch (error) {
    // Stockage local indisponible : la personnalisation reste appliquée.
  }
}

async function api(path, options = {}) {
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

function lines(textarea) {
  return textarea.value
    .split(/\r?\n/)
    .map((value) => value.trim())
    .filter(Boolean);
}

function unique(values) {
  return [...new Set(values)];
}

function setLines(textarea, values) {
  textarea.value = (values || []).join("\n");
}

function setScoreLines(textarea, scores) {
  textarea.value = Object.entries(scores || {})
    .map(([keyword, points]) => `${keyword}: ${points}`)
    .join("\n");
}

// Journal de débogage : un clic sur la pastille télécharge le fichier (le
// journal est activé au besoin). L'état n'est plus affiché par une pastille
// allumée : seulement l'infobulle, pour ne rien laisser en surbrillance.
let debugEnabled = false;

function renderDebugStatus(status) {
  const button = $("debug-toggle");
  if (!button) return;

  debugEnabled = Boolean(status?.enabled);
  button.title = debugEnabled
    ? "Télécharger le journal (logs/debug.log). Maj+clic : désactiver le journal."
    : "Activer le journal de débogage et le télécharger.";
}

async function loadDebugStatus() {
  try {
    renderDebugStatus(await api("/api/debug"));
  } catch (error) {
    // API indisponible : l'option sera active après redémarrage.
  }
}

async function saveDebugStatus(enabled) {
  const button = $("debug-toggle");
  button.disabled = true;
  try {
    const status = await api("/api/debug", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    });
    renderDebugStatus(status);
    toast(
      enabled ? "Journal de débogage activé." : "Journal de débogage désactivé."
    );
  } catch (error) {
    renderDebugStatus({ enabled: !enabled });
    toast(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

function triggerDebugDownload() {
  // Lien temporaire : le serveur envoie le fichier en pièce jointe, la page
  // reste ouverte.
  const link = document.createElement("a");
  link.href = "/debug.log";
  link.download = "galliJobs-debug.log";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

async function downloadDebugJournal() {
  const button = $("debug-toggle");
  if (button) button.disabled = true;
  try {
    // Le journal doit exister : on l'active une première fois si nécessaire.
    if (!debugEnabled) {
      await saveDebugStatus(true);
    }
    triggerDebugDownload();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    if (button) button.disabled = false;
  }
}

const THEME_KEY = "galliJobsTheme";

function renderThemeButton(theme) {
  const button = $("theme-toggle");
  if (!button) return;
  const light = theme === "light";
  // Le libellé décrit le thème courant ; le clic bascule sur l'autre thème.
  button.textContent = light ? "Thème clair" : "Thème sombre";
  button.setAttribute("aria-pressed", light ? "true" : "false");
  button.title = light ? "Passer au thème sombre" : "Passer au thème clair";
}

function applyTheme(theme) {
  const normalized = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = normalized;
  try {
    localStorage.setItem(THEME_KEY, normalized);
  } catch (error) {
    // stockage indisponible : le thème reste appliqué pour cette page
  }
  renderThemeButton(normalized);
}

function initTheme() {
  let theme = "dark";
  try {
    theme = localStorage.getItem(THEME_KEY) || "dark";
  } catch (error) {
    theme = "dark";
  }
  applyTheme(theme);
  const button = $("theme-toggle");
  if (button) {
    button.addEventListener("click", () => {
      const current = document.documentElement.dataset.theme;
      applyTheme(current === "light" ? "dark" : "light");
    });
  }
}

function scheduleTaskState(schedule) {
  const tasks = schedule && typeof schedule === "object" ? schedule.tasks : null;
  const list = tasks && Array.isArray(tasks.tasks) ? tasks.tasks : [];
  const profile = String(schedule?.profile || "");
  const task = profile
    ? list.find((item) => item && item.name === `GalliJobs Search - ${profile}`)
    : null;
  const intervalHours = task ? Number(task.interval_hours) : null;
  return {
    known: Boolean(tasks && tasks.checked === true),
    applied: Boolean(task),
    nextRun: typeof task?.next_run === "string" ? task.next_run : "",
    intervalHours: Number.isFinite(intervalHours) ? intervalHours : null,
  };
}

function formatIsoTime(value) {
  const match = /^\d{4}-\d{2}-\d{2}T(\d{2}):(\d{2})/.exec(String(value || ""));
  return match ? `${match[1]}h${match[2]}` : "";
}

function parseIsoDate(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?/.exec(
    String(value || "")
  );
  if (!match) return null;
  return new Date(
    Number(match[1]),
    Number(match[2]) - 1,
    Number(match[3]),
    Number(match[4]),
    Number(match[5]),
    Number(match[6] || 0)
  );
}

function remainingLabel(iso, now = new Date()) {
  const target = parseIsoDate(iso);
  if (!target) return "";
  const minutes = Math.round((target.getTime() - now.getTime()) / 60000);
  if (minutes <= 0) return "maintenant";
  if (minutes < 60) return `dans ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest === 0
    ? `dans ${hours} h`
    : `dans ${hours} h ${String(rest).padStart(2, "0")}`;
}

function formatFrequencyHours(hours) {
  const value = Number(hours);
  if (!Number.isFinite(value) || value <= 0) return "—";
  return `Toutes les ${value}h`;
}

function renderScheduleFrequency(schedule) {
  const profile = $("schedule-current-profile");
  if (profile) {
    profile.textContent =
      schedule?.profile || profilesState.current || "—";
  }
  const element = $("schedule-current-frequency");
  if (element) {
    const task = scheduleTaskState(schedule);
    element.textContent =
      task.applied && task.intervalHours
        ? formatFrequencyHours(task.intervalHours)
        : "Non planifiée";
  }
}

function renderScheduleBanner(schedule, configured = true) {
  scheduleBannerState = { schedule: schedule || {}, configured };
  renderScheduleFrequency(schedule);
  if (serverStopped) return;
  updateScheduleNextRun();
}

function updateScheduleNextRun() {
  if (serverStopped) return;
  const element = $("schedule-next-run");
  if (!element) return;

  const { schedule, configured } = scheduleBannerState;
  const tasks = scheduleTaskState(schedule);
  let text = "";

  if (!configured) {
    text = "";
  } else if (!tasks.known) {
    // Serveur qui ne renvoie pas l'état des tâches (interface à redémarrer)
    // ou Planificateur illisible : on le signale au lieu de masquer la ligne.
    text = "Prochaine collecte planifiée : inconnue (état du Planificateur indisponible).";
  } else if (!tasks.applied) {
    text = "Prochaine collecte planifiée : en attente… ⚠️ veille inactive";
  } else if (!tasks.nextRun) {
    text = "Prochaine collecte planifiée : aucune exécution prévue (tâche désactivée ?).";
  } else {
    const remaining = remainingLabel(tasks.nextRun);
    const suffix = runRunning ? " (collecte en cours)" : "";
    text =
      `Prochaine collecte planifiée à ${formatIsoTime(tasks.nextRun)}` +
      (remaining ? ` (${remaining})` : "") +
      `.` +
      suffix;
  }

  if (!text) {
    element.hidden = true;
    element.textContent = "";
    return;
  }

  element.textContent = text;
  element.hidden = false;
}

function setScheduleServerDisabled(disabled) {
  const containers = [$("schedule-card")].filter(Boolean);
  containers.forEach((container) => {
    container.classList.toggle("server-disabled", disabled);
    container.setAttribute("aria-disabled", disabled ? "true" : "false");
    container.querySelectorAll("button, input, select, textarea").forEach((control) => {
      control.disabled = disabled;
    });
  });
  if (!disabled) {
    updateRunAllAvailability();
    const runNow = $("run-now");
    if (runNow) runNow.disabled = runRunning;
  }
}

async function refreshScheduleState() {
  if (serverStopped) return;
  try {
    const data = await api("/api/schedule");
    if (serverStopped) return;
    if (!data || !data.schedule) return;
    const schedule = data.schedule;
    const configured = schedule.configured !== false;
    renderScheduleBanner(schedule, configured);
  } catch (error) {
    // API indisponible : conserver l'estimation locale.
  }
}

function limitGeoExclusions(notify = false) {
  const checkboxes = [
    ...document.querySelectorAll('input[name="geo-exclusion"]'),
  ];
  const checked = checkboxes.filter((checkbox) => checkbox.checked);
  if (checked.length <= 3) {
    return true;
  }
  checked.slice(3).forEach((checkbox) => {
    checkbox.checked = false;
  });
  if (notify) {
    toast(
      "Trois exclusions géographiques maximum. Décochez une option avant d’en cocher une autre.",
      "error"
    );
  }
  return false;
}

function normalizeSearchText(value) {
  return String(value || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function countryLabel(value) {
  const key = String(value || "").trim().toLowerCase();
  if (!key) return "";
  const country = (countriesState || []).find(
    (item) => String(item.value || "").toLowerCase() === key
  );
  return country ? String(country.label || "") : "";
}

function updateGeoExclusionAvailability() {
  const fieldset = $("geo-exclusions");
  const hint = $("geo-exclusion-hint");
  if (!fieldset) return;
  const foreign = String($("country").value || "").toLowerCase() !== "france";
  fieldset.classList.toggle("geo-disabled", foreign);
  document.querySelectorAll('input[name="geo-exclusion"]').forEach((checkbox) => {
    checkbox.disabled = foreign;
  });
  if (hint) {
    hint.textContent = foreign
      ? "Recherche hors de France : les exclusions géographiques françaises ne s’appliquent pas."
      : "Cochez au maximum trois exclusions.";
  }
}

function setSaveBarVisible(visible) {
  const bar = $("save-bar");
  if (!bar) return;
  bar.hidden = !visible;
  document.body.classList.toggle("save-bar-visible", visible);
}

function rememberSavedState() {
  savedSnapshot = JSON.stringify(collect());
  setSaveBarVisible(false);
}

function refreshSavedState() {
  if (savedSnapshot === null) return;
  setSaveBarVisible(JSON.stringify(collect()) !== savedSnapshot);
}

function renderSearchTermKeywords() {
  const container = $("search-term-keywords");
  if (!container) return;
  const terms = unique(lines($("terms")));
  container.innerHTML = "";
  container.hidden = !terms.length;
  terms.forEach((term) => {
    const tag = document.createElement("span");
    tag.className = "keyword-tag";
    tag.textContent = term;
    container.appendChild(tag);
  });
}

function setKeywordLines(textarea, values) {
  const searchTermSet = new Set(
    lines($("terms")).map(normalizeSearchText).filter(Boolean)
  );
  setLines(
    textarea,
    unique(values).filter(
      (value) => !searchTermSet.has(normalizeSearchText(value))
    )
  );
}

// Dernières propositions du générateur : affichées en pastilles cliquables.
// Les deux listes (titre et description) restent la seule source de vérité :
// une pastille ne fait que l'ajouter ou le retirer de la liste qui correspond
// à son origine (`field` fourni par le serveur).
let keywordGroupsState = [];

function keywordTextareaFor(group) {
  return (group && group.field) === "description"
    ? $("description-keywords")
    : $("keywords");
}

function keywordLineSetOf(textarea) {
  return new Set(
    lines(textarea).map(normalizeSearchText).filter(Boolean)
  );
}

function keywordLineSet() {
  return new Set([
    ...keywordLineSetOf($("keywords")),
    ...keywordLineSetOf($("description-keywords")),
  ]);
}

function toggleKeywordLine(keyword, textarea) {
  const target = textarea || $("keywords");
  const wanted = normalizeSearchText(keyword);
  const current = lines(target);
  const kept = current.filter((line) => normalizeSearchText(line) !== wanted);
  if (kept.length === current.length) {
    kept.push(keyword);
  }
  setLines(target, kept);
  refreshSavedState();
}

function renderKeywordSuggestions() {
  const container = $("keyword-suggestions");
  if (!container) return;
  const groups = (keywordGroupsState || []).filter(
    (group) => (group.keywords || []).length
  );
  container.innerHTML = "";
  container.hidden = !groups.length;
  if (!groups.length) return;

  const caption = document.createElement("p");
  caption.className = "hint keyword-suggestions-hint";
  caption.textContent =
    "Propositions du générateur : cliquez sur un mot-clé pour l’ajouter ou le " +
    "retirer de la liste ci-dessous.";
  container.appendChild(caption);

  groups.forEach((group) => {
    const block = document.createElement("div");
    block.className = "keyword-group";

    const label = document.createElement("span");
    label.className = "keyword-group-label";
    label.textContent = group.label || group.key;
    block.appendChild(label);

    const tags = document.createElement("div");
    tags.className = "keyword-tags";
    // L'état de la pastille est celui de la liste où elle s'ajoute : une
    // proposition de titre n'est pas « active » parce qu'elle figure côté
    // description.
    const active = keywordLineSetOf(keywordTextareaFor(group));
    (group.keywords || []).forEach((keyword) => {
      const on = active.has(normalizeSearchText(keyword));
      const tag = document.createElement("button");
      tag.type = "button";
      tag.className = "keyword-tag keyword-toggle";
      tag.classList.toggle("is-active", on);
      tag.setAttribute("aria-pressed", on ? "true" : "false");
      tag.textContent = keyword;
      tag.addEventListener("click", () => {
        toggleKeywordLine(keyword, keywordTextareaFor(group));
        renderKeywordSuggestions();
      });
      tags.appendChild(tag);
    });
    block.appendChild(tags);
    container.appendChild(block);
  });
}

function fill(settings) {
  const search = settings.search;
  document.querySelectorAll('input[name="site"]').forEach((checkbox) => {
    checkbox.checked = (search.sites || []).includes(checkbox.value);
  });

  setLines($("terms"), search.search_terms);
  setCountry(search.country_indeed, search.location);
  $("distance").value = search.distance_km;
  $("reference-city").value = search.reference_city || "Paris";
  $("days").value = Math.max(1, Math.round((search.hours_old || 168) / 24));
  $("ignore-hybrid").checked = Boolean(search.distance_ignore_hybrid);
  const geoExclusions = new Set(search.geo_exclusions || []);
  document.querySelectorAll('input[name="geo-exclusion"]').forEach((checkbox) => {
    checkbox.checked = geoExclusions.has(checkbox.value);
  });
  limitGeoExclusions();
  updateGeoExclusionAvailability();

  const filters = settings.filters;
  renderSearchTermKeywords();
  setKeywordLines($("keywords"), filters.title_keywords || []);
  setKeywordLines(
    $("description-keywords"),
    filters.description_keywords || []
  );
  keywordGroupsState = [];
  renderKeywordSuggestions();
  setLines($("reject-keywords"), filters.reject_keywords || []);
  setLines(
    $("description-reject-keywords"),
    filters.description_reject_keywords || []
  );
  const wholeFilters = filters.whole_expressions || {};
  $("whole-title-keywords").checked = Boolean(wholeFilters.title_keywords);
  $("whole-description-keywords").checked = Boolean(
    wholeFilters.description_keywords
  );
  $("whole-reject-keywords").checked = Boolean(wholeFilters.reject_keywords);
  $("whole-description-reject-keywords").checked = Boolean(
    wholeFilters.description_reject_keywords
  );
  document.querySelectorAll('input[name="contract"]').forEach((checkbox) => {
    checkbox.checked = (filters.contract_types || []).includes(checkbox.value);
  });
  document.querySelectorAll('input[name="duration"]').forEach((checkbox) => {
    checkbox.checked = (filters.work_durations || []).includes(checkbox.value);
  });
  document.querySelectorAll('input[name="remote"]').forEach((checkbox) => {
    checkbox.checked = (filters.remote_modes || []).includes(checkbox.value);
  });

  const scoringSettings = settings.scoring || {};
  // Un serveur resté sur une version antérieure à la séparation des malus
  // (processus non relancé après la mise à jour) ne renvoie que
  // `penalty_scores` : les deux blocs de malus paraîtraient vides et
  // l'enregistrement écraserait la saisie. On le signale au lieu de laisser
  // croire à une perte de données.
  if (
    scoringSettings.title_scores !== undefined &&
    (scoringSettings.title_penalty_scores === undefined ||
      scoringSettings.description_penalty_scores === undefined)
  ) {
    toast(
      "Le serveur tourne encore une ancienne version : cliquez sur " +
        "« Relancer » (ou relancez GalliJobs Search) avant de modifier le " +
        "scoring, sinon les malus ne seront pas enregistrés.",
      "error"
    );
  }
  setScoreLines($("title-scores"), scoringSettings.title_scores);
  setScoreLines($("description-scores"), scoringSettings.description_scores);
  setScoreLines(
    $("title-penalty-scores"),
    scoringSettings.title_penalty_scores
  );
  setScoreLines(
    $("description-penalty-scores"),
    scoringSettings.description_penalty_scores
  );
  const wholeScoring = scoringSettings.whole_expressions || {};
  $("whole-title-scores").checked = Boolean(wholeScoring.title_scores);
  $("whole-description-scores").checked = Boolean(
    wholeScoring.description_scores
  );
  $("whole-title-penalty-scores").checked = Boolean(
    wholeScoring.title_penalty_scores
  );
  $("whole-description-penalty-scores").checked = Boolean(
    wholeScoring.description_penalty_scores
  );

  const discord = settings.discord;
  $("min-score").value = discord.min_score;
  $("delay").value = discord.delay_seconds;
  $("webhook-url").value = discord.webhook_url || "";

  const schedule = settings.schedule || {};
  $("schedule-interval").value = schedule.interval_hours ?? 2;
  const scheduleConfigured = schedule.configured !== false;
  renderScheduleBanner(schedule, scheduleConfigured);
  rememberSavedState();
}

function collect() {
  // Le menu des pays est le seul champ géographique : son libellé sert de
  // localisation pour toutes les sources (« France » par défaut).
  const country = $("country").value;

  return {
    search: {
      sites: [...document.querySelectorAll('input[name="site"]:checked')].map(
        (checkbox) => checkbox.value
      ),
      search_terms: lines($("terms")),
      location: countryLabel(country),
      country_indeed: country,
      distance_km: Number($("distance").value),
      reference_city: $("reference-city").value.trim(),
      hours_old: Math.max(1, Number($("days").value)) * 24,
      distance_ignore_hybrid: $("ignore-hybrid").checked,
      geo_exclusions: [
        ...document.querySelectorAll('input[name="geo-exclusion"]:checked'),
      ].map((checkbox) => checkbox.value),
      international: country !== "france",
    },
    filters: {
      title_keywords: lines($("keywords")),
      description_keywords: lines($("description-keywords")),
      reject_keywords: lines($("reject-keywords")),
      description_reject_keywords: lines($("description-reject-keywords")),
      whole_expressions: {
        title_keywords: $("whole-title-keywords").checked,
        description_keywords: $("whole-description-keywords").checked,
        reject_keywords: $("whole-reject-keywords").checked,
        description_reject_keywords: $("whole-description-reject-keywords")
          .checked,
      },
      contract_types: [
        ...document.querySelectorAll('input[name="contract"]:checked'),
      ].map((checkbox) => checkbox.value),
      work_durations: [
        ...document.querySelectorAll('input[name="duration"]:checked'),
      ].map((checkbox) => checkbox.value),
      remote_modes: [
        ...document.querySelectorAll('input[name="remote"]:checked'),
      ].map((checkbox) => checkbox.value),
    },
    scoring: {
      title_scores: $("title-scores").value,
      description_scores: $("description-scores").value,
      title_penalty_scores: $("title-penalty-scores").value,
      description_penalty_scores: $("description-penalty-scores").value,
      whole_expressions: {
        title_scores: $("whole-title-scores").checked,
        description_scores: $("whole-description-scores").checked,
        title_penalty_scores: $("whole-title-penalty-scores").checked,
        description_penalty_scores: $("whole-description-penalty-scores")
          .checked,
      },
    },
    discord: {
      min_score: Number($("min-score").value),
      delay_seconds: Number($("delay").value),
      webhook_url: $("webhook-url").value.trim(),
    },
    schedule: {
      interval_hours: Number($("schedule-interval").value),
    },
  };
}

let toastTimer = null;
function toast(message, kind = "success") {
  const element = $("toast");
  element.textContent = message;
  element.className = `toast show ${kind}`;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    element.className = "toast";
  }, 6000);
}

function renderHistoryStatus(status) {
  const history = status.history || {};
  const last = history.last || {};
  const setText = (id, value) => {
    const element = $(id);
    if (element) element.textContent = value;
  };

  setText("seen-count", summaryCount(status.seen_count ?? 0));
  setText("seen-today", summaryCount(status.seen_today ?? 0));
  setText("discord-total", summaryCount(history.discord_sent ?? 0));
  setText(
    "discord-today",
    `${summaryCount(history.discord_sent_today ?? 0)} aujourd'hui`
  );
  setText("collections-total", summaryCount(history.collections ?? 0));
  setText(
    "collections-today",
    `${summaryCount(history.collections_today ?? 0)} aujourd'hui`
  );
  setText(
    "last-collection",
    last.finished_display
      ? [
          last.finished_display,
          last.profile,
          `${summaryCount(last.new_offers ?? 0)} nouvelle(s)`,
          `${summaryCount(last.discord_sent ?? 0)} envoyée(s) sur Discord`,
        ]
          .filter(Boolean)
          .join(" · ")
      : "aucune collecte enregistrée pour ce profil."
  );
}

function renderStatus(status) {
  renderHistoryStatus(status);
  const badge = $("webhook-badge");
  const shared = status.webhook_shared_profiles || [];
  if (!status.webhook_configured) {
    badge.textContent = "absent";
    badge.className = "badge warn";
  } else if (shared.length) {
    // Même webhook que d'autres profils : les annonces arrivent dans le même
    // salon, sans dire de quel univers elles viennent.
    badge.textContent = "partagé avec " + shared.join(", ");
    badge.className = "badge warn";
  } else {
    badge.textContent = "configuré";
    badge.className = "badge ok";
  }
}

async function refreshStatus() {
  renderStatus(await api("/api/status"));
}

function formatActivityDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("fr-FR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function activityLevelClass(level) {
  if (level === "CRITICAL" || level === "ERROR") return "err";
  if (level === "WARNING") return "warn";
  if (level === "INFO") return "ok";
  return "ok";
}

function closeActivityBubble() {
  const bubble = $("activity-bubble");
  if (!bubble || bubble.hidden) return;
  bubble.hidden = true;
  document.querySelectorAll('.activity-row[aria-expanded="true"]').forEach((row) => {
    row.setAttribute("aria-expanded", "false");
  });
}

function openActivityBubble(entry, row) {
  const bubble = $("activity-bubble");
  if (!bubble) return;
  closeActivityBubble();
  $("activity-bubble-title").textContent = [
    entry.level_label || entry.level,
    entry.category || entry.source,
    formatActivityDate(entry.timestamp),
  ].join(" · ");
  $("activity-bubble-details").textContent = entry.details || entry.summary || "";
  bubble.hidden = false;
  row.setAttribute("aria-expanded", "true");

  const rect = row.getBoundingClientRect();
  const margin = 12;
  const width = bubble.offsetWidth;
  let left = Math.min(
    Math.max(margin, rect.left),
    Math.max(margin, window.innerWidth - width - margin)
  );
  let top = rect.bottom + 8;
  if (top + bubble.offsetHeight > window.innerHeight - margin) {
    top = Math.max(margin, rect.top - bubble.offsetHeight - 8);
  }
  bubble.style.left = `${left}px`;
  bubble.style.top = `${top}px`;
}

function renderActivity(data) {
  closeActivityBubble();
  const entries = Array.isArray(data?.entries) ? data.entries : [];
  const body = $("activity-body");
  const count = $("activity-count");
  const profile = $("activity-profile");
  const path = $("activity-path");
  if (!body) return;

  if (profile) {
    profile.textContent = data?.profile || profilesState.current || "…";
  }
  if (count) {
    count.textContent = `${entries.length} événement${entries.length === 1 ? "" : "s"}`;
    count.className = "badge " + (entries.length ? "warn" : "ok");
  }
  if (path) {
    path.textContent = data?.journal ? `Fichier : ${data.journal}` : "";
  }

  body.innerHTML = "";
  if (!entries.length) {
    const row = document.createElement("tr");
    row.className = "activity-empty";
    const cell = document.createElement("td");
    cell.colSpan = 4;
    cell.textContent = "Aucune erreur enregistrée pour ce profil.";
    row.appendChild(cell);
    body.appendChild(row);
    return;
  }

  entries.forEach((entry, index) => {
    const row = document.createElement("tr");
    row.className = "activity-row";
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.setAttribute("aria-expanded", "false");
    row.dataset.index = String(index);

    const dateCell = document.createElement("td");
    dateCell.textContent = formatActivityDate(entry.timestamp);

    const levelCell = document.createElement("td");
    const levelBadge = document.createElement("span");
    levelBadge.className = `badge ${activityLevelClass(entry.level)}`;
    levelBadge.textContent = entry.level_label || entry.level || "Avertissement";
    levelCell.appendChild(levelBadge);

    const sourceCell = document.createElement("td");
    sourceCell.textContent = entry.category || entry.source || "Pipeline";

    const messageCell = document.createElement("td");
    messageCell.textContent = entry.summary || "—";
    messageCell.title = entry.summary || "";

    row.append(dateCell, levelCell, sourceCell, messageCell);
    row.addEventListener("click", (event) => {
      event.stopPropagation();
      openActivityBubble(entry, row);
    });
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openActivityBubble(entry, row);
      }
      if (event.key === "Escape") {
        closeActivityBubble();
      }
    });
    body.appendChild(row);
  });
}

async function loadActivity() {
  try {
    renderActivity(await api("/api/activity"));
  } catch (error) {
    const body = $("activity-body");
    if (!body) return;
    body.innerHTML = "";
    const row = document.createElement("tr");
    row.className = "activity-empty";
    const cell = document.createElement("td");
    cell.colSpan = 4;
    cell.textContent = "Journal indisponible : redémarrez l'interface.";
    row.appendChild(cell);
    body.appendChild(row);
  }
}

async function clearActivity(allProfiles = false) {
  const confirmed = window.confirm(
    allProfiles
      ? "Supprimer les journaux d'activité de tous les profils ?\n" +
          "Les erreurs des collectes précédentes ne seront plus affichées pour aucun profil."
      : "Supprimer le journal d'activité du profil actuel ?\n" +
          "Les erreurs des collectes précédentes ne seront plus affichées."
  );
  if (!confirmed) {
    return;
  }

  const buttons = [$("activity-clear"), $("activity-clear-all")].filter(Boolean);
  buttons.forEach((button) => {
    button.disabled = true;
  });
  try {
    const data = await api(
      allProfiles ? "/api/activity/clear/all" : "/api/activity/clear",
      {
        method: "POST",
        body: JSON.stringify({ confirm: true }),
      }
    );
    closeActivityBubble();
    renderActivity(data.activity);
    if (allProfiles) {
      toast(
        `${data.deleted} entrée(s) supprimée(s) dans ${data.profiles} profil(s).`
      );
    } else {
      toast(`${data.deleted} entrée(s) supprimée(s).`);
    }
  } catch (error) {
    toast(error.message, "error");
  } finally {
    buttons.forEach((button) => {
      button.disabled = false;
    });
  }
}

function updateRunAllAvailability() {
  const button = $("run-all");
  if (!button) return;
  const enabledCount = (profilesState.profiles || []).filter((name) =>
    profileEnabled(name)
  ).length;
  const unavailable = enabledCount < 2;
  button.disabled = runRunning || serverStopped || unavailable;
  button.title = unavailable
    ? "Ajoutez au moins deux profils actifs pour lancer tous les profils."
    : "Lancer une recherche sur tous les profils actifs.";
}

function profileEnabled(name = profilesState.current) {
  const enabled = profilesState.enabled || {};
  return enabled[name] !== false;
}

function showCursorTooltip(event, text) {
  const tooltip = $("cursor-tooltip");
  if (!tooltip) return;
  tooltip.textContent = text;
  tooltip.hidden = false;
  positionCursorTooltip(event);
}

function positionCursorTooltip(event) {
  const tooltip = $("cursor-tooltip");
  if (!tooltip || tooltip.hidden) return;
  const margin = 8;
  const offset = 14;
  const rect = tooltip.getBoundingClientRect();
  let left = (event.clientX || 0) + offset;
  let top = (event.clientY || 0) + offset;
  if (left + rect.width > window.innerWidth - margin) {
    left = (event.clientX || 0) - rect.width - offset;
  }
  if (top + rect.height > window.innerHeight - margin) {
    top = (event.clientY || 0) - rect.height - offset;
  }
  tooltip.style.left = `${Math.max(margin, left)}px`;
  tooltip.style.top = `${Math.max(margin, top)}px`;
}

function hideCursorTooltip() {
  const tooltip = $("cursor-tooltip");
  if (tooltip) tooltip.hidden = true;
}

function updateProfileRunControls() {
  const enabled = profileEnabled();
  const runNow = $("run-now");
  if (runNow) {
    runNow.disabled = runRunning || serverStopped || !enabled;
    runNow.title = enabled
      ? ""
      : "Profil inactif : activez-le avant de lancer une collecte.";
  }
  const apply = $("apply-schedule");
  if (apply) {
    apply.disabled = serverStopped || !enabled;
    apply.title = enabled
      ? ""
      : "Profil inactif : activez-le avant d'appliquer une fréquence.";
  }
}

function renderProfileFavorite() {
  const button = $("profile-favorite");
  if (!button) return;
  const hasProfile = Boolean(profilesState.current);
  button.hidden = !hasProfile;
  if (!hasProfile) return;
  const favorite = (profilesState.favorites || []).includes(
    profilesState.current
  );
  button.textContent = "Favoris";
  button.className = favorite ? "favorite-on" : "favorite-off";
  button.disabled = runRunning || serverStopped;
  button.setAttribute("aria-pressed", String(favorite));
  button.title = favorite
    ? "Retirer ce profil des favoris"
    : "Ajouter ce profil aux favoris";
}

function renderProfileActive() {
  const button = $("profile-active");
  if (!button) return;
  const hasProfile = Boolean(profilesState.current);
  button.hidden = !hasProfile;
  if (!hasProfile) {
    updateProfileRunControls();
    return;
  }
  const enabled = profileEnabled();
  button.textContent = enabled ? "Actif" : "Inactif";
  button.className = enabled ? "primary" : "warning";
  button.disabled = runRunning || serverStopped;
  button.setAttribute("aria-pressed", String(enabled));
  button.setAttribute(
    "aria-label",
    enabled
      ? "Profil actif. Cliquez pour désactiver le profil."
      : "Profil inactif. Cliquez pour activer le profil."
  );
  updateProfileRunControls();
}

function profileActiveTooltip(event) {
  const text = profileEnabled()
    ? "Cliquez pour désactiver le profil"
    : "Cliquez pour activer le profil";
  showCursorTooltip(event, text);
}

function renderActivityButton(dismissed, notify = false) {
  const button = $("activity-show");
  const hint = $("activity-hint");
  if (!button || !hint) return;
  const wrapper = button.closest(".activity-button-wrap");
  const shouldShow = activityButtonUnlocked || dismissed;
  button.hidden = !shouldShow;
  if (wrapper) wrapper.hidden = !shouldShow;
  if (!shouldShow) {
    hint.hidden = true;
    window.clearTimeout(activityHintTimer);
    return;
  }
  if (dismissed && !activityButtonUnlocked) {
    activityButtonUnlocked = true;
    try {
      window.localStorage.setItem("galliJobsActivityUnlocked", "1");
    } catch (error) {
      // Navigation privée ou stockage indisponible : le bouton reste visible
      // pendant la session, sans mémorisation.
    }
  }
  if (!dismissed) {
    hint.hidden = true;
    window.clearTimeout(activityHintTimer);
    return;
  }
  if (notify) {
    if (activityHintViews >= 2) {
      hint.hidden = true;
      window.clearTimeout(activityHintTimer);
      return;
    }
    activityHintViews += 1;
    try {
      window.localStorage.setItem(
        "galliJobsActivityHintViews",
        String(activityHintViews)
      );
    } catch (error) {
      // Stockage indisponible : la limitation reste valable pour la session.
    }
    hint.hidden = false;
    window.clearTimeout(activityHintTimer);
    activityHintTimer = window.setTimeout(() => {
      hint.hidden = true;
    }, 9000);
  }
}

function setActivityButtonActive(active) {
  const button = $("activity-show");
  if (!button) return;
  // État visuel : bleu accent quand le journal est ouvert (actif), bleu
  // ardoise et graisse normale quand il est fermé.
  button.setAttribute("aria-pressed", active ? "true" : "false");
}

function setFavoriteProfilesDisabled(disabled) {
  document.querySelectorAll("#favorite-profiles button").forEach((button) => {
    if (!button.classList.contains("empty")) {
      button.disabled = disabled;
    }
  });
}

function renderFavoriteProfiles() {
  const container = $("favorite-profiles");
  if (!container) return;
  container.innerHTML = "";

  const favorites = (
    profilesState.favorites || (profilesState.profiles || []).slice(0, 4)
  ).slice(0, 6);
  favorites.forEach((name) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = name === profilesState.current ? "current" : "";
    button.textContent = `★ ${name}`;
    button.title = `Ouvrir le profil ${name}`;
    button.disabled = runRunning || serverStopped;
    button.setAttribute(
      "aria-current",
      name === profilesState.current ? "true" : "false"
    );
    button.addEventListener("click", async () => {
      if (name === profilesState.current) return;
      button.disabled = true;
      try {
        const data = await api("/api/profiles/select", {
          method: "POST",
          body: JSON.stringify({ name }),
        });
        applyProfileData(data);
        toast(`Profil « ${name} » chargé.`);
      } catch (error) {
        toast(error.message, "error");
        renderFavoriteProfiles();
      }
    });
    container.appendChild(button);
  });

  for (let index = favorites.length; index < 4; index += 1) {
    const placeholder = document.createElement("button");
    placeholder.type = "button";
    placeholder.className = "empty";
    placeholder.textContent = "-";
    placeholder.disabled = true;
    placeholder.setAttribute("aria-label", "Emplacement favori vide");
    container.appendChild(placeholder);
  }
}

function renderProfiles() {
  renderFavoriteProfiles();
  const select = $("profile-select");
  select.innerHTML = "";

  const names = profilesState.profiles || [];
  if (!names.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "— aucun profil —";
    select.appendChild(option);
    updateRunAllAvailability();
    renderProfileActive();
    renderProfileFavorite();
    return;
  }

  names.forEach((name) => {
    const option = document.createElement("option");
    option.value = name;
    const favorite = (profilesState.favorites || []).includes(name);
    const label = favorite ? `★ ${name}` : name;
    option.textContent = profileEnabled(name) ? label : `${label} (inactif)`;
    select.appendChild(option);
  });
  select.value = profilesState.current;
  updateRunAllAvailability();
  renderProfileActive();
  renderProfileFavorite();
}

function applyProfileData(data) {
  profilesState = data.profiles;
  renderProfiles();
  fill(data.settings);
  if (data.status) {
    renderStatus(data.status);
  }
  renderProfileActive();
  void loadActivity();
}

// Liste des pays gérés par JobSpy : c'est la seule qu'acceptent Indeed et
// Glassdoor. Le menu est le seul champ géographique de la page : le pays
// choisi sert de localisation (« France » par défaut) et de site national.
function countryForLocation(location) {
  const text = normalizeSearchText(location);
  if (!text) return "";
  const countries = (countriesState || []).filter(Boolean);
  const direct = countries.find(
    (country) =>
      normalizeSearchText(country.value) === text ||
      normalizeSearchText(country.label) === text
  );
  if (direct) return String(direct.value);
  const byLabelLength = [...countries].sort(
    (a, b) =>
      normalizeSearchText(b.label).length -
      normalizeSearchText(a.label).length
  );
  const found = byLabelLength.find((country) => {
    const label = normalizeSearchText(country.label);
    return label && ` ${text} `.includes(` ${label} `);
  });
  return found ? String(found.value) : "";
}

function applyCountrySelection() {
  const select = $("country");
  if (!select) return;
  const known = [...select.options].some(
    (option) => option.value === countrySelection
  );
  const fallback = select.options.length ? select.options[0].value : "";
  select.value = known ? countrySelection : fallback;
}

function renderCountries() {
  const select = $("country");
  if (!select) return;
  select.innerHTML = "";
  countriesState.forEach((country) => {
    const option = document.createElement("option");
    option.value = country.value;
    option.textContent = country.label;
    select.appendChild(option);
  });
  applyCountrySelection();
}

// Un profil plus ancien peut n'avoir qu'une localisation (« Berlin,
// Allemagne ») : elle est convertie en pays. Sans information, la France est
// sélectionnée (valeur par défaut du programme).
function setCountry(value, location) {
  const key = String(value || "").trim().toLowerCase();
  countrySelection = key || countryForLocation(location) || "france";
  applyCountrySelection();
}

$("country").addEventListener("change", () => {
  countrySelection = $("country").value;
  updateGeoExclusionAvailability();
});

async function loadCountries() {
  const data = await api("/api/countries");
  countriesState = data.countries || [];
  renderCountries();
}

async function loadProfiles() {
  profilesState = await api("/api/profiles");
  renderProfiles();
}

$("profile-select").addEventListener("change", async () => {
  try {
    const data = await api("/api/profiles/select", {
      method: "POST",
      body: JSON.stringify({ name: $("profile-select").value }),
    });
    applyProfileData(data);
    toast(`Profil « ${profilesState.current} » chargé.`);
  } catch (error) {
    toast(error.message, "error");
    renderProfiles();
  }
});

$("profile-new").addEventListener("click", async () => {
  const name = window.prompt("Nom du nouveau profil (ex. drone) :");
  if (!name) {
    return;
  }
  try {
    const data = await api("/api/profiles/create", {
      method: "POST",
      body: JSON.stringify({ name, copy_from: null }),
    });
    applyProfileData(data);
    toast(`Profil « ${profilesState.current} » créé (vierge).`);
  } catch (error) {
    toast(error.message, "error");
  }
});

$("profile-rename").addEventListener("click", async () => {
  const current = profilesState.current;
  const name = window.prompt(
    `Nouveau nom du profil « ${current} » :`,
    current
  );
  if (!name || name.trim() === current) {
    return;
  }
  try {
    const data = await api("/api/profiles/rename", {
      method: "POST",
      body: JSON.stringify({ name: current, new_name: name }),
    });
    applyProfileData(data);
    toast(
      data.message || `Profil « ${current} » renommé.`,
      data.task_ok === false ? "error" : "success"
    );
  } catch (error) {
    toast(error.message, "error");
  }
});

$("profile-favorite").addEventListener("click", async () => {
  const name = profilesState.current;
  if (!name) return;
  const button = $("profile-favorite");
  button.disabled = true;
  try {
    // Relit l'état avant de basculer : un autre onglet a pu changer les
    // favoris entre-temps.
    profilesState = await api("/api/profiles");
    renderProfiles();
    const favorite = !(profilesState.favorites || []).includes(name);
    const data = await api("/api/profiles/favorite", {
      method: "POST",
      body: JSON.stringify({ name, favorite }),
    });
    profilesState = data.profiles || profilesState;
    renderProfiles();
    toast(
      data.message ||
        `Profil « ${name} » ${favorite ? "ajouté aux favoris" : "retiré des favoris"}.`
    );
  } catch (error) {
    toast(error.message, "error");
    renderProfileFavorite();
  }
});

$("profile-active").addEventListener("click", async () => {
  const name = profilesState.current;
  if (!name) return;
  const target = !profileEnabled(name);
  const button = $("profile-active");
  button.disabled = true;
  try {
    const data = await api("/api/profiles/enabled", {
      method: "POST",
      body: JSON.stringify({ name, enabled: target }),
    });
    profilesState = data.profiles || profilesState;
    renderProfiles();
    renderProfileActive();
    updateRunAllAvailability();
    const message =
      data.message || `Profil « ${name} » ${target ? "activé" : "désactivé"}.`;
    toast(message, data.task_ok === false ? "error" : "success");
  } catch (error) {
    toast(error.message, "error");
    renderProfileActive();
  }
});

$("profile-delete").addEventListener("click", async () => {
  const name = profilesState.current;
  const confirmed = window.confirm(
    `Supprimer le profil « ${name} » ?\n` +
      "Il sera déplacé dans data/profiles/.trash (récupérable à la main)."
  );
  if (!confirmed) {
    return;
  }
  try {
    const data = await api("/api/profiles/delete", {
      method: "POST",
      body: JSON.stringify({ name, confirm: true }),
    });
    applyProfileData(data);
    toast("Profil supprimé (déplacé dans .trash).");
  } catch (error) {
    toast(error.message, "error");
  }
});

function downloadProfileFile(filename, content) {
  const blob = new Blob([content], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function profileFileSlug(name) {
  const slug = String(name || "profil")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || "profil";
}

// ---------------------------------------------------------------------------
// Export : sélection des profils dans un tableau (une ou plusieurs lignes).
// ---------------------------------------------------------------------------
function exportCheckboxes() {
  return Array.from(
    document.querySelectorAll("#export-rows input[type=checkbox]")
  );
}

function updateExportSelection() {
  const boxes = exportCheckboxes();
  const checked = boxes.filter((box) => box.checked);
  const all = $("export-all");
  if (all) {
    all.checked = boxes.length > 0 && checked.length === boxes.length;
    all.indeterminate = checked.length > 0 && checked.length < boxes.length;
  }
  const summary = $("export-summary");
  if (summary) {
    summary.textContent = checked.length
      ? `${checked.length} profil(s) sélectionné(s).`
      : "Aucun profil sélectionné.";
  }
  const confirm = $("export-confirm");
  if (confirm) confirm.disabled = checked.length === 0;
}

function openExportDialog() {
  const dialog = $("export-dialog");
  if (!dialog) return;
  const rows = $("export-rows");
  rows.innerHTML = "";
  const names = profilesState.profiles || [];
  const favorites = profilesState.favorites || [];
  names.forEach((name) => {
    const row = document.createElement("tr");

    const checkCell = document.createElement("td");
    checkCell.className = "dialog-check";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.value = name;
    // Le profil courant est coché d'avance : c'est le cas le plus fréquent.
    checkbox.checked = name === profilesState.current;
    checkbox.setAttribute("aria-label", `Exporter le profil ${name}`);
    checkbox.addEventListener("change", updateExportSelection);
    checkCell.appendChild(checkbox);

    const nameCell = document.createElement("td");
    nameCell.textContent = favorites.includes(name) ? `★ ${name}` : name;

    const stateCell = document.createElement("td");
    stateCell.textContent = profileEnabled(name) ? "actif" : "inactif";

    row.append(checkCell, nameCell, stateCell);
    rows.appendChild(row);
  });
  dialog.hidden = false;
  updateExportSelection();
  $("export-confirm").focus();
}

function closeExportDialog() {
  const dialog = $("export-dialog");
  if (dialog) dialog.hidden = true;
}

function exportStamp() {
  const now = new Date();
  const pad = (value) => String(value).padStart(2, "0");
  return (
    `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}` +
    `-${pad(now.getHours())}${pad(now.getMinutes())}`
  );
}

async function confirmExport() {
  const names = exportCheckboxes()
    .filter((box) => box.checked)
    .map((box) => box.value);
  if (!names.length) return;
  const button = $("export-confirm");
  button.disabled = true;
  try {
    const payload = await api(
      `/api/profiles/export?names=${encodeURIComponent(names.join(","))}`
    );
    const bundles = Array.isArray(payload.profiles) ? payload.profiles : [];
    if (bundles.length === 1) {
      // Un seul profil : même fichier que l'export simple d'avant.
      const bundle = bundles[0];
      const slug = profileFileSlug(bundle.profile || names[0]);
      downloadProfileFile(
        `gallijobs-${slug}.json`,
        JSON.stringify(bundle, null, 2)
      );
      toast(`Profil « ${bundle.profile || names[0]} » exporté.`);
    } else {
      downloadProfileFile(
        `gallijobs-profils-${exportStamp()}.json`,
        JSON.stringify(payload, null, 2)
      );
      toast(`${bundles.length} profils exportés.`);
    }
    closeExportDialog();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

$("export-all").addEventListener("change", (event) => {
  exportCheckboxes().forEach((box) => {
    box.checked = event.target.checked;
  });
  updateExportSelection();
});
$("export-cancel").addEventListener("click", closeExportDialog);
$("export-confirm").addEventListener("click", confirmExport);
$("export-dialog").addEventListener("click", (event) => {
  // Clic sur le fond assombri : ferme la boîte.
  if (event.target === $("export-dialog")) closeExportDialog();
});
document.addEventListener("keydown", (event) => {
  const dialog = $("export-dialog");
  if (event.key === "Escape" && dialog && !dialog.hidden) closeExportDialog();
});

async function importProfileFile() {
  const input = $("profile-import-file");
  const file = input.files && input.files[0];
  // Le champ est vidé pour pouvoir réimporter le même fichier.
  input.value = "";
  if (!file) return;
  let bundle;
  try {
    bundle = JSON.parse(await file.text());
  } catch (error) {
    toast("Fichier illisible : JSON invalide.", "error");
    return;
  }
  const button = $("profile-import");
  button.disabled = true;
  try {
    const data = await api("/api/profiles/import", {
      method: "POST",
      body: JSON.stringify(bundle),
    });
    applyProfileData(data);
    toast(data.message || "Profil importé.");
  } catch (error) {
    toast(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

$("profile-export").addEventListener("click", openExportDialog);
$("profile-import").addEventListener("click", () =>
  $("profile-import-file").click()
);
$("profile-import-file").addEventListener("change", importProfileFile);

function showBanner(message) {
  const banner = $("banner");
  banner.textContent = message;
  banner.hidden = false;
}

// ---------------------------------------------------------------------------
// Mises à jour : le serveur compare sa version à celle du dépôt GitHub.
// ---------------------------------------------------------------------------
const UPDATE_POLL_MS = 60_000;
let updateState = null;

function announceUpdate(data) {
  // Bandeau de victoire : la mise à jour vient de s'installer (drapeau écrit
  // par le processus d'installation, lisible dix minutes). Il reste affiché
  // jusqu'au clic sur « Ok, je suis content » (mémorisé par version).
  const banner = $("update-success");
  if (!banner) return;
  const done = data && data.just_updated;
  if (!done || !done.version) {
    banner.hidden = true;
    return;
  }
  const key = `galliJobsUpdateAck:${done.version}`;
  let acknowledged = false;
  try {
    acknowledged = window.localStorage.getItem(key) === "1";
  } catch (error) {
    // Stockage indisponible : le message reste visible.
  }
  if (acknowledged) {
    banner.hidden = true;
    return;
  }
  $("update-success-text").textContent =
    `Mise à jour ${done.version} installée : l'interface a été relancée.`;
  banner.hidden = false;
}

function acknowledgeUpdate() {
  const version = (updateState && updateState.just_updated?.version) || "";
  if (version) {
    try {
      window.localStorage.setItem(`galliJobsUpdateAck:${version}`, "1");
    } catch (error) {
      // Stockage indisponible : le bandeau sera masqué pour cette visite.
    }
  }
  const banner = $("update-success");
  if (banner) banner.hidden = true;
}

$("update-success-ok").addEventListener("click", acknowledgeUpdate);

function announceServerStart(data) {
  // Le serveur expose l'horodatage de son démarrage : la page annonce une
  // relance ou un rallumage, sans le deviner (et sans bruit à chaque
  // rechargement d'une même session de serveur).
  const started = data && data.server_started;
  if (!started) return;
  const key = "galliJobsServerBoot";
  let previous = "";
  try {
    previous = window.sessionStorage.getItem(key) || "";
  } catch (error) {
    // Stockage indisponible : on n'annonce que les démarrages récents.
  }
  try {
    window.sessionStorage.setItem(key, String(started));
  } catch (error) {
    // Sans stockage, l'annonce se limite au cas « serveur récent ».
  }
  if (previous === String(started)) return;
  const age = Number(data.server_started_age);
  // Première visite sur un serveur déjà ancien : ce n'est pas un démarrage.
  if (!previous && Number.isFinite(age) && age > 120) return;
  const version = data.current ? ` (version ${data.current})` : "";
  toast(previous ? `Serveur redémarré${version}.` : `Serveur démarré${version}.`);
}

function updateBannerMessage(data) {
  const version = data.remote || data.current || "";
  if (data.applying) {
    return `Mise à jour ${version} en cours : l'interface redémarre dans un instant…`;
  }
  const installed = data.current ? ` (installée : ${data.current})` : "";
  const suffix = data.blocked
    ? ` ${data.blocked}`
    : " Cliquez sur Installer maintenant pour l'appliquer.";
  return `Nouvelle version ${version} disponible${installed}.${suffix}`;
}

function renderUpdateBanner(data) {
  const banner = $("update-banner");
  if (!banner) return;
  const applying = Boolean(data && data.applying);
  const visible = Boolean(
    data && (applying || (data.available && !data.snoozed))
  );
  banner.hidden = !visible;
  if (!visible) return;
  const text = $("update-banner-text");
  if (applying) {
    // Pendant l'installation, les points clignotent l'un après l'autre : la
    // page montre qu'elle travaille, même sans la console.
    const version = data.remote || data.current || "";
    const label = document.createElement("span");
    label.textContent = `Mise à jour ${version} en cours`;
    const dots = document.createElement("span");
    dots.className = "update-dots";
    for (let index = 0; index < 3; index += 1) {
      const dot = document.createElement("span");
      dot.textContent = ".";
      dots.appendChild(dot);
    }
    text.textContent = "";
    text.append(label, dots);
  } else {
    text.textContent = updateBannerMessage(data);
  }
  $("update-install").hidden = applying;
  $("update-later").hidden = applying;
}

async function refreshUpdate(force = false) {
  try {
    const data = force
      ? await api("/api/update", {
          method: "POST",
          body: JSON.stringify({ action: "check" }),
        })
      : await api("/api/update");
    updateState = data;
    renderUpdateBanner(data);
    renderUpdatePill(data);
    announceUpdate(data);
    announceServerStart(data);
  } catch (error) {
    // Serveur indisponible (mise à jour en cours) : nouvel essai au cycle suivant.
  }
}

// Pastille du header : version installée, mise en évidence si une nouvelle
// version est disponible, et vérification à la demande au clic.
function renderUpdatePill(data) {
  const button = $("update-check");
  if (!button) return;
  const version = (data && data.current) || "";
  button.textContent = version ? `v${version}` : "Mise à jour";
  button.dataset.available = data && data.available ? "true" : "false";
  const tail = data && data.dev_log ? ` Journal permanent : ${data.dev_log}` : "";
  if (data && data.last_error) {
    button.title = `Vérification impossible : ${data.last_error}${tail}`;
  } else if (data && data.checked_at) {
    button.title =
      `Version ${version} — dernière vérification : ${data.checked_at}. ` +
      "Cliquer pour vérifier maintenant." +
      tail;
  } else {
    button.title = "Vérifier les mises à jour" + tail;
  }
}

async function checkUpdate() {
  const button = $("update-check");
  if (button) button.disabled = true;
  try {
    const data = await api("/api/update", {
      method: "POST",
      body: JSON.stringify({ action: "check" }),
    });
    updateState = data;
    renderUpdateBanner(data);
    renderUpdatePill(data);
    if (data.last_error) {
      toast(`Vérification impossible : ${data.last_error}`, "error");
    } else if (data.available) {
      toast(
        `Nouvelle version ${data.remote} disponible (installée : ${data.current}).`
      );
    } else {
      toast(`À jour : version ${data.current}.`);
    }
  } catch (error) {
    toast(error.message, "error");
  } finally {
    if (button) button.disabled = false;
  }
}

async function waitForUpdate() {
  // L'installateur arrête l'interface, remplace les fichiers puis relance
  // l'icône : la page se recharge dès que le nouveau serveur répond.
  let stopped = false;
  let elapsed = 0;
  for (let attempt = 0; attempt < 900; attempt += 1) {
    await new Promise((resolve) => window.setTimeout(resolve, 2000));
    elapsed += 2;
    try {
      const data = await api("/api/update");
      if (stopped) {
        window.location.reload();
        return;
      }
      // L'interface est toujours debout et plus rien ne s'installe : le
      // lanceur s'est arrêté. Autant le dire et pointer le journal.
      if (!data.applying && elapsed >= 60) {
        toast("La mise à jour n'a pas démarré : voir logs/update.log.", "error");
        await refreshUpdate();
        return;
      }
    } catch (error) {
      stopped = true;
    }
  }
  toast(
    "La mise à jour ne répond pas : relancez GalliJobs Search à la main.",
    "error"
  );
}

// Une mise à jour automatique (ou un simple relancement) coupe le serveur :
// la page se recharge dès qu'il répond de nouveau.
let serverDown = false;

async function watchServer() {
  try {
    await api("/api/status");
  } catch (error) {
    serverDown = true;
    return;
  }
  if (serverDown) {
    window.location.reload();
  }
}

async function installUpdate() {
  const button = $("update-install");
  const saveBar = $("save-bar");
  if (
    saveBar &&
    !saveBar.hidden &&
    !window.confirm(
      "Des réglages ne sont pas enregistrés.\n" +
        "La mise à jour redémarre l'interface et les perdra.\n" +
        "Continuer ?"
    )
  ) {
    return;
  }
  button.disabled = true;
  try {
    const data = await api("/api/update", {
      method: "POST",
      body: JSON.stringify({ action: "apply" }),
    });
    toast(data.message || "Mise à jour en cours…");
    renderUpdateBanner({ ...(updateState || {}), applying: true });
    await waitForUpdate();
  } catch (error) {
    toast(error.message, "error");
    button.disabled = false;
    await refreshUpdate();
  }
}

async function snoozeUpdate() {
  try {
    updateState = await api("/api/update", {
      method: "POST",
      body: JSON.stringify({ action: "snooze" }),
    });
  } catch (error) {
    // Bandeau masqué pour cette visite ; l'état reviendra au prochain cycle.
  }
  renderUpdateBanner(updateState);
  toast("Mise à jour reportée de quelques heures.");
}

$("update-install").addEventListener("click", installUpdate);
$("update-later").addEventListener("click", snoozeUpdate);
$("update-check").addEventListener("click", checkUpdate);

async function load() {
  try {
    await loadCountries();
  } catch (error) {
    toast("Impossible de charger la liste des pays.", "error");
  }

  try {
    await loadProfiles();
  } catch (error) {
    renderProfiles();
    showBanner(
      "Impossible de charger les profils de recherche.\n" +
        "Le serveur de l'interface doit être redémarré : " +
        "fermez le terminal puis relancez GalliJobs Search.bat, " +
        "et rechargez cette page."
    );
  }

  try {
    const settings = await api("/api/settings");
    fill(settings);
    if (!settings.schedule) {
      showBanner(
        "Le serveur de réglages ne connaît pas encore la planification : " +
          "fermez le terminal puis relancez GalliJobs Search.bat, " +
          "et rechargez cette page."
      );
    }
    await loadDebugStatus();
    await refreshStatus();
    await loadActivity();
    await pollRun();
  } catch (error) {
    showBanner(error.message);
  }
}

function summaryCount(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number.toLocaleString("fr-FR") : "–";
}

function resetRunCopy() {
  window.clearTimeout(copyResetTimer);
  const button = $("run-copy");
  if (!button) return;
  button.classList.remove("copied");
  button.textContent = "⧉ Copier le log";
}

function fallbackCopyText(text) {
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.top = "-1000px";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  let copied = false;
  try {
    copied = document.execCommand("copy");
  } catch (error) {
    copied = false;
  } finally {
    area.remove();
  }
  return copied;
}

async function copyRunLog() {
  const log = $("run-log");
  const button = $("run-copy");
  const text = log ? log.textContent || "" : "";
  if (!text.trim()) {
    toast("Aucun log à copier.", "error");
    return;
  }

  let copied = false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      copied = true;
    }
  } catch (error) {
    copied = false;
  }
  if (!copied) {
    copied = fallbackCopyText(text);
  }
  if (!copied) {
    toast("Copie impossible : vérifiez les permissions du presse-papiers.", "error");
    return;
  }

  if (button) {
    button.classList.add("copied");
    button.textContent = "✓ Copié";
  }
  toast("Log copié dans le presse-papiers.");
  window.clearTimeout(copyResetTimer);
  copyResetTimer = window.setTimeout(resetRunCopy, 2500);
}

// Blocs affichés dans le résumé, dans l'ordre (le dernier est mis en avant).
const SUMMARY_STATS = [
  ["Offres trouvées", "offers_found"],
  ["Doublons supprimés", "duplicates_removed"],
  ["Rejetées filtres métier", "offers_rejected_business"],
  ["Rejetées distance", "offers_rejected_distance"],
  ["Nouvelles", "new_offers"],
  ["Déjà vues", "already_seen"],
  ["Repostées", "reposted_offers"],
  ["Sous score min.", "below_min_score"],
  ["Échecs Discord", "discord_failed"],
  ["Envoyées à Discord", "discord_sent"],
];

function summaryCard(summary) {
  const card = document.createElement("article");
  card.className = "run-summary-card";

  const head = document.createElement("div");
  head.className = "run-summary-card-head";
  const name = document.createElement("strong");
  name.textContent = summary.profile || "Profil";
  const date = document.createElement("span");
  date.className = "hint";
  date.textContent = summary.finished_display
    ? `Terminée le ${summary.finished_display}`
    : "";
  head.append(name, date);

  const grid = document.createElement("div");
  grid.className = "run-summary-grid";
  SUMMARY_STATS.forEach(([label, key]) => {
    const stat = document.createElement("div");
    stat.className = "run-summary-stat";
    if (key === "discord_sent") stat.classList.add("run-summary-success");
    const labelElement = document.createElement("span");
    labelElement.textContent = label;
    const valueElement = document.createElement("strong");
    valueElement.textContent = summaryCount(summary[key]);
    stat.append(labelElement, valueElement);
    grid.appendChild(stat);
  });

  card.append(head, grid);
  return card;
}

function renderRunSummary(summaries) {
  const box = $("run-summary");
  const list = $("run-summary-list");
  const title = $("run-summary-title");
  if (!box || !list) return;

  const entries = (Array.isArray(summaries) ? summaries : []).filter(Boolean);
  list.innerHTML = "";
  if (!entries.length) {
    box.hidden = true;
    return;
  }
  entries.forEach((summary) => list.appendChild(summaryCard(summary)));
  if (title) {
    title.textContent =
      entries.length > 1
        ? `Résumé de la collecte (${entries.length} profils)`
        : "Résumé de la dernière collecte";
  }
  box.hidden = false;
}

function renderRun(data) {
  const dismissed = Boolean(data?.dismissed);
  const running = Boolean(data?.running);
  const panelOpen = Boolean(data?.has_run) && !dismissed && !activityPanelCollapsed;
  renderActivityButton(Boolean(data?.has_run) && dismissed, activityHintPending);
  setActivityButtonActive(panelOpen);
  activityHintPending = false;
  if (!data || !data.has_run || dismissed || activityPanelCollapsed) {
    $("run-panel").hidden = true;
    $("run-panel").classList.remove("run-active", "run-running", "run-error");
    $("run-spinner").hidden = true;
    renderRunSummary(null);
    resetRunCopy();
    const copyButton = $("run-copy");
    if (copyButton) copyButton.disabled = true;
    const stopServerButton = $("stop-server");
    if (stopServerButton) {
      stopServerButton.disabled = running;
      stopServerButton.title = running
        ? "Arrêtez d'abord la collecte en cours"
        : "Arrêter le serveur local";
    }
    setRunRunning(running);
    setFavoriteProfilesDisabled(running || serverStopped);
    $("save").disabled = running;
    $("restart-server").disabled = running;
    $("run-now").disabled = running || !profileEnabled();
    renderProfileActive();
    updateRunAllAvailability();
    PROFILE_CONTROL_IDS.forEach((id) => {
      $(id).disabled = running;
    });
    return;
  }

  setRunRunning(running);
  setFavoriteProfilesDisabled(running || serverStopped);
  $("run-panel").hidden = false;

  const panel = $("run-panel");
  const returncode = data.returncode;
  const failed =
    !data.running &&
    (Boolean(data.error) ||
      (returncode !== null &&
        returncode !== undefined &&
        Number(returncode) !== 0));
  panel.classList.toggle("run-running", Boolean(data.running));
  panel.classList.toggle("run-error", failed);
  panel.classList.toggle("run-active", !data.running && !failed);
  panel.classList.toggle("run-stopped", serverStopped);

  const badge = $("run-badge");
  if (data.running) {
    badge.textContent = "En cours de collecte";
    badge.className = "badge warn";
  } else if (data.returncode === 0) {
    badge.textContent = "Collecte terminée";
    badge.className = "badge ok";
  } else {
    badge.textContent = "Collecte en erreur";
    badge.className = "badge err";
  }

  $("run-stop").hidden = !data.has_run;
  $("run-stop").textContent = data.running ? "Arrêter" : "Fermer";
  $("run-stop").title = data.running
    ? "Arrêter la collecte en cours"
    : "Fermer le panneau d'activité";
  $("run-stop").className = "danger";
  $("run-spinner").hidden = !data.running;

  const meta = [];
  if (data.profile) {
    meta.push(`Profil : ${data.profile}`);
  }
  if (data.started_at) {
    meta.push(`Démarrée : ${data.started_at}`);
  }
  meta.push(`Durée : ${data.elapsed_seconds}s`);
  const progress = data.progress;
  if (data.running && progress && progress.total > 0 && progress.label) {
    meta.push(`Étape ${progress.step}/${progress.total} : ${progress.label}`);
  }
  if (data.returncode !== null && data.returncode !== undefined) {
    meta.push(`Code retour : ${data.returncode}`);
  }
  if (Array.isArray(data.profiles) && data.profiles.length > 1) {
    meta.push(`Séquence : ${data.profiles.join(" → ")}`);
  } else if (data.queue_total > 1) {
    const done = Math.max(0, data.queue_total - (data.queue_remaining || 0));
    meta.push(`Séquence : ${done}/${data.queue_total}`);
  }
  const scheduled = data.source === "scheduled" || Boolean(data.external);
  meta.push(
    scheduled
      ? "Lancée par le planificateur Windows"
      : "Lancée depuis l'interface"
  );
  $("run-meta").textContent = meta.join(" · ");
  // Un bloc par profil du lot ; utiliser « summary » si « summaries » est absent.
  const summaries = Array.isArray(data.summaries)
    ? data.summaries
    : data.summary
      ? [data.summary]
      : [];
  renderRunSummary(summaries);

  const log = $("run-log");
  const wasAtBottom =
    log.scrollHeight - log.scrollTop - log.clientHeight <= 8;
  const previousScrollTop = log.scrollTop;
  const logText = (data.log_tail || []).join("\n");
  if (log.textContent !== logText) {
    log.textContent = logText;
  }
  log.scrollTop = wasAtBottom ? log.scrollHeight : previousScrollTop;
  const copyButton = $("run-copy");
  if (copyButton) {
    copyButton.disabled = !log.textContent.trim();
  }

  $("save").disabled = data.running;
  $("restart-server").disabled = data.running;
  const stopServerButton = $("stop-server");
  if (stopServerButton) {
    stopServerButton.disabled = Boolean(data.running);
    stopServerButton.title = data.running
      ? "Arrêtez d'abord la collecte en cours"
      : "Arrêter le serveur local";
  }
  $("run-now").disabled = data.running || !profileEnabled();
  renderProfileActive();
  updateRunAllAvailability();
  PROFILE_CONTROL_IDS.forEach((id) => {
    $(id).disabled = data.running;
  });
}

function scheduleRunPolling() {
  window.clearTimeout(runPollTimer);
  runPollTimer = window.setTimeout(pollRun, 2000);
}

async function pollRun() {
  try {
    const data = await api("/api/run");
    const signature = [
      data?.has_run ? "1" : "0",
      data?.running ? "1" : "0",
      data?.dismissed ? "1" : "0",
      data?.profile || "",
      data?.started_at || "",
      data?.returncode ?? "",
    ].join("|");
    const changed = signature !== runLastSignature;
    runLastSignature = signature;
    renderRun(data);
    if (changed && data?.has_run && !data?.running) {
      await refreshStatus();
      await loadActivity();
    }
  } catch (error) {
    // silencieux : le panneau se mettra à jour au prochain passage.
    // L'activité n'est plus confirmée (serveur injoignable) : le titre
    // « Serveur » cesse de s'animer jusqu'au prochain état connu.
    setRunRunning(false);
  } finally {
    // On continue à interroger l'état : une tâche planifiée peut démarrer
    // sans passer par le bouton « Lancer une recherche ».
    scheduleRunPolling();
  }
}

$("generate-keywords").addEventListener("click", async () => {
  const terms = lines($("terms"));
  if (!terms.length) {
    toast(
      "Renseignez d'abord vos termes de recherche : le générateur s'appuie " +
        "dessus pour travailler.",
      "error"
    );
    $("terms").focus();
    return;
  }

  const button = $("generate-keywords");
  button.disabled = true;
  try {
    const before = keywordLineSet();
    const data = await api("/api/keywords/generate", {
      method: "POST",
      body: JSON.stringify({
        terms,
        current_keywords: lines($("keywords")),
        current_description_keywords: lines($("description-keywords")),
        whole_expressions: {
          title_keywords: $("whole-title-keywords").checked,
          description_keywords: $("whole-description-keywords").checked,
        },
      }),
    });
    const keywords = data.keywords || [];
    setKeywordLines($("keywords"), data.title_keywords || keywords);
    setKeywordLines(
      $("description-keywords"),
      data.description_keywords || keywords
    );
    keywordGroupsState = data.groups || [];
    renderKeywordSuggestions();
    const added = [
      ...lines($("keywords")),
      ...lines($("description-keywords")),
    ].filter((keyword) => !before.has(normalizeSearchText(keyword))).length;
    refreshSavedState();
    const sources = data.sources || {};
    const details = [];
    if (sources.lexique) details.push(`${sources.lexique} du lexique métier`);
    if (sources.voisins) details.push(`${sources.voisins} métier(s) proche(s) proposé(s)`);
    if (sources.offres) details.push(`${sources.offres} repéré(s) dans vos offres`);
    const detail = details.length ? ` (${details.join(", ")})` : "";
    const summary = added
      ? `${added} nouveau(x) mot(s)-clé(s) ajouté(s)${detail}. Cliquez sur une proposition pour l’ajuster.`
      : "Vos mots-clés couvraient déjà toutes les propositions du générateur pour ces termes.";
    toast(summary);
  } catch (error) {
    toast(error.message, "error");
  } finally {
    button.disabled = runRunning;
  }
});

$("keywords").addEventListener("input", renderKeywordSuggestions);
$("description-keywords").addEventListener("input", renderKeywordSuggestions);

$("generate-scoring").addEventListener("click", async () => {
  const terms = lines($("terms"));
  if (!terms.length) {
    toast(
      "Attention : renseignez d'abord vos termes de recherche, le générateur " +
        "s'appuie dessus pour travailler.",
      "error"
    );
    $("terms").focus();
    return;
  }

  const button = $("generate-scoring");
  button.disabled = true;
  try {
    const data = await api("/api/scoring/generate", {
      method: "POST",
      body: JSON.stringify({
        terms,
        whole_expressions: {
          title_scores: $("whole-title-scores").checked,
          description_scores: $("whole-description-scores").checked,
        },
      }),
    });
    const generated = data.scoring || {};
    setScoreLines($("title-scores"), generated.title_scores);
    setScoreLines($("description-scores"), generated.description_scores);
    refreshSavedState();
    const titleCount = Object.keys(generated.title_scores || {}).length;
    const descriptionCount = Object.keys(generated.description_scores || {}).length;
    const sources = data.sources || {};
    const details = [];
    if (sources.lexique) details.push(`${sources.lexique} du lexique métier`);
    if (sources.offres) details.push(`${sources.offres} de vos offres`);
    const detail = details.length ? ` (${details.join(", ")})` : "";
    toast(
      `Scoring généré : ${titleCount} mot(s)-clé(s) dans le titre, ` +
        `${descriptionCount} en description${detail}. ` +
        `Enregistrez pour l'appliquer.`
    );
  } catch (error) {
    toast(error.message, "error");
  } finally {
    button.disabled = runRunning;
  }
});

async function saveSettings() {
  const data = await api("/api/settings", {
    method: "POST",
    body: JSON.stringify(collect()),
  });
  fill(data.settings);
  return data;
}

$("save").addEventListener("click", async () => {
  const button = $("save");
  button.disabled = true;
  try {
    const data = await saveSettings();
    const applied = data.schedule_apply;
    if (applied && applied.ok === false) {
      toast(applied.message, "error");
    } else {
      toast("Réglages enregistrés.");
    }
    await refreshStatus();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    button.disabled = false;
  }
});

async function saveAndRun(allProfiles = false) {
  const saveButton = $("save");
  const nowButton = $("run-now");
  const allButton = $("run-all");
  saveButton.disabled = true;
  nowButton.disabled = true;
  allButton.disabled = true;
  try {
    await saveSettings();
    await refreshStatus();
    const data = await api(allProfiles ? "/api/run/all" : "/api/run", {
      method: "POST",
      body: JSON.stringify(
        allProfiles ? {} : { profile: profilesState.current }
      ),
    });
    renderRun(data);
    scheduleRunPolling();
    // Une collecte manuelle remet le chrono à zéro : on recharge tout de
    // suite la prochaine exécution planifiée.
    void refreshScheduleState();
    toast(
      allProfiles
        ? "Réglages enregistrés, collecte lancée pour tous les profils."
        : "Réglages enregistrés, collecte lancée."
    );
  } catch (error) {
    toast(error.message, "error");
    saveButton.disabled = false;
    nowButton.disabled = false;
    updateRunAllAvailability();
    await pollRun();
  }
}

$("run-now").addEventListener("click", () => saveAndRun(false));
$("run-all").addEventListener("click", () => saveAndRun(true));
async function showActivityPanel() {
  const panel = $("run-panel");
  if (panel && !panel.hidden) {
    if (runRunning) {
      // Pendant une collecte, on peut replier le panneau localement ; la
      // collecte continue et le bouton Activité permet de le rouvrir.
      activityPanelCollapsed = true;
      panel.hidden = true;
      setActivityButtonActive(false);
      return;
    }
    try {
      const data = await api("/api/run/dismiss", {
        method: "POST",
        body: JSON.stringify({}),
      });
      renderRun(data);
      toast("Panneau d'activité masqué.");
      await pollRun();
    } catch (error) {
      toast(error.message, "error");
    }
    return;
  }

  activityPanelCollapsed = false;
  try {
    const data = await api("/api/run/show", {
      method: "POST",
      body: JSON.stringify({}),
    });
    renderRun(data);
    await pollRun();
  } catch (error) {
    toast(error.message, "error");
  }
}

$("run-copy").addEventListener("click", copyRunLog);
$("activity-show").addEventListener("click", showActivityPanel);

function setServerLifecycle(stopped) {
  serverStopped = Boolean(stopped);
  // Serveur arrêté : le titre du header cesse de s'animer.
  updateServerTitleAnimation();
  const restart = $("restart-server");
  const stop = $("stop-server");
  if (!restart || !stop) return;
  stop.hidden = serverStopped;
  stop.disabled = false;
  restart.disabled = false;
  restart.textContent = serverStopped ? "Démarrer" : "Relancer";
  restart.className = serverStopped ? "primary" : "warning";
  restart.title = serverStopped
    ? "Démarrer le serveur local"
    : "Redémarrer le serveur local";
  setScheduleServerDisabled(serverStopped);
  setFavoriteProfilesDisabled(serverStopped || runRunning);
  const runPanel = $("run-panel");
  if (runPanel) {
    runPanel.classList.toggle("run-stopped", serverStopped);
    if (serverStopped) {
      runPanel.classList.remove("run-active", "run-running");
    }
  }
  renderProfileActive();
  renderProfileFavorite();
  hideCursorTooltip();
  const activityButton = $("activity-show");
  if (activityButton) {
    activityButton.disabled = serverStopped;
    activityButton.title = serverStopped
      ? "Serveur arrêté"
      : "Afficher ou masquer le journal des activités du serveur";
  }
}

// ---------------------------------------------------------------------------
// Titre « Serveur » du header : pendant une collecte (serveur actif), chaque
// lettre du libellé s'allume 0,24 s à tour de rôle, en boucle. Un serveur
// simplement allumé, sans collecte, laisse le titre fixe. Le halo est fondu par
// les transitions de style.css ; le rythme est piloté ici pour s'adapter à la
// longueur du texte (personnalisable dans le backoffice).
// ---------------------------------------------------------------------------
const SERVER_TITLE_STEP_MS = 240;
// Le halo est retiré avant l'allumage de la lettre suivante : la transition de
// sortie (0,08 s) se termine pile quand la nouvelle lettre s'allume.
const SERVER_TITLE_LIT_MS = 160;
let serverTitleLetters = [];
let serverTitleTimer = null;
let serverTitleLitTimer = null;
let serverTitleCursor = 0;

// Découpe le libellé en un span par lettre. Les espaces restent des nœuds
// texte pour ne pas modifier le rendu ; un texte déjà découpé n'est pas
// retouché (sauf si le backoffice l'a remplacé entre-temps).
function splitServerTitle() {
  const title = $("server-title");
  if (!title) return;
  const text = title.textContent || "";
  if (serverTitleLetters.length && title.dataset.serverTitleText === text) {
    return;
  }
  title.dataset.serverTitleText = text;
  title.textContent = "";
  serverTitleLetters = [];
  Array.from(text).forEach((character) => {
    if (!character.trim()) {
      title.appendChild(document.createTextNode(character));
      return;
    }
    const letter = document.createElement("span");
    letter.className = "server-title-letter";
    letter.textContent = character;
    title.appendChild(letter);
    serverTitleLetters.push(letter);
  });
}

function stopServerTitleAnimation() {
  window.clearTimeout(serverTitleTimer);
  window.clearTimeout(serverTitleLitTimer);
  serverTitleTimer = null;
  serverTitleLitTimer = null;
  serverTitleLetters.forEach((letter) => letter.classList.remove("is-lit"));
}

function stepServerTitleAnimation() {
  serverTitleTimer = null;
  if (serverStopped || !runRunning || !serverTitleLetters.length) return;
  if (serverTitleCursor >= serverTitleLetters.length) {
    serverTitleCursor = 0;
  }
  const letter = serverTitleLetters[serverTitleCursor];
  serverTitleCursor = (serverTitleCursor + 1) % serverTitleLetters.length;
  letter.classList.add("is-lit");
  window.clearTimeout(serverTitleLitTimer);
  serverTitleLitTimer = window.setTimeout(() => {
    letter.classList.remove("is-lit");
  }, SERVER_TITLE_LIT_MS);
  serverTitleTimer = window.setTimeout(
    stepServerTitleAnimation,
    SERVER_TITLE_STEP_MS
  );
}

// (Re)lance la séquence depuis la première lettre, ou l'arrête si le serveur
// est arrêté ou inactif. Appelée au chargement, à chaque changement d'état du
// serveur et au début / à la fin d'une collecte.
function updateServerTitleAnimation() {
  stopServerTitleAnimation();
  splitServerTitle();
  if (serverStopped || !runRunning || !serverTitleLetters.length) return;
  serverTitleCursor = 0;
  stepServerTitleAnimation();
}

// L'état « collecte en cours » pilote aussi le titre du header : l'animation
// démarre quand la collecte part et s'arrête dès qu'elle se termine.
function setRunRunning(running) {
  const changed = runRunning !== running;
  runRunning = running;
  if (changed) updateServerTitleAnimation();
}

async function waitForRestart() {
  for (let attempt = 0; attempt < 24; attempt += 1) {
    await new Promise((resolve) => window.setTimeout(resolve, 500));
    try {
      await api("/api/status");
      window.location.reload();
      return;
    } catch (error) {
      // serveur en cours de redémarrage : on réessaie
    }
  }
  toast(
    "Le serveur ne répond pas : relancez GalliJobs Search.bat à la main.",
    "error"
  );
  $("restart-server").disabled = false;
}

async function startStoppedServer() {
  const button = $("restart-server");
  button.disabled = true;
  try {
    const response = await fetch(`${CONTROL_URL}/api/server/start`, {
      cache: "no-store",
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
        : ["Le serveur n'a pas pu démarrer."];
      throw new Error(messages.join("\n"));
    }
    toast(data.message || "Le serveur démarre…");
    await waitForRestart();
  } catch (error) {
    toast(
      `Impossible de démarrer le serveur : ${error.message}`,
      "error"
    );
    button.disabled = false;
  }
}

async function stopServer() {
  if (serverStopped) return;
  const confirmed = window.confirm(
    "Arrêter le serveur ?\n" +
      "L'interface de réglages ne répondra plus jusqu'au redémarrage."
  );
  if (!confirmed) {
    return;
  }
  const button = $("stop-server");
  button.disabled = true;
  try {
    const data = await api("/api/server/stop", {
      method: "POST",
      body: JSON.stringify({}),
    });
    setServerLifecycle(true);
    toast(data.message || "Le serveur est arrêté.");
  } catch (error) {
    toast(error.message, "error");
    button.disabled = false;
  }
}

$("restart-server").addEventListener("click", async () => {
  if (serverStopped) {
    await startStoppedServer();
    return;
  }
  const confirmed = window.confirm(
    "Relancer le serveur ?\n" +
      "Les réglages non enregistrés seront perdus et la page va se reconnecter."
  );
  if (!confirmed) {
    return;
  }
  const button = $("restart-server");
  button.disabled = true;
  try {
    const data = await api("/api/restart", {
      method: "POST",
      body: JSON.stringify({}),
    });
    toast(data.message || "Le serveur redémarre…");
    await waitForRestart();
  } catch (error) {
    toast(error.message, "error");
    button.disabled = false;
  }
});

$("stop-server").addEventListener("click", stopServer);

$("run-stop").addEventListener("click", async () => {
  if (!runRunning) {
    try {
      activityHintPending = true;
      const data = await api("/api/run/dismiss", {
        method: "POST",
        body: JSON.stringify({}),
      });
      renderRun(data);
      toast("Panneau d'activité masqué. Utilisez « Activité » pour le rouvrir.");
      await pollRun();
    } catch (error) {
      activityHintPending = false;
      toast(error.message, "error");
      await pollRun();
    }
    return;
  }

  const confirmed = window.confirm(
    "Arrêter la collecte en cours ?\n" +
      "Les offres déjà envoyées ne seront pas renvoyées, mais l'historique de cette collecte peut être incomplet."
  );
  if (!confirmed) {
    return;
  }
  try {
    const data = await api("/api/run/stop", {
      method: "POST",
      body: JSON.stringify({}),
    });
    renderRun(data);
    toast("Collecte arrêtée.");
    await pollRun();
  } catch (error) {
    toast(error.message, "error");
  }
});

$("apply-schedule").addEventListener("click", async () => {
  const button = $("apply-schedule");
  button.disabled = true;
  try {
    const data = await api("/api/schedule", {
      method: "POST",
      body: JSON.stringify({
        schedule: {
          interval_hours: Number($("schedule-interval").value),
        },
      }),
    });
    $("schedule-interval").value = data.schedule.interval_hours;
    if (data.ok) {
      renderScheduleBanner(data.schedule, true);
      toast(data.message);
    } else {
      toast(data.message, "error");
    }
  } catch (error) {
    toast(error.message, "error");
  } finally {
    button.disabled = false;
  }
});

$("test-discord").addEventListener("click", async () => {
  const button = $("test-discord");
  button.disabled = true;
  try {
    await saveSettings();
    const data = await api("/api/discord-test", {
      method: "POST",
      body: JSON.stringify({}),
    });
    await refreshStatus();
    if (data.ok) {
      toast(data.message);
    } else {
      toast(data.message, "error");
    }
  } catch (error) {
    toast(error.message, "error");
  } finally {
    button.disabled = false;
  }
});

$("reset-seen").addEventListener("click", async () => {
  const confirmed = window.confirm(
    "Supprimer définitivement l'historique des offres déjà vues ?\n" +
      "Toutes les offres seront considérées comme nouvelles au prochain passage."
  );
  if (!confirmed) {
    return;
  }

  try {
    const data = await api("/api/reset-seen", {
      method: "POST",
      body: JSON.stringify({ confirm: true }),
    });
    toast(`${data.deleted} offre(s) retirée(s) de l'historique.`);
    await refreshStatus();
  } catch (error) {
    toast(error.message, "error");
  }
});

$("reset-seen-all").addEventListener("click", async () => {
  const confirmed = window.confirm(
    "Supprimer définitivement l'historique de tous les profils ?\n" +
      "Toutes les offres seront considérées comme nouvelles au prochain passage pour chaque profil."
  );
  if (!confirmed) {
    return;
  }

  try {
    const data = await api("/api/reset-seen/all", {
      method: "POST",
      body: JSON.stringify({ confirm: true }),
    });
    toast(
      `${data.deleted} offre(s) retirée(s) de l'historique de ${data.profiles} profil(s).`
    );
    await refreshStatus();
  } catch (error) {
    toast(error.message, "error");
  }
});

$("debug-toggle").addEventListener("click", (event) => {
  // Clic : télécharger le journal (activé au besoin). Maj+clic : le désactiver.
  if (event.shiftKey) {
    saveDebugStatus(false);
    return;
  }
  downloadDebugJournal();
});

$("activity-refresh").addEventListener("click", () => {
  closeActivityBubble();
  loadActivity();
});

$("activity-clear").addEventListener("click", () => clearActivity(false));
$("activity-clear-all").addEventListener("click", () => clearActivity(true));

$("activity-bubble-close").addEventListener("click", closeActivityBubble);

document.addEventListener("click", (event) => {
  const bubble = $("activity-bubble");
  if (!bubble || bubble.hidden) return;
  if (bubble.contains(event.target) || event.target.closest(".activity-row")) {
    return;
  }
  closeActivityBubble();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeActivityBubble();
  }
});

window.addEventListener("resize", closeActivityBubble);

document.querySelectorAll('input[name="geo-exclusion"]').forEach((checkbox) => {
  checkbox.addEventListener("change", () => {
    limitGeoExclusions(true);
  });
});

$("settings").addEventListener("input", refreshSavedState);
$("settings").addEventListener("change", refreshSavedState);

const scheduleCard = $("schedule-card");
if (scheduleCard) {
  scheduleCard.addEventListener("input", refreshSavedState);
  scheduleCard.addEventListener("change", refreshSavedState);
}

$("terms").addEventListener("input", renderSearchTermKeywords);

const profileActiveButton = $("profile-active");
if (profileActiveButton) {
  profileActiveButton.addEventListener("mouseenter", profileActiveTooltip);
  profileActiveButton.addEventListener("mousemove", profileActiveTooltip);
  profileActiveButton.addEventListener("mouseleave", hideCursorTooltip);
  profileActiveButton.addEventListener("blur", hideCursorTooltip);
  profileActiveButton.addEventListener("click", hideCursorTooltip);
}
window.addEventListener("scroll", hideCursorTooltip, true);

// ---------------------------------------------------------------------------
// Cartouches d'explication
// Chaque texte de bloc est un encadré refermable (croix). L'état fermé est
// mémorisé par bloc dans le navigateur ; la pastille ⓘ le rouvre.
// ---------------------------------------------------------------------------
const CARTOUCHES_STORAGE_KEY = "galliJobsClosedCartouches";

function readClosedCartouches() {
  try {
    const stored = JSON.parse(
      window.localStorage.getItem(CARTOUCHES_STORAGE_KEY) || "[]"
    );
    if (!Array.isArray(stored)) return new Set();
    return new Set(stored.filter((name) => typeof name === "string"));
  } catch (error) {
    return new Set();
  }
}

function writeClosedCartouches(closed) {
  try {
    window.localStorage.setItem(
      CARTOUCHES_STORAGE_KEY,
      JSON.stringify([...closed])
    );
  } catch (error) {
    // Stockage local indisponible : l'état reste valable pour cette visite.
  }
}

function cartoucheToggleFor(name) {
  if (!name) return null;
  return document.querySelector(
    `.cartouche-toggle[data-cartouche-toggle="${name}"]`
  );
}

function applyCartoucheState(cartouche, open, closed) {
  const name = cartouche.dataset.cartouche || "";
  const toggle = cartoucheToggleFor(name);
  cartouche.hidden = !open;
  if (toggle) {
    toggle.hidden = open;
    toggle.setAttribute("aria-expanded", String(open));
  }
  if (!closed) return;
  if (open) {
    closed.delete(name);
  } else {
    closed.add(name);
  }
  writeClosedCartouches(closed);
}

// ---------------------------------------------------------------------------
// Parallaxe : la lueur d'arrière-plan (body::before) remonte doucement quand la
// page défile. La position est publiée dans --page-glow-scroll (0 → 1), le CSS
// se charge du déplacement ; le tout passe par requestAnimationFrame pour ne
// calculer qu'une fois par image.
// ---------------------------------------------------------------------------
const GLOW_PARALLAX_SPAN = 1; // hauteur d'écran pour atteindre l'amplitude max

let glowScrollFrame = 0;

function applyGlowParallax() {
  glowScrollFrame = 0;
  const limit = window.innerHeight * GLOW_PARALLAX_SPAN;
  const progress = limit > 0 ? Math.min(1, window.scrollY / limit) : 0;
  document.documentElement.style.setProperty(
    "--page-glow-scroll",
    progress.toFixed(4)
  );
}

function requestGlowParallax() {
  if (glowScrollFrame) return;
  glowScrollFrame = window.requestAnimationFrame(applyGlowParallax);
}

function initGlowParallax() {
  // Moins d'animations demandé par le système : la lueur reste fixe.
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  window.addEventListener("scroll", requestGlowParallax, { passive: true });
  window.addEventListener("resize", requestGlowParallax);
  applyGlowParallax();
}

function initCartouches() {
  const closed = readClosedCartouches();
  document.querySelectorAll(".cartouche").forEach((cartouche) => {
    const name = cartouche.dataset.cartouche;
    if (!name) return;
    const close = cartouche.querySelector(".cartouche-close");
    if (close) {
      close.addEventListener("click", () =>
        applyCartoucheState(cartouche, false, closed)
      );
    }
    const toggle = cartoucheToggleFor(name);
    if (toggle) {
      toggle.addEventListener("click", () =>
        applyCartoucheState(cartouche, true, closed)
      );
    }
    applyCartoucheState(cartouche, !closed.has(name), null);
  });
}

initGlowParallax();
initCartouches();
initTheme();
applyUiTheme();
updateServerTitleAnimation();
load();
refreshUpdate();
// La vérification du dépôt démarre avec le serveur : deux rappels rapides
// font apparaître le bandeau sans attendre le cycle d'une minute.
window.setTimeout(refreshUpdate, 4000);
window.setTimeout(refreshUpdate, 15000);
window.setInterval(updateScheduleNextRun, 30_000);
window.setInterval(refreshScheduleState, 60_000);
window.setInterval(() => refreshUpdate(), UPDATE_POLL_MS);
window.setInterval(watchServer, 10_000);
