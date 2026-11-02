// State shared by the modules.

export const VERSION_NAMES = { hidden: "Version 1", used: "Version 2", changed: "Version 3" };

export const state = {
  settings: {},       // mode, model, model_picker, models, ...
  mode: "changed",    // how memory shows under answers: hidden, used or changed
  memories: [],       // the memory list in the sidebar
  busy: false,        // an answer is being written
  // Set by the study flow:
  studyTitle: "",     // "Assistant A" or "Assistant B" by position, so participants never see interface names
  requestId: null,    // the study request the next message belongs to
  studyLock: false,   // the composer is locked until the participant moves on
  onTurnStart: null,  // called with the turn when its answer starts
  onTurnDone: null,   // called with the turn once its answer and memory details are shown
};
