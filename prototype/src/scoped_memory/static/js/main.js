// Entry point: wire up each part of the interface, then load settings, memories and any study session.

import { $, applyIcons, toast } from "./dom.js";
import { initChat } from "./chat.js";
import { initMemories, narrow, renderMemories } from "./memories.js";
import { initResearcher } from "./researcher.js";
import { initSettings } from "./settings.js";
import { initStudy } from "./study.js";

// Any action that failed without its own message (sidebar edits, removes, restores) still says so.
addEventListener("unhandledrejection", () => toast("That didn't work. Try again."));
applyIcons();
initMemories();
if (narrow()) { $("#sidebar").hidden = true; $("#open-sidebar").hidden = false; }  // a phone: the chat gets the width
initChat();
initResearcher();
await initSettings();
await renderMemories();
await initStudy();
$("#input").focus();
