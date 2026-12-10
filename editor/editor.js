// The playground editor: CodeMirror 6 with YAML front matter over markdown, as in a task file.
// Adapted from Sonic Guild's editor/codemirror.js. `npm run build` bundles it into
// site/editor.js (window.FlatEditor), which is checked in.
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { markdown } from "@codemirror/lang-markdown";
import { yamlFrontmatter, yamlLanguage } from "@codemirror/lang-yaml";
import { bracketMatching, HighlightStyle, indentOnInput, syntaxHighlighting } from "@codemirror/language";
import { highlightSelectionMatches, search, searchKeymap } from "@codemirror/search";
import { EditorState } from "@codemirror/state";
import {
  Decoration, drawSelection, EditorView, highlightActiveLine, highlightActiveLineGutter, highlightSpecialChars,
  keymap, lineNumbers, MatchDecorator, ViewPlugin,
} from "@codemirror/view";
import { tags } from "@lezer/highlight";

// Colours come from CSS variables on the page (--ed-*), so the page decides light or dark.
const theme = EditorView.theme({
  "&": { height: "100%", color: "var(--ed-fg)", backgroundColor: "var(--ed-bg)", fontSize: "13.5px" },
  "&.cm-focused": { outline: "none" },
  ".cm-scroller": { fontFamily: "var(--mono)", lineHeight: "1.65", overflow: "auto" },
  ".cm-content": { caretColor: "var(--ed-fg)", padding: "14px 0" },
  ".cm-line": { padding: "0 18px 0 10px" },
  ".cm-cursor, .cm-dropCursor": { borderLeftColor: "var(--ed-fg)", borderLeftWidth: "2px" },
  "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection":
    { backgroundColor: "var(--ed-selection)" },
  ".cm-gutters": { backgroundColor: "var(--ed-bg)", color: "var(--ed-gutter)", border: "none", paddingLeft: "6px" },
  ".cm-activeLine": { backgroundColor: "var(--ed-active)" },
  ".cm-activeLineGutter": { backgroundColor: "transparent", color: "var(--ed-fg)" },
  ".cm-selectionMatch": { backgroundColor: "var(--ed-match)" },
  ".cm-panels": { backgroundColor: "var(--ed-panel)", color: "var(--ed-fg)", borderColor: "var(--ed-border)" },
  ".cm-panels input, .cm-panels button": { font: "inherit" },
});

const colors = HighlightStyle.define([
  // markdown
  { tag: tags.heading, fontWeight: "700", color: "var(--ed-heading)" },
  { tag: tags.strong, fontWeight: "700" },
  { tag: tags.emphasis, fontStyle: "italic" },
  { tag: tags.strikethrough, textDecoration: "line-through" },
  { tag: [tags.link, tags.url], color: "var(--ed-link)" },
  { tag: tags.monospace, color: "var(--ed-code)" },
  { tag: tags.quote, color: "var(--ed-muted)", fontStyle: "italic" },
  { tag: [tags.processingInstruction, tags.contentSeparator], color: "var(--ed-punct)" },
  { tag: tags.list, color: "var(--ed-punct)" },
  // yaml front matter
  { tag: [tags.propertyName, tags.definition(tags.propertyName)], color: "var(--ed-key)" },
  { tag: [tags.string, tags.special(tags.string)], color: "var(--ed-string)" },
  { tag: [tags.number, tags.integer, tags.float], color: "var(--ed-number)" },
  { tag: [tags.bool, tags.null, tags.atom, tags.keyword], color: "var(--ed-atom)" },
  { tag: [tags.meta, tags.separator, tags.punctuation, tags.squareBracket, tags.brace], color: "var(--ed-punct)" },
  { tag: tags.comment, color: "var(--ed-muted)", fontStyle: "italic" },
]);

// FlatTasks specifics on top of the grammar: task ids, and the `[from -> to]` of a move.
const STATUS = "backlog|ready|in_progress|review|qa|acceptance|blocked|needs_human|done|cancelled";
const marks = new MatchDecorator({
  regexp: new RegExp(String.raw`\b(?:(?:[A-Z][A-Z0-9]*-)?[A-Z][A-Z0-9]*-\d{4})\b|\b(?:${STATUS})(?=\s*->|\])|(?<=status: )(?:${STATUS})\b|^### \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ|(?<=^\s*(?:- )?[\w-]+: )(?:true|false|null|-?\d+(?:\.\d+)?)$`, "g"),
  decoration: (m) => {
    if (/^###/.test(m[0])) return Decoration.mark({ class: "cm-ft-time" });
    if (/-\d{4}$/.test(m[0])) return Decoration.mark({ class: "cm-ft-id" });
    if (/^(?:true|false|null)$/.test(m[0])) return Decoration.mark({ class: "cm-ft-atom" });
    if (/^-?\d/.test(m[0])) return Decoration.mark({ class: "cm-ft-num" });
    return Decoration.mark({ class: `cm-ft-status cm-ft-s-${m[0]}` });
  },
});
const flatTasks = ViewPlugin.fromClass(class {
  constructor(view) { this.decorations = marks.createDeco(view); }
  update(update) { this.decorations = marks.updateDeco(update, this.decorations); }
}, { decorations: (v) => v.decorations });

export function create(parent, { text = "", label = "Task file", onChange } = {}) {
  const view = new EditorView({
    parent,
    state: EditorState.create({
      doc: text,
      extensions: [
        lineNumbers(), highlightActiveLineGutter(), highlightActiveLine(), highlightSpecialChars(), history(),
        drawSelection(), indentOnInput(), bracketMatching(), highlightSelectionMatches(), search({ top: true }),
        keymap.of([...defaultKeymap, ...historyKeymap, ...searchKeymap, indentWithTab]),
        yamlFrontmatter({ content: markdown({ codeLanguages: (info) => /^ya?ml$/i.test(info.trim()) ? yamlLanguage : null }) }),
        syntaxHighlighting(colors), flatTasks, theme, EditorView.lineWrapping,
        EditorState.tabSize.of(2),
        EditorView.contentAttributes.of({ "aria-label": label, spellcheck: "false", autocapitalize: "off" }),
        EditorView.updateListener.of((u) => { if (u.docChanged) onChange?.(u.state.doc.toString()); }),
      ],
    }),
  });
  return {
    text: () => view.state.doc.toString(),
    set: (value) => view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: value } }),
    focus: () => view.focus(),
  };
}
