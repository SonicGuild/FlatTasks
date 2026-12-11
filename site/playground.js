// FlatTasks playground: reads a task file in the browser and renders it the way Sonic Guild does.
// Handles the YAML that FlatTasks writers produce (scalars, flow and block lists, lists of
// maps, one level of nesting). It is a teaching aid; tools/validate.py is the full check.

(function () {
  "use strict";

  const STATUSES = ["backlog", "ready", "in_progress", "review", "qa", "acceptance",
    "blocked", "needs_human", "done", "cancelled"];
  const REQUIRED = ["id", "title", "team", "type", "status", "owner", "priority",
    "complexity", "depends_on", "attempts", "created_by", "created"];
  const MARK = "\n---\n\n## Comments\n";
  const TS = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
  const ENTRY = /^### (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z) -\s+([^\[\]\s](?:[^\[\]]*[^\[\]\s])?)(?:\s+\[([^\[\]]+)\])?$/;
  const MOVE = /^(\w+)\s*->\s*(\w+)$/;

  // ---- a small YAML reader, enough for front matter

  function stripYamlComment(line) {
    let inS = false, inD = false;
    for (let i = 0; i < line.length; i++) {
      const c = line[i];
      if (inS) {
        if (c === "'" && line[i + 1] === "'") { i++; continue; }
        if (c === "'") inS = false;
      } else if (inD) {
        if (c === "\\") { i++; continue; }
        if (c === '"') inD = false;
      } else if (c === "'") inS = true;
      else if (c === '"') inD = true;
      else if (c === "#" && (i === 0 || /\s/.test(line[i - 1]))) return line.slice(0, i).trimEnd();
    }
    return line;
  }

  function scalar(raw) {
    const s = raw.trim();
    if (s === "" || s === "~" || s === "null") return null;
    if (s === "true") return true;
    if (s === "false") return false;
    if (/^-?\d+$/.test(s)) return parseInt(s, 10);
    if (/^-?\d+\.\d+$/.test(s)) return parseFloat(s);
    if (s.startsWith("'") && s.endsWith("'")) return s.slice(1, -1).replace(/''/g, "'");
    if (s.startsWith('"') && s.endsWith('"')) return JSON.parse(s);
    if (s.startsWith("[") && s.endsWith("]")) {
      const inner = s.slice(1, -1).trim();
      return inner ? splitFlow(inner).map(scalar) : [];
    }
    if (s.startsWith("{") && s.endsWith("}")) {
      const out = {};
      const inner = s.slice(1, -1).trim();
      if (inner) {
        for (const part of splitFlow(inner)) {
          const at = part.indexOf(":");
          if (at < 0) throw new Error(`cannot read "${part}" in ${s}`);
          const fk = part.slice(0, at).trim();
          if (Object.prototype.hasOwnProperty.call(out, fk)) throw new Error(`duplicate YAML key "${fk}"`);
          out[fk] = scalar(part.slice(at + 1));
        }
      }
      return out;
    }
    return s;
  }

  function splitFlow(text) {
    const parts = [];
    let depth = 0, quote = null, start = 0;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quote) { if (c === quote) quote = null; continue; }
      if (c === "'" || c === '"') quote = c;
      else if (c === "[" || c === "{") depth++;
      else if (c === "]" || c === "}") depth--;
      else if (c === "," && depth === 0) { parts.push(text.slice(start, i)); start = i + 1; }
    }
    parts.push(text.slice(start));
    return parts.map((p) => p.trim()).filter((p) => p !== "");
  }

  function readYaml(text) {
    const lines = text.split("\n").map(stripYamlComment).filter((l) => l.trim() !== "");
    const out = {};
    let i = 0;
    const indent = (l) => l.length - l.trimStart().length;
    while (i < lines.length) {
      const line = lines[i];
      const m = /^([A-Za-z_][\w-]*):(?:\s+(.*))?$/.exec(line);
      if (!m || indent(line) !== 0) throw new Error(`cannot read line: ${line}`);
      const key = m[1];
      if (Object.prototype.hasOwnProperty.call(out, key)) throw new Error(`duplicate YAML key "${key}"`);
      i++;
      if (m[2] !== undefined && m[2].trim() !== "") { out[key] = scalar(m[2]); continue; }
      const block = [];
      while (i < lines.length && (indent(lines[i]) > 0 || lines[i].startsWith("- "))) block.push(lines[i++]);
      if (!block.length) { out[key] = null; continue; }
      if (block[0].trimStart().startsWith("- ")) {
        const items = [];
        const base = indent(block[0]);
        for (const b of block) {
          const t = b.trimStart();
          if (indent(b) === base && t.startsWith("- ")) {
            const body = t.slice(2);
            const kv = /^([A-Za-z_][\w-]*):\s+(.*)$/.exec(body);
            items.push(kv ? { [kv[1]]: scalar(kv[2]) } : scalar(body));
          } else {
            const kv = /^([A-Za-z_][\w-]*):\s+(.*)$/.exec(t);
            const last = items[items.length - 1];
            if (!kv || typeof last !== "object" || last === null) throw new Error(`cannot read line: ${b}`);
            if (Object.prototype.hasOwnProperty.call(last, kv[1])) throw new Error(`duplicate YAML key "${kv[1]}"`);
            last[kv[1]] = scalar(kv[2]);
          }
        }
        out[key] = items;
      } else {
        const map = {};
        for (const b of block) {
          const kv = /^([A-Za-z_][\w-]*):(?:\s+(.*))?$/.exec(b.trim());
          if (!kv) throw new Error(`cannot read line: ${b}`);
          if (Object.prototype.hasOwnProperty.call(map, kv[1])) throw new Error(`duplicate YAML key "${kv[1]}"`);
          map[kv[1]] = scalar(kv[2] || "");
        }
        out[key] = map;
      }
    }
    return out;
  }

  // ---- reading a task file

  function read(text) {
    text = text.replace(/\r\n/g, "\n");
    const problems = [];
    if (!text.startsWith("---\n") || text.indexOf("\n---\n", 3) < 0) {
      return { problems: ["The file must start with a '---' line, then YAML front matter, then another '---' line."] };
    }
    const end = text.indexOf("\n---\n", 3);
    let meta;
    try { meta = readYaml(text.slice(4, end)); } catch (e) {
      return { problems: [`Front matter: ${e.message}`] };
    }
    const rest = text.slice(end + 5);
    const at = rest.indexOf(MARK);
    if (at < 0) problems.push("No comment log: the file should end with a '---' line and '## Comments', even before anything has happened.");
    const body = (at < 0 ? rest : rest.slice(0, at)).trim();
    const log = at < 0 ? "" : rest.slice(at + MARK.length);

    const entries = [];
    let current = null, last = "";
    for (const line of log.split("\n")) {
      if (/^### \d{4}-/.test(line)) {
        if (/[^\x00-\x7F]/.test(line)) {
          problems.push(`Comment heading must use only ASCII characters ("-" and "->"): ${line}`);
          continue;
        }
        const m = ENTRY.exec(line);
        if (!m) {
          problems.push(`Comment heading is not "### <timestamp> - <author>" or "### <timestamp> - <author> [<prev_state> -> <new_state>]": ${line}`);
          continue;
        }
        if (m[1] < last) problems.push(`The entry at ${m[1]} is earlier than the one before it: the log is in time order.`);
        last = m[1];
        const kind = (m[3] || "").trim();
        if (kind) {
          const mv = MOVE.exec(kind);
          if (!mv) problems.push(`Square brackets in a comment heading are only for "[<prev_state> -> <new_state>]"; omit them when there is no transition: ${line}`);
          else if (mv[1] === mv[2]) problems.push(`Transition "[${kind}]" has identical states; omit square brackets when status does not change.`);
        }
        current = { when: m[1], author: m[2], kind, data: null, rawLines: [], text: "" };
        entries.push(current);
      } else if (current) {
        current.rawLines.push(line);
      }
    }
    for (const e of entries) {
      const lines = e.rawLines;
      let idx = 0;
      while (idx < lines.length && !lines[idx].trim()) idx++;
      if (idx < lines.length && /^```ya?ml\s*$/i.test(lines[idx])) {
        let endIdx = -1;
        for (let j = idx + 1; j < lines.length; j++) {
          if (lines[j].trim() === "```") { endIdx = j; break; }
        }
        if (endIdx < 0) {
          problems.push(`Unclosed \`\`\`yaml block under the comment heading at ${e.when}.`);
          e.text = lines.slice(idx).join("\n").trim();
        } else {
          try {
            e.data = readYaml(lines.slice(idx + 1, endIdx).join("\n"));
          } catch (err) {
            problems.push(`Comment YAML block at ${e.when}: ${err.message}`);
          }
          e.text = lines.slice(endIdx + 1).join("\n").trim();
        }
      } else {
        e.text = lines.join("\n").trim();
      }
      delete e.rawLines;
    }

    check(meta, body, entries, problems);
    return { meta, body, entries, problems };
  }

  function check(meta, body, entries, problems) {
    for (const key of REQUIRED) if (!(key in meta)) problems.push(`Missing required field \`${key}\`.`);
    const id = meta.id;
    if (id !== undefined && !/^(?:[A-Z][A-Z0-9]*-)?[A-Z][A-Z0-9]*-\d{4}$/.test(String(id))) problems.push(`\`id\` should look like ENG-0007 (or WEB-ENG-0007 in a project), not ${id}.`);
    if ("status" in meta && !STATUSES.includes(meta.status)) problems.push(`\`status\` ${meta.status} is not one of: ${STATUSES.join(", ")}.`);
    if ("priority" in meta && ![1, 2, 3, 4].includes(meta.priority)) problems.push("`priority` is 1 (first) to 4 (last).");
    if ("complexity" in meta && !["low", "medium", "high"].includes(meta.complexity)) problems.push("`complexity` is low, medium or high.");
    for (const key of ["created", "updated"]) {
      if (key in meta && !TS.test(String(meta[key]))) problems.push(`\`${key}\` should be a quoted UTC timestamp like '2026-12-03T19:49:58Z'.`);
    }
    for (const key of ["depends_on", "spec_refs", "touches", "tags", "skip_gates"]) {
      if (key in meta && !Array.isArray(meta[key])) problems.push(`\`${key}\` must be a list${typeof meta[key] === "string" && meta[key].includes(",") ? " (one item per line, not a comma-separated string)" : ""}.`);
    }
    if (Array.isArray(meta.skip_gates) && meta.skip_gates.some((g) => !["review", "qa", "acceptance"].includes(g))) {
      problems.push("`skip_gates` entries must be review, qa or acceptance.");
    }
    if (Array.isArray(meta.depends_on) && id && meta.depends_on.includes(id)) problems.push("A task cannot depend on itself.");
    const criteria = Array.isArray(meta.criteria) ? meta.criteria : [];
    if (meta.criteria !== undefined && !Array.isArray(meta.criteria)) problems.push("`criteria` must be a list of {text, done}.");
    criteria.forEach((c, n) => {
      if (typeof c !== "object" || c === null || typeof c.text !== "string" || typeof c.done !== "boolean") problems.push(`Criterion ${n + 1} should be {text: ..., done: true|false}.`);
    });
    if (meta.status === "done" && criteria.some((c) => c && c.done === false)) problems.push("The task is done but has unchecked criteria. A task cannot reach done until every criterion is checked.");
    if (meta.status === "needs_human" && !meta.blocked_on) problems.push("A needs_human task names the decision it waits on in `blocked_on`.");
    let inFence = false;
    for (const bLine of body.split("\n")) {
      if (bLine.trim().startsWith("```")) inFence = !inFence;
      else if (!inFence && /^#\s+\S/.test(bLine)) {
        problems.push("The body must not contain a `# ...` H1 heading: the single title lives in YAML front matter (`title`).");
        break;
      }
    }

    let expected = null;
    for (const e of entries) {
      const m = MOVE.exec(e.kind);
      if (m && m[1] !== m[2]) {
        if (!STATUSES.includes(m[1]) || !STATUSES.includes(m[2])) problems.push(`Unknown status in "[${e.kind}]".`);
        expected = m[2];
      }
      const hasData = e.data && Object.keys(e.data).length > 0;
      const isClaim = Boolean(m && m[1] === "ready" && m[2] === "in_progress");
      if (!e.text && !hasData && !isClaim) problems.push(`The entry at ${e.when} has no text or YAML block. Every entry says something a later reader needs.`);
    }
    if (expected && meta.status !== expected) {
      problems.push(`\`status\` is ${meta.status}, but the last move in the log went to ${expected}. Status is set by recording an outcome (or set \`enforce_status_transitions: false\` in \`tasks/config.yaml\` to relax this rule).`);
    } else if (!expected && STATUSES.includes(meta.status) && meta.status !== "backlog" && meta.status !== "ready") {
      problems.push(`\`status\` is ${meta.status}, but the comment log has no status transitions (expected history starting with \`[ready -> in_progress]\`).`);
    }
  }

  // ---- showing it: render.js draws the ticket in the chosen theme

  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  function renderProblems(problems, into) {
    into.replaceChildren();
    if (!problems.length) { into.append(el("p", "ok", "Reads cleanly. No problems found.")); return; }
    const list = el("ul", "problems");
    for (const p of problems) {
      const li = el("li");
      p.split(/(`[^`]+`)/).forEach((part) => li.append(/^`.*`$/.test(part) ? el("code", "", part.slice(1, -1)) : part));
      list.append(li);
    }
    into.append(list);
  }

  // ---- examples

  const EXAMPLES = {
    done: `---
id: ENG-0001
title: Store notes in SQLite
team: engineering
type: code
status: done
owner: engineer
priority: 1
complexity: medium
milestone: 1
depends_on: []
spec_refs:
- specs/requirements/notes.md#REQ-NOTE-001
touches:
- src/storage
- src/db/migrations
attempts: 0
created_by: guildmaster (codex/gpt-6.2-sol)
created: '2026-12-01T12:38:20Z'
criteria:
- text: Notes are stored in a SQLite file and survive a restart
  done: true
- text: The schema is created by a numbered migration
  done: true
checks:
- name: unit
  ok: true
  seconds: 11.4
updated: '2026-12-02T10:40:33Z'
---

## Description
Persist notes on the device (REQ-NOTE-001).

---

## Comments

### 2026-12-02T09:12:04Z - engineer (claude/claude-sonnet-5-5) [ready -> in_progress]

### 2026-12-02T09:50:12Z - engineer (claude/claude-sonnet-5-5) [in_progress -> review]

Added src/db/migrations/0001-notes.sql and src/storage/notes.ts. Ran npm test.

### 2026-12-02T09:50:31Z - coordinator
\`\`\`yaml
checks:
  typecheck: pass (6.1s)
  unit: pass (11.4s)
\`\`\`

All checks passed.

### 2026-12-02T10:15:47Z - code-reviewer (agy/gemini-4-carbon) [review -> acceptance]

Matches the criteria. Fixed one nit myself: list() sorted by created, not updated.

### 2026-12-02T10:40:33Z - acceptance (claude/claude-opus-5-5) [acceptance -> done]

Created two notes in a fresh folder, restarted, both listed newest first.
`,
    rejected: `---
id: ENG-0008
title: Rename a note from the list
team: engineering
type: code
status: ready
owner: engineer
priority: 2
complexity: medium
depends_on:
- ENG-0001
touches:
- src/ui/note-list
attempts: 1
created_by: guildmaster (codex/gpt-6.2-sol)
created: '2026-12-08T17:00:00Z'
criteria:
- text: Double-clicking a title makes it editable; Enter saves, Escape cancels
  done: true
- text: An empty title is refused with a message, and the old title is kept
  done: false
rejections: 1
updated: '2026-12-08T18:20:31Z'
---

## Description
Let a person rename a note in place from the note list.

---

## Comments

### 2026-12-08T17:30:10Z - engineer (claude/claude-sonnet-5-5) [ready -> in_progress]

### 2026-12-08T18:02:55Z - engineer (claude/claude-sonnet-5-5) [in_progress -> review]

Added rename.ts and wired it into NoteList. Ran npm test.

### 2026-12-08T18:20:31Z - code-reviewer (agy/gemini-4-carbon) [review -> ready]

1. A title of only spaces is accepted (rename.ts:31). Criterion 2 says empty titles are refused.
2. Escape leaves the input focused (rename.ts:48). Blur on Escape.
`,
    broken: `---
id: ENG-12
title: Fix the thing
team: engineering
type: code
status: done
owner: engineer
priority: 7
complexity: medium
depends_on: []
touches: src/a, src/b
attempts: 0
created_by: human
created: 2026-12-10
criteria:
- text: The thing is fixed
  done: false
---

# Fix the thing

Fixed it.

---

## Comments

### 2026-12-08T17:30:10Z - engineer (claude/claude-sonnet-5-5) [ready -> in_progress]

### 2026-12-08T18:02:55Z - engineer (claude/claude-sonnet-5-5) [in_progress -> review]

Done.
`,
  };

  window.FlatPlayground = { read, EXAMPLES };
  if (typeof document === "undefined" || !document.getElementById("input")) return;

  // ---- wiring

  const input = document.getElementById("input");
  const ticket = document.getElementById("ticket");
  const problems = document.getElementById("problems");
  // CodeMirror when its bundle loaded; otherwise the plain textarea it replaces still works.
  let editor;
  const changed = () => run();
  if (window.FlatEditor) {
    input.remove();
    editor = window.FlatEditor.create(document.getElementById("editor"), { label: "Task file", onChange: changed });
  } else {
    input.addEventListener("input", changed);
    editor = { text: () => input.value, set: (v) => { input.value = v; run(); } };
  }
  // The theme changes only the rendered ticket. Always defaults to light mode unless ?mode=dark
  // is explicitly in the URL.
  try { localStorage.removeItem("ft-theme"); } catch { /* private mode */ }
  const params = new URLSearchParams(location.search);
  const themes = window.TicketRender.themes;
  let theme = themes.includes(params.get("theme")) ? params.get("theme") : "guild";
  let mode = params.get("mode") === "dark" ? "dark" : "light";
  let last = null;

  const draw = () => { if (last) window.TicketRender.render(last, ticket, theme, mode); };
  const showPicker = () => {
    document.querySelectorAll("[data-theme]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.theme === theme)));
    document.querySelectorAll("[data-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === mode)));
  };
  const choose = (next) => {
    ({ theme = theme, mode = mode } = next);
    const url = new URL(location.href);
    if (theme === "guild") url.searchParams.delete("theme"); else url.searchParams.set("theme", theme);
    if (mode === "light") url.searchParams.delete("mode"); else url.searchParams.set("mode", mode);
    history.replaceState(null, "", url);
    showPicker();
    draw();
  };
  document.querySelectorAll("[data-theme]").forEach((b) => b.addEventListener("click", () => choose({ theme: b.dataset.theme })));
  document.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => choose({ mode: b.dataset.mode })));
  showPicker();

  const run = () => {
    last = read(editor.text());
    draw();
    renderProblems(last.problems, problems);
  };
  document.querySelectorAll("[data-example]").forEach((b) => {
    b.addEventListener("click", () => editor.set(EXAMPLES[b.dataset.example]));
  });
  // ?example=rejected (or broken) opens that example, so it can be linked to.
  const wanted = new URLSearchParams(location.search).get("example");
  editor.set(EXAMPLES[wanted] || EXAMPLES.done);
  run();
})();
