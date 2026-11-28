// Entry point: wire up each part of the interface, then load settings, memories and any study session.

import { $, applyIcons, toast } from "./dom.js";
import { initChat } from "./chat.js";
import { initMemories, renderMemories } from "./memories.js";
import { initResearcher } from "./researcher.js";
import { initSettings } from "./settings.js";
import { initStudy } from "./study.js";

// Any action that failed without its own message (sidebar edits, removes, restores) still says so.
addEventListener("unhandledrejection", () => toast("That didn't work. Try again."));
applyIcons();
initMemories();
initChat();
initResearcher();
await initSettings();
await renderMemories();
await initStudy();
$("#input").focus();
