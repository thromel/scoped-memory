// Entry point: wire up each part of the interface, then load settings, memories and any study session.

import { $, applyIcons } from "./dom.js";
import { initChat } from "./chat.js";
import { initMemories, renderMemories } from "./memories.js";
import { initResearcher } from "./researcher.js";
import { initSettings } from "./settings.js";
import { initStudy } from "./study.js";

applyIcons();
initMemories();
initChat();
initResearcher();
await initSettings();
await renderMemories();
await initStudy();
$("#input").focus();
