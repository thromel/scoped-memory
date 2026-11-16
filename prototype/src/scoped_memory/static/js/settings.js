// The Settings dialog: version (mode), model, and whether the header model picker shows.

import { getJSON, put } from "./api.js";
import { $, el, toast } from "./dom.js";
import { renderMemories } from "./memories.js";
import { VERSION_NAMES, state } from "./state.js";

/** Show settings from the server: title, model menus and picker visibility. */
export function applySettings(settings) {
  state.settings = settings;
  state.mode = settings.mode;
  $("#version").textContent = state.studyTitle || VERSION_NAMES[state.mode];
  for (const select of [$("#model-picker"), $("#settings-model")]) {
    const options = Object.entries(settings.models).map(([id, name]) => el("option", { value: id, textContent: name }));
    select.replaceChildren(...options);
    select.value = settings.model;
  }
  $("#model-picker").hidden = !settings.model_picker;
  $("#settings-picker").checked = settings.model_picker;
}

async function saveSettings(change, message) {
  applySettings(await put("/api/settings", change));
  await renderMemories();
  if (message) toast(message);
}

export function openSettings() {
  document.querySelector(`input[name="mode"][value="${state.mode}"]`).checked = true;
  document.querySelector(`input[name="scope"][value="${state.settings.scope_method}"]`).checked = true;
  $("#settings").showModal();
}

export async function initSettings() {
  $("#open-settings").onclick = openSettings;
  $("#close-settings").onclick = () => $("#settings").close();
  $("#settings").addEventListener("click", e => { if (e.target === $("#settings")) $("#settings").close(); });  // outside
  for (const radio of document.querySelectorAll('input[name="mode"]')) {
    radio.onchange = () => saveSettings({ mode: radio.value }, `Switched to ${VERSION_NAMES[radio.value]}. Applies from the next answer.`);
  }
  for (const radio of document.querySelectorAll('input[name="scope"]')) {
    radio.onchange = () => saveSettings({ scope_method: radio.value }, "Applies from the next answer.");
  }
  const pickModel = e => saveSettings({ model: e.target.value },
    `Switched to ${state.settings.models[e.target.value]}. Applies from the next answer.`);
  $("#model-picker").onchange = pickModel;
  $("#settings-model").onchange = pickModel;
  $("#settings-picker").onchange = e => saveSettings({ model_picker: e.target.checked });
  applySettings(await getJSON("/api/settings"));
}
