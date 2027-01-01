/* Battery Log card — served by the battery_log integration, no build step. */
const CARD_VERSION = "0.4.0";

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const DAY = 86400000;

function relTime(iso, lang) {
  if (!iso) return "never";
  const diff = new Date(iso).getTime() - Date.now();
  const rtf = new Intl.RelativeTimeFormat(lang || "en", { numeric: "auto" });
  const abs = Math.abs(diff);
  if (abs < 3600000) return rtf.format(Math.round(diff / 60000), "minute");
  if (abs < DAY) return rtf.format(Math.round(diff / 3600000), "hour");
  if (abs < 45 * DAY) return rtf.format(Math.round(diff / DAY), "day");
  if (abs < 365 * DAY) return rtf.format(Math.round(diff / (30.44 * DAY)), "month");
  return rtf.format(Math.round((diff / (365.25 * DAY)) * 10) / 10, "year");
}

function fmtDuration(fromIso) {
  if (!fromIso) return "?";
  const m = Math.max(0, (Date.now() - new Date(fromIso).getTime()) / 60000);
  if (m < 60) return `${Math.round(m)} min`;
  if (m < 48 * 60) return `${Math.round(m / 60)} h`;
  return `${Math.round(m / 1440)} days`;
}

function fmtDate(iso, lang, withTime = false) {
  if (!iso) return "—";
  const opts = { year: "numeric", month: "short", day: "numeric" };
  if (withTime) Object.assign(opts, { hour: "2-digit", minute: "2-digit" });
  return new Date(iso).toLocaleString(lang || undefined, opts);
}

function fmtInterval(days) {
  if (days == null) return "–";
  if (days < 1) return `${Math.round(days * 24)} h`;
  if (days < 60) return `${Math.round(days)} days`;
  if (days < 730) return `${(days / 30.44).toFixed(1)} months`;
  return `${(days / 365.25).toFixed(1)} years`;
}

