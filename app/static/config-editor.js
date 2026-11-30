/* Simple Site Rip - JSON editor for the settings (CodeMirror 6, loaded from the local bundle).
   If it can't load, the plain text box keeps working. */
import { EditorView, basicSetup, json, jsonParseLinter, linter, lintGutter,
         HighlightStyle, syntaxHighlighting, tags } from "cm";

const box = document.getElementById("config_text");
const host = document.getElementById("configEditor");
const status = document.getElementById("configJsonStatus");
const pos = document.getElementById("configCursorPos");
const dark = document.documentElement.getAttribute("data-theme") !== "light";

// Colours that follow the app theme
const theme = EditorView.theme({
  "&": { height: "60vh", fontSize: "0.92rem", backgroundColor: "var(--bg-secondary)", color: "var(--text-primary)",
         border: "1px solid var(--border-input)", borderRadius: "10px" },
  ".cm-scroller": { fontFamily: "ui-monospace, Consolas, monospace" },
  ".cm-content": { caretColor: "var(--focus-color)" },
  ".cm-gutters": { backgroundColor: "var(--bg-tertiary)", color: "var(--text-muted)", border: "none",
                   borderRight: "1px solid var(--border-input)", borderRadius: "10px 0 0 10px" },
  ".cm-activeLine": { backgroundColor: dark ? "rgba(255,255,255,0.04)" : "rgba(0,0,0,0.04)" },
  ".cm-activeLineGutter": { backgroundColor: dark ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.06)", color: "var(--text-primary)" },
  "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection": { backgroundColor: "rgba(249,115,22,0.28) !important" },
  ".cm-cursor": { borderLeftColor: "var(--focus-color)" },
  ".cm-matchingBracket": { backgroundColor: "rgba(249,115,22,0.25)", outline: "none" },
}, { dark });

const colours = HighlightStyle.define(dark ? [
  { tag: tags.propertyName, color: "#7cc4ff" },
  { tag: tags.string, color: "#a5e3a1" },
  { tag: tags.number, color: "#f7b267" },
  { tag: [tags.bool, tags.null], color: "#d6a2ff" },
  { tag: tags.punctuation, color: "#9aa4b2" },
] : [
  { tag: tags.propertyName, color: "#0550ae" },
  { tag: tags.string, color: "#116329" },
  { tag: tags.number, color: "#953800" },
  { tag: [tags.bool, tags.null], color: "#8250df" },
  { tag: tags.punctuation, color: "#57606a" },
]);

function check(text) {
  try { JSON.parse(text); status.textContent = "Valid JSON."; status.className = "text-success"; }
  catch (e) { status.textContent = "Not valid JSON yet: " + e.message; status.className = "text-danger"; }
}

const view = new EditorView({
  doc: box.value,
  parent: host,
  extensions: [
    basicSetup, json(), linter(jsonParseLinter()), lintGutter(), theme, syntaxHighlighting(colours),
    EditorView.updateListener.of((u) => {
      if (u.docChanged) { box.value = u.state.doc.toString(); check(box.value); }
      const line = u.state.doc.lineAt(u.state.selection.main.head);
      pos.textContent = `Ln ${line.number}, Col ${u.state.selection.main.head - line.from + 1}`;
    }),
  ],
});
host.hidden = false;
box.hidden = true;
check(box.value);
box.form.addEventListener("submit", () => { box.value = view.state.doc.toString(); });

const errLine = parseInt(box.dataset.errorLine || "", 10);
if (errLine > 0 && errLine <= view.state.doc.lines) {
  view.dispatch({ selection: { anchor: view.state.doc.line(errLine).from }, scrollIntoView: true });
  view.focus();
}
