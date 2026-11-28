// Saving a rule from a memory card (effects.js).

import { del, post } from "./api.js";
import { lowerFirst, quote, toast } from "./dom.js";
import { offerRedo } from "./chat.js";
import { renderMemories } from "./memories.js";
import { state } from "./state.js";

/** Save a rule on the memory and offer Undo. Like an edit in Memory List, it applies from the next answer ("Answer again
 * with your changes"); only "Not for this answer" changes the answer on screen, in both interfaces (Nov 28). */
export async function saveRule(turn, effect, text) {
  const memoryId = effect.memory_id;
  const had = state.memories.find(m => m.id === memoryId)?.rules?.some(r => r.text.toLowerCase() === text.toLowerCase());
  if (had) return toast(`That rule is already saved.`);  // Undo here would delete the earlier rule
  await post(`/api/memories/${memoryId}/rules`, { text });
  await renderMemories();
  offerRedo();
  toast(`Rule saved. From the next answer, I won't use ${quote(effect.memory_text)} for ${lowerFirst(text)}.`, async () => {
    const memory = state.memories.find(m => m.id === memoryId);
    const rule = memory?.rules?.find(r => r.text === text);
    if (rule) {
      await del(`/api/memories/${memoryId}/rules/${rule.id}`);
      renderMemories();
    }
  });
}
