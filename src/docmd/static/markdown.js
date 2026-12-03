/*
 * Markdown to a small object tree, for the formatted preview (the "Preview" choice).
 *
 * This file never produces HTML and never touches the page: it returns plain objects, and
 * app.js turns them into DOM nodes with createElement and textContent. Converted text and
 * file names are untrusted, so there is deliberately no raw-HTML support: a tag in the
 * source is shown as the characters it is made of. Links are kept only for web and mail
 * addresses; anything else becomes plain text.
 *
 * It covers what the engines write: headings, paragraphs, bold, italic, code, links,
 * images (shown as a placeholder), lists (nested), tables, fenced code, quotes, rules.
 * Anything it does not recognise stays as text, so no content is ever dropped.
 *
 * Block nodes:  heading {level, inline}, paragraph {inline}, list {ordered, items: [{blocks}]},
 *               code {lang, text}, quote {blocks}, hr, table {align, head, rows}
 * Inline nodes: text {v}, code {v}, strong {c}, em {c}, link {href, c}, image {alt}
 */
"use strict";

(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api; // tests run it in Node
  else root.docmdMarkdown = api;
})(typeof self !== "undefined" ? self : this, function () {
  const SAFE_URL = /^(https?:|mailto:)/i;
  const ESCAPABLE = /[!-/:-@[-`{-~]/; // ASCII punctuation may be backslash-escaped
  const LIST_ITEM = /^( *)([-*+]|\d{1,9}[.)])[ \t]+(.*)$/;
  const FENCE = /^ {0,3}(`{3,}|~{3,})[ \t]*([^\s`]*)/;
  const HEADING = /^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$/;
  const RULE = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/;
  const QUOTE = /^ {0,3}>/;
  const SEPARATOR = /^[ \t]*\|?[ \t]*:?-+:?[ \t]*(\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$/;

  function isSafeUrl(url) {
    return SAFE_URL.test(String(url).trim());
  }

  // --- inline -------------------------------------------------------------------------------

  // [label](address) starting at src[i] === "[". Returns {label, href, end} or null.
  function matchLink(src, i) {
    let depth = 0;
    let close = -1;
    for (let k = i; k < src.length; k++) {
      const c = src[k];
      if (c === "\\") k++;
      else if (c === "[") depth++;
      else if (c === "]" && --depth === 0) {
        close = k;
        break;
      }
    }
    if (close === -1 || src[close + 1] !== "(") return null;
    let parens = 0;
    let end = -1;
    for (let k = close + 1; k < src.length; k++) {
      const c = src[k];
      if (c === "\\") k++;
      else if (c === "(") parens++;
      else if (c === ")" && --parens === 0) {
        end = k;
        break;
      }
    }
    if (end === -1) return null;
    let href = src.slice(close + 2, end).trim().split(/\s+/)[0] || "";
    if (href.startsWith("<") && href.endsWith(">")) href = href.slice(1, -1);
    return { label: src.slice(i + 1, close), href, end: end + 1 };
  }

  // The index of the delimiter that closes an emphasis run opened at `from`, or -1.
  function findClosing(src, marker, from) {
    const ch = marker[0];
    for (let k = from; k < src.length; k++) {
      if (src[k] === "\\") {
        k++;
        continue;
      }
      if (src.startsWith(marker, k) && !/\s/.test(src[k - 1] || " ")) {
        if (marker.length === 1 && src[k + 1] === ch) {
          k++; // part of a longer run
          continue;
        }
        if (ch === "_" && /\w/.test(src[k + marker.length] || "")) continue; // snake_case
        return k;
      }
    }
    return -1;
  }

  function plain(nodes) {
    return nodes
      .map((node) => node.v ?? (node.c ? plain(node.c) : node.alt || ""))
      .join("");
  }

  function parseInline(src) {
    const out = [];
    let buffer = "";
    const flush = () => {
      if (buffer) out.push({ t: "text", v: buffer });
      buffer = "";
    };
    let i = 0;
    while (i < src.length) {
      const ch = src[i];

      if (ch === "\\" && i + 1 < src.length && ESCAPABLE.test(src[i + 1])) {
        buffer += src[i + 1];
        i += 2;
        continue;
      }

      if (ch === "`") {
        let n = 1;
        while (src[i + n] === "`") n++;
        const fence = "`".repeat(n);
        const end = src.indexOf(fence, i + n);
        if (end !== -1) {
          flush();
          out.push({ t: "code", v: src.slice(i + n, end).replace(/^ (.+) $/, "$1") });
          i = end + n;
        } else {
          buffer += fence;
          i += n;
        }
        continue;
      }

      if (ch === "!" && src[i + 1] === "[") {
        const m = matchLink(src, i + 1);
        if (m) {
          flush();
          out.push({ t: "image", alt: plain(parseInline(m.label)) });
          i = m.end;
          continue;
        }
      }

      if (ch === "[") {
        const m = matchLink(src, i);
        if (m) {
          flush();
          const label = parseInline(m.label);
          if (isSafeUrl(m.href)) out.push({ t: "link", href: m.href, c: label });
          else out.push(...label); // an address that is not web or mail: keep just the words
          i = m.end;
          continue;
        }
      }

      if (ch === "*" || ch === "_") {
        let run = 1;
        while (src[i + run] === ch) run++;
        const marker = ch.repeat(Math.min(run, 2));
        const start = i + marker.length;
        const opens = !/\s/.test(src[start] || " ") && !(ch === "_" && /\w/.test(src[i - 1] || ""));
        const end = opens && start < src.length ? findClosing(src, marker, start) : -1;
        if (end > start) {
          flush();
          out.push({ t: marker.length === 2 ? "strong" : "em", c: parseInline(src.slice(start, end)) });
          i = end + marker.length;
        } else {
          buffer += ch.repeat(run);
          i += run;
        }
        continue;
      }

      buffer += ch;
      i++;
    }
    flush();
    return out;
  }

  // --- blocks -------------------------------------------------------------------------------

  function splitRow(line) {
    let s = line.trim();
    if (s.startsWith("|")) s = s.slice(1);
    if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
    const cells = [];
    let cell = "";
    for (let k = 0; k < s.length; k++) {
      if (s[k] === "\\" && s[k + 1] === "|") {
        cell += "|";
        k++;
      } else if (s[k] === "|") {
        cells.push(cell.trim());
        cell = "";
      } else {
        cell += s[k];
      }
    }
    cells.push(cell.trim());
    return cells;
  }

  const startsTable = (lines, i) =>
    lines[i].includes("|") &&
    i + 1 < lines.length &&
    lines[i + 1].includes("-") &&
    SEPARATOR.test(lines[i + 1]) &&
    splitRow(lines[i]).length === splitRow(lines[i + 1]).length;

  const startsBlock = (lines, i) =>
    FENCE.test(lines[i]) ||
    HEADING.test(lines[i]) ||
    RULE.test(lines[i]) ||
    QUOTE.test(lines[i]) ||
    LIST_ITEM.test(lines[i]) ||
    startsTable(lines, i);

  // Inside a paragraph, a wrapped line that merely starts with a number ("2024. The ...") is
  // not a new list: only a list that begins at 1 may interrupt a paragraph.
  function interruptsParagraph(lines, i) {
    const m = LIST_ITEM.exec(lines[i]);
    if (m && /^\d/.test(m[2]) && Number.parseInt(m[2], 10) !== 1) {
      return FENCE.test(lines[i]) || HEADING.test(lines[i]) || RULE.test(lines[i]) || QUOTE.test(lines[i]);
    }
    return startsBlock(lines, i);
  }

  const indentOf = (line) => /^ */.exec(line)[0].length;

  function parseTable(lines, start) {
    const head = splitRow(lines[start]);
    const align = splitRow(lines[start + 1]).map((cell) =>
      cell.startsWith(":") && cell.endsWith(":") ? "center" : cell.endsWith(":") ? "right" : "left",
    );
    const rows = [];
    let i = start + 2;
    while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
      const cells = splitRow(lines[i]);
      while (cells.length < head.length) cells.push("");
      rows.push(cells.slice(0, head.length).map(parseInline));
      i++;
    }
    return { block: { type: "table", align, head: head.map(parseInline), rows }, next: i };
  }

  function parseList(lines, start) {
    const first = LIST_ITEM.exec(lines[start]);
    const baseIndent = first[1].length;
    const ordered = /\d/.test(first[2][0]);
    const items = [];
    let i = start;
    while (i < lines.length) {
      const m = LIST_ITEM.exec(lines[i]);
      if (!m || m[1].length > baseIndent + 1 || /\d/.test(m[2][0]) !== ordered) break;
      const contentIndent = lines[i].length - m[3].length;
      const itemLines = [m[3]];
      i++;
      while (i < lines.length) {
        const next = lines[i];
        if (!next.trim()) {
          let j = i;
          while (j < lines.length && !lines[j].trim()) j++;
          if (j < lines.length && indentOf(lines[j]) >= contentIndent) {
            itemLines.push("");
            i++;
            continue;
          }
          break;
        }
        if (indentOf(next) >= contentIndent) {
          itemLines.push(next.slice(contentIndent)); // nested content, shifted back to the left
          i++;
        } else if (itemLines[itemLines.length - 1] !== "" && !startsBlock(lines, i)) {
          itemLines.push(next.trim()); // a wrapped line of the same item
          i++;
        } else {
          break;
        }
      }
      items.push({ blocks: parseBlocks(itemLines) });
    }
    return { block: { type: "list", ordered, items }, next: i };
  }

  function parseBlocks(lines) {
    const blocks = [];
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) {
        i++;
        continue;
      }

      let m = FENCE.exec(line);
      if (m) {
        const body = [];
        i++;
        while (i < lines.length && !new RegExp(`^ {0,3}${m[1][0]}{${m[1].length},}[ \\t]*$`).test(lines[i])) {
          body.push(lines[i++]);
        }
        i++; // the closing fence (or the end of the text)
        blocks.push({ type: "code", lang: m[2], text: body.join("\n") });
        continue;
      }

      m = HEADING.exec(line);
      if (m) {
        blocks.push({ type: "heading", level: m[1].length, inline: parseInline(m[2]) });
        i++;
        continue;
      }

      if (RULE.test(line)) {
        blocks.push({ type: "hr" });
        i++;
        continue;
      }

      if (startsTable(lines, i)) {
        const { block, next } = parseTable(lines, i);
        blocks.push(block);
        i = next;
        continue;
      }

      if (QUOTE.test(line)) {
        const inner = [];
        while (i < lines.length && QUOTE.test(lines[i])) {
          inner.push(lines[i].replace(/^ {0,3}> ?/, ""));
          i++;
        }
        blocks.push({ type: "quote", blocks: parseBlocks(inner) });
        continue;
      }

      if (LIST_ITEM.test(line)) {
        const { block, next } = parseList(lines, i);
        blocks.push(block);
        i = next;
        continue;
      }

      const text = [line.trim()];
      i++;
      while (i < lines.length && lines[i].trim() && !interruptsParagraph(lines, i)) {
        text.push(lines[i++].trim());
      }
      blocks.push({ type: "paragraph", inline: parseInline(text.join(" ")) });
    }
    return blocks;
  }

  function parse(markdown) {
    return parseBlocks(String(markdown).replace(/\r\n?/g, "\n").split("\n"));
  }

  return { parse, parseInline, isSafeUrl };
});