function toLocalInput(d = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/* "start 98 %" / "start 3.05 V" / "reading start level…" for one history entry. */
function startText(r) {
  if (r.start_level != null) return `start ${Math.round(r.start_level)} %`;
  if (r.start_voltage != null) return `start ${r.start_voltage.toFixed(2)} V`;
  const until = r.start_level_pending_until;
  if (until && new Date(until) > new Date()) return "reading start level…";
  return "";
}

function entryDetails(r) {
  return [r.brand, startText(r), r.note].filter(Boolean).map(esc).join(" · ");
}

function levelColor(v) {
  if (v.dead) return "var(--error-color, #db4437)";
  if (v.low) return "var(--warning-color, #ffa600)";
  return "var(--success-color, #43a047)";
}

/* No level to show (the "?" battery icon): state unknown/missing/not a number,
 * unavailable but not dead yet, or a voltage sensor without a voltage range. */
function isUnknown(v) {
  return !v.dead && v.kind !== "binary" && v.level == null;
}

function unknownReason(v) {
  if (v.state == null) return "no state";
  if (v.state === "unavailable") return `unavailable for ${fmtDuration(v.unavailable_since)}`;
  if (v.state === "unknown") return "unknown";
  if (v.kind === "voltage" && v.voltage != null) return `${v.voltage.toFixed(2)} V · no range set`;
  return v.display;
}

function batteryIcon(v) {
  if (v.dead) return "mdi:battery-off-outline";
  if (v.kind === "binary") return v.low ? "mdi:battery-alert" : "mdi:battery";
  if (isUnknown(v)) return "mdi:battery-unknown";
  const step = Math.max(10, Math.min(100, Math.round(v.level / 10) * 10));
  return step === 100 ? "mdi:battery" : `mdi:battery-${step}`;
}

class BatteryLogCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = null;
    this._unsub = null;
    this._dialogDevice = null;
    this._toastTimer = null;
    this._form = null; // record/edit form state: { editId, ts, start }
    this._quick = false; // dialog opened from a box's Replaced button
  }

  static getStubConfig() {
    return { type: "custom:battery-log-card" };
  }

  static async getConfigElement() {
    await ensureHaForm();
    return document.createElement("battery-log-card-editor");
  }

  setConfig(config) {
    this._config = { ...DEFAULTS, areas: null, ...config };
    this._renderShell();
    this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first || !this._unsub) this._subscribe();
  }

  getCardSize() {
    return 6;
  }

  connectedCallback() {
    if (this._hass && !this._unsub) this._subscribe();
  }

  disconnectedCallback() {
    if (this._unsub) {
      this._unsub.then((u) => u()).catch(() => {});
      this._unsub = null;
    }
  }

  _subscribe() {
    if (!this._hass || this._unsub || !this.isConnected) return;
    this._unsub = this._hass.connection.subscribeMessage(
      (data) => {
        this._data = data;
        this._render();
        this._renderDialogLive();
      },
      { type: "battery_log/subscribe" }
    );
    this._unsub.catch((err) => {
      this._unsub = null;
      this._error = err?.message || "Battery Log integration not loaded";
      this._render();
    });
  }

  _call(service, data, returnResponse = false) {
    return this._hass.callService("battery_log", service, data, undefined, true, returnResponse).catch((err) => {
      this._toast(`Error: ${err.message || err}`);
      throw err;
    });
  }

  get _lang() {
    return this._hass?.locale?.language || this._hass?.language;
  }

  _devices() {
    let list = this._data?.devices || [];
    const areas = this._config.areas;
    // Area IDs (from the editor) or area names (older hand-written YAML)
    if (Array.isArray(areas) && areas.length) {
      list = list.filter((d) => areas.includes(d.area_id) || areas.includes(d.area));
    }
    return list;
  }

  // ------------------------------------------------------------------ render

  _renderShell() {
    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <ha-card>
        <div class="header"><span id="title"></span><span id="summary" class="muted"></span></div>
        <div id="main" class="content"></div>
        <div id="toast" class="toast" hidden></div>
      </ha-card>
      <dialog id="dlg"></dialog>`;
    const root = this.shadowRoot;
    root.getElementById("main").addEventListener("click", (e) => this._onMainClick(e));
    root.getElementById("dlg").addEventListener("click", (e) => this._onDialogClick(e));
    root.getElementById("dlg").addEventListener("close", () => (this._dialogDevice = null));
  }

  _render() {
    if (!this._config || !this.shadowRoot.getElementById("main")) return;
    const root = this.shadowRoot;
    root.getElementById("title").textContent = this._config.title || "";
    const main = root.getElementById("main");
    if (this._error && !this._data) {
      main.innerHTML = `<div class="empty">${esc(this._error)}</div>`;
      return;
    }
    if (!this._data) {
      main.innerHTML = `<div class="empty">Loading…</div>`;
      return;
    }
    const all = this._devices();
    const devices = all.filter((d) => !d.ignored);
    const ignored = all.filter((d) => d.ignored).sort((a, b) => a.name.localeCompare(b.name));
    const dead = devices.filter((d) => d.dead);
    const low = devices.filter((d) => d.low).sort((a, b) => (a.level ?? -1) - (b.level ?? -1));
    const unknown = devices.filter(isUnknown).sort((a, b) => a.name.localeCompare(b.name));
    root.getElementById("summary").textContent =
      `${devices.length} devices · ${dead.length} dead · ${low.length} low · ${unknown.length} unknown` +
      (ignored.length ? ` · ${ignored.length} ignored` : "");

    const parts = [];
    if (this._config.show_dead) {
      parts.push(this._section("Dead", "dead", dead, (d) =>
        `<span class="pill dead">dead for ${esc(fmtDuration(d.unavailable_since))}</span>`));
    }
    if (this._config.show_low) {
      parts.push(this._section("Low", "low", low, (d) =>
        `<span class="pill low">${esc(d.display)}</span>`));
    }
    if (this._config.show_unknown) {
      parts.push(this._section("Unknown", "unknown", unknown, (d) =>
        `<span class="pill unknown">${esc(unknownReason(d))}</span>`));
    }
    if (this._config.show_devices) parts.push(this._grid(devices));
    const shop = this._data.shopping_list || {};
    const shopKeys = Object.keys(shop);
    if (shopKeys.length) {
      parts.push(`<div class="shop"><ha-icon icon="mdi:cart-outline"></ha-icon> Need: ${shopKeys
        .map((k) => `${shop[k]}× ${esc(k)}`).join(", ")}</div>`);
    }
    if (ignored.length) parts.push(this._ignoredSection(ignored));
    main.innerHTML = parts.join("");
  }

  _section(title, cls, items, badge) {
    if (!items.length) {
      return `<div class="section"><div class="section-title ${cls}">${title} <span class="count">0</span></div>
        <div class="none">None 🎉</div></div>`;
    }
    const rows = items.map((d) => `
      <div class="row" data-open="${esc(d.device_id)}">
        <ha-icon icon="${batteryIcon(d)}" style="color:${levelColor(d)}"></ha-icon>
        <span class="row-name">${esc(d.name)}</span>
        <span class="muted">${esc(d.area)}</span>
        ${d.battery_type ? `<span class="muted">${d.battery_qty || 1}× ${esc(d.battery_type)}</span>` : ""}
        ${badge(d)}
      </div>`).join("");
    return `<div class="section"><div class="section-title ${cls}">${title} <span class="count">${items.length}</span></div>${rows}</div>`;
  }

  _ignoredSection(items) {
    const rows = items.map((d) => `
      <div class="row" data-open="${esc(d.device_id)}">
        <ha-icon icon="${batteryIcon(d)}" class="muted"></ha-icon>
        <span class="row-name">${esc(d.name)}</span>
        <span class="muted">${esc(d.area)}</span>
        <span class="muted">${esc(d.display)}</span>
        <button class="unignore" data-unignore="${esc(d.device_id)}">Unignore</button>
      </div>`).join("");
    return `<div class="section ignored"><div class="section-title ignored">Ignored <span class="count">${items.length}</span></div>${rows}</div>`;
  }

  _sorted(list) {
    const s = this._config.sort;
    const by = {
      area: (a, b) => a.area.localeCompare(b.area) || a.name.localeCompare(b.name),
      name: (a, b) => a.name.localeCompare(b.name),
      level: (a, b) => (a.dead ? -1 : a.level ?? 101) - (b.dead ? -1 : b.level ?? 101),
      last_replaced: (a, b) => (a.last_replaced || "").localeCompare(b.last_replaced || ""),
      next_predicted: (a, b) => (a.next_predicted || "9").localeCompare(b.next_predicted || "9"),
    }[s] || ((a, b) => a.area.localeCompare(b.area) || a.name.localeCompare(b.name));
    return [...list].sort(by);
  }

  _grid(devices) {
    if (!devices.length) return `<div class="empty">No battery devices found.</div>`;
    if (!this._config.group_by_area) {
      return `<div class="grid">${this._sorted(devices).map((d) => this._box(d)).join("")}</div>`;
    }
    const groups = {};
    for (const d of devices) (groups[d.area] ||= []).push(d);
    return `<div class="grid">${Object.keys(groups)
      .sort((a, b) => a.localeCompare(b))
      .map((area) => `<div class="area-title">${esc(area)}</div>${this._sorted(groups[area]).map((d) => this._box(d)).join("")}`)
      .join("")}</div>`;
  }

  _box(d) {
    const lang = this._lang;
    const pct = d.level != null ? Math.max(0, Math.min(100, d.level)) : d.kind === "binary" && !d.dead ? (d.low ? 10 : 100) : null;
    const hist = [...(d.replacements || [])].reverse();
    const tip = hist.length
      ? `<div class="tip"><b>Battery changes</b>${hist.map((r, i) => {
          const details = entryDetails(r);
          return `<div>${esc(fmtDate(r.ts, lang, true))}${details ? ` · ${details}` : ""}</div>`;
        }).join("")}</div>`
      : `<div class="tip">No battery changes recorded yet.</div>`;
    return `
      <div class="box ${d.dead ? "is-dead" : d.low ? "is-low" : ""}" data-open="${esc(d.device_id)}">
        <div class="box-head">
          <div>
            <div class="name">${esc(d.name)}</div>
            <div class="muted small">${esc(d.area)}</div>
          </div>
          <ha-icon icon="${batteryIcon(d)}" style="color:${levelColor(d)}"></ha-icon>
        </div>
        <div class="level">
          ${pct != null ? `<div class="bar"><div style="width:${pct}%;background:${levelColor(d)}"></div></div>` : `<div class="bar-none muted small">${d.kind === "voltage" && !d.dead ? "set voltage range for %" : ""}</div>`}
          <span>${esc(d.display)}</span>
        </div>
        <div class="facts">
          <div class="last" tabindex="0"><span class="muted">Changed</span>
            <span>${d.last_replaced ? esc(relTime(d.last_replaced, lang)) : "never"}${hist.length > 1 ? ` <span class="muted">(${hist.length}×)</span>` : ""}</span>
            ${tip}
          </div>
          <div><span class="muted">Avg</span><span>${esc(fmtInterval(d.avg_interval_days))}</span></div>
          <div><span class="muted">Next</span><span class="${d.next_predicted && new Date(d.next_predicted) < new Date() ? "overdue" : ""}">${d.next_predicted ? esc(fmtDate(d.next_predicted, lang)) : "–"}</span></div>
          <div><span class="muted">Battery</span><span ${d.battery_type_source === "library" ? `title="From the Battery Notes device library"` : ""}>${d.battery_type ? `${d.battery_qty || 1}× ${esc(d.battery_type)}` : "–"}</span></div>
        </div>
        <button class="replace" data-replace="${esc(d.device_id)}"><ha-icon icon="mdi:battery-sync"></ha-icon> Replaced</button>
      </div>`;
  }

  // ---------------------------------------------------------------- actions

  _find(id) {
    return (this._data?.devices || []).find((d) => d.device_id === id);
  }

  async _onMainClick(e) {
    const un = e.target.closest("[data-unignore]");
    if (un) {
      e.stopPropagation();
      const d = this._find(un.dataset.unignore);
      await this._call("set_ignored", { device_id: un.dataset.unignore, ignored: false });
      this._toast(`${d?.name || "Device"} is no longer ignored`);
      return;
    }
    const rep = e.target.closest("[data-replace]");
    if (rep) {
      e.stopPropagation();
      this._openDialog(rep.dataset.replace, true);
      return;
    }
    const open = e.target.closest("[data-open]");
    if (open) this._openDialog(open.dataset.open);
  }

  /* undo: { device_id, replacement_id } of the entry just recorded. Undo deletes that
   * exact entry, not the newest by time (history may hold a later, future-dated one). */
  _toast(text, undo) {
    const t = this.shadowRoot.getElementById("toast");
    t.innerHTML = `<span>${esc(text)}</span>${undo ? `<button data-undo>Undo</button>` : ""}`;
    t.hidden = false;
    const btn = t.querySelector("[data-undo]");
    if (btn) btn.onclick = async () => {
      t.hidden = true;
      await this._call("delete_replacement", undo);
    };
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => (t.hidden = true), 10000);
  }

  _openDialog(deviceId, quick = false) {
    const d = this._find(deviceId);
    if (!d) return;
    this._dialogDevice = deviceId;
    this._quick = quick;
    const dlg = this.shadowRoot.getElementById("dlg");
    const c = d.config || {};
    const orphans = this._data.orphans || [];
    const val = (v) => (v == null ? "" : esc(v));
    dlg.innerHTML = `
      <div class="dlg-head">
        <div><div class="name">${esc(d.name)}</div><div class="muted small">${esc(d.area)} · ${esc(d.primary_entity)}</div></div>
        <button class="icon" data-close>✕</button>
      </div>
      <div class="hint" id="dlg-ignored-hint" hidden>This device is ignored: it is left out of the lists, totals, shopping list and Repairs.</div>
      <div id="dlg-live"></div>
      <h4 id="rec-title"></h4>
      <datalist id="brand-list">${(this._data.brands || []).map((b) => `<option value="${esc(b)}"></option>`).join("")}</datalist>
      <div class="settings">
        <label>When<input type="datetime-local" id="rec-ts"></label>
        <label>Brand<input type="text" id="rec-brand" list="brand-list" autocomplete="off" placeholder="e.g. Panasonic"></label>
        <label>Starting level %<input type="number" id="rec-start" min="0" max="100" step="1"></label>
        ${d.kind === "voltage" ? `<label>Starting voltage V<input type="number" id="rec-start-v" min="0" max="100" step="0.01"></label>` : ""}
        <label>Note<input type="text" id="rec-note" placeholder="Optional"></label>
      </div>
      <div class="hint" id="rec-hint"></div>
      <div class="form-row end">
        <button data-rec-cancel hidden>Cancel</button>
        <button class="primary" data-rec-save></button>
      </div>
      <h4>Settings</h4>
      <div class="settings">
        <label>Battery type<input id="cfg-battery_type" type="text" placeholder="${d.library_battery_type ? `${esc(d.library_battery_type)} (library)` : "e.g. CR2032"}" value="${val(c.battery_type)}"></label>
        <label>Quantity<input id="cfg-battery_qty" type="number" min="1" max="99" placeholder="${d.library_battery_qty ? `${d.library_battery_qty} (library)` : "1"}" value="${val(c.battery_qty)}"></label>
        <label>Low threshold %<input id="cfg-low_threshold" type="number" min="0" max="100" placeholder="${esc(this._data.options.low_threshold)} (default)" value="${val(c.low_threshold)}"></label>
        <label>Dead after (min)<input id="cfg-dead_grace_min" type="number" min="0" placeholder="${esc(this._data.options.dead_grace_min)} (default)" value="${val(c.dead_grace_min)}"></label>
        ${d.kind === "voltage" ? `
        <label>Empty voltage<input id="cfg-voltage_min" type="number" step="0.01" placeholder="e.g. 2.4" value="${val(c.voltage_min)}"></label>
        <label>Full voltage<input id="cfg-voltage_max" type="number" step="0.01" placeholder="e.g. 3.0" value="${val(c.voltage_max)}"></label>` : ""}
        ${d.battery_entities.length > 1 ? `
        <label>Battery entity<select id="cfg-primary_entity">${d.battery_entities
          .map((e) => `<option value="${esc(e)}" ${e === d.primary_entity ? "selected" : ""}>${esc(e)}</option>`).join("")}</select></label>` : ""}
      </div>
      ${d.library_battery_type ? `<div class="hint">${c.battery_type ? "Your battery type overrides the library suggestion" : "Suggested by the Battery Notes library"} (${d.library_battery_qty || 1}× ${esc(d.library_battery_type)}, matched “${esc(d.library_model)}”). Leave the field empty to use it.</div>` : ""}
      <div class="form-row end">
        <button id="dlg-ignore" data-ignore></button>
        <button data-save>Save settings</button>
      </div>
      ${orphans.length ? `
      <h4>Import history from a removed device</h4>
      <div class="form-row">
        <select id="orphan">${orphans.map((o) => `<option value="${esc(o.device_id)}">${esc(o.name)} (${esc(o.area)}, ${o.replacement_count} changes)</option>`).join("")}</select>
        <button data-migrate>Import</button>
      </div>` : ""}
      ${this._data.library ? `<div class="credit">Battery types from the <a href="${esc(this._data.library.url)}" target="_blank" rel="noopener">Battery Notes device library</a>
        by Andrew Jackson and contributors (MIT, ${esc(this._data.library.device_count)} devices). Missing a device? Please contribute it there.</div>` : ""}`;
    this._renderDialogLive();
    this._resetRecordForm(d);
    const brand = dlg.querySelector("#rec-brand");
    brand.addEventListener("focus", () => brand.select()); // typing replaces the suggestion
    if (!dlg.open) dlg.showModal();
    if (quick) brand.focus();
  }

  /* Empty form for a new battery change, brand suggested from earlier changes. */
  _resetRecordForm(d) {
    const dlg = this.shadowRoot.getElementById("dlg");
    const $ = (sel) => dlg.querySelector(sel);
    const ts = toLocalInput();
    this._form = { editId: null, ts, start: "", startV: "" };
    $("#rec-title").textContent = "Record a battery change";
    $("#rec-ts").value = ts;
    $("#rec-brand").value = (d.battery_type && this._data.last_brand_by_type?.[d.battery_type]) || d.last_brand || "";
    $("#rec-start").value = "";
    $("#rec-start").placeholder = d.kind === "binary" ? "e.g. 100" : "auto from sensor";
    if ($("#rec-start-v")) Object.assign($("#rec-start-v"), { value: "", placeholder: "auto from sensor" });
    $("#rec-note").value = "";
    $("#rec-hint").textContent = d.kind === "binary"
      ? "This device only reports low/OK: type the starting level if you know it."
      : "Leave the starting level empty to read it from the device during the next 24 hours.";
    $("[data-rec-save]").textContent = "Record battery change";
    $("[data-rec-cancel]").hidden = true;
  }

  _editEntry(d, r) {
    const dlg = this.shadowRoot.getElementById("dlg");
    const $ = (sel) => dlg.querySelector(sel);
    const ts = toLocalInput(new Date(r.ts));
    const start = r.start_level != null ? String(Math.round(r.start_level * 100) / 100) : "";
    const startV = r.start_voltage != null ? String(Math.round(r.start_voltage * 100) / 100) : "";
    this._form = { editId: r.id, ts, start, startV };
    $("#rec-title").textContent = `Edit battery change from ${fmtDate(r.ts, this._lang, true)}`;
    $("#rec-ts").value = ts;
    $("#rec-brand").value = r.brand || "";
    $("#rec-start").value = start;
    $("#rec-start").placeholder = "";
    if ($("#rec-start-v")) Object.assign($("#rec-start-v"), { value: startV, placeholder: "" });
    $("#rec-note").value = r.note || "";
    const pending = r.start_level_pending_until && new Date(r.start_level_pending_until) > new Date();
    $("#rec-hint").textContent = pending
      ? `The starting level is still being read from the sensor until ${fmtDate(r.start_level_pending_until, this._lang, true)}. Typing a value stops that.`
      : r.start_level_source === "auto" ? "The starting level was read from the sensor." : "";
    $("[data-rec-save]").textContent = "Save changes";
    $("[data-rec-cancel]").hidden = false;
    $("#rec-title").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  _renderDialogLive() {
    const live = this.shadowRoot.getElementById("dlg-live");
    if (!live || !this._dialogDevice) return;
    const d = this._find(this._dialogDevice);
    if (!d) {
      live.innerHTML = `<div class="empty">Device is no longer tracked.</div>`;
      return;
    }
    this._renderDialogIgnored(d);
    const lang = this._lang;
    const hist = [...(d.replacements || [])].reverse();
    live.innerHTML = `
      <div class="stats">
        <div><span class="muted">Level</span><b style="color:${levelColor(d)}">${esc(d.display)}</b></div>
        <div><span class="muted">Average</span><b>${esc(fmtInterval(d.avg_interval_days))}</b></div>
        <div><span class="muted">Next</span><b>${d.next_predicted ? esc(fmtDate(d.next_predicted, lang)) : "–"}</b></div>
      </div>
      <h4>Battery changes (${hist.length})</h4>
      ${hist.length ? `<ul class="hist">${hist.map((r, i) => {
        const prev = hist[i + 1];
        const gap = prev ? (new Date(r.ts) - new Date(prev.ts)) / DAY : null;
        const details = entryDetails(r);
        return `<li><span>${esc(fmtDate(r.ts, lang, true))}</span>
          <span class="muted small">${gap != null ? `+${esc(fmtInterval(gap))}` : ""} ${esc(r.source)}${details ? ` · ${details}` : ""}</span>
          <button class="icon" title="Edit" data-edit="${esc(r.id)}">✎</button>
          <button class="icon" title="Delete" data-del="${esc(r.id)}">🗑</button></li>`;
      }).join("")}</ul>` : `<div class="none">No changes recorded yet.</div>`}`;
  }

  /* Ignore button and hint follow live updates (another client or an automation may
   * change it while the dialog is open). Form inputs are left alone. */
  _renderDialogIgnored(d) {
    const root = this.shadowRoot;
    const btn = root.getElementById("dlg-ignore");
    const hint = root.getElementById("dlg-ignored-hint");
    if (!btn || !hint) return;
    hint.hidden = !d.ignored;
    btn.dataset.ignore = d.ignored ? "0" : "1";
    btn.textContent = d.ignored ? "Unignore device" : "Ignore device";
    btn.title = d.ignored
      ? "Show this device in the lists again"
      : "Hide this device from the lists, totals, shopping list and Repairs";
  }

  async _saveRecordForm(id) {
    const dlg = this.shadowRoot.getElementById("dlg");
    const $ = (sel) => dlg.querySelector(sel);
    const f = this._form;
    const d = this._find(id);
    const ts = $("#rec-ts").value;
    const brand = $("#rec-brand").value.trim();
    const start = $("#rec-start").value.trim();
    const note = $("#rec-note").value.trim();
    const startV = $("#rec-start-v")?.value.trim() ?? f.startV;
    if (!ts || !d) return;
    if (start !== "" && !(Number(start) >= 0 && Number(start) <= 100)) {
      this._toast("Starting level must be between 0 and 100 %");
      return;
    }
    if (startV !== "" && !(Number(startV) >= 0 && Number(startV) <= 100)) {
      this._toast("Starting voltage must be between 0 and 100 V");
      return;
    }
    // An untouched time means "now" (the form may have been open a while)
    const data = { device_id: id };
    if (ts !== f.ts) data.timestamp = new Date(ts).toISOString();
    if (f.editId) {
      Object.assign(data, { replacement_id: f.editId, brand: brand || null, note: note || null });
      if (start !== f.start) data.start_level = start === "" ? null : Number(start);
      if (startV !== f.startV) data.start_voltage = startV === "" ? null : Number(startV);
      await this._call("update_replacement", data);
      this._resetRecordForm(d);
      this._toast("Battery change updated");
      return;
    }
    if (brand) data.brand = brand;
    if (note) data.note = note;
    if (start !== "") data.start_level = Number(start);
    if (startV !== "") data.start_voltage = Number(startV);
    const res = await this._call("record_replacement", data, true);
    if (this._quick) dlg.close();
    else this._resetRecordForm(d);
    const recorded = res?.response?.replacement?.id;
    this._toast(`Battery change recorded for ${d.name}`, recorded ? { device_id: id, replacement_id: recorded } : null);
  }

  async _onDialogClick(e) {
    const dlg = this.shadowRoot.getElementById("dlg");
    const id = this._dialogDevice;
    if (e.target === dlg || e.target.closest("[data-close]")) return dlg.close();
    if (!id) return;
    const $ = (sel) => dlg.querySelector(sel);
    if (e.target.closest("[data-del]")) {
      if (!confirm("Delete this battery change?")) return;
      const delId = e.target.closest("[data-del]").dataset.del;
      await this._call("delete_replacement", { device_id: id, replacement_id: delId });
      if (this._form?.editId === delId) this._resetRecordForm(this._find(id));
    } else if (e.target.closest("[data-edit]")) {
      const d = this._find(id);
      const r = d?.replacements.find((x) => x.id === e.target.closest("[data-edit]").dataset.edit);
      if (r) this._editEntry(d, r);
    } else if (e.target.closest("[data-rec-cancel]")) {
      this._resetRecordForm(this._find(id));
    } else if (e.target.closest("[data-rec-save]")) {
      await this._saveRecordForm(id);
    } else if (e.target.closest("[data-save]")) {
      const data = { device_id: id };
      const num = (v) => (v === "" ? null : Number(v));
      for (const key of ["battery_qty", "low_threshold", "dead_grace_min", "voltage_min", "voltage_max"]) {
        const el = $(`#cfg-${key}`);
        if (el) data[key] = num(el.value);
      }
      data.battery_type = $("#cfg-battery_type").value.trim() || null;
      if ($("#cfg-primary_entity")) data.primary_entity = $("#cfg-primary_entity").value;
      await this._call("set_device_config", data);
      this._toast("Settings saved");
    } else if (e.target.closest("[data-ignore]")) {
      const ignored = e.target.closest("[data-ignore]").dataset.ignore === "1";
      const name = this._find(id)?.name || "Device";
      await this._call("set_ignored", { device_id: id, ignored });
      dlg.close();
      this._toast(ignored ? `${name} is now ignored` : `${name} is no longer ignored`);
    } else if (e.target.closest("[data-migrate]")) {
      const from = $("#orphan").value;
      if (!confirm("Import the battery history of the removed device into this one?")) return;
      await this._call("migrate_history", { from_device_id: from, to_device_id: id });
      this._openDialog(id);
    }
  }
}

