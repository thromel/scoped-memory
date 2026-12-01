// Small DOM helpers, icons, the undo toast and screen-reader announcements.

// Lucide icons (ISC licence), inlined
const ICONS = {
  panel: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 3v18"/>',
  pen: '<path d="M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.375 2.625a1 1 0 0 1 3 3l-9.013 9.014a2 2 0 0 1-.853.505l-2.873.84a.5.5 0 0 1-.62-.62l.84-2.873a2 2 0 0 1 .506-.852z"/>',
  plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
  settings: '<path d="M20 7h-9"/><path d="M14 17H5"/><circle cx="17" cy="17" r="3"/><circle cx="7" cy="7" r="3"/>',
  up: '<path d="m5 12 7-7 7 7"/><path d="M12 19V5"/>',
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  edit: '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/><path d="m15 5 4 4"/>',
  trash: '<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>',
  copy: '<rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  memory: '<path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"/>',
  chev: '<path d="m6 9 6 6 6-6"/>',
};

export const $ = selector => document.querySelector(selector);

/** Create an element: el("button", { className: "primary", onclick }, "Save"). */
export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

export function svg(name) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  node.setAttribute("viewBox", "0 0 24 24");
  node.setAttribute("aria-hidden", "true");
  node.innerHTML = ICONS[name];  // constant markup above, never user text
  return node;
}

/** An icon-only button with an accessible name and tooltip. */
export function iconButton(name, label) {
  const button = el("button", { className: "icon ghost", title: label }, svg(name));
  button.setAttribute("aria-label", label);
  return button;
}

/** Put the icon named in data-icon at the start of each element. */
export function applyIcons(root = document) {
  root.querySelectorAll("[data-icon]").forEach(node => node.prepend(svg(node.dataset.icon)));
}

/** A memory in quotes, without its final full stop. */
export const quote = text => `"${text.replace(/\.$/, "")}"`;

/** "Date nights with Sam" -> "date nights with Sam". */
export const lowerFirst = text => text.charAt(0).toLowerCase() + text.slice(1);

export const announce = text => { $("#announce").textContent = text; };

let toastTimer;
/** A message at the bottom for 10 seconds, with Undo when undo is given. */
export function toast(text, undo) {
  clearTimeout(toastTimer);
  $("#toast-text").textContent = text;
  announce(text);  // #toast enters the page already filled, which most screen readers don't read
  $("#toast").hidden = false;
  $("#toast-undo").hidden = !undo;
  const before = document.activeElement;
  $("#toast-undo").onclick = async () => {
    $("#toast").hidden = true;  // hides the focused Undo button, so focus goes back to where it was
    await undo();
    const back = before?.isConnected && before !== document.body ? before
      : document.querySelector("#sidebar:not([hidden]) #show-add") || $("#input");
    back.focus();
  };
  toastTimer = setTimeout(() => { $("#toast").hidden = true; }, 10000);
}
