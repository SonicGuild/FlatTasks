// FlatTasks ticket renderer for the playground: one task file, shown the way four different
// trackers would show it. Each theme has its own layout, not just its own colours:
//
//   guild   Sonic Guild's web UI: a card of facts, the description, then the comment log
//   trac    Trac's ticket page: the yellow ticket box, a properties table, Change History
//   linear  Linear's issue view: title and description, an activity feed, a properties sidebar
//   github  GitHub's issue page: state pill, comment boxes on a timeline, a sidebar of sections
//
// Everything is built as DOM nodes; nothing from the file is ever parsed as HTML.

(function () {
  "use strict";

  // ---- small helpers

  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  };
  const add = (parent, ...kids) => { parent.append(...kids.filter((k) => k !== undefined && k !== null && k !== false && k !== 0 && k !== "")); return parent; };
  const SVG = "http://www.w3.org/2000/svg";
  const svg = (tag, attrs, ...kids) => {
    const node = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    node.append(...kids);
    return node;
  };

  const absolute = (v) => /^\d{4}-\d\d-\d\dT/.test(v) && !isNaN(Date.parse(v))
    ? new Date(v).toLocaleString([], { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : String(v || "");
  const short = (v) => /^\d{4}-\d\d-\d\dT/.test(v) && !isNaN(Date.parse(v))
    ? new Date(v).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : String(v || "");

  // "3 days ago", or "3d ago" with brief. Shown with the exact time as a tooltip.
  function ago(v, brief) {
    const t = Date.parse(v);
    if (!/^\d{4}-\d\d-\d\dT/.test(v || "") || isNaN(t)) return String(v || "");
    const s = Math.round((Date.now() - t) / 1000);
    if (s < -60) return short(v);  // a clock ahead of ours: show the date rather than "in 3 hours"
    const n = Math.max(0, s);
    const units = [["year", "y", 31536000], ["month", "mo", 2592000], ["week", "w", 604800], ["day", "d", 86400],
      ["hour", "h", 3600], ["minute", "m", 60]];
    for (const [word, letter, size] of units) {
      if (n >= size) {
        const k = Math.floor(n / size);
        const text = brief ? `${k}${letter}` : `${k} ${word}${k === 1 ? "" : "s"}`;
        return `${text} ago`;
      }
    }
    return "just now";
  }
  const time = (v, brief, cls) => { const t = el("time", cls, ago(v, brief)); t.dateTime = String(v || ""); t.title = absolute(v); return t; };

  // "engineer (claude/claude-sonnet-5-5)" -> who is the role, via the runner and model.
  function person(author) {
    const m = /^(.+?) \((.+)\)$/.exec(String(author || ""));
    if (!m) return { name: String(author || "someone"), detail: "", model: "" };
    return { name: m[1], detail: m[2], model: m[2].split("/").pop() };
  }

  function hue(text) {
    let h = 0;
    for (const c of String(text)) h = (h * 31 + c.charCodeAt(0)) % 360;
    return h;
  }

  // A round avatar with initials; its colour comes from the name, as a class (no inline styles).
  function avatar(name, size) {
    const a = el("span", `avatar avatar-${size || "md"} avatar-h${Math.round(hue(name) / 30) % 12}`);
    const words = String(name).split(/[\s-]+/).filter(Boolean);
    a.textContent = (words.length > 1 ? words[0][0] + words[1][0] : String(name).slice(0, 2)).toUpperCase();
    a.setAttribute("aria-hidden", "true");
    return a;
  }

  const human = (s) => String(s || "").replace(/_/g, " ");
  const title = (s) => human(s).replace(/^\w/, (c) => c.toUpperCase());

  // ---- markdown, as Guild renders it (headings, rules, tables, quotes, nested and task lists,
  // fenced code, paragraphs), with task ids picked out as references.

  function inline(parent, text) {
    const re = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*\s][^*]*\*)|\[([^\]]*)\]\(([^\s)]+)\)|(\b(?:[A-Z][A-Z0-9]*-)?[A-Z][A-Z0-9]*-\d{4}\b)/g;
    let last = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > last) parent.append(text.slice(last, m.index));
      if (m[1]) parent.append(el("code", "", m[1].slice(1, -1)));
      else if (m[2]) { const b = el("strong"); inline(b, m[2].slice(2, -2)); parent.append(b); }
      else if (m[3]) { const i = el("em"); inline(i, m[3].slice(1, -1)); parent.append(i); }
      else if (m[4] !== undefined) {
        const a = el("a");
        inline(a, m[4]);
        if (/^https?:\/\//.test(m[5])) { a.href = m[5]; a.target = "_blank"; a.rel = "noopener noreferrer"; } else a.title = m[5];
        parent.append(a);
      } else parent.append(el("span", "ref", m[6]));
      last = re.lastIndex;
    }
    if (last < text.length) parent.append(text.slice(last));
  }

  const ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

  function markdown(text, into) {
    const lines = String(text || "").replace(/\r/g, "").split("\n");
    const starts = (l) => /^(#{1,6}\s|```|>|\|)/.test(l) || ITEM.test(l) || /^(-{3,}|\*{3,})\s*$/.test(l);
    let i = 0, m;
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      if ((m = /^```\s*([\w+-]*)/.exec(line))) {
        const buf = [];
        i++;
        while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
        i++;
        const pre = el("pre"), code = el("code");
        code.append(window.FlatHighlight ? window.FlatHighlight.highlight(buf.join("\n"), m[1] || undefined) : buf.join("\n"));
        into.append(add(pre, code));
        continue;
      }
      if ((m = /^(#{1,6})\s+(.*)$/.exec(line))) { const h = el("h" + m[1].length); inline(h, m[2]); into.append(h); i++; continue; }
      if (/^(-{3,}|\*{3,})\s*$/.test(line)) { into.append(el("hr")); i++; continue; }
      if (/^\|/.test(line) && /^\|?[\s:|-]*-[\s:|-]*$/.test(lines[i + 1] || "")) {
        const table = el("table"), head = el("tr");
        for (const c of cells(line)) { const th = el("th"); inline(th, c); head.append(th); }
        table.append(head);
        i += 2;
        while (i < lines.length && /^\|/.test(lines[i])) {
          const tr = el("tr");
          for (const c of cells(lines[i])) { const td = el("td"); inline(td, c); tr.append(td); }
          table.append(tr);
          i++;
        }
        into.append(table);
        continue;
      }
      if (/^>/.test(line)) {
        const buf = [];
        while (i < lines.length && /^>/.test(lines[i])) buf.push(lines[i++].replace(/^>\s?/, ""));
        const q = el("blockquote");
        markdown(buf.join("\n"), q);
        into.append(q);
        continue;
      }
      if (ITEM.test(line)) {
        const stack = [];
        while (i < lines.length && (ITEM.test(lines[i]) || (/^\s+\S/.test(lines[i]) && stack.length))) {
          if (!(m = ITEM.exec(lines[i]))) { const li = stack[stack.length - 1].last; li.append(" "); inline(li, lines[i].trim()); i++; continue; }
          const indent = m[1].length;
          while (stack.length > 1 && indent < stack[stack.length - 1].indent) stack.pop();
          if (!stack.length || indent > stack[stack.length - 1].indent) {
            const list = el(/\d/.test(m[2]) ? "ol" : "ul");
            (stack.length ? stack[stack.length - 1].last : into).append(list);
            stack.push({ indent, list, last: null });
          }
          const li = el("li"), task = /^\[([ xX])\]\s+(.*)$/.exec(m[3]);
          if (task) {
            const box = el("input");
            box.type = "checkbox"; box.disabled = true; box.checked = task[1] !== " ";
            li.className = "task";
            li.append(box);
            inline(li, task[2]);
          } else inline(li, m[3]);
          stack[stack.length - 1].list.append(li);
          stack[stack.length - 1].last = li;
          i++;
        }
        continue;
      }
      const buf = [line];
      i++;
      while (i < lines.length && lines[i].trim() && !starts(lines[i])) buf.push(lines[i++]);
      const p = el("p");
      inline(p, buf.join(" "));
      into.append(p);
    }
    return into;
  }

  const md = (text, cls) => markdown(text, el("div", "md" + (cls ? " " + cls : "")));

  // ---- one theme-neutral view of the task

  function formatVal(v) {
    if (v === null || v === undefined) return "null";
    if (Array.isArray(v)) return v.map(formatVal).join(", ");
    if (typeof v === "object") return Object.entries(v).map(([k, x]) => `${k}: ${formatVal(x)}`).join(", ");
    return String(v);
  }

  function dataRows(data) {
    if (!data || typeof data !== "object") return [];
    return Object.entries(data).map(([k, v]) => [k, formatVal(v)]);
  }

  function dataList(rows, cls) {
    const dl = el("dl", cls);
    for (const [k, v] of rows) add(dl, el("dt", "", k), el("dd", "", v));
    return dl;
  }

  function model(result) {
    const f = result.meta || {};
    const criteria = Array.isArray(f.criteria) ? f.criteria.filter((c) => c && typeof c === "object") : [];
    const list = (v) => Array.isArray(v) ? v.map(String) : v ? [String(v)] : [];
    let body = String(result.body || "");
    const heading = new RegExp(`^# ${String(f.id || "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}:[^\n]*\n*`);
    const bodyNoTitle = f.id ? body.replace(heading, "") : body;
    const checklist = criteria.length
      ? "\n\n## Acceptance criteria\n" + criteria.map((c) => `- [${c.done ? "x" : " "}] ${c.text}`).join("\n") : "";
    const entries = (result.entries || []).map((e) => {
      const kind = e.kind || "";
      const mv = /^(\w+)\s*->\s*(\w+)$/.exec(kind);
      const moved = Boolean(mv && mv[1] !== mv[2]);
      return { ...e, kind, rows: dataRows(e.data), who: person(e.author), from: moved ? mv[1] : null, to: moved ? mv[2] : null };
    });
    const number = /-(\d+)$/.exec(String(f.id || ""));
    return {
      ok: Boolean(result.meta && f.id),
      raw: f,
      id: String(f.id || ""),
      number: number ? String(parseInt(number[1], 10)) : "",
      title: String(f.title || "(untitled)"),
      status: String(f.status || "backlog"),
      type: f.type ? String(f.type) : "",
      team: f.team ? String(f.team) : "",
      owner: f.owner ? String(f.owner) : "",
      priority: Number(f.priority) || null,
      complexity: f.complexity ? String(f.complexity) : "",
      milestone: f.milestone === undefined || f.milestone === null ? null : String(f.milestone),
      depends: list(f.depends_on),
      specs: list(f.spec_refs),
      touches: list(f.touches),
      tags: list(f.tags),
      attempts: Number(f.attempts) || 0,
      rejections: Number(f.rejections) || 0,
      checks: Array.isArray(f.checks) ? f.checks.filter((c) => c && typeof c === "object") : [],
      blockedOn: f.blocked_on ? String(f.blocked_on) : "",
      branch: f.branch ? String(f.branch) : "",
      created: f.created ? String(f.created) : "",
      updated: f.updated ? String(f.updated) : "",
      author: person(f.created_by),
      createdBy: f.created_by ? String(f.created_by) : "",
      criteria,
      bodyWithTitle: body + checklist,
      body: bodyNoTitle + checklist,
      entries,
      closed: f.status === "done" || f.status === "cancelled",
    };
  }

  const specName = (ref) => {
    const [path, at] = String(ref).split("#");
    return path.replace(/^specs\//, "").replace(/\.md$/, "") + (at ? "#" + at : "");
  };

  // ---- Guild: a card of facts, the description with its title, the comment log

  function guild(t, into) {
    const card = el("div", "meta");
    const top = el("div", "meta-top");
    add(top, el("span", "pill status-" + t.status, human(t.status)), el("b", "", t.id),
      el("span", "", [t.type, t.priority && "priority " + t.priority, t.complexity && t.complexity + " complexity"].filter(Boolean).join(" · ")));
    const facts = el("dl", "facts");
    const row = (name, value) => {
      if (value === undefined || value === null || value === "" || (Array.isArray(value) && !value.length)) return;
      const dd = el("dd");
      if (value instanceof Node) dd.append(value);
      else if (Array.isArray(value)) add(dd, add(el("ul"), ...value.map((v) => el("li", "", v))));
      else dd.textContent = value;
      facts.append(el("dt", "", name), dd);
    };
    const chips = (ids) => ids.length ? add(el("div", "chips"), ...ids.map((id) => el("span", "ref", id))) : undefined;
    row("Owner", t.owner);
    row("Milestone", t.milestone && el("span", "doc", "MS" + t.milestone));
    row("Attempts", t.attempts ? String(t.attempts) : "");
    row("Blocked on", t.blockedOn);
    row("Depends on", chips(t.depends));
    row("Specs", t.specs.length ? add(el("ul", "specs"), ...t.specs.map((s) => add(el("li"), el("span", "doc", specName(s))))) : undefined);
    row("Touches", t.touches);
    row("Checks", t.checks.length ? add(el("div", "chips"), ...t.checks.map((c) =>
      add(el("span", c.ok ? "check-ok" : "check-bad", `${c.ok ? "✓" : "✗"} ${c.name}`), typeof c.seconds === "number" && el("span", "faint", ` ${Math.round(c.seconds)}s`)))) : undefined);
    row("Tags", t.tags);
    if (t.rejections) row("Rejections", String(t.rejections));
    if (t.branch) row("Branch", t.branch);
    row("Created", [t.created && short(t.created), t.createdBy && "by " + t.createdBy].filter(Boolean).join(" "));
    row("Updated", t.updated && short(t.updated));
    into.append(add(card, top, facts));
    const doc = md(t.bodyWithTitle);
    add(doc, el("hr"), el("h2", "", "Comments"));
    if (!t.entries.length) doc.append(el("p", "faint", "No comments yet."));
    for (const e of t.entries) {
      doc.append(el("h3", "", `${e.when} - ${e.author}${e.from ? ` [${e.from} -> ${e.to}]` : ""}`));
      if (e.rows.length) doc.append(dataList(e.rows, "comment-facts"));
      if (e.text) markdown(e.text, doc);
    }
    into.append(...doc.childNodes);
  }

  // ---- Trac: ticket box with a properties table, then Change History

  const TRAC_PRIORITY = { 1: "critical", 2: "major", 3: "minor", 4: "trivial" };

  function trac(t, into) {
    const page = el("div", "trac");
    const h1 = el("h1", "trac-h1");
    add(h1, `Ticket #${t.id} `, el("span", "trac-status", `(${human(t.status)} ${t.type || "task"})`));
    page.append(h1);

    const box = el("div", "trac-box");
    const dates = add(el("div", "trac-dates"),
      add(el("div"), "Opened ", time(t.created)), t.updated && add(el("div"), "Last modified ", time(t.updated)));
    const summary = add(el("h2", "trac-summary"), el("span", "trac-summary-text", t.title));
    const props = el("table", "trac-props");
    const pairs = [
      ["Reported by:", t.author.name, "Owned by:", t.owner],
      ["Priority:", t.priority ? TRAC_PRIORITY[t.priority] || String(t.priority) : "", "Milestone:", t.milestone ? "MS" + t.milestone : ""],
      ["Component:", t.team, "Complexity:", t.complexity],
      ["Keywords:", t.tags.join(" "), "Blocked by:", t.depends.length ? refs(t.depends) : ""],
      ["Touches:", t.touches.length ? add(el("span", "trac-mono"), t.touches.join(", ")) : "", "Attempts:", t.attempts ? String(t.attempts) : "0"],
    ];
    if (t.specs.length || t.checks.length) {
      pairs.push(["Specs:", t.specs.map(specName).join(", "), "Checks:",
        t.checks.map((c) => `${c.name} ${c.ok ? "passed" : "FAILED"}`).join(", ")]);
    }
    for (const [a, av, b, bv] of pairs) {
      const tr = el("tr");
      add(tr, el("th", "", a), add(el("td"), av || ""), el("th", "", b), add(el("td"), bv || ""));
      props.append(tr);
    }
    const desc = add(el("div", "trac-desc"), el("h3", "trac-desc-h", "Description"),
      md(t.body.replace(/^\s*## Description\s*\n/, ""), "trac-wiki"));
    page.append(add(box, dates, summary, props, desc));

    const history = el("div", "trac-history");
    history.append(el("h2", "trac-hist-h", `Change History (${t.entries.length})`));
    t.entries.forEach((e, n) => {
      const change = el("div", "trac-change");
      const head = el("h3", "trac-change-h");
      add(head, el("span", "trac-cnum", `comment:${n + 1}`), "Changed ", time(e.when), " by ", el("span", "trac-author", e.who.name));
      change.append(head);
      const fields = el("ul", "trac-changes");
      if (e.from) fields.append(add(el("li"), el("strong", "", "Status"), " changed from ", el("em", "", human(e.from)), " to ", el("em", "", human(e.to))));
      for (const [k, v] of e.rows) fields.append(add(el("li"), el("strong", "", k), " ", el("code", "trac-mono", v)));
      if (e.who.detail) fields.append(add(el("li"), el("strong", "", "Agent"), " ", el("em", "", e.who.detail)));
      if (fields.childNodes.length) change.append(fields);
      if (e.text) change.append(md(e.text, "trac-wiki trac-comment"));
      history.append(change);
    });
    page.append(history);
    into.append(page);
  }

  function refs(ids) { return add(el("span"), ...ids.flatMap((id, i) => [i ? ", " : "", el("span", "ref", id)])); }

  // ---- Linear: title, description and activity; properties in a sidebar

  const LINEAR = {
    backlog: ["Backlog", "backlog"], ready: ["Todo", "todo"], in_progress: ["In Progress", "progress"],
    review: ["In Review", "review"], qa: ["In QA", "review"], acceptance: ["Acceptance", "review"],
    blocked: ["Blocked", "blocked"], needs_human: ["Needs human", "human"], done: ["Done", "done"], cancelled: ["Canceled", "canceled"],
  };
  const PRIORITY_NAMES = { 1: "Urgent", 2: "High", 3: "Medium", 4: "Low" };

  function statusIcon(status) {
    const kind = (LINEAR[status] || ["", "todo"])[1];
    const s = svg("svg", { viewBox: "0 0 14 14", width: "14", height: "14", class: "ln-status ln-status-" + kind, "aria-hidden": "true" });
    const ring = { cx: "7", cy: "7", r: "6", fill: "none", "stroke-width": "1.5", class: "ln-ring" };
    if (kind === "backlog") s.append(svg("circle", { ...ring, "stroke-dasharray": "1.4 1.6" }));
    else if (kind === "todo") s.append(svg("circle", ring));
    else if (kind === "progress") s.append(svg("circle", ring), svg("path", { d: "M7 3.5 A3.5 3.5 0 0 1 7 10.5 Z", class: "ln-fill" }));
    else if (kind === "review") s.append(svg("circle", ring), svg("path", { d: "M7 3.5 A3.5 3.5 0 1 1 3.5 7 L7 7 Z", class: "ln-fill" }));
    else if (kind === "done") s.append(svg("circle", { cx: "7", cy: "7", r: "7", class: "ln-fill" }), svg("path", { d: "M4.2 7.2 L6.2 9.1 L9.8 5.2", fill: "none", "stroke-width": "1.6", class: "ln-mark" }));
    else if (kind === "canceled") s.append(svg("circle", { cx: "7", cy: "7", r: "7", class: "ln-fill" }), svg("path", { d: "M4.8 4.8 L9.2 9.2 M9.2 4.8 L4.8 9.2", "stroke-width": "1.5", class: "ln-mark" }));
    else s.append(svg("circle", { cx: "7", cy: "7", r: "7", class: "ln-fill" }), svg("path", { d: "M7 3.6 V7.8 M7 9.6 V10.2", "stroke-width": "1.6", "stroke-linecap": "round", class: "ln-mark" }));
    return s;
  }

  function priorityIcon(p) {
    const s = svg("svg", { viewBox: "0 0 14 14", width: "14", height: "14", class: "ln-prio", "aria-hidden": "true" });
    if (p === 1) {
      s.append(svg("rect", { x: "1", y: "1", width: "12", height: "12", rx: "3", class: "ln-urgent" }),
        svg("path", { d: "M7 3.8 V7.8 M7 9.6 V10.1", "stroke-width": "1.7", "stroke-linecap": "round", class: "ln-mark" }));
      return s;
    }
    const lit = { 2: 3, 3: 2, 4: 1 }[p] || 0;
    [[1.5, 8, 3], [5.5, 5, 6], [9.5, 2, 9]].forEach(([x, y, h], i) =>
      s.append(svg("rect", { x: String(x), y: String(y), width: "3", height: String(h), rx: "1", class: i < lit ? "ln-bar on" : "ln-bar" })));
    return s;
  }

  function linear(t, into) {
    const page = el("div", "linear");
    const crumbs = add(el("div", "ln-crumbs"), el("span", "", title(t.team || "Team")), el("span", "ln-sep", "›"), el("span", "ln-id", t.id));
    const main = el("div", "ln-main");
    add(main, crumbs, el("h1", "ln-title", t.title), md(t.body, "ln-desc"));

    const feed = el("ul", "ln-feed");
    const event = (who, ...parts) => add(el("li", "ln-event"), avatar(who.name, "xs"), el("b", "", who.name), " ", ...parts);
    feed.append(event(t.author, "created the issue", el("span", "ln-dot", " · "), time(t.created, true)));
    for (const e of t.entries) {
      if (e.from) {
        const [label] = LINEAR[e.to] || [title(e.to)];
        const [fromLabel] = LINEAR[e.from] || [title(e.from)];
        feed.append(add(el("li", "ln-event"), statusIcon(e.to), el("b", "", e.who.name), ` moved from ${fromLabel} to ${label}`,
          el("span", "ln-dot", " · "), time(e.when, true)));
      }
      if (e.text || e.rows.length) {
        const c = el("li", "ln-comment");
        const head = add(el("div", "ln-chead"), avatar(e.who.name, "sm"), el("b", "", e.who.name),
          e.who.model && el("span", "ln-model", e.who.model), time(e.when, true, "ln-when"));
        c.append(head);
        if (e.rows.length) c.append(dataList(e.rows, "ln-cdata"));
        if (e.text) c.append(md(e.text, "ln-cbody"));
        feed.append(c);
      }
    }
    add(main, add(el("section", "ln-activity"), add(el("div", "ln-activity-h"), el("h2", "", "Activity"),
      el("span", "ln-sub", `${t.entries.length} update${t.entries.length === 1 ? "" : "s"}`)), feed));

    const side = el("aside", "ln-side");
    const prop = (label, ...value) => add(el("div", "ln-prop"), el("span", "ln-label", label), add(el("span", "ln-value"), ...value));
    const [statusLabel] = LINEAR[t.status] || [title(t.status)];
    add(side,
      add(el("div", "ln-side-h"), el("span", "", "Properties")),
      prop("Status", statusIcon(t.status), statusLabel),
      prop("Priority", priorityIcon(t.priority), t.priority ? PRIORITY_NAMES[t.priority] : "No priority"),
      prop("Assignee", avatar(t.owner || "?", "xs"), t.owner || "Unassigned"),
      t.complexity && prop("Estimate", el("span", "ln-estimate", { low: "S", medium: "M", high: "L" }[t.complexity] || t.complexity), title(t.complexity)),
      add(el("div", "ln-side-h"), el("span", "", "Labels")),
      add(el("div", "ln-labels"), ...[t.type, ...t.tags].filter(Boolean).map((l) => add(el("span", `ln-label-chip h${Math.round(hue(l) / 30) % 12}`), el("i"), l))),
      add(el("div", "ln-side-h"), el("span", "", "Project")),
      prop("Team", el("span", "ln-team", (t.team || "?").slice(0, 1).toUpperCase()), title(t.team)),
      t.milestone && prop("Milestone", el("span", "ln-diamond", "◆"), "MS" + t.milestone),
      (t.depends.length || t.blockedOn) && add(el("div", "ln-side-h"), el("span", "", "Relations")),
      t.depends.length && prop("Blocked by", refs(t.depends)),
      t.blockedOn && prop("Waiting on", el("span", "ref", t.blockedOn)),
      (t.touches.length || t.checks.length) && add(el("div", "ln-side-h"), el("span", "", "Development")),
      t.touches.length && prop("Touches", add(el("span", "ln-mono"), t.touches.join("\n"))),
      t.checks.length && prop("Checks", ...t.checks.map((c) => el("span", c.ok ? "ln-ok" : "ln-bad", `${c.ok ? "✓" : "✗"} ${c.name} `))));
    into.append(add(page, main, side));
  }

  // ---- GitHub: header with state, comment boxes on a timeline, sidebar sections

  const GH_STATE = (t) => t.status === "done" ? ["Closed", "done"] : t.status === "cancelled" ? ["Closed", "notplanned"] : ["Open", "open"];

  function ghStateIcon(kind) {
    const s = svg("svg", { viewBox: "0 0 16 16", width: "16", height: "16", class: "gh-octicon", "aria-hidden": "true" });
    if (kind === "open") s.append(svg("circle", { cx: "8", cy: "8", r: "6.25", fill: "none", "stroke-width": "1.5" }), svg("circle", { cx: "8", cy: "8", r: "1.6", class: "gh-solid" }));
    else if (kind === "done") s.append(svg("circle", { cx: "8", cy: "8", r: "6.25", fill: "none", "stroke-width": "1.5" }), svg("path", { d: "M5.2 8.2 L7.2 10.1 L10.8 6.2", fill: "none", "stroke-width": "1.6" }));
    else s.append(svg("circle", { cx: "8", cy: "8", r: "6.25", fill: "none", "stroke-width": "1.5" }), svg("path", { d: "M4 12 L12 4", "stroke-width": "1.5" }));
    return s;
  }

  function ghLabel(text) { return el("span", `gh-label h${Math.round(hue(text) / 30) % 12}`, text); }

  function ghBox(who, verb, when, body, opener) {
    const item = el("div", "gh-item");
    const box = el("div", "gh-box" + (opener ? " gh-opener" : ""));
    const head = add(el("div", "gh-box-head"), el("b", "", who.name), who.model && el("span", "gh-bot", who.model),
      el("span", "gh-muted", ` ${verb} `), time(when, false, "gh-muted gh-time"),
      add(el("span", "gh-dots"), "···"));
    add(box, head, add(el("div", "gh-box-body"), body));
    return add(item, avatar(who.name, "lg"), box);
  }

  function github(t, into) {
    const page = el("div", "gh");
    const [stateLabel, stateKind] = GH_STATE(t);
    const header = el("div", "gh-header");
    add(header,
      add(el("h1", "gh-title"), el("span", "", t.title + " "), el("span", "gh-num", "#" + t.number)),
      add(el("div", "gh-meta"),
        add(el("span", "gh-state gh-state-" + stateKind), ghStateIcon(stateKind), stateLabel),
        add(el("span", "gh-muted"), el("b", "gh-strong", t.author.name), " opened this issue ", time(t.created),
          ` · ${t.entries.filter((e) => e.text).length} comments`)));
    page.append(header);

    const main = el("div", "gh-main");
    main.append(ghBox(t.author, "opened", t.created, md(t.body), true));
    for (const e of t.entries) {
      if (e.from) {
        main.append(add(el("div", "gh-event"), add(el("span", "gh-event-icon"), ghStateIcon(e.to === "done" ? "done" : e.to === "cancelled" ? "notplanned" : "open")),
          add(el("span"), el("b", "gh-strong", e.who.name), " moved this from ", el("b", "gh-strong", title(e.from)), " to ",
            el("b", "gh-strong", title(e.to)), " ", time(e.when, false, "gh-muted"))));
      }
      if (e.text || e.rows.length) {
        const body = el("div");
        if (e.rows.length) body.append(dataList(e.rows, "gh-cdata"));
        if (e.text) body.append(md(e.text));
        main.append(ghBox(e.who, "commented", e.when, body));
      }
    }

    const side = el("aside", "gh-side");
    const section = (name, ...content) => add(el("div", "gh-section"), add(el("div", "gh-section-h"), el("span", "", name), el("span", "gh-gear", "⚙")), ...content);
    const none = (text) => el("div", "gh-muted", text);
    add(side,
      section("Assignees", t.owner ? add(el("div", "gh-person"), avatar(t.owner, "sm"), el("b", "", t.owner)) : none("No one")),
      section("Labels", [t.team, ...t.tags].filter(Boolean).length
        ? add(el("div", "gh-labels"), ...[t.team, ...t.tags].filter(Boolean).map(ghLabel)) : none("None yet")),
      section("Type", t.type ? add(el("div", "gh-labels"), ghLabel(t.type)) : none("No type")),
      section("Fields", add(el("dl", "gh-fields"),
        el("dt", "", "Priority"), el("dd", "", t.priority ? `P${t.priority} · ${PRIORITY_NAMES[t.priority]}` : "Choose an option"),
        el("dt", "", "Effort"), el("dd", "", t.complexity ? title(t.complexity) : "Choose an option"),
        el("dt", "", "Attempts"), el("dd", "", String(t.attempts)))),
      section("Projects", add(el("div", "gh-project"),
        add(el("div", "gh-project-name"), el("span", "gh-table-icon", "▦"), title(t.team || "Board")),
        add(el("div", "gh-project-row"), el("span", "gh-muted", "Status"), el("span", "gh-pill", title(t.status))))),
      section("Milestone", t.milestone
        ? add(el("div", "gh-milestone"), el("span", "gh-progress" + (t.closed ? " full" : "")), el("b", "", "MS" + t.milestone))
        : none("No milestone")),
      section("Relationships", t.depends.length || t.blockedOn
        ? add(el("div"), el("div", "gh-muted gh-small", "Blocked by"), ...t.depends.map((d) => add(el("div", "gh-rel"), ghStateIcon("open"), el("span", "ref", d))),
          t.blockedOn && add(el("div", "gh-rel"), ghStateIcon("open"), el("span", "ref", t.blockedOn)))
        : none("None yet")),
      section("Development", t.touches.length || t.checks.length
        ? add(el("div"), ...t.checks.map((c) => el("div", c.ok ? "gh-check ok" : "gh-check bad", `${c.ok ? "✓" : "✗"} ${c.name}`)),
          ...t.touches.map((p) => el("div", "gh-path", p)))
        : none("No branches or pull requests")));
    into.append(add(page, add(el("div", "gh-layout"), main, side)));
  }

  const THEMES = { guild, trac, linear, github };

  function render(result, into, theme, mode) {
    into.replaceChildren();
    into.className = `ticket theme-${THEMES[theme] ? theme : "guild"} mode-${mode === "dark" ? "dark" : "light"}`;
    const t = model(result);
    if (!t.ok) {
      into.append(el("p", "ticket-empty", "Nothing to render yet: fix the problems listed above."));
      return;
    }
    (THEMES[theme] || guild)(t, into);
  }

  window.TicketRender = { render, themes: Object.keys(THEMES), markdown };
})();