const STYLE = `
  :host { display:block; }
  ha-card { overflow: visible; }
  .header { display:flex; align-items:baseline; justify-content:space-between; gap:8px; padding:16px 16px 0; font-size:20px; }
  .content { padding: 8px 16px 16px; }
  .muted { color: var(--secondary-text-color); }
  .small { font-size: 12px; }
  .empty, .none { color: var(--secondary-text-color); padding: 6px 0; font-size: 14px; }
  .section { margin-bottom: 12px; }
  .section-title { font-weight: 600; margin: 8px 0 4px; display:flex; gap:6px; align-items:center; }
  .section-title.dead { color: var(--error-color, #db4437); }
  .section-title.low { color: var(--warning-color, #ffa600); }
  .section-title.unknown, .section-title.ignored { color: var(--secondary-text-color); }
  .section.ignored { margin-top: 16px; padding-top: 8px; border-top: 1px solid var(--divider-color); }
  .unignore { margin-left: auto; font-size: 12px; padding: 2px 8px; }
  .count { font-size: 12px; background: var(--secondary-background-color); color: var(--primary-text-color); border-radius: 10px; padding: 0 8px; }
  .row { display:flex; align-items:center; gap:10px; padding:6px 4px; border-radius:8px; cursor:pointer; font-size:14px; flex-wrap: wrap; }
  .row:hover { background: var(--secondary-background-color); }
  .row-name { font-weight: 500; }
  .pill { margin-left:auto; font-size:12px; border-radius: 10px; padding: 1px 8px; color: #fff; }
  .pill.dead { background: var(--error-color, #db4437); }
  .pill.low { background: var(--warning-color, #ffa600); }
  .pill.unknown { background: var(--disabled-text-color, #9e9e9e); }
  .area-title { grid-column: 1 / -1; font-weight:600; margin: 8px 0 0; color: var(--secondary-text-color); text-transform: uppercase; font-size: 12px; letter-spacing: .05em; }
  .grid { display:grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 10px; }
  .box { position:relative; border:1px solid var(--divider-color); border-radius:12px; padding:12px; cursor:pointer; display:flex; flex-direction:column; gap:8px; background: var(--card-background-color); }
  .box:hover { border-color: var(--primary-color); }
  .box.is-dead { border-color: var(--error-color, #db4437); }
  .box.is-low { border-color: var(--warning-color, #ffa600); }
  .box-head { display:flex; justify-content:space-between; align-items:flex-start; gap:8px; }
  .name { font-weight:600; font-size: 15px; }
  .level { display:flex; align-items:center; gap:8px; font-size: 14px; }
  .bar { flex:1; height:6px; border-radius:3px; background: var(--secondary-background-color); overflow:hidden; }
  .bar-none { flex:1; }
  .bar > div { height:100%; border-radius:3px; }
  .facts { display:grid; grid-template-columns: 1fr 1fr; gap:4px 10px; font-size: 13px; }
  .facts > div { display:flex; flex-direction:column; }
  .last { position: relative; }
  .last .tip { display:none; position:absolute; z-index: 10; left:0; top: 100%; min-width: 190px; padding:8px 10px; border-radius:8px;
    background: var(--card-background-color); color: var(--primary-text-color); border:1px solid var(--divider-color);
    box-shadow: 0 4px 16px rgba(0,0,0,.25); font-size: 12px; line-height: 1.6; }
  .last:hover .tip, .last:focus .tip { display:block; }
  button { font: inherit; cursor:pointer; border-radius: 8px; border: 1px solid var(--divider-color); background: var(--secondary-background-color); color: var(--primary-text-color); padding: 6px 10px; }
  button:hover { border-color: var(--primary-color); }
  button.primary, .replace { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: transparent; }
  .overdue { color: var(--warning-color, #ffa600); font-weight: 600; }
  .overdue::after { content: " · overdue"; font-weight: 400; }
  .replace { margin-top: auto; display:flex; align-items:center; justify-content:center; gap:6px; --mdc-icon-size: 18px; }
  button.icon { background: none; border: none; padding: 2px 6px; }
  .shop { margin-top: 12px; font-size: 14px; display:flex; align-items:center; gap: 6px; }
  .toast { position: sticky; bottom: 8px; margin: 0 16px 12px; padding: 8px 12px; border-radius: 8px; display:flex; justify-content: space-between; align-items:center; gap: 12px;
    background: var(--primary-text-color); color: var(--card-background-color); font-size: 14px; }
  .toast[hidden] { display: none; }
  .toast button { background: none; color: inherit; border: 1px solid currentColor; }
  dialog { border: none; border-radius: 16px; padding: 20px; width: min(520px, calc(100vw - 32px)); max-height: calc(100vh - 64px);
    background: var(--card-background-color); color: var(--primary-text-color); box-shadow: 0 8px 40px rgba(0,0,0,.4); }
  dialog::backdrop { background: rgba(0,0,0,.45); }
  .dlg-head { display:flex; justify-content:space-between; align-items:flex-start; }
  h4 { margin: 16px 0 6px; }
  .stats { display:grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 12px; }
  .stats > div { display:flex; flex-direction:column; background: var(--secondary-background-color); border-radius: 8px; padding: 8px; font-size: 13px; }
  .hist { list-style:none; padding:0; margin:0; max-height: 220px; overflow:auto; }
  .hist li { display:flex; align-items:center; gap: 10px; padding: 4px 0; border-bottom: 1px solid var(--divider-color); font-size: 14px; }
  .hist li .muted { margin-left:auto; text-align: right; }
  .form-row { display:flex; gap: 8px; flex-wrap: wrap; margin-top: 6px; }
  .form-row.end { justify-content: flex-end; margin-top: 10px; }
  .hint { font-size: 12px; color: var(--secondary-text-color); margin-top: 8px; }
  .credit { font-size: 11px; color: var(--secondary-text-color); margin-top: 16px; padding-top: 8px; border-top: 1px solid var(--divider-color); }
  .credit a { color: var(--primary-color); }
  .settings { display:grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  label { display:flex; flex-direction:column; font-size: 12px; color: var(--secondary-text-color); gap: 2px; }
  input, select { font: inherit; font-size: 14px; padding: 6px 8px; border-radius: 8px; border: 1px solid var(--divider-color); background: var(--secondary-background-color); color: var(--primary-text-color); min-width: 0; }
  .form-row input[type=text] { flex: 1; }
  @media (max-width: 450px) { .settings { grid-template-columns: 1fr; } }
`;

