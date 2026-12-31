/* AntiScam's local Safety Center. The caller supplies signed-API guide data.
   No requests, storage, account inspection, or application navigation occur here. */
(function (global) {
  "use strict";

  const TOPICS = ["link", "account", "payment", "device"];
  const ARTICLES = ["results", "files", "evidence", "data"];
  const UI = {
    ru: {
      tabs: ["Инцидент", "Настройки", "Памятки"], tablist: "Разделы центра безопасности",
      checklist: "Ваш чек-лист", progress: "Выполнено", articles: "Памятки",
      articleNote: "Как понимать результаты, действовать после инцидента и защищать личные данные.",
      unavailable: "Инструкции пока недоступны.",
    },
    en: {
      tabs: ["Incident", "Checkup", "Guides"], tablist: "Safety Center sections",
      checklist: "Your checklist", progress: "Steps completed", articles: "Guides",
      articleNote: "Understand scan results, respond to incidents and protect personal data.",
      unavailable: "Guidance is unavailable right now.",
    },
    uk: {
      tabs: ["Випадок", "Захист", "Пам’ятки"], tablist: "Розділи центру безпеки",
      checklist: "Ваш чекліст", progress: "Виконано", articles: "Пам’ятки",
      articleNote: "Як читати результати, діяти після інциденту й захищати особисті дані.",
      unavailable: "Інструкції поки що недоступні.",
    },
    es: {
      tabs: ["Incidente", "Ajustes", "Guías"], tablist: "Secciones del centro de seguridad",
      checklist: "Tu lista de comprobación", progress: "Pasos completados", articles: "Guías",
      articleNote: "Interpreta los resultados, actúa tras un incidente y protege tus datos.",
      unavailable: "Las guías no están disponibles en este momento.",
    },
  };

  const CSS = `
.safety-guide {
  --sg-bg:var(--bg,#101a16);--sg-panel:var(--panel,#17251e);--sg-raised:var(--raised,#1d2c24);
  --sg-line:var(--line,#314139);--sg-text:var(--text,#f1f5ee);--sg-muted:var(--muted,#a1b1a6);
  --sg-accent:var(--accent,#b9eb8f);--sg-warn:var(--yellow,#f4c679);
  min-width:0;width:100%;color:var(--sg-text);font:inherit;
}
.safety-guide *, .safety-guide *::before, .safety-guide *::after {box-sizing:border-box}
.safety-guide [hidden] {display:none!important}
.safety-guide button {font:inherit;cursor:pointer;min-width:0;touch-action:manipulation}
.safety-guide button:focus-visible,.safety-guide input:focus-visible,.safety-guide [role="tabpanel"]:focus-visible {
  outline:2px solid var(--sg-accent);outline-offset:3px
}
.safety-guide .sg-tabs {
  display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px;
  padding:4px;margin:0 0 16px;background:var(--sg-bg);
  border:1px solid var(--sg-line);border-radius:11px
}
.safety-guide .sg-tab {
  display:flex;align-items:center;justify-content:center;text-align:center;min-height:44px;
  border:1px solid transparent;border-radius:7px;padding:6px 4px;background:transparent;
  color:var(--sg-muted);font-size:13px;font-weight:650;line-height:1.2;overflow-wrap:anywhere
}
.safety-guide .sg-tab[aria-selected="true"] {background:var(--sg-accent);color:#152218}
.safety-guide .sg-panel {min-width:0;outline:none}
.safety-guide .sg-heading {
  margin:0 0 8px;color:var(--sg-text);font-size:clamp(18px,2.2vw,22px);font-weight:730;
  line-height:1.25;letter-spacing:-.02em;overflow-wrap:anywhere;scroll-margin-top:85px
}
.safety-guide .sg-subhead {margin:0;color:var(--sg-text);font-size:15px;font-weight:700;line-height:1.4;overflow-wrap:anywhere}
.safety-guide .sg-prose {display:grid;gap:9px;margin:0 0 17px;color:var(--sg-muted);font-size:14px;line-height:1.57;min-width:0}
.safety-guide .sg-prose p {margin:0;white-space:pre-line;overflow-wrap:anywhere}
.safety-guide .sg-prose strong {color:var(--sg-text);font-weight:690}
.safety-guide .sg-choice-grid {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,210px),1fr));gap:8px}
.safety-guide .sg-choice {
  display:flex;align-items:center;gap:10px;text-align:left;width:100%;min-height:54px;padding:10px;
  background:var(--sg-raised);color:var(--sg-text);border:1px solid var(--sg-line);border-radius:10px;
  transition:border-color .15s,background .15s,transform .12s
}
.safety-guide .sg-choice:hover {border-color:var(--sg-accent)}
.safety-guide .sg-choice:active {transform:translateY(1px)}
.safety-guide .sg-choice.sg-unsure {grid-column:1/-1;background:transparent;border-style:dashed}
.safety-guide .sg-index {
  flex:0 0 29px;display:grid;place-items:center;min-height:32px;border-radius:7px;
  background:var(--sg-bg);border:1px solid var(--sg-line);color:var(--sg-accent);
  font-size:12px;font-weight:700;font-variant-numeric:tabular-nums
}
.safety-guide .sg-choice-copy {flex:1;min-width:0;display:grid;gap:3px}
.safety-guide .sg-choice-label {min-width:0;font-size:14px;line-height:1.35;font-weight:650;overflow-wrap:anywhere}
.safety-guide .sg-choice-progress {font-size:11px;line-height:1.35;color:var(--sg-muted);font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.safety-guide .sg-chevron {flex:none;margin-left:1px;font-size:21px;color:var(--sg-muted);line-height:1}
.safety-guide .sg-back {
  display:flex;align-items:center;gap:4px;justify-content:flex-start;text-align:left;min-height:44px;
  border:0;background:transparent;color:var(--sg-accent);font-size:13px;font-weight:660;padding:0 3px;margin:0 0 5px;
  overflow-wrap:anywhere
}
.safety-guide .sg-urgent {
  padding:12px 13px;margin:6px 0 20px;border:1px solid var(--sg-line);border-left:3px solid var(--sg-warn);
  background:var(--sg-bg);border-radius:9px
}
.safety-guide .sg-urgent .sg-subhead {margin-bottom:6px;color:var(--sg-warn)}
.safety-guide .sg-urgent .sg-prose {margin:0;color:var(--sg-text)}
.safety-guide .sg-progress-box {margin:8px 0 12px;display:grid;gap:8px;min-width:0}
.safety-guide .sg-progress-label {font-size:13px;font-weight:650;color:var(--sg-muted);font-variant-numeric:tabular-nums}
.safety-guide .sg-progress {
  display:block;width:100%;height:8px;border:0;border-radius:20px;overflow:hidden;
  color:var(--sg-accent);background:var(--sg-bg);accent-color:var(--sg-accent);appearance:none
}
.safety-guide .sg-progress::-webkit-progress-bar {background:var(--sg-bg);border-radius:20px}
.safety-guide .sg-progress::-webkit-progress-value {background:var(--sg-accent);border-radius:20px;transition:width .15s}
.safety-guide .sg-progress::-moz-progress-bar {background:var(--sg-accent);border-radius:20px}
.safety-guide .sg-steps {display:grid;gap:8px;margin:0 0 12px;padding:0;border:0;min-width:0}
.safety-guide .sg-step {
  display:flex;align-items:flex-start;gap:11px;min-height:53px;padding:12px;border:1px solid var(--sg-line);
  border-radius:10px;background:var(--sg-raised);cursor:pointer;min-width:0
}
.safety-guide .sg-step[data-done="true"] {background:var(--sg-panel)}
.safety-guide .sg-step input {
  flex:none;width:20px;height:20px;min-width:20px;margin:1px 0 0;accent-color:var(--sg-accent);cursor:pointer
}
.safety-guide .sg-step-copy {flex:1;min-width:0;display:grid;gap:5px}
.safety-guide .sg-step-title {font-size:14px;line-height:1.4;font-weight:680;overflow-wrap:anywhere}
.safety-guide .sg-step[data-done="true"] .sg-step-title {color:var(--sg-muted)}
.safety-guide .sg-detail {font-size:13px;line-height:1.55;color:var(--sg-muted);white-space:pre-line;overflow-wrap:anywhere}
.safety-guide .sg-done {
  font-size:13px;line-height:1.5;color:var(--sg-text);background:var(--sg-panel);
  border-left:2px solid var(--sg-accent);padding:10px 12px;margin:0 0 10px;overflow-wrap:anywhere
}
.safety-guide .sg-reset {
  min-height:44px;max-width:100%;text-align:left;background:transparent;border:1px solid var(--sg-line);border-radius:8px;
  color:var(--sg-text);font-size:13px;font-weight:630;line-height:1.3;padding:8px 12px;overflow-wrap:anywhere
}
.safety-guide .sg-reset:disabled {opacity:.48;cursor:default}
.safety-guide .sg-article .sg-prose {color:var(--sg-text);gap:13px}
.safety-guide .sg-article .sg-prose p {padding-bottom:11px;border-bottom:1px solid var(--sg-line)}
.safety-guide .sg-article .sg-prose p:last-child {border-bottom:0;padding-bottom:0}
.safety-guide .sg-error {font-size:14px;line-height:1.5;color:var(--sg-muted);padding:12px 0;margin:0}
@media (prefers-reduced-motion:reduce) {
  .safety-guide *, .safety-guide *::before, .safety-guide *::after {transition:none!important;animation:none!important}
}
`;

  let mountCount = 0;
  const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
  const text = (value) => typeof value === "string" && value.trim().length > 0 && value.length <= 8192;
  const textKeys = (value, keys) => object(value) && keys.every((key) => text(value[key]));
  const article = (value) => textKeys(value, ["title", "body"]);
  const steps = (value, expected) => Array.isArray(value) && value.length === expected
    && value.every((step) => textKeys(step, ["title", "detail"]));

  function validGuide(guide) {
    if (!object(guide) || !article(guide.triage) || !article(guide.triage.unsure)
      || !Array.isArray(guide.triage.choices) || !Array.isArray(guide.triage.unsure.order)
      || !object(guide.plans) || !object(guide.articles)) return false;
    const choices = guide.triage.choices;
    const ids = [...TOPICS, "unsure"];
    if (choices.length !== ids.length || !ids.every((id) =>
      choices.filter((choice) => object(choice) && choice.id === id && text(choice.label)).length === 1)) return false;
    const order = guide.triage.unsure.order;
    if (order.length !== TOPICS.length || !TOPICS.every((id) => order.includes(id))) return false;
    return TOPICS.every((topic) => textKeys(guide.plans[topic], ["title", "urgent"]) && steps(guide.plans[topic].steps, 4))
      && textKeys(guide.checkup, ["title", "intro", "done"]) && steps(guide.checkup.steps, 6)
      && ARTICLES.every((id) => article(guide.articles[id]))
      && textKeys(guide.labels, ["now", "followup", "progress", "incident_done", "reset", "back"]);
  }

  function mount(container, guide, options = {}) {
    if (!container || !container.ownerDocument || typeof container.replaceChildren !== "function") {
      throw new TypeError("AntiScam Safety Center needs a DOM container");
    }
    const doc = container.ownerDocument;
    const locale = options && Object.prototype.hasOwnProperty.call(UI, options.language) ? options.language : "en";
    const ui = UI[locale];
    const instance = "antiscam-safety-" + (++mountCount);

    function element(tag, className, content) {
      const node = doc.createElement(tag);
      if (className) node.className = className;
      if (content !== undefined) node.textContent = content;
      return node;
    }
    function button(className, content, handler) {
      const node = element("button", className, content);
      node.type = "button";
      node.addEventListener("click", handler);
      return node;
    }
    const root = element("div", "safety-guide");
    root.lang = locale;
    root.append(element("style", "", CSS));
    container.replaceChildren(root);

    // Cleanup only this mount. A cleanup retained by a previous render cannot remove a new one.
    function cleanup() {
      if (root.parentNode === container) root.remove();
      root.replaceChildren();
    }
    if (!validGuide(guide)) {
      const message = element("p", "sg-error", ui.unavailable);
      message.setAttribute("role", "status");
      root.append(message);
      return cleanup;
    }

    const choices = new Map(guide.triage.choices.map((choice) => [choice.id, choice.label]));
    const marks = Object.create(null);
    TOPICS.forEach((topic) => { marks[topic] = guide.plans[topic].steps.map(() => false); });
    marks.telegram = guide.checkup.steps.map(() => false);

    function heading(content) {
      const node = element("h3", "sg-heading", content);
      node.tabIndex = -1;
      return node;
    }
    function subhead(content) {
      return element("h4", "sg-subhead", content);
    }
    function prose(content, emphasize = false) {
      const box = element("div", "sg-prose");
      content.split(/\n\s*\n/).filter((part) => part.trim()).forEach((part) => {
        const paragraph = element("p", "");
        // The curated captions use short titled paragraphs. Preserve their visual
        // hierarchy without interpreting API text as markup.
        const match = emphasize && part.match(/^((?:\d+\.\s*)?[^.?!\n]{1,60}[.?!])\s+/);
        if (match) {
          paragraph.append(element("strong", "", match[1]), doc.createTextNode(" " + part.slice(match[0].length)));
        } else {
          paragraph.textContent = part;
        }
        box.append(paragraph);
      });
      return box;
    }
    function back(handler) {
      return button("sg-back", guide.labels.back, handler);
    }
    function progressText(count, total) {
      return guide.labels.progress.replace(/\{count\}/g, String(count)).replace(/\{total\}/g, String(total));
    }
    function choiceGrid(items, handler, includeUnsure = false) {
      const grid = element("div", "sg-choice-grid");
      items.forEach((item, index) => {
        const choice = button("sg-choice" + (includeUnsure && item.id === "unsure" ? " sg-unsure" : ""),
          undefined, () => handler(item.id));
        const number = element("span", "sg-index", String(index + 1).padStart(2, "0"));
        number.setAttribute("aria-hidden", "true");
        const arrow = element("span", "sg-chevron", "›");
        arrow.setAttribute("aria-hidden", "true");
        const copy = element("span", "sg-choice-copy");
        copy.append(element("span", "sg-choice-label", item.label));
        const state = marks[item.id];
        const marked = state ? state.filter(Boolean).length : 0;
        if (marked) copy.append(element("span", "sg-choice-progress", progressText(marked, state.length)));
        choice.append(number, copy, arrow);
        grid.append(choice);
      });
      return grid;
    }

    function checklist(parent, topic, planSteps, titleText, doneText) {
      const title = subhead(titleText);
      const progressBox = element("div", "sg-progress-box");
      const progressLabel = element("span", "sg-progress-label");
      progressLabel.setAttribute("role", "status");
      progressLabel.setAttribute("aria-live", "polite");
      progressLabel.setAttribute("aria-atomic", "true");
      const bar = element("progress", "sg-progress");
      bar.max = planSteps.length;
      bar.setAttribute("aria-label", ui.progress);
      progressBox.append(progressLabel, bar);
      const field = element("div", "sg-steps");
      field.setAttribute("role", "group");
      field.setAttribute("aria-label", titleText);
      const done = element("p", "sg-done", doneText);
      done.hidden = true;
      const reset = button("sg-reset", guide.labels.reset, () => {
        marks[topic].fill(false);
        sync();
        controls[0].input.focus();
      });
      const controls = planSteps.map((step, index) => {
        const row = element("label", "sg-step");
        const input = element("input", "");
        input.type = "checkbox";
        input.setAttribute("aria-label", step.title);
        const description = element("span", "sg-detail", step.detail);
        description.id = instance + "-" + topic + "-detail-" + index;
        const copy = element("span", "sg-step-copy");
        copy.append(element("strong", "sg-step-title", (index + 1) + ". " + step.title), description);
        row.append(input, copy);
        input.addEventListener("change", () => {
          marks[topic][index] = input.checked;
          sync();
        });
        field.append(row);
        return { row, input, description };
      });

      function sync() {
        let count = 0;
        controls.forEach(({ row, input, description }, index) => {
          const checked = marks[topic][index];
          if (checked) count++;
          input.checked = checked;
          row.dataset.done = String(checked);
          description.hidden = checked;
          if (checked) input.removeAttribute("aria-describedby");
          else input.setAttribute("aria-describedby", description.id);
        });
        progressLabel.textContent = progressText(count, planSteps.length);
        bar.value = count;
        done.hidden = count !== planSteps.length;
        reset.disabled = count === 0;
      }

      parent.append(title, progressBox, field, done, reset);
      sync();
    }

    const tabNames = ["triage", "checkup", "articles"];
    const tablist = element("div", "sg-tabs");
    tablist.setAttribute("role", "tablist");
    tablist.setAttribute("aria-label", ui.tablist);
    const tabs = {};
    const panels = {};
    tabNames.forEach((name, index) => {
      const tab = button("sg-tab", ui.tabs[index], () => select(name));
      const panel = element("section", "sg-panel");
      tab.id = instance + "-tab-" + name;
      tab.setAttribute("role", "tab");
      panel.id = instance + "-panel-" + name;
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", tab.id);
      panel.tabIndex = 0;
      tab.setAttribute("aria-controls", panel.id);
      tabs[name] = tab;
      panels[name] = panel;
      tablist.append(tab);
    });
    function select(name, focus = false) {
      tabNames.forEach((id) => {
        const active = name === id;
        tabs[id].setAttribute("aria-selected", String(active));
        tabs[id].tabIndex = active ? 0 : -1;
        panels[id].hidden = !active;
      });
      if (focus) tabs[name].focus();
    }
    tablist.addEventListener("keydown", (event) => {
      const index = tabNames.findIndex((name) => tabs[name] === event.target);
      if (index < 0) return;
      let next;
      if (event.key === "ArrowRight") next = (index + 1) % tabNames.length;
      else if (event.key === "ArrowLeft") next = (index + tabNames.length - 1) % tabNames.length;
      else if (event.key === "Home") next = 0;
      else if (event.key === "End") next = tabNames.length - 1;
      else return;
      event.preventDefault();
      select(tabNames[next], true);
    });
    root.append(tablist, ...tabNames.map((name) => panels[name]));

    function showTriage(focus = false) {
      const title = heading(guide.triage.title);
      panels.triage.replaceChildren(title, prose(guide.triage.body),
        choiceGrid(guide.triage.choices, (topic) => {
          if (topic === "unsure") showUnsure();
          else showPlan(topic, false);
        }, true));
      if (focus) title.focus();
    }
    function showUnsure() {
      const info = guide.triage.unsure;
      const title = heading(info.title);
      panels.triage.replaceChildren(back(() => showTriage(true)), title, prose(info.body, true),
        choiceGrid(info.order.map((id) => ({ id, label: choices.get(id) })), (topic) => showPlan(topic, true)));
      title.focus();
    }
    function showPlan(topic, fromUnsure) {
      const plan = guide.plans[topic];
      const title = heading(plan.title);
      const urgent = element("div", "sg-urgent");
      urgent.append(subhead(guide.labels.now), prose(plan.urgent));
      panels.triage.replaceChildren(back(() => {
        if (fromUnsure) showUnsure();
        else showTriage(true);
      }), title, urgent);
      checklist(panels.triage, topic, plan.steps, guide.labels.followup, guide.labels.incident_done);
      title.focus();
    }
    function buildCheckup() {
      const plan = guide.checkup;
      panels.checkup.append(heading(plan.title), prose(plan.intro));
      checklist(panels.checkup, "telegram", plan.steps, ui.checklist, plan.done);
    }
    function showArticles(focus = false) {
      const title = heading(ui.articles);
      panels.articles.replaceChildren(title, prose(ui.articleNote), choiceGrid(
        ARTICLES.map((id) => ({ id, label: guide.articles[id].title })), showArticle));
      if (focus) title.focus();
    }
    function showArticle(id) {
      const item = guide.articles[id];
      const title = heading(item.title);
      const body = element("article", "sg-article");
      body.append(title, prose(item.body, true));
      panels.articles.replaceChildren(back(() => showArticles(true)), body);
      title.focus();
    }

    showTriage();
    buildCheckup();
    showArticles();
    select("triage");
    return cleanup;
  }

  global.AntiScamSafety = { mount };
})(window);
