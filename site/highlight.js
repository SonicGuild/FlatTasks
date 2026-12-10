// FlatTasks highlighter. Adapted from the one in Sonic Guild's web UI: it builds DOM nodes
// (never HTML strings), uses no libraries, and does not fully parse, so an unusual construct may
// be coloured wrongly. On top of Guild's YAML and shell rules it understands whole task files:
// front matter, the markdown body, and the comment log with its `[from -> to]` moves.
//
// Every <pre><code> on the page is highlighted. The language comes from a `language-*` class
// (flattask, yaml, sh, tree, text) or is guessed from the content.

(function () {
  "use strict";

  const STATUSES = "backlog ready in_progress review qa acceptance blocked needs_human done cancelled";
  const STATUS = new RegExp(`\\b(?:${STATUSES.split(" ").join("|")})\\b`);
  const TASK_ID = String.raw`\b(?:(?:[A-Z][A-Z0-9]*-)?[A-Z][A-Z0-9]*-\d{4}|DEC-\d{4}|MSG-\d{4})\b`;
  const STRING = String.raw`"(?:\\.|[^"\\\n])*"|'(?:''|[^'\n])*'`;
  const NUMBER = String.raw`(?<![\w.-])-?\d+(?:\.\d+)?(?![\w.:-])`;
  const ENTRY = /^(### )(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)( -\s+)([^\[\]\s](?:[^\[\]]*[^\[\]\s])?)(\s+\[([^\[\]]+)\])?$/;

  // ---- building blocks

  const span = (cls, text) => {
    const s = document.createElement("span");
    s.className = cls;
    s.textContent = text;
    return s;
  };

  // Run a set of named regex rules over one string; unmatched text is passed to `rest`.
  function tokens(out, text, rules, rest) {
    const kinds = Object.keys(rules);
    const pattern = new RegExp(kinds.map((k) => `(?<${k}>${rules[k]})`).join("|"), "g");
    let last = 0;
    for (const m of text.matchAll(pattern)) {
      if (m[0] === "") { pattern.lastIndex++; continue; }
      if (m.index > last) (rest || plain)(out, text.slice(last, m.index));
      const kind = kinds.find((k) => m.groups[k] !== undefined);
      out.append(span("hl-" + kind, m[0]));
      last = m.index + m[0].length;
    }
    if (last < text.length) (rest || plain)(out, text.slice(last));
  }

  function plain(out, text) { out.append(text); }

  // ---- inline markdown: code, bold, links, task ids

  function inline(out, text) {
    tokens(out, text, {
      code: "`[^`\\n]+`",
      strong: String.raw`\*\*[^*\n]+\*\*`,
      link: String.raw`\[[^\]\n]+\]\([^)\s]+\)`,
      id: TASK_ID,
    });
  }

  // ---- YAML (front matter, milestones.yaml, guild.yaml)

  function yamlValue(out, text) {
    // Brackets and commas are punctuation only in a flow value ([a, b] or {k: v}); in a plain
    // value like "Enter saves, Escape cancels" a comma is just text.
    const flow = /^\s*[\[{]/.test(text);
    tokens(out, text, {
      comment: String.raw`(?<=^|\s)#.*$`,
      string: STRING,
      id: TASK_ID,
      word: String.raw`(?<![\w-])(?:true|false|null|yes|no|~)(?![\w-])`,
      number: NUMBER,
      punct: flow ? String.raw`[\[\]{},]` : String.raw`^\s*\[\]\s*$|^\s*\{\}\s*$`,
    });
  }

  function yamlLine(out, line) {
    let m;
    if ((m = /^(\s*)(#.*)$/.exec(line))) { out.append(m[1], span("hl-comment", m[2])); return; }
    if ((m = /^(\s*)(- )?((?:[A-Za-z_][\w.\/-]*|<[\w-]+>))(:)(.*)$/.exec(line))) {
      out.append(m[1]);
      if (m[2]) out.append(span("hl-punct", m[2]));
      out.append(span("hl-key", m[3]), span("hl-punct", m[4]));
      if (m[3] === "status" && STATUS.test(m[5])) {
        const value = m[5].trim();
        out.append(m[5].slice(0, m[5].indexOf(value)), span("hl-status hl-s-" + value, value));
        return;
      }
      yamlValue(out, m[5]);
      return;
    }
    if ((m = /^(\s*)(- )(.*)$/.exec(line))) { out.append(m[1], span("hl-punct", m[2])); yamlValue(out, m[3]); return; }
    yamlValue(out, line);
  }

  // ---- markdown body and comment log

  function entryHeading(out, m) {
    out.append(span("hl-hash", m[1]), span("hl-time", m[2]), span("hl-punct", m[3]), span("hl-author", m[4]));
    if (!m[5]) return;
    out.append(m[5].slice(0, m[5].indexOf("[")), span("hl-punct", "["));
    const move = /^(\w+)(\s*->\s*)(\w+)$/.exec(m[6]);
    if (!move) out.append(span("hl-verb", m[6]));
    else out.append(span("hl-status hl-s-" + move[1], move[1]), span("hl-punct", move[2]), span("hl-status hl-s-" + move[3], move[3]));
    out.append(span("hl-punct", "]"));
  }

  function markdownLine(out, line, state) {
    let m;
    if ((m = /^```(\w*)\s*$/.exec(line))) {
      state.fence = state.fence ? null : (m[1].toLowerCase() || "plain");
      out.append(span("hl-punct", line));
      return;
    }
    if (state.fence) {
      if (state.fence === "yaml" || state.fence === "yml") yamlLine(out, line);
      else if (state.fence === "sh" || state.fence === "bash" || state.fence === "shell") shellLine(out, line, null);
      else out.append(span("hl-codeblock", line));
      return;
    }
    if ((m = ENTRY.exec(line))) { entryHeading(out, m); return; }
    if ((m = /^(#{1,6} )(.*)$/.exec(line))) {
      out.append(span("hl-hash", m[1]));
      const h = span("hl-heading", "");
      inline(h, m[2]);
      out.append(h);
      return;
    }
    if (/^(-{3,}|\*{3,})\s*$/.test(line)) { out.append(span("hl-punct", line)); return; }
    if ((m = /^(\s*)([-*] |\d+\. )(\[[ xX]\] )?(.*)$/.exec(line))) {
      out.append(m[1], span("hl-punct", m[2]));
      if (m[3]) out.append(span(/x/i.test(m[3]) ? "hl-checked" : "hl-unchecked", m[3]));
      inline(out, m[4]);
      return;
    }
    if ((m = /^(>\s?)(.*)$/.exec(line))) { out.append(span("hl-punct", m[1])); inline(out, m[2]); return; }
    inline(out, line);
  }

  // A task file: front matter, then markdown. Also used for any markdown-looking block.
  function flattask(out, text) {
    const lines = text.split("\n");
    const state = { fence: false };
    let i = 0;
    if (lines[0] === "---") {
      const end = lines.indexOf("---", 1);
      if (end > 0) {
        out.append(span("hl-fence", "---"), "\n");
        for (i = 1; i < end; i++) { yamlLine(out, lines[i]); out.append("\n"); }
        out.append(span("hl-fence", "---"));
        i = end + 1;
        if (i < lines.length) out.append("\n");
      }
    }
    for (; i < lines.length; i++) {
      markdownLine(out, lines[i], state);
      if (i < lines.length - 1) out.append("\n");
    }
  }

  function yaml(out, text) {
    text.split("\n").forEach((line, i, all) => { yamlLine(out, line); if (i < all.length - 1) out.append("\n"); });
  }

  // ---- shell, with heredocs shown as markdown

  // `open` is the quote character of a string still open from an earlier line, or null.
  // Returns the quote still open at the end of this line.
  function shellLine(out, line, open) {
    if (open) {
      const close = line.indexOf(open);
      if (close < 0) { out.append(span("hl-string", line)); return open; }
      out.append(span("hl-string", line.slice(0, close + 1)));
      line = line.slice(close + 1);
    } else {
      const m = /^(\s*)(\$ )?([A-Za-z][\w.\/-]*)(.*)$/.exec(line);
      const words = /^(?:if|then|else|fi|for|do|done|cd|export|set)$/;
      if (/^\s*#/.test(line)) { out.append(span("hl-comment", line)); return null; }
      if (m && !words.test(m[3])) {
        out.append(m[1]);
        if (m[2]) out.append(span("hl-prompt", m[2]));
        out.append(span("hl-command", m[3]));
        line = m[4];
      }
    }
    // A quote that opens and does not close on this line runs on to the next.
    let unclosed = null;
    const tail = /(?:^|\s)(["'])((?:\\.|(?!\1)[^\\])*)$/.exec(line);
    if (tail) {
      unclosed = tail[1];
      const at = tail.index + tail[0].indexOf(tail[1]);
      shellTokens(out, line.slice(0, at));
      out.append(span("hl-string", line.slice(at)));
      return unclosed;
    }
    shellTokens(out, line);
    return null;
  }

  function shellTokens(out, text) {
    tokens(out, text, {
      comment: String.raw`(?<=\s)#.*$`,
      string: STRING,
      flag: String.raw`(?<=\s)--?[A-Za-z][\w-]*`,
      id: TASK_ID,
      punct: String.raw`&&|\|\||<<-?|[|<>;\\]`,
      variable: String.raw`\$[A-Za-z_]\w*|\$\{[^}]+\}`,
    });
  }

  function shell(out, text) {
    const lines = text.split("\n");
    const prompted = lines.some((l) => /^\$ /.test(l));
    const state = { fence: false };
    let heredoc = null, open = null;
    lines.forEach((line, i) => {
      if (heredoc && line.trim() === heredoc) { out.append(span("hl-punct", line)); heredoc = null; }
      else if (heredoc) markdownLine(out, line, state);
      else if (prompted && !/^\$ /.test(line) && !open) out.append(span("hl-output", line));  // command output
      else {
        open = shellLine(out, line, open);
        const h = !open && /<<-?\s*'?"?(\w+)'?"?/.exec(line);
        if (h) heredoc = h[1];
      }
      if (i < lines.length - 1) out.append("\n");
    });
  }

  // ---- folder trees

  function tree(out, text) {
    text.split("\n").forEach((line, i, all) => {
      const m = /^([│├└─\s]*)(\S+?)(\s{2,}.*)?$/.exec(line);
      if (!m) out.append(line);
      else {
        out.append(span("hl-punct", m[1]), span(m[2].endsWith("/") ? "hl-folder" : "hl-file", m[2]));
        if (m[3]) out.append(span("hl-comment", m[3]));
      }
      if (i < all.length - 1) out.append("\n");
    });
  }

  const LANGUAGES = { flattask, markdown: flattask, md: flattask, yaml, yml: yaml, sh: shell, shell, tree,
    text: (out, t) => out.append(t) };

  function guess(text) {
    const first = text.split("\n").find((l) => l.trim()) || "";
    if (/[├└│]/.test(text)) return "tree";
    if (first === "---" || /^#{1,6} /.test(first)) return "flattask";
    if (/^(\$ )?(ft|git|grep|uv|npx|tools\/|guild|python3?|cat|node)\b/.test(first)) return "sh";
    if (/^(- \{|[A-Za-z_][\w-]*:(\s|$))/.test(first)) return "yaml";
    return "text";
  }

  function highlight(text, language) {
    const out = document.createDocumentFragment();
    (LANGUAGES[language || guess(text)] || LANGUAGES.text)(out, text);
    return out;
  }

  function highlightAll(root) {
    for (const code of (root || document).querySelectorAll("pre > code")) {
      if (code.dataset.highlighted) continue;
      const named = /\blanguage-(\w+)/.exec(code.className);
      const text = code.textContent;
      code.replaceChildren(highlight(text, named && named[1]));
      code.dataset.highlighted = "yes";
    }
  }

  window.FlatHighlight = { highlight, highlightAll };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => highlightAll());
  else highlightAll();
})();