// ------------------------------------------------------------------ editor

const DEFAULTS = {
  title: "Batteries",
  show_dead: true,
  show_low: true,
  show_unknown: true,
  show_devices: true,
  group_by_area: false,
  sort: "area",
};

const SORT_OPTIONS = [
  { value: "area", label: "Area, then name" },
  { value: "name", label: "Name" },
  { value: "level", label: "Battery level (lowest first)" },
  { value: "last_replaced", label: "Last replaced (oldest first)" },
  { value: "next_predicted", label: "Next change due (soonest first)" },
];

const EDITOR_SCHEMA = [
  { name: "title", selector: { text: {} } },
  {
    type: "grid",
    name: "",
    schema: [
      { name: "show_dead", selector: { boolean: {} } },
      { name: "show_low", selector: { boolean: {} } },
      { name: "show_unknown", selector: { boolean: {} } },
      { name: "show_devices", selector: { boolean: {} } },
      { name: "group_by_area", selector: { boolean: {} } },
    ],
  },
  { name: "sort", selector: { select: { mode: "dropdown", options: SORT_OPTIONS } } },
  { name: "areas", selector: { area: { multiple: true } } },
];

const EDITOR_LABELS = {
  title: "Title",
  show_dead: "Show dead batteries",
  show_low: "Show low batteries",
  show_unknown: "Show batteries with unknown level",
  show_devices: "Show all devices",
  group_by_area: "Group devices by area",
  sort: "Sort devices by",
  areas: "Only these areas (empty = all)",
};

