"use strict";
(() => {
  const meta = (name) => document.querySelector(`meta[name="app-${name}"]`)?.content ?? "";
  const MODE = meta("mode"); // "static" (GitHub Pages, runs in the browser) or "server" (local dashboard)
  const ROOT = meta("root") || "./";
  const TOKEN = meta("token");
  const PRESET = meta("tool");
  const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.26.4/full/";
  const FX = window.FX || { thumb: () => document.createElement("span"), observe() {}, toggleTheme() {} };
  const CATS = {
    files: "Files", "pdf-docs": "PDF & Docs", github: "GitHub", email: "Email", "web-scraping": "Web",
    "notion-productivity": "Productivity", data: "Data", system: "System", security: "Security",
    media: "Media", text: "Text", devops: "DevOps",
  };
  const SAMPLES = {
    "notes.txt": "buy milk\nbuy eggs\nbuy milk\ncall mum\n",
    "notes copy.txt": "buy milk\nbuy eggs\nbuy milk\ncall mum\n",
    "Report Final (1).CSV": "name,score\nada,10\nlin,7\nada,10\n",
    "Holiday Photo 01.JPG": "fake-image-bytes-1",
    "Holiday Photo 02.JPG": "fake-image-bytes-2",
    "readme.md": "# Sample\n\nHello from the sample workspace.\n\n## Usage\n\nRun a tool on this folder.\n",
  };
  const app = document.getElementById("app");
  const toastEl = document.getElementById("toast");
  let catalog = { tools: [], repo: "", cwd: "" };

  /* ---------- helpers ---------- */
  function h(tag, props = {}, ...kids) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (value == null || value === false) continue;
      if (key === "class") el.className = value;
      else if (key === "text") el.textContent = value;
      else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
      else el.setAttribute(key, value === true ? "" : value);
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid);
    return el;
  }
  const NS = "http://www.w3.org/2000/svg";
  function arrow() {
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(NS, "path");
    for (const [k, v] of Object.entries({ d: "M3.5 12.5L12.5 3.5M5 3.5h7.5V11", fill: "none", stroke: "currentColor", "stroke-width": "1.4", "stroke-linecap": "round", "stroke-linejoin": "round" })) path.setAttribute(k, v);
    svg.append(path);
    return svg;
  }
  const withVar = (el, name, value) => { el.style.setProperty(name, String(value)); return el; };
  const line = (index, ...kids) => h("span", { class: "line" }, withVar(h("span", {}, kids), "--d", index));
  const panelTitle = (num, text) => h("h2", {}, h("span", { class: "num" }, num), text);
  const quote = (s) => (/^[\w@%+=:,./\\-]+$/.test(s) ? s : `"${s.replace(/"/g, '\\"')}"`);
  const pyFile = (tool) => `${tool.name.replaceAll("-", "_")}.py`;
  const home = () => (MODE === "static" ? ROOT : "#");
  const toolHref = (tool) => (MODE === "static" ? `${ROOT}tools/${tool.id}/` : `#${tool.id}`);
  const runsHere = (tool) => MODE === "server" || tool.browser?.ok;
  let toastTimer;
  function toast(message) {
    toastEl.textContent = message;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2200);
  }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); toast("Copied"); } catch { toast("Couldn't copy. Select the text and copy it."); }
  }
  const store = {
    get(key) { try { return JSON.parse(localStorage.getItem(key)); } catch { return null; } },
    set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage unavailable */ } },
  };

  /* ---------- argument handling (mirrors web/dashboard.py build_argv) ---------- */
  function buildArgv(args, values) {
    const options = [], positionals = [];
    for (const arg of args) {
      const value = values[arg.dest];
      const items = (Array.isArray(value) ? value : [value]).filter((v) => v !== null && v !== undefined && v !== "" && v !== false).map(String);
      if (arg.positional) {
        if (arg.required && !items.length) throw new Error(`${arg.metavar || arg.dest} is required`);
        positionals.push(...items);
        continue;
      }
      const flag = [...arg.flags].sort((a, b) => b.length - a.length)[0];
      if (arg.kind === "flag") { if (value === true) options.push(flag); continue; }
      if (arg.required && !items.length) throw new Error(`${flag} is required`);
      if (arg.kind === "multi" && arg.nargs) { if (items.length) options.push(flag, ...items); }
      else for (const item of items) options.push(flag, item);
    }
    return positionals.length ? [...options, "--", ...positionals] : options;
  }

  /* ---------- Pyodide (in-browser Python) ---------- */
  let pyodidePromise;
  function getPyodide() {
    pyodidePromise ??= new Promise((resolve, reject) => {
      const script = h("script", { src: `${PYODIDE}pyodide.js` });
      script.onload = () => window.loadPyodide({ indexURL: PYODIDE }).then(resolve, reject);
      script.onerror = () => reject(new Error("Couldn't download Python for the browser. Check your connection."));
      document.head.append(script);
    });
    return pyodidePromise;
  }
  const RUNNER = `
import contextlib, io, json, os, runpy, sys, traceback
os.chdir('/work')
sys.argv = [tool_path] + json.loads(argv_json)
sys.path.insert(0, os.path.dirname(tool_path))
sys.stdin = io.TextIOWrapper(io.BytesIO(stdin_text.encode('utf-8')), encoding='utf-8')
out, err = io.StringIO(), io.StringIO()
code = 0
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
    try:
        runpy.run_path(tool_path, run_name='__main__')
    except SystemExit as exc:
        if exc.code is None:
            code = 0
        elif isinstance(exc.code, int):
            code = exc.code
        else:
            print(exc.code, file=sys.stderr)
            code = 1
    except BaseException:
        traceback.print_exc()
        code = 1
files = []
for base, _, names in os.walk('/work'):
    for name in names:
        full = os.path.join(base, name)
        files.append([full[len('/work/'):], os.path.getsize(full)])
json.dumps({'code': code, 'stdout': out.getvalue(), 'stderr': err.getvalue(), 'files': sorted(files)})
`;
  async function runInBrowser(tool, argv, stdin, uploads) {
    const started = performance.now();
    const py = await getPyodide();
    for (const name of tool.browser?.packages || []) {
      try {
        await py.loadPackage(name); // bundled with Pyodide
      } catch {
        await py.loadPackage("micropip"); // not bundled: install the pure-Python package from PyPI
        await py.pyimport("micropip").install(name);
      }
    }
    const response = await fetch(ROOT + tool.source);
    if (!response.ok) throw new Error("Couldn't load the tool's source code.");
    py.FS.mkdirTree("/tool");
    py.FS.writeFile(`/tool/${pyFile(tool)}`, await response.text());
    // A previous run leaves the process inside /work, and a folder can't be removed while it is
    // the current directory, so step out first and don't fail if anything is left behind.
    py.runPython("import os, shutil\nos.chdir('/')\nshutil.rmtree('/work', ignore_errors=True)\nos.makedirs('/work', exist_ok=True)");
    for (const [path, file] of uploads) {
      if (path.endsWith("/")) { py.FS.mkdirTree(`/work/${path}`); continue; }
      const dir = path.split("/").slice(0, -1).join("/");
      if (dir) py.FS.mkdirTree(`/work/${dir}`);
      py.FS.writeFile(`/work/${path}`, new Uint8Array(await file.arrayBuffer()));
    }
    py.globals.set("tool_path", `/tool/${pyFile(tool)}`);
    py.globals.set("argv_json", JSON.stringify(argv));
    py.globals.set("stdin_text", stdin);
    const result = JSON.parse(py.runPython(RUNNER));
    return {
      exit_code: result.code, stdout: result.stdout, stderr: result.stderr, timed_out: false,
      seconds: Math.round((performance.now() - started) / 10) / 100,
      files: result.files.map(([path, size]) => ({ path, size, isNew: !uploads.has(path) || uploads.get(path).size !== size })),
    };
  }
  async function runOnServer(tool, values, stdin) {
    const reply = await fetch("api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Dashboard-Token": TOKEN },
      body: JSON.stringify({ script: tool.id, values, stdin }),
    });
    const body = await reply.json();
    if (!reply.ok) throw new Error(body.error || "The server refused that request.");
    return body;
  }

  /* ---------- catalog ---------- */
  async function loadCatalog() {
    const reply = await fetch(MODE === "static" ? `${ROOT}data/tools.json` : "api/scripts");
    if (!reply.ok) throw new Error("Couldn't load the tool list.");
    const data = await reply.json();
    catalog = { tools: data.tools || data.scripts || [], repo: data.repo || "", cwd: data.cwd || "", samples: data.samples || {} };
  }

  /* ---------- shared chrome ---------- */
  function topbar() {
    return h("header", { class: "top" },
      h("a", { class: "logo", href: home(), "aria-label": "Daily Automation Scripts, home" }, "Daily", h("em", {}, "Automation"), h("sup", {}, "300")),
      h("nav", { class: "nav", "aria-label": "Site" },
        h("a", { href: MODE === "static" ? `${ROOT}#tools` : "#", class: "hide-sm" }, "Tools"),
        h("button", { class: "search-btn hide-sm", type: "button", onclick: openPalette },
          "Search", h("span", { class: "kbd" }, /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘K" : "Ctrl K")),
        catalog.repo && h("a", { href: catalog.repo, rel: "noopener" }, "GitHub"),
        h("button", { class: "icon-btn", type: "button", "aria-label": "Switch light and dark theme", onclick: () => FX.toggleTheme() }, "◐")));
  }
  function footer() {
    return h("footer", { class: "foot" },
      h("a", { class: "foot-big", href: catalog.repo || home() }, "Daily Automation"),
      h("div", { class: "foot-row" },
        h("span", {}, "MIT licensed. Built one script a day."),
        h("span", {}, MODE === "static" ? "Runs in your browser. Your files never leave your device." : "Running locally on your computer.")));
  }
  function mount(...nodes) {
    app.replaceChildren(h("div", { class: "wrap" }, topbar(), h("main", { id: "main" }, nodes), footer()));
    window.scrollTo(0, 0);
    FX.observe(app);
  }
  function pills(tool) {
    return h("div", { class: "pills" },
      tool.day && h("span", { class: "pill" }, `Day ${tool.day}`),
      h("span", { class: "pill" }, CATS[tool.category] || tool.category),
      h("span", { class: `pill ${runsHere(tool) ? "ok" : "local"}` }, MODE === "server" ? "Runs here" : runsHere(tool) ? "Runs in browser" : "Local only"));
  }

  function card(t, index) {
    const item = h("li", { class: "card", "data-reveal": "" },
      h("a", { class: "card-link", href: toolHref(t), "data-tilt": "" },
        h("figure", { class: "thumb" }, FX.thumb(t.name, t.category),
          h("span", { class: "tag" }, t.day ? `Day ${t.day}` : (CATS[t.category] || t.category)),
          runsHere(t) && h("span", { class: "tag live" }, MODE === "server" ? "Local" : "Live")),
        h("div", { class: "card-meta" }, h("h3", {}, t.name), h("span", { class: "arrow" }, arrow())),
        h("p", { class: "sub" }, t.summary || "Open to see what it does.")));
    return withVar(item, "--i", index % 8);
  }

  /* Art preview that follows the pointer over the category list */
  let peekEl;
  function peek(tool) {
    if (!FX.fine || FX.reduce) return;
    if (!peekEl) {
      peekEl = h("div", { class: "peek", "aria-hidden": "true" });
      document.body.append(peekEl);
      addEventListener("pointermove", (e) => {
        peekEl.style.transform = `translate3d(${e.clientX + 28}px, ${e.clientY - 70}px, 0)`;
      });
    }
    peekEl.classList.toggle("show", !!tool);
    if (tool) peekEl.replaceChildren(FX.thumb(tool.name, tool.category));
  }

  /* Command palette: Ctrl/Cmd+K or / */
  let palette;
  const closePalette = () => palette?.root.classList.remove("open");
  function openPalette() {
    if (!palette) {
      const input = h("input", { class: "pi", type: "text", placeholder: "Jump to a tool…", "aria-label": "Search tools", autocomplete: "off", spellcheck: "false" });
      const list = h("ul", { role: "listbox", "aria-label": "Matching tools" });
      const root = h("div", { class: "palette", onclick: (e) => { if (e.target === root) closePalette(); } },
        h("div", { class: "palette-box", role: "dialog", "aria-modal": "true", "aria-label": "Search tools" }, input, list,
          h("p", { class: "help pal-foot" }, "↑ ↓ to move · Enter to open · Esc to close")));
      document.body.append(root);
      let sel = 0, shown = [];
      const draw = () => {
        const q = input.value.trim().toLowerCase();
        shown = catalog.tools.filter((t) => !q || `${t.name} ${t.summary} ${t.category}`.toLowerCase().includes(q)).slice(0, 8);
        sel = Math.min(sel, Math.max(0, shown.length - 1));
        list.replaceChildren(...(shown.length ? shown.map((t, i) => h("li", { role: "option", "aria-selected": String(i === sel) },
          h("a", { href: toolHref(t), onclick: closePalette }, h("span", {}, t.name), h("span", { class: "help" }, CATS[t.category] || t.category))))
          : [h("li", { class: "help pal-empty" }, "No match. Try another word.")]));
      };
      input.addEventListener("input", () => { sel = 0; draw(); });
      input.addEventListener("keydown", (e) => {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + shown.length) % Math.max(1, shown.length);
          draw();
        } else if (e.key === "Enter" && shown[sel]) { location.href = toolHref(shown[sel]); closePalette(); }
        else if (e.key === "Escape") closePalette();
      });
      palette = { root, input, draw };
    }
    palette.root.classList.add("open");
    palette.input.value = "";
    palette.draw();
    palette.input.focus();
  }
  addEventListener("keydown", (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName ?? "");
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); }
    else if (e.key === "/" && !typing) { e.preventDefault(); openPalette(); }
    else if (e.key === "Escape") closePalette();
  });

  function outBlock(text, cls) {
    const pre = h("pre", { class: cls });
    text.replace(/\n$/, "").split("\n").forEach((ln, i) => {
      if (i < 80) pre.append(withVar(h("span", { class: "ln" }, ln || " "), "--i", i));
      else pre.append(`${ln}\n`);
    });
    return pre;
  }

  /* ---------- home ---------- */
  function renderHome() {
    document.title = "Daily Automation Scripts";
    const tools = catalog.tools;
    const cats = [...new Set(tools.map((t) => t.category))].sort();
    let query = "", active = "all";
    const grid = h("ul", { class: "grid", "aria-label": "Tools" });
    const count = h("p", { class: "count", role: "status" });
    const chips = h("div", { class: "chips", role: "group", "aria-label": "Filter by category" });
    const countIn = (cat) => tools.filter((t) => cat === "all" || t.category === cat).length;

    const draw = () => {
      const q = query.trim().toLowerCase();
      const shown = tools.filter((t) => (active === "all" || t.category === active)
        && (!q || `${t.name} ${t.summary} ${t.category}`.toLowerCase().includes(q)));
      grid.replaceChildren(...(shown.length ? shown.map(card) : [h("li", { class: "empty" }, "Nothing matches that. Try another word.")]));
      count.textContent = `${shown.length} of ${tools.length}`;
      for (const chip of chips.children) chip.setAttribute("aria-pressed", String(chip.dataset.cat === active));
      FX.observe(grid);
    };
    for (const cat of ["all", ...cats]) {
      chips.append(h("button", { class: "chip", type: "button", "data-cat": cat, "aria-pressed": "false",
        onclick: () => { active = cat; draw(); } }, cat === "all" ? "All" : (CATS[cat] || cat), h("sup", {}, String(countIn(cat)))));
    }
    const picks = [0, Math.floor(tools.length / 2), tools.length - 1].map((i) => tools[i]).filter(Boolean);
    const rows = cats.map((cat, i) => {
      const first = tools.find((t) => t.category === cat);
      const row = h("button", { class: "cat-row", type: "button", onclick: () => {
        active = cat; draw(); peek(null);
        document.getElementById("tools").scrollIntoView({ behavior: FX.reduce ? "auto" : "smooth" });
      } },
        h("span", { class: "n" }, String(i + 1).padStart(2, "0")), h("span", { class: "name" }, CATS[cat] || cat),
        h("span", { class: "c" }, `${countIn(cat)} ${countIn(cat) === 1 ? "tool" : "tools"}`), h("span", { class: "arrow" }, arrow()));
      row.addEventListener("pointerenter", () => peek(first));
      row.addEventListener("pointerleave", () => peek(null));
      return row;
    });
    const words = ["Rename", "Dedupe", "Organize", "Clean", "Count", "Convert", "Sort", "Scan", "Back up", "Report"];
    const ticker = [...words, ...words].map((w) => h("span", {}, w));
    const runnable = tools.filter(runsHere).length;

    mount(
      h("section", { class: "hero" },
        h("div", { class: "hero-art", "aria-hidden": "true" }, picks.map((t, i) => withVar(h("div", { class: "tile" }, FX.thumb(t.name, t.category)), "--k", i))),
        h("p", { class: "eyebrow" }, h("b", {}, "Collection"), h("span", {}, "30 days"), h("span", {}, "300 scripts"), h("span", {}, MODE === "static" ? "Runs in the browser" : "Runs on this computer")),
        h("h1", { class: "display" }, line(0, "Small scripts"), line(1, h("em", {}, "for big"), " boring"), line(2, "jobs.")),
        h("div", { class: "hero-foot" },
          h("p", { class: "lede", "data-reveal": "" }, MODE === "static"
            ? "Tested Python tools for the dull stuff, from renaming files to cleaning CSVs. Pick one and run it right here. No install, no upload."
            : "Tested Python tools for the dull stuff, from renaming files to cleaning CSVs. Pick one and run it on this computer."),
          h("div", { class: "stats", "data-reveal": "" },
            h("div", { class: "stat" }, h("b", { "data-count": String(tools.length) }, "0"), h("span", {}, "tools live")),
            h("div", { class: "stat" }, h("b", { "data-count": String(cats.length) }, "0"), h("span", {}, "categories")),
            h("div", { class: "stat" }, h("b", { "data-count": String(runnable) }, "0"), h("span", {}, MODE === "static" ? "in browser" : "runnable"))),
          h("a", { class: "cue", href: "#tools" }, h("i", {}), "Scroll"))),
      h("div", { class: "ticker", "aria-hidden": "true" }, h("div", {}, ticker)),
      h("section", { class: "index", "aria-label": "Browse by category", "data-reveal": "" }, rows),
      h("section", { class: "filters", id: "tools" },
        h("div", {}, h("span", { class: "label" }, "Filters"), chips),
        h("div", {}, h("label", { class: "label", for: "q" }, "Search"),
          h("input", { id: "q", class: "search", type: "search", placeholder: "Try “rename” or “csv”", autocomplete: "off",
            oninput: (e) => { query = e.target.value; draw(); } }))),
      h("div", { class: "list-head" }, h("h2", {}, "All tools"), count),
      grid,
      h("section", { class: "band", "data-reveal": "" },
        h("h2", {}, "Python that runs ", h("em", {}, "inside"), " your tab."),
        h("div", { class: "steps" },
          h("div", { class: "step" }, h("b", {}, "01"), h("p", {}, "Pick a tool and add a few files, or use the sample set.")),
          h("div", { class: "step" }, h("b", {}, "02"), h("p", {}, "Preview first. Every tool that changes files is a dry run by default.")),
          h("div", { class: "step" }, h("b", {}, "03"), h("p", {}, "Download the results. Nothing is uploaded anywhere."))
        )));
    draw();
  }

  /* ---------- tool page ---------- */
  function field(arg, getters, saved) {
    const id = `f-${arg.dest}`;
    const label = arg.flags.length ? arg.flags[arg.flags.length - 1] : (arg.metavar || arg.dest);
    const start = saved[arg.dest] ?? arg.default;
    const help = arg.help && h("p", { class: "help", id: `${id}-help` }, arg.help);
    const describedBy = arg.help ? `${id}-help` : null;
    if (arg.kind === "flag") {
      const box = h("input", { type: "checkbox", id, role: "switch", "aria-describedby": describedBy, checked: start === true });
      getters[arg.dest] = () => box.checked;
      return h("div", { class: "field" }, h("div", { class: "switch" }, h("label", { for: id }, h("code", {}, label)), box), help);
    }
    let control;
    // An optional choice with no default must start on "default" (send nothing), not on the first item.
    const noDefault = !arg.required && (arg.default === null || arg.default === undefined);
    const options = arg.choices ? (noDefault && arg.kind !== "multi" ? ["", ...arg.choices] : arg.choices) : null;
    const optionLabel = (c) => (c === "" ? "default" : String(c));
    if (arg.choices && arg.kind === "multi") {
      const chosen = new Set((Array.isArray(start) ? start : []).map(String));
      control = h("div", { class: "seg", role: "group", "aria-labelledby": `${id}-l` },
        arg.choices.flatMap((c, i) => [
          h("input", { type: "checkbox", id: `${id}-${i}`, value: c, checked: chosen.has(String(c)) }),
          h("label", { for: `${id}-${i}` }, String(c))]));
      getters[arg.dest] = () => [...control.querySelectorAll("input:checked")].map((box) => box.value);
    } else if (options && options.length <= 6) {
      const name = `r-${arg.dest}`;
      const choose = start ?? options[0];
      control = h("div", { class: "seg", role: "radiogroup", "aria-labelledby": `${id}-l` },
        options.flatMap((c, i) => [
          h("input", { type: "radio", name, id: `${id}-${i}`, value: c, checked: String(c) === String(choose) }),
          h("label", { for: `${id}-${i}` }, optionLabel(c))]));
      getters[arg.dest] = () => control.querySelector("input:checked")?.value ?? "";
    } else if (options) {
      control = h("select", { id, "aria-describedby": describedBy }, options.map((c) => h("option", { value: c, selected: String(c) === String(start ?? options[0]) }, optionLabel(c))));
      getters[arg.dest] = () => control.value;
    } else if (arg.kind === "multi") {
      control = h("textarea", { id, "aria-describedby": describedBy, placeholder: "One value per line", spellcheck: "false" });
      control.value = Array.isArray(start) ? start.join("\n") : "";
      getters[arg.dest] = () => control.value.split("\n").map((s) => s.trim()).filter(Boolean);
    } else if (typeof start === "string" && start.includes("\n")) {
      // A single-line input would silently drop the line breaks, so give this value a box.
      control = h("textarea", { id, rows: 4, "aria-describedby": describedBy, spellcheck: "false" });
      control.value = start;
      getters[arg.dest] = () => control.value;
    } else {
      const numeric = arg.type === "int" || arg.type === "float";
      control = h("input", { id, type: numeric ? "number" : "text", step: arg.type === "float" ? "any" : numeric ? "1" : null,
        "aria-describedby": describedBy, spellcheck: "false", autocomplete: "off",
        placeholder: arg.metavar || (arg.type === "Path" ? "path/to/it" : "") });
      control.value = start ?? "";
      getters[arg.dest] = () => control.value;
    }
    return h("div", { class: "field" },
      h("label", { for: id, id: `${id}-l` }, h("code", {}, label), arg.required && h("span", { class: "req" }, "required")), control, help);
  }

  async function renderTool(id) {
    let tool = catalog.tools.find((t) => t.id === id);
    if (!tool) {
      mount(h("div", { class: "tool-hero" }, h("h1", { class: "tool-title" }, "Not found"), h("p", { class: "tool-sum" }, "That tool doesn't exist yet."), h("a", { class: "crumb", href: home() }, "← All tools")));
      return;
    }
    if (!tool.schema) Object.assign(tool, await (await fetch(`api/scripts/${id}`)).json());
    document.title = `${tool.name} · Daily Automation Scripts`;
    const schema = tool.schema || { arguments: [] };
    const sections = tool.sections || {};
    const canRun = runsHere(tool);
    const args = schema.arguments || [];
    const applyArg = args.find((a) => a.dest === "apply" && a.kind === "flag");
    const saved = store.get(`das:${id}`) || {};
    const getters = {};
    const uploads = new Map();

    const form = h("form", { novalidate: true, autocomplete: "off" });
    const stdinBox = tool.stdin ? h("textarea", { id: "stdin-text", placeholder: "Optional: text for the tool to work on", spellcheck: "false" }) : null;
    const cmd = h("pre", { class: "cmd", "aria-label": "Equivalent command" });
    const results = h("section", { class: "panel sticky", "aria-live": "polite" },
      panelTitle("→", "Results"), h("p", { class: "help" }, "Run the tool and the output appears here."));
    const put = (...nodes) => results.replaceChildren(...nodes.flat().filter(Boolean));
    const collect = () => {
      const values = {};
      for (const [dest, get] of Object.entries(getters)) values[dest] = get();
      if (applyArg) values.apply = form.querySelector("input[name=mode]:checked")?.value === "apply";
      return values;
    };
    const updateCmd = () => {
      let text;
      try { text = ["python", `scripts/${tool.category}/${tool.name}/${pyFile(tool)}`, ...buildArgv(args, collect()).map(quote)].join(" "); }
      catch (err) { text = `# ${err.message}`; }
      cmd.textContent = text;
      store.set(`das:${id}`, collect());
    };

    const buildForm = (vals) => {
      for (const key of Object.keys(getters)) delete getters[key];
      form.replaceChildren();
      for (const arg of args) if (arg !== applyArg) form.append(field(arg, getters, vals));
      if (!args.length || (args.length === 1 && applyArg)) form.prepend(h("p", { class: "help" }, "This tool has no extra options."));
      if (applyArg) {
        form.prepend(h("div", { class: "field" }, h("div", { class: "lab" }, h("code", {}, "mode")),
          h("div", { class: "seg", role: "radiogroup", "aria-label": "Mode" },
            h("input", { type: "radio", name: "mode", id: "m-prev", value: "preview", checked: !vals.apply }),
            h("label", { for: "m-prev" }, "Preview (dry run)"),
            h("input", { type: "radio", name: "mode", id: "m-apply", value: "apply", checked: vals.apply === true }),
            h("label", { for: "m-apply" }, "Apply changes")),
          h("p", { class: "help" }, "Preview shows what would happen and changes nothing. Apply really does it.")));
      }
    };
    buildForm(saved);
    const runBtn = h("button", { class: "btn blue", type: "submit", disabled: !canRun, "data-magnetic": "" }, "Run");
    const syncLabel = () => { runBtn.textContent = applyArg && collect().apply ? "Apply changes" : applyArg ? "Preview" : "Run"; };

    let workspace = null;
    let drawFiles = () => {};
    const loadSamples = () => {
      const source = Object.keys(catalog.samples || {}).length ? catalog.samples : SAMPLES;
      for (const [name, content] of Object.entries(source)) {
        if (name.endsWith("/")) uploads.set(name, new File([], name));
        else if (content && content.base64) uploads.set(name, new File([Uint8Array.from(atob(content.base64), (c) => c.charCodeAt(0))], name));
        else uploads.set(name, new File([content], name));
      }
      drawFiles();
    };
    if (MODE === "static" && canRun) {
      const list = h("div", { class: "files" });
      drawFiles = () => list.replaceChildren(...[...uploads].map(([path, file]) =>
        h("div", { class: "file" }, h("span", {}, path.endsWith("/") ? `${path} · empty folder` : `${path} · ${file.size} B`),
          h("button", { class: "btn ghost small", type: "button", onclick: () => { uploads.delete(path); drawFiles(); } }, "Remove"))));
      const add = (files) => { for (const f of files) uploads.set(f.webkitRelativePath || f.name, f); drawFiles(); };
      const pick = (dir) => { const i = h("input", { type: "file", multiple: true, webkitdirectory: dir || null, hidden: true, onchange: () => add(i.files) }); i.click(); };
      workspace = h("section", { class: "panel", "data-reveal": "" }, panelTitle("02", "Workspace"),
        h("p", { class: "about" }, "Add files or a folder. They stay inside your browser and appear to the tool as the current folder, so use ", h("code", {}, "."), " as the path."),
        h("div", { class: "actions" },
          h("button", { class: "btn ghost small", type: "button", onclick: () => pick(false) }, "Add files"),
          h("button", { class: "btn ghost small", type: "button", onclick: () => pick(true) }, "Add a folder"),
          h("button", { class: "btn ghost small", type: "button", onclick: () => { loadSamples(); toast("Sample files added"); } }, "Sample files")),
        list);
    }

    const dialog = h("dialog", {}, h("h2", {}, "Apply changes?"),
      h("p", { class: "help" }, "This will really change files on your computer. Run a preview first if you aren't sure."),
      h("div", { class: "actions" },
        h("button", { class: "btn ghost small", type: "button", onclick: () => dialog.close() }, "Cancel"),
        h("button", { class: "btn danger small", type: "button", onclick: () => { dialog.close(); go(); } }, "Yes, apply")));

    async function go() {
      const values = collect();
      const stdin = stdinBox ? stdinBox.value : "";
      let argv;
      try { argv = buildArgv(args, values); } catch (err) {
        toast(err.message);
        put(panelTitle("→", "Results"), h("span", { class: "status bad" }, "Missing input"),
          h("p", { class: "about" }, `${err.message}.`),
          MODE === "static" && tool.example && h("p", { class: "help" }, "Not sure what to enter? Press “Try an example” and it will fill everything in and run it for you."));
        return;
      }
      runBtn.disabled = true;
      put(panelTitle("→", "Results"), h("span", { class: "status wait" }, MODE === "static" ? "Warming up Python…" : "Running…"), h("div", { class: "bar" }));
      try {
        const res = MODE === "static" ? await runInBrowser(tool, argv, stdin, uploads) : await runOnServer(tool, values, stdin);
        const good = res.exit_code === 0;
        const findings = res.exit_code === 1 && res.stdout.trim() !== ""; // many tools exit 1 to say "I found something"
        const label = res.timed_out ? "Timed out" : good ? `Done · ${res.seconds}s`
          : findings ? `Finished with findings · ${res.seconds}s` : `Exit ${res.exit_code} · ${res.seconds}s`;
        const exampleValues = JSON.stringify(tool.example || {});
        const wantsFiles = MODE === "static" && uploads.size === 0 && !stdin.trim() && (/"\."/.test(exampleValues)
          || Object.keys(catalog.samples || {}).some((name) => exampleValues.includes(JSON.stringify(name))));
        put(panelTitle("→", "Results"),
          h("span", { class: `status ${good ? "" : findings ? "warn" : "bad"}` }, label),
          wantsFiles && h("p", { class: "notice" }, "Your workspace is empty, so there was nothing to work on. Add files above, or press “Try an example”."),
          res.stdout ? outBlock(res.stdout, "out") : h("p", { class: "help" }, "No output."),
          res.stderr && outBlock(res.stderr, "out err"),
          res.files?.length ? h("div", { class: "files" }, h("p", { class: "help" }, "Workspace after the run"),
            res.files.map((f) => h("div", { class: "file" }, h("span", {}, f.path, f.isNew && h("span", { class: "pill ok" }, "new or changed")),
              h("button", { class: "btn ghost small", type: "button", onclick: async () => {
                const py = await getPyodide();
                const url = URL.createObjectURL(new Blob([py.FS.readFile(`/work/${f.path}`)]));
                h("a", { href: url, download: f.path.split("/").pop() }).click();
                setTimeout(() => URL.revokeObjectURL(url), 5000);
              } }, "Download")))) : null);
      } catch (err) {
        put(panelTitle("→", "Results"), h("span", { class: "status bad" }, "Couldn't run"), h("pre", { class: "out err" }, err.message));
      } finally { runBtn.disabled = !canRun; }
    }
    const runExample = () => {
      loadSamples();
      buildForm({ ...tool.example });
      updateCmd();
      syncLabel();
      go();
    };
    const hasExample = MODE === "static" && canRun && tool.example;
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (MODE === "server" && applyArg && collect().apply) dialog.showModal(); else go();
    });
    form.addEventListener("input", () => { updateCmd(); syncLabel(); });
    form.addEventListener("change", () => { updateCmd(); syncLabel(); });

    const sourceUrl = catalog.repo && `${catalog.repo}/blob/main/scripts/${tool.category}/${tool.name}/${pyFile(tool)}`;
    const same = catalog.tools.filter((t) => t.category === tool.category && t.id !== tool.id).slice(0, 3);
    const at = catalog.tools.findIndex((t) => t.id === tool.id);
    const [before, after] = [catalog.tools[at - 1], catalog.tools[at + 1]];
    const related = same.length ? h("section", { class: "related" },
      h("h2", {}, "More in ", h("em", {}, CATS[tool.category] || tool.category)),
      h("ul", { class: "grid" }, same.map(card))) : null;
    const pager = (before || after) && h("nav", { class: "pager", "aria-label": "Previous and next tool" },
      before ? h("a", { href: toolHref(before) }, h("small", {}, "← Previous"), h("b", {}, before.name)) : h("span"),
      after ? h("a", { href: toolHref(after) }, h("small", {}, "Next →"), h("b", {}, after.name)) : h("span"));
    const art = h("div", { class: "art-banner", "data-reveal": "" }, FX.thumb(tool.name, tool.category));
    art.firstChild.setAttribute("data-parallax", "0.06");
    mount(
      h("a", { class: "crumb", href: home() }, "← All tools"),
      h("section", { class: "tool-hero" },
        h("p", { class: "eyebrow" }, tool.day && h("b", {}, `Day ${tool.day}`), h("span", {}, CATS[tool.category] || tool.category), tool.num && h("span", {}, `No. ${tool.num}`)),
        h("h1", { class: "tool-title" }, line(0, tool.name)),
        h("p", { class: "tool-sum", "data-reveal": "" }, tool.summary || ""),
        pills(tool),
        hasExample && h("div", { class: "actions try" },
          h("button", { class: "btn blue", type: "button", onclick: runExample, "data-magnetic": "" }, "Try an example"),
          h("span", { class: "help" }, "Loads sample files, fills in the form and runs it for you."))),
      art,
      !canRun && h("div", { class: "notice" }, `This one can't run in a browser (${tool.browser?.reason || "it needs your computer"}). Run it locally with the command below.`),
      h("div", { class: "layout" },
        h("div", { class: "stack" },
          h("section", { class: "panel", "data-reveal": "" }, panelTitle("01", "About"),
            h("p", { class: "about" }, sections.Purpose || tool.summary || ""),
            sections.Notes && h("p", { class: "help about" }, sections.Notes)),
          workspace,
          h("section", { class: "panel", "data-reveal": "" }, panelTitle("03", "Options"), form,
            stdinBox && h("div", { class: "field" }, h("label", { for: "stdin-text" }, h("code", {}, "stdin")), stdinBox,
              h("p", { class: "help" }, "Text sent to the tool as its input. It is used when you don't give a file.")),
            h("div", { class: "actions" }, runBtn, hasExample && h("button", { class: "btn ghost small", type: "button", onclick: runExample }, "Try an example"), sourceUrl && h("a", { class: "btn ghost small", href: sourceUrl, rel: "noopener" }, "View source"))),
          h("section", { class: "panel", "data-reveal": "" }, panelTitle("04", "Command"), cmd,
            h("div", { class: "actions" }, h("button", { class: "btn ghost small", type: "button", onclick: () => copy(cmd.textContent) }, "Copy command")))),
        h("div", {}, results)),
      related, pager,
      dialog);
    updateCmd();
    syncLabel();
  }

  /* ---------- boot ---------- */
  function route() {
    const id = PRESET || location.hash.slice(1);
    return id && id !== "tools" ? renderTool(id) : renderHome();
  }
  loadCatalog().then(route).catch((err) => {
    app.replaceChildren(h("div", { class: "wrap" }, h("h1", { class: "tool-title" }, "Oops"), h("p", { class: "tool-sum" }, err.message)));
  });
  if (MODE === "server") window.addEventListener("hashchange", () => { if (location.hash !== "#tools") route(); });
})();
