/*
 * docmd UI. No framework, no build step, no network access except to this server.
 *
 * Rules this file follows:
 *  - Filenames, server messages and converted Markdown are untrusted. They are only
 *    ever inserted as plain text (textContent / setAttribute), never parsed as HTML.
 *  - No inline handlers or style attributes: the Content-Security-Policy forbids them.
 */
"use strict";

(() => {
  // Plain-language messages (DESIGN §10.4), one per API error code, plus client-side
  // failures. When the server sends its own message it is used instead, because it
  // carries specifics such as the size limit or the number of seconds.
  const ERROR_MESSAGES = {
    unsupported_type: "This kind of file isn't supported.",
    unsupported_for_engine:
      "The selected engine can't read this kind of file. Choose Auto or another engine.",
    engine_unavailable: "The selected engine isn't available. Choose Auto or another engine.",
    too_large: "This file is too large.",
    too_many_files: "That's too many files at once. Try fewer files.",
    conversion_failed:
      "This file couldn't be converted. It may be damaged or password-protected.",
    busy: "The server is busy converting other files. Wait a moment, then try again.",
    timeout:
      "Conversion took too long. Try a smaller or simpler file.",
    unauthorized: "Sign-in is needed. Reload the page and enter the username and password.",
    bad_request: "The request couldn't be understood. Reload the page and try again.",
    network: "Couldn't reach docmd. Check that it is still running, then try again.",
    server: "Something went wrong on the server. Try again.",
  };

  const ENGINE_LABELS = { markitdown: "MarkItDown", pandoc: "Pandoc", docling: "Docling" };

  // Friendly names for the "accepted types" hint, in display order.
  const TYPE_GROUPS = [
    ["PDF", [".pdf"]],
    ["Word", [".docx"]],
    ["PowerPoint", [".pptx"]],
    ["Excel", [".xlsx"]],
    ["HTML", [".html", ".htm"]],
    ["CSV", [".csv"]],
  ];

  const $ = (id) => document.getElementById(id);
  const els = {
    drop: $("drop"),
    hint: $("drop-hint"),
    input: $("file-input"),
    engine: $("engine"),
    list: $("files"),
    downloadAll: $("download-all"),
    clear: $("clear"),
    preview: $("preview"),
    previewName: $("preview-name"),
    previewText: $("preview-text"),
    rendered: $("rendered"),
    copy: $("copy"),
    render: $("render"),
    download: $("download"),
    notice: $("notice"),
    announcer: $("announcer"),
  };

  // The "no text" hint depends on the image: only the full image runs OCR.
  const NO_TEXT_LITE =
    "No text found. If this is a scanned PDF, it needs the full version (OCR).";
  const NO_TEXT_FULL =
    "No text found, even after OCR. The page may be blank, or the scan too faint to read.";

  const state = {
    items: [],
    nextId: 1,
    running: false,
    selectedId: null,
    view: "raw", // "raw" (the default for every file) or "rendered" (the Preview choice)
    controller: null,
    copyTimer: null,
    noTextHint: NO_TEXT_LITE,
  };

  // --- helpers ---------------------------------------------------------------------

  function announce(message) {
    // Clearing first makes screen readers re-announce identical text.
    els.announcer.textContent = "";
    window.setTimeout(() => {
      els.announcer.textContent = message;
    }, 50);
  }

  function showNotice(message) {
    els.notice.textContent = message;
    els.notice.hidden = !message;
    if (message) announce(message);
  }

  function seconds(ms) {
    return (ms / 1000).toFixed(1);
  }

  function filenameFrom(response, fallback) {
    const header = response.headers.get("Content-Disposition") || "";
    const star = /filename\*=UTF-8''([^;]+)/i.exec(header);
    if (star) {
      try {
        return decodeURIComponent(star[1]);
      } catch (_) {
        /* fall through to the plain filename */
      }
    }
    const plain = /filename="([^"]+)"/i.exec(header);
    return plain ? plain[1] : fallback;
  }

  function saveBlob(blob, name) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 10000);
  }

  async function readError(response) {
    let code = "server";
    let message = "";
    try {
      const body = await response.json();
      if (body && body.error) {
        code = body.error.code || code;
        message = body.error.message || "";
      }
    } catch (_) {
      /* not JSON: keep the generic server error */
    }
    return {
      code,
      message: message || ERROR_MESSAGES[code] || ERROR_MESSAGES.server,
      reference: response.headers.get("X-Request-Id") || "",
    };
  }

  // --- startup: settings from the server ----------------------------------------------

  async function loadInfo() {
    try {
      const response = await fetch("/api/info");
      if (!response.ok) throw new Error("info failed");
      applyInfo(await response.json());
    } catch (_) {
      showNotice("Couldn't load settings from docmd. You can still try converting files.");
    }
  }

  function applyInfo(info) {
    if (info.variant === "full") state.noTextHint = NO_TEXT_FULL;
    const engines = info.engines || {};
    const names = Object.keys(engines);

    for (const name of names) {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = ENGINE_LABELS[name] || name;
      els.engine.append(option);
    }

    const extensions = new Set(names.flatMap((name) => engines[name]));
    els.input.accept = [...extensions].join(",");

    const shown = new Set();
    const labels = [];
    for (const [label, exts] of TYPE_GROUPS) {
      if (exts.some((ext) => extensions.has(ext))) {
        labels.push(label);
        exts.forEach((ext) => shown.add(ext));
      }
    }
    const hasMore = [...extensions].some((ext) => !shown.has(ext));
    const limit = info.limits && info.limits.max_upload_mb;
    let text = labels.join(", ") + (hasMore ? " and more" : "");
    if (limit) text += ` · up to ${limit} MB`;
    els.hint.textContent = text;
  }

  // --- rows ---------------------------------------------------------------------------

  function addItem(file) {
    const item = {
      id: state.nextId++,
      file,
      name: file.name,
      status: "queued",
      message: "",
      markdown: "",
      outName: "",
      durationMs: 0,
      warnings: 0,
      nodes: {},
    };
    buildRow(item);
    state.items.push(item);
    els.list.scrollTop = 0; // the newest file is on top: make sure it is in view
    return item;
  }

  // A row is one button: choosing a file shows its raw Markdown on the right. Download, Copy
  // and the formatted Preview live in the right pane and act on the chosen file. New rows go
  // to the top, so the newest file is always the first one in the list.
  function buildRow(item) {
    const row = document.createElement("li");
    row.className = "file";

    const choose = document.createElement("button");
    choose.type = "button";
    choose.className = "file-select";
    choose.addEventListener("click", () => select(item.id));

    const name = document.createElement("span");
    name.className = "file-name";
    name.textContent = item.name;

    const status = document.createElement("span");
    status.className = "file-status";

    choose.append(name, status);
    row.append(choose);
    els.list.prepend(row);

    item.nodes = { row, choose, status, progress: null };
    renderRow(item);
  }

  function renderRow(item) {
    const { row, choose, status, progress } = item.nodes;
    row.classList.remove("is-done", "is-warn", "is-error");
    row.classList.toggle("is-selected", state.selectedId === item.id);

    // Only a converted file can be chosen. Other rows stay in the tab order off, but their
    // status is still read out, and a click on them does nothing.
    const finished = item.status === "done";
    choose.setAttribute("aria-disabled", String(!finished));
    choose.tabIndex = finished ? 0 : -1;

    if (item.status === "queued") {
      status.textContent = "Waiting…";
    } else if (item.status === "converting") {
      status.textContent = "Converting…";
    } else if (item.status === "error") {
      row.classList.add("is-error");
      status.textContent = item.message;
    } else if (item.markdown.trim() === "") {
      row.classList.add("is-warn");
      status.textContent = state.noTextHint;
    } else {
      row.classList.add("is-done");
      const warning = item.warnings > 0 ? ", with a warning" : "";
      status.textContent = `Converted in ${seconds(item.durationMs)} s${warning}`;
    }

    if (item.status === "converting" && !progress) {
      item.nodes.progress = document.createElement("div");
      item.nodes.progress.className = "progress";
      item.nodes.progress.setAttribute("role", "presentation");
      row.append(item.nodes.progress);
    } else if (item.status !== "converting" && progress) {
      progress.remove();
      item.nodes.progress = null;
    }

    choose.setAttribute("aria-pressed", String(state.selectedId === item.id));
  }

  // The toolbar is always on screen, so nothing jumps when the first file arrives. Its
  // buttons are disabled, not hidden, while there is nothing for them to act on.
  function renderChrome() {
    els.clear.disabled = state.items.length === 0;
    els.downloadAll.disabled = !state.items.some((item) => item.status === "done");
  }

  // --- conversion queue --------------------------------------------------------------------

  function addFiles(fileList) {
    const files = Array.from(fileList);
    if (files.length === 0) return;
    showNotice("");
    files.forEach(addItem);
    renderChrome();
    processQueue();
  }

  async function processQueue() {
    if (state.running) return;
    state.running = true;
    let converted = 0;
    let failed = 0;
    try {
      let next;
      while ((next = state.items.find((item) => item.status === "queued"))) {
        const ok = await convert(next);
        if (ok === null) return; // aborted by "Clear list"
        if (ok) converted += 1;
        else failed += 1;
        renderChrome();
      }
    } finally {
      state.running = false;
    }
    announce(summary(converted, failed));
  }

  function summary(converted, failed) {
    const noun = (n) => `${n} ${n === 1 ? "file" : "files"}`;
    if (failed === 0) return `${noun(converted)} converted.`;
    if (converted === 0) return `${noun(failed)} could not be converted.`;
    return `${noun(converted)} converted, ${failed} failed.`;
  }

  // Returns true on success, false on failure, null if cancelled.
  async function convert(item) {
    item.status = "converting";
    renderRow(item);

    const form = new FormData();
    form.append("file", item.file, item.file.name);
    form.append("engine", els.engine.value);

    state.controller = new AbortController();
    try {
      const response = await fetch("/api/convert", {
        method: "POST",
        body: form,
        signal: state.controller.signal,
      });
      if (!response.ok) {
        const error = await readError(response);
        return fail(item, error.message, error.reference);
      }
      item.markdown = await response.text();
      item.outName = filenameFrom(response, item.name.replace(/\.[^.]*$/, "") + ".md");
      item.durationMs = Number(response.headers.get("X-Docmd-Duration-Ms")) || 0;
      item.warnings = Number(response.headers.get("X-Docmd-Warnings")) || 0;
      item.status = "done";
      renderRow(item);
      if (state.selectedId === null) select(item.id);
      return true;
    } catch (error) {
      if (error && error.name === "AbortError") return null;
      return fail(item, ERROR_MESSAGES.network);
    } finally {
      state.controller = null;
    }
  }

  // The reference is the request id: quoting it lets an admin find this request in the logs.
  function fail(item, message, reference) {
    item.status = "error";
    item.message = reference ? `${message} Reference: ${reference}` : message;
    renderRow(item);
    announce(`${item.name} could not be converted. ${message}`);
    return false;
  }

  // --- preview, copy, download ------------------------------------------------------------------

  function selectedItem() {
    return state.items.find((candidate) => candidate.id === state.selectedId);
  }

  // Choosing a file always starts with its raw Markdown, whatever view the last one was in.
  function select(id) {
    const item = state.items.find((candidate) => candidate.id === id);
    if (!item || item.status !== "done") return;
    state.selectedId = id;
    els.previewName.textContent = item.outName;
    els.previewText.textContent = item.markdown;
    els.preview.classList.remove("is-idle");
    els.copy.disabled = false;
    els.render.disabled = false;
    els.download.disabled = false;
    resetCopyButton();
    setView("raw");
    state.items.forEach(renderRow);
  }

  // The two views share one pane. The formatted one is built only when it is asked for.
  function setView(view) {
    state.view = view;
    const formatted = view === "rendered";
    els.rendered.hidden = !formatted;
    els.previewText.hidden = formatted;
    els.render.setAttribute("aria-pressed", String(formatted));
    els.render.title = formatted ? "Back to the raw Markdown" : "Show the formatted preview";
    els.previewText.scrollTop = 0; // a new file or view starts at its top
    els.rendered.scrollTop = 0;
    if (formatted && !window.docmdMarkdown) {
      showNotice("The formatted preview isn't available. Reload the page and try again.");
      setView("raw");
    } else if (formatted) {
      const item = selectedItem();
      els.rendered.replaceChildren(...buildBlocks(window.docmdMarkdown.parse(item ? item.markdown : "")));
    } else {
      els.rendered.replaceChildren();
    }
  }

  // Builds DOM nodes from the parser's tree. Text only ever goes in through createTextNode or
  // textContent, and a link address is re-checked here, so nothing in a document can become
  // markup, script or a style.
  function buildInline(nodes) {
    return nodes.map((node) => {
      if (node.t === "text") return document.createTextNode(node.v);
      if (node.t === "image") {
        const image = document.createElement("span");
        image.className = "md-image";
        image.textContent = node.alt ? `[image: ${node.alt}]` : "[image]";
        return image;
      }
      const tag = { code: "code", strong: "strong", em: "em", link: "a" }[node.t];
      const element = document.createElement(tag);
      if (node.t === "code") {
        element.textContent = node.v;
      } else {
        element.append(...buildInline(node.c));
      }
      if (node.t === "link") {
        if (!window.docmdMarkdown.isSafeUrl(node.href)) return document.createTextNode(element.textContent);
        element.setAttribute("href", node.href);
        element.setAttribute("target", "_blank");
        element.setAttribute("rel", "noopener noreferrer");
      }
      return element;
    });
  }

  function buildBlocks(blocks) {
    return blocks.map((block) => {
      let element;
      if (block.type === "heading") {
        // The page's own headings use h1 and h2, so a document's top heading is an h3.
        element = document.createElement(`h${Math.min(block.level + 2, 6)}`);
        element.className = `md-h${block.level}`;
        element.append(...buildInline(block.inline));
      } else if (block.type === "paragraph") {
        element = document.createElement("p");
        element.append(...buildInline(block.inline));
      } else if (block.type === "list") {
        element = document.createElement(block.ordered ? "ol" : "ul");
        for (const item of block.items) {
          const li = document.createElement("li");
          li.append(...buildBlocks(item.blocks));
          element.append(li);
        }
      } else if (block.type === "code") {
        element = document.createElement("pre");
        const code = document.createElement("code");
        code.textContent = block.text;
        element.append(code);
      } else if (block.type === "quote") {
        element = document.createElement("blockquote");
        element.append(...buildBlocks(block.blocks));
      } else if (block.type === "table") {
        element = buildTable(block);
      } else {
        element = document.createElement("hr");
      }
      return element;
    });
  }

  function buildTable(block) {
    const wrap = document.createElement("div");
    wrap.className = "md-table";
    const table = document.createElement("table");
    const row = (cells, tag, parent) => {
      const tr = document.createElement("tr");
      cells.forEach((cell, column) => {
        const td = document.createElement(tag);
        if (block.align[column] !== "left") td.className = `is-${block.align[column]}`;
        td.append(...buildInline(cell));
        tr.append(td);
      });
      parent.append(tr);
    };
    const head = document.createElement("thead");
    row(block.head, "th", head);
    const body = document.createElement("tbody");
    block.rows.forEach((cells) => row(cells, "td", body));
    table.append(head, body);
    wrap.append(table);
    return wrap;
  }

  function resetCopyButton() {
    window.clearTimeout(state.copyTimer);
    els.copy.textContent = "Copy Markdown";
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {
      // The Clipboard API needs a secure context; plain-HTTP LAN use falls back here.
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.className = "offscreen";
      document.body.append(area);
      area.select();
      let ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (_) {
        ok = false;
      }
      area.remove();
      return ok;
    }
  }

  async function onCopy() {
    const item = selectedItem();
    if (!item) return;
    if (await copyText(item.markdown)) {
      els.copy.textContent = "Copied";
      announce("Markdown copied to the clipboard.");
      window.clearTimeout(state.copyTimer);
      state.copyTimer = window.setTimeout(resetCopyButton, 2000);
    } else {
      showNotice("Couldn't copy automatically. Select the text in the preview and copy it.");
    }
  }

  function downloadItem(item) {
    saveBlob(new Blob([item.markdown], { type: "text/markdown;charset=utf-8" }), item.outName);
  }

  async function downloadAll() {
    const files = state.items
      .filter((item) => item.status === "done")
      .map((item) => ({ name: item.outName, content: item.markdown }));
    if (files.length === 0) return;

    els.downloadAll.disabled = true;
    try {
      const response = await fetch("/api/bundle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ files }),
      });
      if (!response.ok) {
        showNotice((await readError(response)).message);
        return;
      }
      saveBlob(await response.blob(), filenameFrom(response, "docmd-markdown.zip"));
      announce(`Downloaded ${files.length} ${files.length === 1 ? "file" : "files"} as a zip.`);
    } catch (_) {
      showNotice(ERROR_MESSAGES.network);
    } finally {
      renderChrome();
    }
  }

  function clearList() {
    if (state.controller) state.controller.abort();
    state.items = [];
    state.selectedId = null;
    els.list.replaceChildren();
    els.previewName.textContent = "Preview";
    els.previewText.textContent = "";
    els.preview.classList.add("is-idle");
    els.copy.disabled = true;
    els.render.disabled = true;
    els.download.disabled = true;
    resetCopyButton();
    setView("raw");
    showNotice("");
    renderChrome();
    announce("List cleared.");
    els.drop.focus();
  }

  // --- wiring ------------------------------------------------------------------------------------------

  els.drop.addEventListener("click", () => els.input.click());
  els.drop.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      els.input.click();
    }
  });
  els.input.addEventListener("change", () => {
    addFiles(els.input.files);
    els.input.value = ""; // lets the same file be chosen again
  });

  els.drop.addEventListener("dragenter", (event) => {
    event.preventDefault();
    els.drop.classList.add("is-over");
  });
  els.drop.addEventListener("dragover", (event) => {
    event.preventDefault();
    els.drop.classList.add("is-over");
  });
  els.drop.addEventListener("dragleave", (event) => {
    if (!els.drop.contains(event.relatedTarget)) els.drop.classList.remove("is-over");
  });
  els.drop.addEventListener("drop", (event) => {
    event.preventDefault();
    els.drop.classList.remove("is-over");
    addFiles(event.dataTransfer.files);
  });
  // A file dropped outside the zone must not make the browser navigate away from the page.
  for (const type of ["dragover", "drop"]) {
    window.addEventListener(type, (event) => event.preventDefault());
  }

  els.copy.addEventListener("click", onCopy);
  els.render.addEventListener("click", () => setView(state.view === "raw" ? "rendered" : "raw"));
  els.download.addEventListener("click", () => {
    const item = selectedItem();
    if (item) downloadItem(item);
  });
  els.downloadAll.addEventListener("click", downloadAll);
  els.clear.addEventListener("click", clearList);

  loadInfo();
})();