const EDITOR_HELPERS = {
  areas: "Thresholds, exclusions and battery types are set in the integration's options and per device on the card.",
};

// ha-form is loaded lazily by the frontend; borrow a built-in card's editor to load it.
async function ensureHaForm() {
  if (customElements.get("ha-form")) return;
  try {
    const helpers = await window.loadCardHelpers?.();
    const card = await helpers?.createCardElement({ type: "entities", entities: [] });
    await card?.constructor?.getConfigElement?.();
  } catch (_e) {
    /* the editor then falls back to the YAML editor message below */
  }
}

class BatteryLogCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = config;
    this._update();
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  _update() {
    if (!this._config || !this._hass) return;
    if (!customElements.get("ha-form")) {
      this.textContent = "Use the code editor to configure this card.";
      return;
    }
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.schema = EDITOR_SCHEMA;
      this._form.computeLabel = (s) => EDITOR_LABELS[s.name] ?? s.name;
      this._form.computeHelper = (s) => EDITOR_HELPERS[s.name];
      this._form.addEventListener("value-changed", (ev) => this._changed(ev));
      this.replaceChildren(this._form);
    }
    this._form.hass = this._hass;
    this._form.data = { ...DEFAULTS, ...this._config, areas: this._areaIds(this._config.areas) };
  }

  // Older configs list area names; the area picker needs IDs.
  _areaIds(areas) {
    if (!Array.isArray(areas)) return [];
    const byName = {};
    for (const a of Object.values(this._hass.areas || {})) byName[a.name] = a.area_id;
    return areas.map((a) => (this._hass.areas?.[a] ? a : byName[a] ?? a));
  }

  _changed(ev) {
    ev.stopPropagation();
    const value = ev.detail.value;
    // Keep the YAML short: leave out anything that equals the default
    const config = { type: this._config.type };
    for (const [key, val] of Object.entries({ ...this._config, ...value })) {
      if (key === "type") continue;
      if (key in DEFAULTS && val === DEFAULTS[key]) continue;
      if (key === "areas" && (!Array.isArray(val) || !val.length)) continue;
      if (val === undefined || val === null) continue;
      config[key] = val;
    }
    this._config = config;
    this._update(); // ha-form keeps no state of its own: show the new values right away
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
  }
}

if (!customElements.get("battery-log-card-editor")) {
  customElements.define("battery-log-card-editor", BatteryLogCardEditor);
}

if (!customElements.get("battery-log-card")) {
  customElements.define("battery-log-card", BatteryLogCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "battery-log-card",
    name: "Battery Log",
    description: "Dead / low / unknown batteries and battery-change history per device.",
    preview: true,
    documentationURL: "https://github.com/esmann/ha-battery-log",
  });
  console.info(`%c BATTERY-LOG-CARD %c ${CARD_VERSION} `, "background:#43a047;color:#fff", "");
}
