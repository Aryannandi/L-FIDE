(function () {
  "use strict";

  var API_BASE = "";
  var HISTORY_LIMIT = 12;

  var state = {
    selectedFile: null,
    selectedUrl: null,
    busy: false,
    displayed: null,
    history: [],
    historyCounter: 0,
    notes: "",
    viewMode: "side",
    gain: 100,
    contrast: 100,
    loupeEnabled: false,
    loupeZoom: 2.5,
    softwareVersion: null,
    exporting: false
  };

  var dom = {};
  var pillStretchTimer = 0;

  /* ============================================================
     Logging / tracing
     Open the browser DevTools console to see function ENTER events.
     Set localStorage.LFDIE_DEBUG_LOGS = "0" to disable traces.
     ============================================================ */
  var DEBUG_LOGS = (function () {
    // TRACE: Read the browser trace flag; enabled by default.
    try { return localStorage.getItem("LFDIE_DEBUG_LOGS") !== "0"; }
    catch (error) { return true; }
  })();

  // TRACE: Convert a value into a short, safe console-log summary.
  function logValue(value) {
    if (value === undefined) return 'undefined';
    if (value === null) return 'null';
    if (typeof value === 'string') return JSON.stringify(value.slice(0, 160));
    if (typeof value === 'number' || typeof value === 'boolean') return String(value);
    if (Array.isArray(value)) return 'Array(' + value.length + ')';
    if (value instanceof Node) return '<' + value.nodeName + '>';
    if (value instanceof File) return '<File ' + value.name + '>';
    if (typeof value === 'object') {
      try { return JSON.stringify(value).slice(0, 160); }
      catch (error) { return '<object>'; }
    }
    return String(value).slice(0, 160);
  }

  // TRACE: Emit one ENTER event with safely summarized arguments.
  function trace(functionName, args) {
    if (!DEBUG_LOGS || !window.console || !console.debug) return;
    var summary = [];
    for (var i = 0; i < args.length; i += 1) summary.push(logValue(args[i]));
    console.debug("[L-FDIE][" + functionName + "]", summary.join(", "));
  }

  /* ============================================================
     Small helpers
     ============================================================ */

  // TRACE: El — ENTER event logged to the browser console.
  function el(tag, className, content) {
    trace("el", arguments);
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (content !== undefined && content !== null) node.textContent = String(content);
    return node;
  }

  // TRACE: Clear Node — ENTER event logged to the browser console.
  function clearNode(node) {
    trace("clearNode", arguments);
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  // TRACE: Replay Enter — restart the fade + slide-up animation on a node.
  function replayEnter(node) {
    trace("replayEnter", arguments);
    if (!node) return;
    node.classList.remove("is-entering");
    // Force a reflow so the class removal is applied before re-adding it.
    void node.offsetWidth;
    node.classList.add("is-entering");
  }

  // TRACE: Prefers Reduced Motion — true when motion effects should be skipped.
  function prefersReducedMotion() {
    return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  // TRACE: Pop Workspace Contents — bubble-pop panels and cards with a stagger.
  function popWorkspaceContents(workspace) {
    trace("popWorkspaceContents", arguments);
    if (!workspace) return;
    var items = workspace.querySelectorAll(".panel, .card");
    var index;
    for (index = 0; index < items.length; index += 1) {
      items[index].classList.remove("is-popping");
      items[index].style.removeProperty("--pop-delay");
    }
    if (!items.length) return;
    // Force a reflow so the animation restarts on every switch.
    void workspace.offsetWidth;
    for (index = 0; index < items.length; index += 1) {
      items[index].style.setProperty("--pop-delay", Math.min(index * 45, 225) + "ms");
      items[index].classList.add("is-popping");
    }
  }

  // TRACE: Init Button Ripples — delegated springy ripple for clickable controls.
  function initButtonRipples() {
    trace("initButtonRipples", arguments);
    var selector = ".btn, .primary-button, .secondary-button, .ghost-button, .action-button, .icon-button, .loupe-toggle, .mode-tab, .segmented button";
    document.addEventListener("pointerdown", function (event) {
      if (event.button !== 0 || prefersReducedMotion()) return;
      var target = event.target;
      var button = target && target.closest ? target.closest(selector) : null;
      if (!button || button.disabled) return;
      var rect = button.getBoundingClientRect();
      var size = Math.max(rect.width, rect.height) * 1.6;
      var ripple = document.createElement("span");
      ripple.className = "btn-ripple";
      ripple.setAttribute("aria-hidden", "true");
      ripple.style.width = size + "px";
      ripple.style.height = size + "px";
      ripple.style.left = (event.clientX - rect.left) + "px";
      ripple.style.top = (event.clientY - rect.top) + "px";
      button.appendChild(ripple);
      var remove = function () {
        if (ripple.parentNode) ripple.parentNode.removeChild(ripple);
      };
      ripple.addEventListener("animationend", remove);
      // Fallback in case the animation is interrupted or disabled.
      window.setTimeout(remove, 700);
    }, { passive: true });
  }

  // TRACE: Is Number — ENTER event logged to the browser console.
  function isNumber(value) {
    trace("isNumber", arguments);
    return typeof value === "number" && isFinite(value);
  }

  // TRACE: Is Object — ENTER event logged to the browser console.
  function isObject(value) {
    trace("isObject", arguments);
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  // TRACE: Has Value — ENTER event logged to the browser console.
  function hasValue(value) {
    trace("hasValue", arguments);
    if (value === undefined || value === null || value === "") return false;
    if (Array.isArray(value)) return value.length > 0;
    if (isObject(value)) return Object.keys(value).length > 0;
    return true;
  }

  // TRACE: Fmt Num — ENTER event logged to the browser console.
  function fmtNum(value, digits) {
    trace("fmtNum", arguments);
    if (!isNumber(value)) return null;
    var d = digits === undefined ? 2 : digits;
    return Number(value.toFixed(d)).toString();
  }

  // TRACE: Fmt Percent — ENTER event logged to the browser console.
  function fmtPercent(ratio, digits) {
    trace("fmtPercent", arguments);
    if (!isNumber(ratio)) return null;
    var d = digits === undefined ? 1 : digits;
    return Number((ratio * 100).toFixed(d)).toString() + "%";
  }

  // TRACE: Read Size — ENTER event logged to the browser console.
  function readSize(bytes) {
    trace("readSize", arguments);
    if (!isNumber(bytes)) return null;
    var units = ["bytes", "KB", "MB", "GB"];
    var index = 0;
    var value = bytes;
    while (value >= 1024 && index < units.length - 1) {
      value /= 1024;
      index += 1;
    }
    return (index ? value.toFixed(value >= 100 ? 0 : 1) : String(value)) + " " + units[index];
  }

  // TRACE: Size Text — ENTER event logged to the browser console.
  function sizeText(bytes) {
    trace("sizeText", arguments);
    if (!isNumber(bytes)) return null;
    return readSize(bytes) + " (" + bytes.toLocaleString() + " bytes)";
  }

  // TRACE: Bool Text — ENTER event logged to the browser console.
  function boolText(value) {
    trace("boolText", arguments);
    if (value === true) return "Yes";
    if (value === false) return "No";
    return null;
  }

  // TRACE: Humanize Key — ENTER event logged to the browser console.
  function humanizeKey(key) {
    trace("humanizeKey", arguments);
    var labels = {
      ela: "ELA",
      jpeg: "JPEG",
      jpeg_compression: "JPEG compression",
      icc_profile_description: "ICC profile description",
      icc_profile_present: "ICC profile present",
      png_text_chunks: "PNG text chunks",
      xmp_present: "XMP present",
      iptc_present: "IPTC present",
      jpeg_comment: "JPEG comment",
      datetime_original: "Original datetime",
      datetime_digitized: "Digitized datetime",
      f_number: "Aperture",
      iso: "ISO",
      gps_present: "GPS present",
      gps_coordinates: "GPS coordinates",
      thumbnail_present: "Thumbnail present",
      color_mode: "Color mode",
      bit_depth: "Bit depth",
      has_alpha: "Alpha channel",
      detected_format: "Detected format",
      page_category_hint: "Page category",
      text_char_count: "Text characters",
      embedded_image_count: "Embedded images",
      font_count: "Fonts",
      spatial_variance: "Spatial variance",
      edge_density: "Edge density"
    };
    if (labels[key]) return labels[key];
    return String(key)
      .replace(/_/g, " ")
      .replace(/\b[a-z]/g, function (char) { return char.toUpperCase(); });
  }

  // TRACE: Friendly Assessment — ENTER event logged to the browser console.
  function friendlyAssessment(value) {
    trace("friendlyAssessment", arguments);
    if (!value || value === "NOT_DETERMINED") return "No verdict";
    return humanizeKey(value);
  }

  // TRACE: Friendly Scope — ENTER event logged to the browser console.
  function friendlyScope(value) {
    trace("friendlyScope", arguments);
    if (!value || value === "Measurements and experimental indicators only") {
      return "Measurements and early signals only";
    }
    return value;
  }

  // TRACE: Evidence Label — ENTER event logged to the browser console.
  function evidenceLabel(key) {
    trace("evidenceLabel", arguments);
    var labels = {
      ela: "ELA residuals",
      entropy: "Entropy & edge density",
      spatial: "Spatial variance",
      document_consistency: "Page consistency",
      localization: "Localization"
    };
    return labels[key] || humanizeKey(key);
  }

  // TRACE: Format Value — ENTER event logged to the browser console.
  function formatValue(value) {
    trace("formatValue", arguments);
    if (value === undefined || value === null || value === "") return null;
    if (typeof value === "boolean") return value ? "Yes" : "No";
    if (Array.isArray(value)) {
      return value.length ? value.map(function (item) { return String(item); }).join(", ") : "None";
    }
    if (isObject(value)) {
      try { return JSON.stringify(value); } catch (error) { return String(value); }
    }
    return String(value);
  }

  // TRACE: Format Gps — ENTER event logged to the browser console.
  function formatGps(coords) {
    trace("formatGps", arguments);
    if (!isObject(coords)) return null;
    if (isNumber(coords.latitude) && isNumber(coords.longitude)) {
      return coords.latitude.toFixed(6) + "°, " + coords.longitude.toFixed(6) + "°";
    }
    return formatValue(coords);
  }

  // TRACE: Format Exposure — ENTER event logged to the browser console.
  function formatExposure(value) {
    trace("formatExposure", arguments);
    if (!isNumber(value)) return null;
    if (value > 0 && value < 1) {
      return fmtNum(value, 4) + " s (≈ 1/" + Math.round(1 / value) + " s)";
    }
    return fmtNum(value, 4) + " s";
  }

  // TRACE: Format FNumber — ENTER event logged to the browser console.
  function formatFNumber(value) {
    trace("formatFNumber", arguments);
    return isNumber(value) ? "f/" + fmtNum(value, 1) : null;
  }

  // TRACE: Format Focal Length — ENTER event logged to the browser console.
  function formatFocalLength(value) {
    trace("formatFocalLength", arguments);
    return isNumber(value) ? fmtNum(value, 1) + " mm" : null;
  }

  // TRACE: Format Flash — ENTER event logged to the browser console.
  function formatFlash(value) {
    trace("formatFlash", arguments);
    if (!isNumber(value)) return null;
    if (value === 0) return "No flash fired (EXIF 0)";
    if (value === 1) return "Flash fired (EXIF 1)";
    return "EXIF flash value " + value;
  }

  // TRACE: Format Timestamp — ENTER event logged to the browser console.
  function formatTimestamp(iso) {
    trace("formatTimestamp", arguments);
    if (!iso) return "Unknown time";
    var date = new Date(iso);
    if (isNaN(date.getTime())) return String(iso);
    return date.toISOString().slice(0, 16).replace("T", " ") + " UTC";
  }

  // TRACE: Short Hash — ENTER event logged to the browser console.
  function shortHash(hash, length) {
    trace("shortHash", arguments);
    if (!hash) return "no SHA-256";
    var limit = length === undefined ? 12 : length;
    return hash.slice(0, limit) + (hash.length > limit ? "…" : "");
  }

  // TRACE: Base Name — ENTER event logged to the browser console.
  function baseName(filename) {
    trace("baseName", arguments);
    var value = String(filename || "examination").replace(/^.*[\\/]/, "");
    var dot = value.lastIndexOf(".");
    if (dot > 0) value = value.slice(0, dot);
    return value.replace(/[\\/:*?"<>|]+/g, "-") || "examination";
  }

  // TRACE: Extension Of — ENTER event logged to the browser console.
  function extensionOf(filename) {
    trace("extensionOf", arguments);
    var parts = String(filename || "").split(".");
    if (parts.length < 2) return "FILE";
    return parts.pop().toUpperCase().slice(0, 8);
  }

  // TRACE: Reduced Motion — ENTER event logged to the browser console.
  function reducedMotion() {
    trace("reducedMotion", arguments);
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  // TRACE: Get Result — ENTER event logged to the browser console.
  function getResult(payload) {
    trace("getResult", arguments);
    return payload && isObject(payload.result) ? payload.result : {};
  }

  // TRACE: Get Analysis — ENTER event logged to the browser console.
  function getAnalysis(payload) {
    trace("getAnalysis", arguments);
    var result = getResult(payload);
    return isObject(result.analysis) ? result.analysis : {};
  }

  // TRACE: Get Record — ENTER event logged to the browser console.
  function getRecord(payload) {
    trace("getRecord", arguments);
    var result = getResult(payload);
    return isObject(result.examination_record) ? result.examination_record : {};
  }

  // TRACE: Get Image Info — ENTER event logged to the browser console.
  function getImageInfo(payload) {
    trace("getImageInfo", arguments);
    var result = getResult(payload);
    var analysis = getAnalysis(payload);
    if (isObject(result.image_info)) return result.image_info;
    if (isObject(analysis.image_info)) return analysis.image_info;
    return null;
  }

  // TRACE: Kind Label — ENTER event logged to the browser console.
  function kindLabel(fileType) {
    trace("kindLabel", arguments);
    if (fileType === "image") return "Image";
    if (fileType === "document") return "Document";
    if (fileType === "video") return "Video";
    return "Unknown";
  }

  /* ============================================================
     Clipboard, downloads, feedback
     ============================================================ */

  var toastTimer = null;

  // TRACE: Toast — ENTER event logged to the browser console.
  function toast(message, kind) {
    trace("toast", arguments);
    if (!dom.toast) return;
    dom.toast.textContent = message;
    dom.toast.className = "toast" + (kind ? " toast--" + kind : "");
    dom.toast.hidden = false;
    if (toastTimer) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      dom.toast.hidden = true;
    }, kind === "error" ? 5000 : 2800);
  }

  // TRACE: Fallback Copy — ENTER event logged to the browser console.
  function fallbackCopy(text, message) {
    trace("fallbackCopy", arguments);
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    document.body.appendChild(area);
    area.select();
    var copied = false;
    try { copied = document.execCommand("copy"); } catch (error) { copied = false; }
    document.body.removeChild(area);
    toast(copied ? (message || "Copied to clipboard.") : "Copy failed — select the text manually.", copied ? "success" : "error");
  }

  // TRACE: Copy Text — ENTER event logged to the browser console.
  function copyText(text, message) {
    trace("copyText", arguments);
    if (!text) {
      toast("There is nothing to copy.", "error");
      return;
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        toast(message || "Copied to clipboard.", "success");
      }).catch(function () {
        fallbackCopy(text, message);
      });
    } else {
      fallbackCopy(text, message);
    }
  }

  // TRACE: Trigger Download — ENTER event logged to the browser console.
  function triggerDownload(url, filename, revoke) {
    trace("triggerDownload", arguments);
    var link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.rel = "noopener";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    if (revoke) {
      window.setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
    }
  }

  // TRACE: Download Blob — ENTER event logged to the browser console.
  function downloadBlob(blob, filename) {
    trace("downloadBlob", arguments);
    var url = URL.createObjectURL(blob);
    triggerDownload(url, filename, true);
  }

  // TRACE: Filename From Disposition — ENTER event logged to the browser console.
  function filenameFromDisposition(header, fallback) {
    trace("filenameFromDisposition", arguments);
    if (!header) return fallback;
    var match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(header);
    if (!match) return fallback;
    try { return decodeURIComponent(match[1].trim()); } catch (error) { return match[1].trim(); }
  }

  /* ============================================================
     Building blocks
     ============================================================ */

  // TRACE: Fact — ENTER event logged to the browser console.
  function fact(label, value, options) {
    trace("fact", arguments);
    var settings = options || {};
    var wrap = el("div", "fact" + (settings.wide ? " fact--wide" : ""));
    wrap.appendChild(el("span", "fact__label", label));
    var missing = value === undefined || value === null || value === "";
    var strong = el(
      "strong",
      "fact__value" + (missing ? " is-missing" : ""),
      missing ? "Not available" : String(value)
    );
    wrap.appendChild(strong);
    return wrap;
  }

  // TRACE: Facts — ENTER event logged to the browser console.
  function facts(items) {
    trace("facts", arguments);
    var grid = el("div", "facts");
    items.forEach(function (pair) {
      if (!pair) return;
      grid.appendChild(fact(pair[0], pair[1], pair[2]));
    });
    return grid;
  }

  // TRACE: Kv Grid — ENTER event logged to the browser console.
  function kvGrid(rows) {
    trace("kvGrid", arguments);
    var grid = el("div", "kv-grid");
    rows.forEach(function (row) {
      if (!row) return;
      var missing = row[1] === undefined || row[1] === null || row[1] === "";
      var item = el("div", "kv");
      item.appendChild(el("span", "kv__label", row[0]));
      var valueClass = "kv__value" + (missing ? " is-missing" : (row[2] && row[2].mono ? " is-mono" : ""));
      item.appendChild(el("span", valueClass, missing ? "Not available" : String(row[1])));
      grid.appendChild(item);
    });
    return grid;
  }

  // TRACE: Subfacts Block — ENTER event logged to the browser console.
  function subfactsBlock(title, pairs) {
    trace("subfactsBlock", arguments);
    var box = el("div", "subfacts");
    box.appendChild(el("div", "subfacts__head", title));
    var rows = el("div", "subfacts__rows");
    pairs.forEach(function (pair) {
      var row = el("div", "subfact");
      row.appendChild(el("span", "subfact__key", pair[0]));
      row.appendChild(el("span", "subfact__value", pair[1]));
      rows.appendChild(row);
    });
    box.appendChild(rows);
    return box;
  }

  // TRACE: Meter — ENTER event logged to the browser console.
  function meter(name, valueText, fillRatio, leftLabel, rightLabel, note) {
    trace("meter", arguments);
    var box = el("div", "meter");
    var top = el("div", "meter__top");
    top.appendChild(el("span", "meter__name", name));
    top.appendChild(el("span", "meter__value", valueText));
    box.appendChild(top);

    var bar = el("div", "meter__bar");
    var fill = el("div", "meter__fill");
    var pct = isNumber(fillRatio) ? Math.max(0, Math.min(1, fillRatio)) * 100 : 0;
    window.requestAnimationFrame(function () { fill.style.width = pct + "%"; });
    bar.appendChild(fill);
    box.appendChild(bar);

    var scale = el("div", "meter__scale");
    scale.appendChild(el("span", "", leftLabel || ""));
    scale.appendChild(el("span", "", rightLabel || ""));
    box.appendChild(scale);

    if (note) box.appendChild(el("p", "meter__note", note));
    return box;
  }

  var CARD_INFO_GUIDE = [
    ["quick summary", "Combines metadata software checks and calibrated image signals.", "Compare the score against the review level and read the bullet reasons.", "Signals above the review level warrant closer manual inspection; not a final verdict."],
    ["identity", "Records the file's SHA-256 hash, size, and detected format.", "Use the SHA-256 fingerprint to verify whether two copies are byte-for-byte identical.", "Any 1-bit change produces a completely different SHA-256 hash."],
    ["metadata", "Reads embedded EXIF, XMP, PNG, and ICC tags plus thumbnail consistency.", "Check Software/Creator tags, dates, and whether the EXIF thumbnail matches the main image.", "Editing software tags or thumbnail mismatches indicate post-processing."],
    ["error level", "Recompresses the image at a fixed quality and measures pixel-level differences.", "Brighter regions or high max_tile_z (>= 3.5) differ more from the rest of the image.", "Localized bright blocks can indicate spliced or edited areas; uniform darkness is normal after re-saving."],
    ["jpeg compression", "Inspects JPEG quantization tables, estimated quality, and chroma subsampling.", "Compare estimated quality and quantization stats against typical camera defaults.", "Unusual tables or recompression signs show the image was re-saved by software."],
    ["forensic signals", "Runs Noise Residual, Copy-Move, 2D FFT, RGB PCA, and 8x8 DCT checks.", "Switch tabs to inspect each derived map and check outlier/cluster counts.", "Consistent local outliers or matched clusters highlight regions for manual review."],
    ["pdf", "Scans PDF structure, %%EOF incremental updates, fonts, text layers, and embedded images.", "Review revision count, creator/producer metadata, and any flagged embedded images.", "Multiple %%EOF revisions or mismatched fonts can indicate post-creation edits."],
    ["consistency", "Checks page-to-page structural counts and layout outliers across a PDF.", "Look for pages flagged as statistical outliers compared to the document median.", "Outlier pages may have pasted images or altered page content."],
    ["comparison", "Measures pixel, hash, and histogram differences between Image A and Image B.", "Use Overlay Blend, Difference Map, and Amplified Map to locate changed pixels.", "Bright areas in Difference/Amplified maps pinpoint exact edits between the two copies."],
    ["notes", "Stores human examiner observations in the local SQLite database.", "Add notes after reviewing the measurements and export the PDF report.", "Documents your own findings alongside the automated measurements."]
  ];

  function buildInfoTip(title, subtitle) {
    var lower = String(title || "").toLowerCase();
    var entry = null;
    for (var i = 0; i < CARD_INFO_GUIDE.length; i++) {
      if (lower.indexOf(CARD_INFO_GUIDE[i][0]) !== -1) { entry = CARD_INFO_GUIDE[i]; break; }
    }
    var what = entry ? entry[1] : (subtitle || "Shows derived measurements for this section.");
    var how = entry ? entry[2] : "Review the values and any highlighted outliers below.";
    var ind = entry ? entry[3] : "Use these readings as clues alongside the other panels.";

    var wrap = el("span", "info-tip");
    var btn = el("button", "info-tip__btn", "i");
    btn.type = "button";
    btn.setAttribute("aria-label", "About " + title);
    btn.setAttribute("aria-expanded", "false");

    var pop = el("div", "info-tip__pop");
    pop.setAttribute("role", "tooltip");
    var p1 = el("p", ""); p1.appendChild(el("strong", "", "What it is: ")); p1.appendChild(document.createTextNode(what));
    var p2 = el("p", ""); p2.appendChild(el("strong", "", "How to read: ")); p2.appendChild(document.createTextNode(how));
    var p3 = el("p", ""); p3.appendChild(el("strong", "", "Indicates: ")); p3.appendChild(document.createTextNode(ind));
    pop.appendChild(p1); pop.appendChild(p2); pop.appendChild(p3);

    function placePop() {
      var rect = btn.getBoundingClientRect();
      var pw = Math.min(340, window.innerWidth - 24);
      var left = Math.max(12, Math.min(rect.left, window.innerWidth - pw - 12));
      var top = rect.bottom + 8;
      pop.style.width = pw + "px";
      pop.style.left = left + "px";
      pop.style.top = top + "px";
      var ph = pop.offsetHeight || 160;
      if (top + ph > window.innerHeight - 12) {
        pop.style.top = Math.max(12, rect.top - ph - 8) + "px";
      }
    }

    wrap.addEventListener("mouseenter", placePop);
    btn.addEventListener("focus", placePop);
    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      placePop();
      var pinned = !wrap.classList.contains("is-pinned");
      document.querySelectorAll(".info-tip.is-pinned").forEach(function (n) {
        n.classList.remove("is-pinned");
        var b = n.querySelector(".info-tip__btn");
        if (b) b.setAttribute("aria-expanded", "false");
      });
      if (pinned) {
        wrap.classList.add("is-pinned");
        btn.setAttribute("aria-expanded", "true");
      }
    });

    wrap.appendChild(btn);
    wrap.appendChild(pop);
    return wrap;
  }

  function syncSegmentedPill(seg, animate) {
    if (!seg) return;
    var pill = seg.querySelector(".segmented__pill");
    if (!pill) {
      pill = el("span", "segmented__pill");
      pill.setAttribute("aria-hidden", "true");
      seg.insertBefore(pill, seg.firstChild);
    }
    var active = seg.querySelector('button[aria-pressed="true"]');
    if (!active) return;
    var nextX = active.offsetLeft + "px";
    var nextY = active.offsetTop + "px";
    var moved = pill.dataset.lastX !== nextX || pill.dataset.lastY !== nextY;
    pill.style.width = active.offsetWidth + "px";
    pill.style.height = active.offsetHeight + "px";
    pill.style.translate = nextX + " " + nextY;
    pill.dataset.lastX = nextX;
    pill.dataset.lastY = nextY;
    if (animate && moved && !prefersReducedMotion()) {
      pill.classList.remove("is-gliding");
      void pill.offsetWidth;
      pill.classList.add("is-gliding");
      clearTimeout(pill._glideTimer);
      pill._glideTimer = setTimeout(function () { pill.classList.remove("is-gliding"); }, 560);
    }
    if (!seg.classList.contains("is-pill-ready")) {
      requestAnimationFrame(function () { seg.classList.add("is-pill-ready"); });
    }
  }

  function refreshAllSegmentedPills() {
    document.querySelectorAll(".segmented").forEach(function (seg) { syncSegmentedPill(seg, false); });
  }

  function spawnWaterDrop(btn, e) {
    if (!btn || prefersReducedMotion()) return;
    var rect = btn.getBoundingClientRect();
    var x = (e && typeof e.clientX === "number" && e.clientX > 0) ? (e.clientX - rect.left) : (rect.width / 2);
    var y = (e && typeof e.clientY === "number" && e.clientY > 0) ? (e.clientY - rect.top) : (rect.height / 2);
    var ring = el("span", "water-drop-ripple");
    ring.style.left = x + "px";
    ring.style.top = y + "px";
    btn.appendChild(ring);
    setTimeout(function () { if (ring.parentNode) ring.parentNode.removeChild(ring); }, 640);
  }

  document.addEventListener("click", function (e) {
    var modeBtn = e.target && e.target.closest ? e.target.closest(".mode-tab") : null;
    if (modeBtn) spawnWaterDrop(modeBtn, e);
    var btn = e.target && e.target.closest ? e.target.closest(".segmented button") : null;
    if (!btn) return;
    spawnWaterDrop(btn, e);
    var seg = btn.closest(".segmented");
    if (seg) requestAnimationFrame(function () { syncSegmentedPill(seg, true); });
  });

  if (typeof window !== "undefined") {
    var appContent = document.querySelector(".app-content");
    var bounceTimer = null;
    var clearTimer = null;
    window.addEventListener("wheel", function (e) {
      if (!appContent || prefersReducedMotion()) return;
      var atTop = window.scrollY <= 1 && e.deltaY < 0;
      var maxScroll = document.documentElement.scrollHeight - window.innerHeight;
      var atBottom = maxScroll > 0 && window.scrollY >= maxScroll - 1 && e.deltaY > 0;
      if (!atTop && !atBottom) return;
      var pull = atTop
        ? Math.min(24, Math.abs(e.deltaY) * 0.2)
        : -Math.min(24, Math.abs(e.deltaY) * 0.2);
      clearTimeout(clearTimer);
      appContent.style.transition = "transform 90ms ease-out";
      appContent.style.transform = "translateY(" + pull.toFixed(1) + "px)";
      clearTimeout(bounceTimer);
      bounceTimer = setTimeout(function () {
        appContent.style.transition = "transform 420ms cubic-bezier(0.34, 1.56, 0.64, 1)";
        appContent.style.transform = "translateY(0px)";
        clearTimer = setTimeout(function () {
          appContent.style.transform = "";
          appContent.style.transition = "";
        }, 430);
      }, 95);
    }, { passive: true });
  }

  if (typeof MutationObserver !== "undefined") {
    var segObserver = new MutationObserver(function () {
      requestAnimationFrame(refreshAllSegmentedPills);
    });
    if (document.body) segObserver.observe(document.body, { childList: true, subtree: true });
  }
  window.addEventListener("resize", refreshAllSegmentedPills);

  var toggleHistoryBtn = document.getElementById("toggleSidebarHistoryBtn");
  var sidebarHistoryWrap = document.getElementById("sidebarHistoryWrap");
  if (toggleHistoryBtn && sidebarHistoryWrap) {
    toggleHistoryBtn.addEventListener("click", function () {
      var isHidden = !sidebarHistoryWrap.hidden;
      sidebarHistoryWrap.hidden = isHidden;
      toggleHistoryBtn.setAttribute("aria-expanded", isHidden ? "false" : "true");
      toggleHistoryBtn.textContent = isHidden ? "Show history" : "Hide history";
      if (!isHidden) replayEnter(sidebarHistoryWrap);
    });
  }

  document.addEventListener("click", function (e) {
    if (e.target && e.target.closest && e.target.closest(".info-tip")) return;
    document.querySelectorAll(".info-tip.is-pinned").forEach(function (n) {
      n.classList.remove("is-pinned");
      var b = n.querySelector(".info-tip__btn");
      if (b) b.setAttribute("aria-expanded", "false");
    });
  });

  // TRACE: Card — ENTER event logged to the browser console.
  function card(title, subtitle, bodyNodes) {
    trace("card", arguments);
    var wrap = el("section", "card");
    var head = el("div", "card__head");
    var h3 = el("h3", "", title);
    h3.appendChild(buildInfoTip(title, subtitle));
    head.appendChild(h3);
    if (subtitle) head.appendChild(el("p", "", subtitle));
    wrap.appendChild(head);
    var body = el("div", "card__body");
    (Array.isArray(bodyNodes) ? bodyNodes : [bodyNodes]).forEach(function (node) {
      if (node) body.appendChild(node);
    });
    wrap.appendChild(body);
    return wrap;
  }

  // TRACE: Notice — ENTER event logged to the browser console.
  function notice(message, kind) {
    trace("notice", arguments);
    return el("div", "notice" + (kind ? " notice--" + kind : ""), message);
  }

  // TRACE: Section Label — ENTER event logged to the browser console.
  function sectionLabel(text) {
    trace("sectionLabel", arguments);
    return el("p", "section-label", text);
  }

  // TRACE: Bullet List — ENTER event logged to the browser console.
  function bulletList(items) {
    trace("bulletList", arguments);
    var list = el("ul", "bullet-list");
    items.forEach(function (item) { list.appendChild(el("li", "", item)); });
    return list;
  }

  // TRACE: Chip — ENTER event logged to the browser console.
  function chip(text, muted) {
    trace("chip", arguments);
    return el("span", "chip" + (muted ? " chip--muted" : ""), text);
  }

  // TRACE: Dedupe — ENTER event logged to the browser console.
  function dedupe(items) {
    trace("dedupe", arguments);
    var seen = {};
    var output = [];
    items.forEach(function (item) {
      var key = String(item);
      if (!seen[key]) {
        seen[key] = true;
        output.push(item);
      }
    });
    return output;
  }

  /* ============================================================
     Summary banner
     ============================================================ */

  // TRACE: Summary Card — ENTER event logged to the browser console.
  function summaryCard(payload) {
    trace("summaryCard", arguments);
    var result = getResult(payload);
    var analysis = getAnalysis(payload);
    var evidence = isObject(analysis.evidence) ? analysis.evidence : {};
    var status = result.status || "unsupported";

    var box = el("div", "summary");
    var complete = status === "analysis_complete";
    if (status === "pipeline_pending") box.className = "summary summary--pending";
    if (status === "unsupported") box.className = "summary summary--unsupported";

    var top = el("div", "summary__top");
    var badgeText = complete ? friendlyAssessment(evidence.assessment)
      : status === "pipeline_pending" ? "Still processing" : "Not supported";
    top.appendChild(el("span", "summary__badge", badgeText));
    top.appendChild(el("span", "summary__scope", complete
      ? friendlyScope(evidence.assessment_scope)
      : (result.message || "No measurements were produced for this input")));
    box.appendChild(top);

    if (complete) {
      box.appendChild(el("h3", "", "No final verdict is produced"));
      box.appendChild(el("p", "", "This tool shows measurements and early signals for you to review. It does not decide whether a file is real, edited, or fake."));

      var descriptive = isObject(evidence.descriptive_measurements) ? evidence.descriptive_measurements : {};
      var experimental = isObject(evidence.experimental_indicators) ? evidence.experimental_indicators : {};

      var split = el("div", "summary__split");
      split.appendChild(summaryGroup(
        "What was measured",
        Object.keys(descriptive),
        "None reported for this input.",
        true
      ));
      split.appendChild(summaryGroup(
        "Early signals · for review only",
        Object.keys(experimental),
        "None reported for this input.",
        false
      ));
      box.appendChild(split);

      var triggers = isNumber(evidence.validated_trigger_count) ? evidence.validated_trigger_count : 0;
      box.appendChild(el(
        "p",
        "summary__meta",
        "No verdict · Confirmed triggers: " + triggers +
        " · This tool does not decide whether a file is real or fake."
      ));
    } else if (status === "pipeline_pending") {
      box.appendChild(el("h3", "", "Analysis pipeline not implemented"));
      box.appendChild(el("p", "", result.message || "The file was recognised, but no analysis pipeline is available for this kind of file."));
    } else {
      box.appendChild(el("h3", "", "Unsupported file type"));
      box.appendChild(el("p", "", result.message || "The file was recognised, but its type is outside the supported analysis formats."));
    }

    return box;
  }

  // TRACE: Summary Group — ENTER event logged to the browser console.
  function summaryGroup(title, keys, emptyText, isDescriptive) {
    trace("summaryGroup", arguments);
    var group = el("div", "summary__group");
    group.appendChild(el("h4", "", title));
    if (!keys.length) {
      group.appendChild(el("p", "", emptyText));
      return group;
    }
    var chips = el("div", "chips");
    keys.forEach(function (key) {
      if (isDescriptive) {
        chips.appendChild(chip(evidenceLabel(key), true));
      } else {
        chips.appendChild(chip(evidenceLabel(key) + " · for review"));
      }
    });
    group.appendChild(chips);
    return group;
  }

  /* ============================================================
     File identity & reproducibility
     ============================================================ */

  // TRACE: Identity Card — ENTER event logged to the browser console.
  function identityCard(payload) {
    trace("identityCard", arguments);
    var result = getResult(payload);
    var record = getRecord(payload);
    var info = getImageInfo(payload);
    var recordParameters = isObject(record.parameters) ? record.parameters : {};
    var softwareVersion = record.software_version || state.softwareVersion;

    var dimensions = info && isNumber(info.width) && isNumber(info.height)
      ? info.width + " × " + info.height + " px"
      : null;

    var icc = null;
    if (info) {
      icc = info.icc_profile_present
        ? (info.icc_profile_description || "Present")
        : "Not present";
    }

    var orientation = info && info.orientation !== undefined && info.orientation !== null
      ? "EXIF tag " + info.orientation
      : null;

    var factItems = [
      ["File name", payload.filename || record.original_filename, { wide: true }],
      ["Kind", kindLabel(result.file_type)],
      ["Detected format", result.format || record.detected_format],
      ["Size", sizeText(record.size_bytes !== undefined ? record.size_bytes : payload.size_bytes)],
      ["Dimensions", dimensions],
      ["Color mode", info ? info.color_mode : null],
      ["Bit depth", info && isNumber(info.bit_depth) ? info.bit_depth + "-bit" : null],
      ["Alpha channel", info ? boolText(info.has_alpha) : null],
      ["ICC profile", icc],
      ["Orientation", orientation],
      ["Examination ID", record.examination_id, { wide: true }],
      ["UTC timestamp", record.timestamp_utc],
      ["Software version", softwareVersion],
      ["Record filename", record.original_filename],
      ["Record format", record.detected_format]
    ];

    var nodes = [facts(factItems)];

    var parameterPairs = Object.keys(recordParameters).map(function (key) {
      return [humanizeKey(key), String(recordParameters[key])];
    });
    if (parameterPairs.length) {
      nodes.push(sectionLabel("Examination parameters"));
      nodes.push(facts(parameterPairs));
    }

    nodes.push(hashBlock(record.sha256));
    nodes.push(processorStatusBlock(record.processor_status));

    return card(
      "File identity & reproducibility",
      "Cryptographic identity, fixed run parameters and per-processor status for this examination.",
      nodes
    );
  }

  // TRACE: Hash Block — ENTER event logged to the browser console.
  function hashBlock(sha256) {
    trace("hashBlock", arguments);
    var block = el("div", "hash-block");
    block.appendChild(el("span", "hash-block__label", "SHA-256 · full file digest"));
    if (!sha256) {
      block.appendChild(el("span", "fact__value is-missing", "Not available"));
      return block;
    }
    block.appendChild(el("code", "", sha256));
    var copy = el("button", "copy-button", "Copy SHA-256");
    copy.type = "button";
    copy.onclick = function () { copyText(sha256, "SHA-256 copied to clipboard."); };
    block.appendChild(copy);
    return block;
  }

  // TRACE: Processor Status Block — ENTER event logged to the browser console.
  function processorStatusBlock(status) {
    trace("processorStatusBlock", arguments);
    if (!isObject(status) || !Object.keys(status).length) {
      var empty = el("div");
      empty.appendChild(sectionLabel("Processor status"));
      empty.appendChild(el("p", "hint", "No processor status was reported."));
      return empty;
    }

    var names = Object.keys(status);
    var pills = el("div", "pills");
    var errors = [];
    names.forEach(function (name) {
      var info = isObject(status[name]) ? status[name] : {};
      var value = info.status || "unknown";
      var text = humanizeKey(name) + " · " + value;
      var duration = isNumber(info.duration_ms) ? fmtNum(info.duration_ms, 1) + " ms" : "time unknown";
      if (info.error) text += " · " + info.error;

      var pill = el("span", "pill pill--" + value);
      pill.setAttribute("title", text);
      var dot = el("span", "pill__dot", "");
      dot.setAttribute("aria-hidden", "true");
      pill.appendChild(dot);
      pill.appendChild(el("span", "pill__name", humanizeKey(name)));
      pill.appendChild(el("span", "pill__status", value));
      pill.appendChild(el("span", "pill__time", duration));
      pills.appendChild(pill);

      if (value === "failed") {
        errors.push(humanizeKey(name) + ": " + (info.error || "No error detail reported."));
      }
    });

    var details = el("details", "raw");
    var summaryText = "Processor status · " + names.length + " processor" +
      (names.length === 1 ? "" : "s") +
      (errors.length ? " · " + errors.length + " failed" : " · no failures");
    details.appendChild(el("summary", "", summaryText));

    var body = el("div", "raw__body raw__stack");
    body.appendChild(pills);
    if (errors.length) {
      var list = el("ul", "processor-errors");
      errors.forEach(function (message) { list.appendChild(el("li", "", message)); });
      body.appendChild(list);
    }
    body.appendChild(el("p", "hint", "Per-processor completion, duration and error details. Expand only when auditing processor coverage."));
    details.appendChild(body);
    return details;
  }

  /* ============================================================
     ELA visualization & residuals
     ============================================================ */

  // TRACE: Ela Card — ENTER event logged to the browser console.
  function elaCard(payload, previewUrl) {
    trace("elaCard", arguments);
    var analysis = getAnalysis(payload);
    var ela = analysis.ela;
    if (!isObject(ela)) return null;

    if (ela.error) {
      return card(
        "ELA visualization & residuals",
        "Error Level Analysis output for this run.",
        [
          notice("ELA did not complete: " + ela.error, "error"),
          el("p", "hint", "No derived visualization was produced. Other measurements remain available where their processors succeeded.")
        ]
      );
    }

    var hasViz = typeof ela.ela_image_base64 === "string" && ela.ela_image_base64.indexOf("data:image/") === 0;
    var nodes = [];

    if (hasViz) {
      var toggle = el("div", "segmented");
      toggle.setAttribute("role", "group");
      toggle.setAttribute("aria-label", "ELA view mode");

      var viewer = el("div", "ela-viewer");
      viewer.setAttribute("data-view", state.viewMode);

      var originalPane = el("figure", "ela-pane ela-pane--original");
      if (previewUrl) {
        var originalImage = el("img");
        originalImage.src = previewUrl;
        originalImage.alt = "Original local preview of " + (payload.filename || "the selected file");
        originalImage.loading = "lazy";
        originalPane.appendChild(originalImage);
      } else {
        originalPane.appendChild(el("div", "ela-pane__empty", "Original preview is unavailable for this saved examination."));
      }
      originalPane.appendChild(el("figcaption", "", "Original · local preview, unmodified"));

      var elaPane = el("figure", "ela-pane ela-pane--ela");
      var elaImage = el("img");
      elaImage.src = ela.ela_image_base64;
      elaImage.alt = "Derived Error Level Analysis visualization for " + (payload.filename || "the selected file");
      elaImage.loading = "lazy";
      elaImage.style.filter = "brightness(" + (state.gain / 100) + ") contrast(" + (state.contrast / 100) + ")";
      elaPane.appendChild(elaImage);
      elaPane.appendChild(el("figcaption", "", "ELA map · derived recompression visualization"));

      viewer.appendChild(originalPane);
      viewer.appendChild(elaPane);

      var toolbar = el("div", "ela-toolbar");
      toolbar.appendChild(toggle);

      var loupeControls = el("div", "loupe-controls");
      var loupeBtn = el("button", "loupe-toggle", "Magnifier Loupe (2.5x)");
      loupeBtn.type = "button";
      loupeBtn.setAttribute("aria-pressed", state.loupeEnabled ? "true" : "false");
      loupeBtn.onclick = function () {
        state.loupeEnabled = !state.loupeEnabled;
        loupeBtn.setAttribute("aria-pressed", state.loupeEnabled ? "true" : "false");
        originalPane.classList.toggle("is-loupe-active", state.loupeEnabled);
        elaPane.classList.toggle("is-loupe-active", state.loupeEnabled);
      };
      loupeControls.appendChild(loupeBtn);
      toolbar.appendChild(loupeControls);

      attachLoupe(originalPane, originalImage, false);
      attachLoupe(elaPane, elaImage, true);

      var modes = [
        ["side", "Side-by-Side"],
        ["ela", "ELA Map"],
        ["original", "Original"]
      ];
      var modeButtons = [];
      modes.forEach(function (mode) {
        var button = el("button", "", mode[1]);
        button.type = "button";
        button.setAttribute("aria-pressed", state.viewMode === mode[0] ? "true" : "false");
        button.onclick = function () {
          state.viewMode = mode[0];
          viewer.setAttribute("data-view", state.viewMode);
          modeButtons.forEach(function (pair) {
            pair[0].setAttribute("aria-pressed", pair[1] === state.viewMode ? "true" : "false");
          });
          replayEnter(viewer);
        };
        modeButtons.push([button, mode[0]]);
        toggle.appendChild(button);
      });

      nodes.push(toolbar);
      nodes.push(viewer);
      nodes.push(gainControl(elaImage));
      nodes.push(downloadElaRow(payload, ela));
    } else {
      nodes.push(notice("The engine reported ELA measurements but did not return a visualization image for this run.", "warn"));
    }

    nodes.push(residualMeters(ela));

    var extraFacts = [
      ["Anomaly score", isNumber(ela.anomaly_score) ? fmtNum(ela.anomaly_score, 4) : null],
      ["Visualization size", isNumber(ela.visualization_width) && isNumber(ela.visualization_height)
        ? ela.visualization_width + " × " + ela.visualization_height + " px"
        : null]
    ];
    nodes.push(facts(extraFacts));
    nodes.push(el(
      "p",
      "hint",
      "ELA compares the file with a recompressed copy. Residual differences are descriptive compression-history measurements, not proof of manipulation and not a localisation of forged regions."
    ));

    return card(
      "ELA visualization & residuals",
      "Display and residual measurements derived from a recompressed copy; the original file is never modified.",
      nodes
    );
  }

  function attachLoupe(pane, imgEl, applyFilter) {
    if (!pane || !imgEl) return;
    var lens = el("div", "loupe-lens");
    lens.hidden = true;
    pane.appendChild(lens);

    function updateLens(event) {
      if (!state.loupeEnabled) {
        lens.hidden = true;
        return;
      }
      var rect = imgEl.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      var x = event.clientX - rect.left;
      var y = event.clientY - rect.top;
      if (x < 0 || y < 0 || x > rect.width || y > rect.height) {
        lens.hidden = true;
        return;
      }
      var zoom = state.loupeZoom || 2.5;
      lens.hidden = false;
      lens.style.left = (imgEl.offsetLeft + x) + "px";
      lens.style.top = (imgEl.offsetTop + y) + "px";
      lens.style.backgroundImage = "url(" + imgEl.src + ")";
      lens.style.backgroundSize = (rect.width * zoom) + "px " + (rect.height * zoom) + "px";
      lens.style.backgroundPosition = (-(x * zoom - 74)) + "px " + (-(y * zoom - 74)) + "px";
      lens.style.filter = applyFilter
        ? "brightness(" + (state.gain / 100) + ") contrast(" + (state.contrast / 100) + ")"
        : "none";
    }

    imgEl.addEventListener("mousemove", updateLens);
    imgEl.addEventListener("mouseleave", function () { lens.hidden = true; });
  }

  // TRACE: Gain Control — ENTER event logged to the browser console.
  function gainControl(elaImage) {
    trace("gainControl", arguments);
    var container = el("div", "level-sweep");

    function applyFilter() {
      if (elaImage) {
        elaImage.style.filter = "brightness(" + (state.gain / 100) + ") contrast(" + (state.contrast / 100) + ")";
      }
    }

    var wrap = el("div", "gain");
    var label = el("label", "", "Level-sweep brightness");
    label.setAttribute("for", "elaGain");

    var output = el("output", "", state.gain + "%");
    output.setAttribute("for", "elaGain");
    output.id = "elaGainValue";

    var range = el("input");
    range.type = "range";
    range.id = "elaGain";
    range.min = "50";
    range.max = "400";
    range.step = "10";
    range.value = String(state.gain);
    range.setAttribute("aria-describedby", "elaGainHint");
    range.oninput = function () {
      var value = parseInt(range.value, 10);
      if (!isFinite(value)) value = 100;
      state.gain = value;
      output.textContent = value + "%";
      applyFilter();
    };

    wrap.appendChild(label);
    wrap.appendChild(output);
    wrap.appendChild(range);

    var cWrap = el("div", "gain");
    var cLabel = el("label", "", "Level-sweep contrast");
    cLabel.setAttribute("for", "elaContrast");

    var cOutput = el("output", "", state.contrast + "%");
    cOutput.setAttribute("for", "elaContrast");
    cOutput.id = "elaContrastValue";

    var cRange = el("input");
    cRange.type = "range";
    cRange.id = "elaContrast";
    cRange.min = "50";
    cRange.max = "300";
    cRange.step = "10";
    cRange.value = String(state.contrast);
    cRange.oninput = function () {
      var value = parseInt(cRange.value, 10);
      if (!isFinite(value)) value = 100;
      state.contrast = value;
      cOutput.textContent = value + "%";
      applyFilter();
    };

    cWrap.appendChild(cLabel);
    cWrap.appendChild(cOutput);
    cWrap.appendChild(cRange);

    var hint = el("p", "hint", "Derived display level-sweep (brightness & contrast) only — original file unmodified.");
    hint.id = "elaGainHint";

    container.appendChild(wrap);
    container.appendChild(cWrap);
    container.appendChild(hint);
    return container;
  }

  // TRACE: Download Ela Row — ENTER event logged to the browser console.
  function downloadElaRow(payload, ela) {
    trace("downloadElaRow", arguments);
    var row = el("div", "button-row");
    var button = el("button", "action-button", "Download ELA PNG");
    button.type = "button";
    button.onclick = function () {
      if (typeof ela.ela_image_base64 !== "string" || ela.ela_image_base64.indexOf("data:image/") !== 0) {
        toast("No ELA visualization is available to download.", "error");
        return;
      }
      var quality = ela.quality === undefined || ela.quality === null ? "unknown" : ela.quality;
      triggerDownload(
        ela.ela_image_base64,
        baseName(payload.filename) + "-ela-q" + quality + ".png",
        false
      );
      toast("ELA PNG downloaded.", "success");
    };
    row.appendChild(button);
    return row;
  }

  // TRACE: Residual Meters — ENTER event logged to the browser console.
  function residualMeters(ela) {
    trace("residualMeters", arguments);
    var grid = el("div", "meter-grid");

    var mean = isNumber(ela.mean_residual) ? ela.mean_residual : null;
    grid.appendChild(meter(
      "Mean residual",
      mean === null ? "Not reported" : fmtNum(mean, 2) + " / 255",
      mean === null ? null : mean / 255,
      "low",
      "high",
      "Average pixel difference between the file and its recompressed copy."
    ));

    var max = isNumber(ela.max_residual) ? ela.max_residual : null;
    grid.appendChild(meter(
      "Maximum residual",
      max === null ? "Not reported" : fmtNum(max, 2) + " / 255",
      max === null ? null : max / 255,
      "small",
      "large",
      "Largest single residual value found in the derived difference map."
    ));

    var nonzero = isNumber(ela.nonzero_ratio) ? ela.nonzero_ratio : null;
    grid.appendChild(meter(
      "Non-zero residual ratio",
      nonzero === null ? "Not reported" : fmtPercent(nonzero, 2),
      nonzero,
      "few pixels",
      "most pixels",
      "Share of pixels that changed at all after recompression. Ordinary files usually change somewhere."
    ));

    var quality = isNumber(ela.quality) ? ela.quality : null;
    grid.appendChild(meter(
      "Recompression quality used",
      quality === null ? "Not reported" : quality + " / 100",
      quality === null ? null : quality / 100,
      "1",
      "100",
      "The ELA quality parameter recorded for this run."
    ));

    return grid;
  }

  /* ============================================================
     Metadata examination
     ============================================================ */

  // TRACE: Metadata Card — ENTER event logged to the browser console.
  function metadataCard(payload) {
    trace("metadataCard", arguments);
    var result = getResult(payload);
    var analysis = getAnalysis(payload);
    var record = getRecord(payload);
    var metadata = analysis.metadata;

    if (!isObject(metadata)) {
      if (result.file_type !== "image" && result.file_type !== "document") return null;
      var statusInfo = isObject(record.processor_status) && isObject(record.processor_status.metadata)
        ? record.processor_status.metadata
        : {};
      var detail = statusInfo.error || "No metadata record was returned for this file.";
      return card(
        "Metadata examination",
        "Embedded metadata is self-reported by the file or encoder.",
        [
          notice("Metadata extraction did not complete: " + detail, "error"),
          el("p", "hint", "Absence of metadata is not evidence of manipulation; many tools strip, rewrite, or never embed it.")
        ]
      );
    }

    var isPdf = result.file_type === "document" || result.format === "PDF" || metadata.page_count !== undefined;
    var nodes = [];

    if (isPdf) {
      nodes.push(kvGrid([
        ["Title", metadata.title],
        ["Author", metadata.author],
        ["Subject", metadata.subject],
        ["Creator", metadata.creator],
        ["Producer", metadata.producer],
        ["Creation date", metadata.creation_date],
        ["Modification date", metadata.modification_date],
        ["PDF version", metadata.pdf_version],
        ["Page count", metadata.page_count],
        ["Encrypted", boolText(metadata.is_encrypted)],
        ["Embedded files", metadata.embedded_file_count],
        ["Digital signatures", boolText(metadata.has_signatures)]
      ]));

      var pdfCore = [
        "title", "author", "subject", "creator", "producer",
        "creation_date", "modification_date", "pdf_version"
      ];
      var pdfPresent = pdfCore.filter(function (key) { return hasValue(metadata[key]); });
      var pdfMissing = pdfCore.filter(function (key) { return !hasValue(metadata[key]); });

      if (pdfPresent.length) {
        nodes.push(sectionLabel("Document fields present"));
        var pdfPresentChips = el("div", "chips");
        pdfPresent.forEach(function (key) { pdfPresentChips.appendChild(chip(humanizeKey(key), true)); });
        nodes.push(pdfPresentChips);
      }

      nodes.push(missingFieldsBlock("Document fields absent", pdfMissing, true));

      if (Array.isArray(metadata.embedded_fonts)) {
        if (metadata.embedded_fonts.length) {
          var fonts = el("div", "chips");
          metadata.embedded_fonts.forEach(function (font) { fonts.appendChild(chip(font, true)); });
          nodes.push(sectionLabel("Embedded fonts"));
          nodes.push(fonts);
        } else {
          nodes.push(sectionLabel("Embedded fonts"));
          nodes.push(el("p", "hint", "No embedded fonts were reported."));
        }
      }
    } else {
      nodes.push(kvGrid([
        ["Camera make", metadata.make],
        ["Camera model", metadata.model],
        ["Lens", metadata.lens_model],
        ["Captured (original)", metadata.datetime_original],
        ["Digitized", metadata.datetime_digitized],
        ["File datetime", metadata.datetime],
        ["Software", metadata.software],
        ["Exposure time", formatExposure(metadata.exposure_time)],
        ["Aperture", formatFNumber(metadata.f_number)],
        ["ISO", metadata.iso],
        ["Focal length", formatFocalLength(metadata.focal_length)],
        ["Flash", formatFlash(metadata.flash)],
        ["GPS present", boolText(metadata.gps_present)],
        ["GPS coordinates", formatGps(metadata.gps_coordinates)],
        ["Thumbnail present", boolText(metadata.thumbnail_present)],
        ["Orientation", metadata.orientation],
        ["XMP present", boolText(metadata.xmp_present)],
        ["IPTC present", boolText(metadata.iptc_present)],
        ["JPEG comment", metadata.jpeg_comment]
      ]));

      if (isObject(metadata.png_text_chunks) && Object.keys(metadata.png_text_chunks).length) {
        var chunkPairs = Object.keys(metadata.png_text_chunks).map(function (key) {
          return [key, formatValue(metadata.png_text_chunks[key]) || "Empty"];
        });
        nodes.push(subfactsBlock("PNG text chunks", chunkPairs));
      }

      var hasRawTagGroups = isObject(metadata.raw_tags) && Object.keys(metadata.raw_tags).length;
      var hasRawXmp = typeof metadata.xmp_raw === "string" && !!metadata.xmp_raw;
      if (hasRawTagGroups || hasRawXmp) {
        var rawNodeList = [];
        var rawGroupCount = 0;
        if (hasRawTagGroups) {
          var rawGroupLabels = {
            exif_ifd0: "Raw EXIF tags (IFD0)",
            exif: "Raw EXIF tags (EXIF IFD)",
            gps: "Raw EXIF tags (GPS IFD)",
            ifd1: "Raw EXIF tags (IFD1 / thumbnail)",
            png_info: "Raw PNG info tags"
          };
          Object.keys(metadata.raw_tags).forEach(function (groupKey) {
            var group = metadata.raw_tags[groupKey];
            if (!isObject(group) || !Object.keys(group).length) return;
            var groupPairs = Object.keys(group).sort().map(function (tagKey) {
              return [humanizeKey(tagKey), formatValue(group[tagKey]) || "Empty"];
            });
            rawNodeList.push(subfactsBlock(rawGroupLabels[groupKey] || humanizeKey(groupKey), groupPairs));
            rawGroupCount += 1;
          });
        }
        if (hasRawXmp) {
          rawNodeList.push(sectionLabel("Raw XMP packet"));
          rawNodeList.push(el("pre", "", metadata.xmp_raw));
        }

        var rawDetails = el("details", "raw");
        var rawSummary = "Show raw EXIF / PNG tags" + (hasRawXmp ? " & XMP packet" : "");
        if (rawGroupCount) {
          rawSummary += " · " + rawGroupCount + " tag group" + (rawGroupCount === 1 ? "" : "s");
        }
        rawDetails.appendChild(el("summary", "", rawSummary));
        var rawBody = el("div", "raw__body raw__stack");
        rawNodeList.forEach(function (rawNode) { rawBody.appendChild(rawNode); });
        rawDetails.appendChild(rawBody);
        nodes.push(rawDetails);
      }

      if (Array.isArray(metadata.present_fields) && metadata.present_fields.length) {
        nodes.push(sectionLabel("Fields present in file"));
        var presentChips = el("div", "chips");
        metadata.present_fields.forEach(function (field) {
          presentChips.appendChild(chip(humanizeKey(field), true));
        });
        nodes.push(presentChips);
      }

      var imageMissing = Array.isArray(metadata.missing_fields) ? metadata.missing_fields : [];
      nodes.push(missingFieldsBlock("Fields absent from this file", imageMissing, false));
    }

    var caveats = Array.isArray(metadata.caveats) ? metadata.caveats : [];
    if (caveats.length) {
      nodes.push(sectionLabel("Metadata caveats"));
      nodes.push(bulletList(caveats));
    }

    return card(
      "Metadata examination",
      isPdf
        ? "Document information is self-reported by the PDF producer or encoder."
        : "EXIF, ICC, PNG text, JPEG comment, XMP and IPTC fields extracted from the file.",
      nodes
    );
  }

  // TRACE: Missing Fields Block — ENTER event logged to the browser console.
  function missingFieldsBlock(label, missing, isPdf) {
    trace("missingFieldsBlock", arguments);
    var wrap = el("div");
    wrap.appendChild(sectionLabel(label));
    if (!missing || !missing.length) {
      wrap.appendChild(el("p", "hint", "No core metadata fields are absent."));
      return wrap;
    }
    var list = el("ul", "missing-list");
    missing.forEach(function (field) {
      list.appendChild(el("li", "", humanizeKey(field)));
    });
    wrap.appendChild(list);
    wrap.appendChild(el("p", "hint", isPdf
      ? "Absence of PDF metadata does not prove manipulation; producers often omit or sanitise document information."
      : "Absence of a metadata field does not indicate manipulation: tools may strip, rewrite, or never embed metadata."));
    return wrap;
  }

  /* ============================================================
     JPEG compression characterization
     ============================================================ */

  // TRACE: Jpeg Card — ENTER event logged to the browser console.
  function jpegCard(payload) {
    trace("jpegCard", arguments);
    var analysis = getAnalysis(payload);
    var record = getRecord(payload);
    var jpeg = analysis.jpeg_compression;

    if (!isObject(jpeg)) {
      var statusInfo = isObject(record.processor_status) && isObject(record.processor_status.jpeg_compression)
        ? record.processor_status.jpeg_compression
        : null;
      if (statusInfo && statusInfo.status === "failed") {
        return card(
          "JPEG characterization",
          "Quantization structure only; not proof of manipulation.",
          [
            notice("JPEG characterization did not complete: " + (statusInfo.error || "unknown error"), "error")
          ]
        );
      }
      return null;
    }

    if (jpeg.error) {
      return card(
        "JPEG characterization",
        "Quantization structure only; not proof of manipulation.",
        [notice("JPEG characterization did not complete: " + jpeg.error, "error")]
      );
    }

    var data = isObject(jpeg.jpeg) ? jpeg.jpeg : {};
    var statistics = isObject(jpeg.quantization_statistics) ? jpeg.quantization_statistics : {};
    var components = Array.isArray(data.components) ? data.components : [];
    var tables = isObject(data.quantization_tables) ? data.quantization_tables : {};
    var nodes = [];

    var quality = isNumber(data.estimated_quality) ? data.estimated_quality : null;
    nodes.push(meter(
      "Estimated saved quality",
      quality === null ? "Not reliably estimated" : quality + " / 100",
      quality === null ? null : quality / 100,
      "heavily compressed",
      "high quality",
      "Estimated from the luminance quantization table. Custom encoder tables can make this estimate inaccurate."
    ));

    nodes.push(facts([
      ["Quantization tables", data.quantization_table_count],
      ["Component count", data.component_count],
      ["Quantization minimum", statistics.minimum],
      ["Quantization maximum", statistics.maximum],
      ["Quantization mean", isNumber(statistics.mean) ? fmtNum(statistics.mean, 2) : statistics.mean],
      ["Image mode", isObject(jpeg.image) ? jpeg.image.mode : null],
      ["File size", isObject(jpeg.file) ? sizeText(jpeg.file.size_bytes) : null]
    ]));

    var tableKeys = Object.keys(tables);
    var luminance = null;
    if (tableKeys.length) {
      var preferred = tables["0"];
      if (!Array.isArray(preferred)) {
        for (var i = 0; i < tableKeys.length; i += 1) {
          if (Array.isArray(tables[tableKeys[i]])) { preferred = tables[tableKeys[i]]; break; }
        }
      }
      if (Array.isArray(preferred) && preferred.length >= 64) luminance = preferred;
    }

    var compressionDetails = el("details", "qmatrix");
    compressionDetails.appendChild(el("summary", "", "Quantization tables & chroma sampling details"));
    var compressionBody = el("div", "qmatrix__body raw__stack");

    compressionBody.appendChild(sectionLabel("Chroma subsampling components"));
    if (components.length) {
      var componentList = el("ul", "bullet-list");
      components.forEach(function (component) {
        var id = component.component_id === undefined ? "?" : component.component_id;
        var horizontal = component.horizontal_sampling === undefined ? "?" : component.horizontal_sampling;
        var vertical = component.vertical_sampling === undefined ? "?" : component.vertical_sampling;
        componentList.appendChild(el("li", "", "Component " + id + ": " + horizontal + "×" + vertical + " sampling"));
      });
      compressionBody.appendChild(componentList);
    } else {
      compressionBody.appendChild(el("p", "hint", "No component sampling data was reported."));
    }

    if (luminance) {
      compressionBody.appendChild(sectionLabel("8×8 luminance quantization table"));
      compressionBody.appendChild(quantizationMatrix(luminance));
      compressionBody.appendChild(el("p", "hint", "Values are the 64 luminance quantization steps read from the JPEG stream, in raster order."));
    } else {
      compressionBody.appendChild(el("p", "hint", "No 8×8 luminance quantization table was reported."));
    }

    compressionDetails.appendChild(compressionBody);
    nodes.push(compressionDetails);

    if (jpeg.note) nodes.push(el("p", "hint", jpeg.note));

    return card(
      "JPEG characterization",
      "Estimated quantization structure and chroma sampling. This does not identify forged regions.",
      nodes
    );
  }

  // TRACE: Quantization Matrix — ENTER event logged to the browser console.
  function quantizationMatrix(table) {
    trace("quantizationMatrix", arguments);
    var wrap = el("div", "qtable-wrap");
    var node = el("table", "qtable");
    var head = el("thead");
    var headRow = el("tr");
    headRow.appendChild(el("th", "", "#"));
    for (var column = 1; column <= 8; column += 1) {
      headRow.appendChild(el("th", "", String(column)));
    }
    head.appendChild(headRow);
    node.appendChild(head);

    var body = el("tbody");
    for (var row = 0; row < 8; row += 1) {
      var tr = el("tr");
      tr.appendChild(el("th", "", String(row + 1)));
      for (var col = 0; col < 8; col += 1) {
        tr.appendChild(el("td", "", String(table[row * 8 + col])));
      }
      body.appendChild(tr);
    }
    node.appendChild(body);
    wrap.appendChild(node);
    return wrap;
  }

  /* ============================================================
     Descriptive measurements
     ============================================================ */

  // TRACE: Measurements Card — ENTER event logged to the browser console.
  function measurementsCard(payload) {
    trace("measurementsCard", arguments);
    var analysis = getAnalysis(payload);
    var entropy = analysis.entropy;
    var spatial = analysis.spatial;
    if (!isObject(entropy) && !isObject(spatial)) return null;

    var nodes = [];
    if (isObject(entropy)) {
      var entropyValue = isNumber(entropy.entropy) ? entropy.entropy : null;
      nodes.push(meter(
        "Shannon entropy",
        entropyValue === null ? "Not reported" : fmtNum(entropyValue, 4) + " / 8",
        entropyValue === null ? null : entropyValue / 8,
        "low variety",
        "high variety",
        "Information density across pixel values. It describes content variety, not authenticity."
      ));

      var edgeValue = isNumber(entropy.edge_density) ? entropy.edge_density : null;
      nodes.push(meter(
        "Edge density",
        edgeValue === null ? "Not reported" : fmtPercent(edgeValue, 2),
        edgeValue,
        "smooth",
        "edge-heavy",
        "Share of the image classified as edges by the Canny detector."
      ));

      nodes.push(facts([
        ["Structured region", boolText(entropy.structured_region)]
      ]));
    }

    if (isObject(spatial)) {
      nodes.push(facts([
        ["Spatial variance", isNumber(spatial.spatial_variance) ? fmtNum(spatial.spatial_variance, 2) : spatial.spatial_variance]
      ]));
    }

    nodes.push(el(
      "p",
      "hint",
      "These are descriptive measurements of image content. They are not standalone manipulation detectors and have no fixed 'normal' value."
    ));

    return card(
      "Descriptive measurements",
      "Entropy, edge density and spatial variance reported exactly as measured.",
      nodes
    );
  }

  /* ============================================================
     Experimental Calibrated Fusion Indicator
     ============================================================ */

  /* Reads analysis.evidence.experimental_indicators.calibrated_fusion.
     This is an EXPERIMENTAL signal only. It never changes
     assessment (always "NOT_DETERMINED") and never claims a binary
     manipulation / authenticity verdict. */
  // TRACE: Calibrated Fusion Card — ENTER event logged to the browser console.
  function calibratedFusionCard(payload) {
    trace("calibratedFusionCard", arguments);
    var analysis = getAnalysis(payload);
    var evidence = isObject(analysis.evidence) ? analysis.evidence : {};
    var experimental = isObject(evidence.experimental_indicators) ? evidence.experimental_indicators : {};
    var fusion = isObject(experimental.calibrated_fusion) ? experimental.calibrated_fusion : null;
    var triage = isObject(evidence.triage_summary) ? evidence.triage_summary : null;
    if (!fusion && !triage) return null;

    var nodes = [];
    var badgeRow = el("div", "chips");
    badgeRow.appendChild(chip("Early signal", false));
    badgeRow.appendChild(chip("For review only", true));
    badgeRow.appendChild(chip("No final decision", true));
    nodes.push(badgeRow);

    if (triage && triage.headline) {
      nodes.push(el("p", "triage-headline", triage.headline));
      var triageFacts = [];
      if (triage.status) {
        triageFacts.push(["Overall note", humanizeKey(triage.status)]);
      }
      if (Array.isArray(triage.editing_software_detected) && triage.editing_software_detected.length) {
        triageFacts.push(["Editing software found in file details", triage.editing_software_detected.join(", ")]);
      }
      if (triageFacts.length) nodes.push(facts(triageFacts));

      if (Array.isArray(triage.reasons) && triage.reasons.length) {
        nodes.push(sectionLabel("What stood out"));
        nodes.push(bulletList(triage.reasons));
      }
    }

    if (fusion) {
      var score = isNumber(fusion.score) ? fusion.score : null;
      var threshold = isNumber(fusion.threshold) ? fusion.threshold : null;
      var aboveThreshold = fusion.above_threshold === true
        ? "Yes"
        : (fusion.above_threshold === false ? "No" : null);

      var backendNote = typeof fusion.note === "string" ? fusion.note.trim() : "";
      var disclaimer = backendNote && backendNote !== "Experimental calibrated fusion score; does not prove forgery or authenticity."
        ? backendNote
        : "Combined signal score from early signals; it does not prove whether a file was edited or is authentic.";

      nodes.push(facts([
        ["Overall signal score", score === null ? null : fmtNum(score, 4)],
        ["Review level", threshold === null ? null : fmtNum(threshold, 4)],
        ["Above review level", aboveThreshold]
      ]));

      nodes.push(sectionLabel("What this means"));
      nodes.push(el("p", "hint", disclaimer));
      nodes.push(el(
        "p",
        "hint",
        "A higher score means more early signals lined up for this file. It is not a probability that the file was faked, it is not a verdict, and no final decision has been made."
      ));
    } else {
      nodes.push(notice(
        "No combined signal score was produced for this file. The quick summary above is still available for review.",
        "warn"
      ));
    }

    var cardNode = card(
      "Quick summary",
      "A plain-English overview of early signals. Use it to decide what to review first - not as proof that a file was edited or is authentic.",
      nodes
    );
    cardNode.classList.add("card--triage");
    return cardNode;
  }

  /* ============================================================
     PDF structural & page consistency
     ============================================================ */

  // TRACE: Pdf Card — ENTER event logged to the browser console.
  function pdfCard(payload) {
    trace("pdfCard", arguments);
    var analysis = getAnalysis(payload);
    if (analysis.total_pages === undefined) return null;

    var pages = Array.isArray(analysis.pages) ? analysis.pages : [];
    var consistency = isObject(analysis.document_consistency) ? analysis.document_consistency : {};
    var review = Array.isArray(consistency.review_candidates) ? consistency.review_candidates : [];
    var nodes = [];

    nodes.push(facts([
      ["Total pages", analysis.total_pages],
      ["Pages analyzed", analysis.pages_analyzed],
      ["Truncated", boolText(analysis.truncated)],
      ["Review candidates", review.length]
    ]));

    if (analysis.truncated === true) {
      nodes.push(notice(
        "Page analysis was truncated after " + analysis.pages_analyzed +
        " pages. Remaining pages were not inspected; absence of a finding beyond this point means no measurement was made.",
        "warn"
      ));
    }

    nodes.push(sectionLabel("Review candidates · early signals"));
    if (review.length) {
      var reviewChips = el("div", "chips");
      review.forEach(function (page) { reviewChips.appendChild(chip("Page " + page)); });
      nodes.push(reviewChips);
      nodes.push(el(
        "p",
        "hint",
        "Review candidates are relative statistical outliers in this document. Legitimate layout or content differences can produce the same signal; the flag is not evidence of manipulation."
      ));
    } else {
      nodes.push(el("p", "hint", "No pages were above the review level."));
    }

    if (pages.length) {
      var wrap = el("div", "table-wrap");
      var table = el("table");
      table.appendChild(el("caption", "visually-hidden", "Descriptive page-level measurements and review flags"));

      var thead = el("thead");
      var headerRow = el("tr");
      [
        "Page", "Dimensions", "Category", "Text chars", "Images",
        "Fonts", "Entropy", "Edges", "Spatial var.", "Review"
      ].forEach(function (label) {
        headerRow.appendChild(el("th", "", label));
      });
      thead.appendChild(headerRow);
      table.appendChild(thead);

      var tbody = el("tbody");
      pages.forEach(function (page) {
        var isReview = review.indexOf(page.page) !== -1;
        var row = el("tr", isReview ? "is-review" : "");
        row.appendChild(el("td", "", page.page));
        row.appendChild(el("td", "", isNumber(page.width) && isNumber(page.height)
          ? page.width + " × " + page.height
          : "—"));
        row.appendChild(el("td", "", page.page_category_hint ? humanizeKey(page.page_category_hint) : "—"));
        row.appendChild(el("td", "", isNumber(page.text_char_count) ? String(page.text_char_count) : "—"));
        row.appendChild(el("td", "", isNumber(page.embedded_image_count) ? String(page.embedded_image_count) : "—"));
        row.appendChild(el("td", "", isNumber(page.font_count) ? String(page.font_count) : "—"));
        row.appendChild(el("td", "", page.entropy && isNumber(page.entropy.entropy) ? fmtNum(page.entropy.entropy, 2) : "—"));
        row.appendChild(el("td", "", page.entropy && isNumber(page.entropy.edge_density) ? fmtPercent(page.entropy.edge_density, 1) : "—"));
        row.appendChild(el("td", "", page.spatial && isNumber(page.spatial.spatial_variance) ? fmtNum(page.spatial.spatial_variance, 2) : "—"));
        row.appendChild(el("td", "", isReview ? "Review" : "—"));
        tbody.appendChild(row);
      });
      table.appendChild(tbody);
      wrap.appendChild(table);
      nodes.push(wrap);
      nodes.push(el("p", "table-note", "Dimensions are the rendered page dimensions used for measurement, not the source page box."));
    } else {
      nodes.push(el("p", "hint", "No rendered page measurements were returned."));
    }

    return card(
      "PDF structural & page consistency",
      "Per-page layout details and a comparison across pages.",
      nodes
    );
  }

  /* ============================================================
     Examiner notes & export
     ============================================================ */

  // TRACE: Notes Export Card — ENTER event logged to the browser console.
  function notesExportCard(payload) {
    trace("notesExportCard", arguments);
    var nodes = [];

    var field = el("div", "notes-field");
    var label = el("label", "", "Examiner notes (human-authored)");
    label.setAttribute("for", "examinerNotes");

    var textarea = el("textarea");
    textarea.id = "examinerNotes";
    textarea.value = state.notes || "";
    textarea.setAttribute("aria-describedby", "examinerNotesHelp");
    textarea.placeholder = "Record observations, review steps, or caveats. Notes are authored by the examiner and stay separate from engine measurements.";
    textarea.oninput = function () {
      state.notes = textarea.value;
      if (state.displayed) state.displayed.notes = textarea.value;
      var entry = findHistoryEntry(state.displayed && state.displayed.entryId);
      if (entry) entry.notes = textarea.value;
    };

    var help = el("p", "hint", "Saved per examination in this browser session. Notes are included in both export formats.");
    help.id = "examinerNotesHelp";

    field.appendChild(label);
    field.appendChild(textarea);
    field.appendChild(help);
    nodes.push(field);

    var status = el("p", "export-status");
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    status.hidden = true;

    var row = el("div", "button-row");

    var saveNotesBtn = el("button", "action-button", "Save notes to DB");
    saveNotesBtn.type = "button";
    saveNotesBtn.onclick = function () {
      var rec = getRecord(payload);
      var examId = rec.examination_id || payload.examination_id;
      if (!examId) {
        setExportStatus(status, "No examination ID to save notes against.", "error");
        return;
      }
      saveNotesBtn.disabled = true;
      fetch(API_BASE + "/examinations/" + encodeURIComponent(examId) + "/notes", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ examiner_notes: state.notes || "" })
      }).then(function (resp) {
        if (!resp.ok) throw new Error("Failed to save notes (HTTP " + resp.status + ").");
        setExportStatus(status, "Examiner notes saved to local SQLite database.", "success");
        toast("Notes saved.", "success");
        loadSavedExaminations();
      }).catch(function (err) {
        setExportStatus(status, err.message || "Could not save notes.", "error");
      }).then(function () {
        saveNotesBtn.disabled = false;
      });
    };

    var jsonButton = el("button", "action-button", "Export JSON record");
    jsonButton.type = "button";
    jsonButton.onclick = function () {
      var current = state.displayed && state.displayed.payload;
      if (!current) return;
      var documentRecord = {
        exported_at_utc: new Date().toISOString(),
        examiner_notes: state.notes || "",
        examination: current
      };
      var blob = new Blob([JSON.stringify(documentRecord, null, 2)], { type: "application/json" });
      downloadBlob(blob, baseName(current.filename) + "-examination.json");
      setExportStatus(status, "JSON record exported at " + documentRecord.exported_at_utc + ".", "success");
      toast("JSON record exported.", "success");
    };

    var pdfButton = el("button", "action-button action-button--primary", "Export PDF report");
    pdfButton.type = "button";
    pdfButton.onclick = function () {
      exportPdf(pdfButton, status);
    };

    row.appendChild(saveNotesBtn);
    row.appendChild(jsonButton);
    row.appendChild(pdfButton);
    nodes.push(row);
    nodes.push(status);

    return card(
      "Examiner notes & export",
      "Human-authored notes are kept separate from engine measurements in the exported record.",
      nodes
    );
  }

  // TRACE: Set Export Status — ENTER event logged to the browser console.
  function setExportStatus(node, message, kind) {
    trace("setExportStatus", arguments);
    node.hidden = !message;
    node.textContent = message || "";
    node.className = "export-status" + (kind ? " is-" + kind : "");
  }

  // TRACE: Export Pdf — ENTER event logged to the browser console.
  function exportPdf(button, status) {
    trace("exportPdf", arguments);
    if (state.exporting) return;
    var current = state.displayed && state.displayed.payload;
    if (!current) {
      setExportStatus(status, "No examination is loaded.", "error");
      return;
    }

    state.exporting = true;
    button.disabled = true;
    var originalLabel = button.textContent;
    button.textContent = "Preparing report…";
    setExportStatus(status, "Generating PDF report…", "");

    fetch(API_BASE + "/export/pdf", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/pdf" },
      body: JSON.stringify({
        examination: current,
        examiner_notes: state.notes || ""
      })
    }).then(function (response) {
      if (!response.ok) {
        return response.text().then(function (rawBody) {
          var detail = null;
          try {
            var parsed = JSON.parse(rawBody);
            detail = parsed && parsed.detail;
          } catch (parseError) {
            detail = null;
          }
          if (Array.isArray(detail)) {
            detail = detail.map(function (item) { return item && item.msg ? item.msg : JSON.stringify(item); }).join("; ");
          }
          throw new Error(detail || "The report could not be generated (HTTP " + response.status + ").");
        });
      }
      return response.blob().then(function (blob) {
        return {
          blob: blob,
          disposition: response.headers.get("content-disposition")
        };
      });
    }).then(function (output) {
      var filename = filenameFromDisposition(output.disposition, "lfdie-report.pdf");
      downloadBlob(output.blob, filename);
      setExportStatus(status, "PDF report exported as " + filename + ".", "success");
      toast("PDF report exported.", "success");
    }).catch(function (error) {
      var message = error && error.name === "TypeError"
        ? "The engine could not be reached for PDF export."
        : (error && error.message ? error.message : "The report could not be generated.");
      setExportStatus(status, message, "error");
      toast(message, "error");
    }).then(function () {
      state.exporting = false;
      button.disabled = false;
      button.textContent = originalLabel;
    });
  }

  /* ============================================================
     Limitations & raw inspector
     ============================================================ */

  // TRACE: Limitations Card — ENTER event logged to the browser console.
  function limitationsCard(payload) {
    trace("limitationsCard", arguments);
    var result = getResult(payload);
    var analysis = getAnalysis(payload);
    var evidence = isObject(analysis.evidence) ? analysis.evidence : {};
    var limitations = [];
    if (Array.isArray(result.limitations)) limitations = limitations.concat(result.limitations);
    if (Array.isArray(evidence.limitations)) limitations = limitations.concat(evidence.limitations);
    limitations = dedupe(limitations);

    var nodes = [];
    if (limitations.length) {
      nodes.push(bulletList(limitations));
    } else {
      nodes.push(el("p", "hint", "No limitations were reported for this run."));
    }

    var raw = JSON.stringify(payload, null, 2);
    var details = el("details", "raw");
    details.appendChild(el("summary", "", "Raw JSON inspector"));
    var body = el("div", "raw__body");
    var actions = el("div", "raw__actions");
    var copy = el("button", "copy-button", "Copy JSON");
    copy.type = "button";
    copy.onclick = function () { copyText(raw, "Raw JSON copied to clipboard."); };
    actions.appendChild(copy);
    body.appendChild(actions);
    body.appendChild(el("pre", "", raw));
    details.appendChild(body);
    nodes.push(details);

    return card(
      "Limitations & raw record",
      "Every limitation returned by the engine, plus the full machine-readable examination payload.",
      nodes
    );
  }

  /* ============================================================
     Multi-signal experimental visualizations (Noise, Copy-Move, FFT, DCT)
     ============================================================ */

  // TRACE: Forensic Signals Card — ENTER event logged to the browser console.
  function forensicSignalsCard(payload) {
    trace("forensicSignalsCard", arguments);
    var analysis = getAnalysis(payload);
    var noise = isObject(analysis.noise_residual) ? analysis.noise_residual : null;
    var cm = isObject(analysis.copy_move) ? analysis.copy_move : null;
    var freq = isObject(analysis.frequency_analysis) ? analysis.frequency_analysis : null;
    var pca = isObject(analysis.pca_analysis) ? analysis.pca_analysis : null;
    var dct = isObject(analysis.dct_localization) ? analysis.dct_localization : null;

    var tabs = [];
    if (noise && noise.noise_map_base64) {
      tabs.push({
        key: "noise",
        label: "Noise Residual",
        src: noise.noise_map_base64,
        caption: "Edge-masked Immerkaer noise residual map (" + (noise.outlier_tile_count || 0) + " outlier tile(s)).",
        lookFor: "Look for isolated patches with noticeably smoother or grainier texture than their surroundings.",
        note: noise.note,
        facts: [
          ["Global noise std", noise.global_noise_std],
          ["Median tile std", noise.median_tile_noise_std],
          ["Tiles analyzed", noise.tile_count],
          ["Outlier tiles (z >= 3.2)", noise.outlier_tile_count]
        ]
      });
    }
    if (cm && cm.copymove_map_base64) {
      tabs.push({
        key: "copymove",
        label: "Copy-Move (ORB)",
        src: cm.copymove_map_base64,
        caption: "Clustered ORB keypoint pairs (" + (cm.cluster_count || 0) + " consistent cluster(s)).",
        lookFor: "Look for repeated shapes joined by matching keypoint lines in different parts of the image.",
        note: cm.note,
        facts: [
          ["Keypoints", cm.keypoint_count],
          ["Filtered matches", cm.raw_match_count],
          ["Consistent shift clusters", cm.cluster_count]
        ]
      });
    }
    if (freq && freq.fft_image_base64) {
      var radial = isObject(freq.radial_energy) ? freq.radial_energy : {};
      tabs.push({
        key: "fft",
        label: "2D FFT Spectrum",
        src: freq.fft_image_base64,
        caption: "Centered 2D FFT log-magnitude spectrum.",
        lookFor: "Look for bright periodic spikes or unusual directional streaks in the spectrum.",
        note: freq.note,
        facts: [
          ["Low-freq energy", fmtPercent(radial.low_freq_ratio, 1)],
          ["Mid-freq energy", fmtPercent(radial.mid_freq_ratio, 1)],
          ["High-freq energy", fmtPercent(radial.high_freq_ratio, 1)]
        ]
      });
    }
    if (dct && dct.overlay_image_base64) {
      tabs.push({
        key: "dct",
        label: "8×8 DCT Overlay",
        src: dct.overlay_image_base64,
        caption: "Early-signal JPEG 8×8 DCT alignment outlier overlay (" + (dct.candidate_region_count || 0) + " region(s)).",
        lookFor: "Look for boxed 8×8 blocks where compression alignment differs from nearby areas.",
        note: dct.note,
        facts: [
          ["8×8 blocks", dct.block_count],
          ["Median alignment", dct.median_compression_alignment],
          ["Candidate regions", dct.candidate_region_count]
        ]
      });
    }
    if (pca && pca.pca_image_base64) {
      var pcaVariance = Array.isArray(pca.explained_variance) ? pca.explained_variance : [];
      tabs.push({
        key: "pca",
        label: "RGB PCA",
        src: pca.pca_image_base64,
        caption: "RGB principal-component projection (decorrelated color axes).",
        lookFor: "Look for color-separated regions that stand out from the surrounding projection.",
        note: pca.note,
        facts: [
          ["Explained variance", pcaVariance.length ? pcaVariance.join(" · ") : "Not reported"],
          ["Method", pca.method],
          ["Visualization size", pca.visualization_width && pca.visualization_height
            ? pca.visualization_width + "×" + pca.visualization_height
            : "Not reported"]
        ]
      });
    }

    if (!tabs.length) return null;

    var nodes = [];
    var seg = el("div", "segmented");
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Forensic signal maps");

    var stage = el("figure", "viz-stage");
    var img = el("img");
    var caption = el("figcaption", "");
    var lookForNode = el("p", "viz-lookfor");
    stage.appendChild(img);
    stage.appendChild(caption);
    stage.appendChild(lookForNode);

    var metaBox = el("div");
    var dlRow = el("div", "button-row");
    var dlBtn = el("button", "action-button", "Download PNG");
    dlBtn.type = "button";
    dlRow.appendChild(dlBtn);

    var activeTab = tabs[0];
    var buttons = [];

    // TRACE: Select Tab — ENTER event logged to the browser console.
    function selectTab(tab) {
      trace("selectTab", arguments);
      activeTab = tab;
      img.src = tab.src;
      img.alt = tab.label;
      caption.textContent = tab.caption;
      lookForNode.textContent = tab.lookFor ? ("What to look for: " + tab.lookFor) : "";
      lookForNode.hidden = !tab.lookFor;
      clearNode(metaBox);
      metaBox.appendChild(facts(tab.facts));
      if (tab.note) metaBox.appendChild(notice(tab.note, "warn"));
      buttons.forEach(function (pair) {
        pair[0].setAttribute("aria-pressed", pair[1].key === tab.key ? "true" : "false");
      });
      replayEnter(stage);
    }

    tabs.forEach(function (tab) {
      var b = el("button", "", tab.label);
      b.type = "button";
      b.onclick = function () { selectTab(tab); };
      buttons.push([b, tab]);
      seg.appendChild(b);
    });

    dlBtn.onclick = function () {
      triggerDownload(activeTab.src, baseName(payload.filename) + "-" + activeTab.key + ".png", false);
      toast(activeTab.label + " PNG downloaded.", "success");
    };

    selectTab(tabs[0]);

    nodes.push(seg);
    nodes.push(stage);
    nodes.push(dlRow);
    nodes.push(metaBox);

    if (freq && isObject(freq.channels)) {
      var chPairs = Object.keys(freq.channels).map(function (name) {
        var c = freq.channels[name] || {};
        return [humanizeKey(name), "mean " + c.mean + " · std " + c.std];
      });
      nodes.push(subfactsBlock("Color & luminance channel stats", chPairs));
    }

    return card(
      "Visual maps and frequency views (early signals)",
      "Separate visual overlays on derived copies; none prove manipulation on their own.",
      nodes
    );
  }

  /* ============================================================
     Deep PDF structural forensics
     ============================================================ */

  // TRACE: Pdf Deep Card — ENTER event logged to the browser console.
  function pdfDeepCard(payload) {
    trace("pdfDeepCard", arguments);
    var analysis = getAnalysis(payload);
    var deep = analysis.pdf_forensics;
    if (!isObject(deep)) return null;
    if (deep.error) {
      return card(
        "Deep PDF structural forensics",
        "Revisions, fonts, and embedded objects.",
        [notice("Deep PDF processor failed in isolation: " + deep.error, "error")]
      );
    }

    var revisions = isObject(deep.revisions) ? deep.revisions : {};
    var fontText = isObject(deep.font_and_text_analysis) ? deep.font_and_text_analysis : {};
    var embedded = isObject(deep.embedded_images) ? deep.embedded_images : {};
    var metaCons = isObject(deep.metadata_consistency) ? deep.metadata_consistency : {};

    var nodes = [];
    nodes.push(facts([
      ["%%EOF markers (revisions)", revisions.eof_marker_count],
      ["/Prev xref pointers", revisions.prev_xref_count],
      ["Incremental updates", boolText(revisions.incremental_update_detected)],
      ["Unique font families", fontText.unique_font_count],
      ["Flagged text/font pages", Array.isArray(fontText.pages_with_structural_flags) && fontText.pages_with_structural_flags.length ? fontText.pages_with_structural_flags.join(", ") : "None"],
      ["Unique embedded images", embedded.total_unique_images]
    ]));

    if (Array.isArray(metaCons.observations) && metaCons.observations.length) {
      nodes.push(sectionLabel("Metadata consistency observations"));
      nodes.push(bulletList(metaCons.observations));
    }

    var pageObs = Array.isArray(fontText.page_observations) ? fontText.page_observations : [];
    var flaggedObs = pageObs.filter(function (p) { return Array.isArray(p.structural_flags) && p.structural_flags.length; });
    if (flaggedObs.length) {
      nodes.push(sectionLabel("Page font & text-layer observations"));
      nodes.push(bulletList(flaggedObs.map(function (p) {
        return "Page " + p.page + ": " + p.structural_flags.join(", ") + " (" + p.font_count + " fonts, " + p.span_count + " text spans)";
      })));
    }

    var imgs = Array.isArray(embedded.images) ? embedded.images : [];
    if (imgs.length) {
      nodes.push(sectionLabel("Extracted embedded image objects (" + imgs.length + ")"));
      var wrap = el("div", "table-wrap");
      var tbl = el("table");
      var thead = el("thead");
      var hr = el("tr");
      ["Xref", "Pages", "Format", "Size", "Entropy", "ELA mean", "ELA preview"].forEach(function (h) {
        hr.appendChild(el("th", "", h));
      });
      thead.appendChild(hr);
      tbl.appendChild(thead);
      var tbody = el("tbody");
      imgs.forEach(function (imgObj) {
        var tr = el("tr");
        tr.appendChild(el("td", "", String(imgObj.xref)));
        tr.appendChild(el("td", "", Array.isArray(imgObj.pages) ? imgObj.pages.join(", ") : "—"));
        tr.appendChild(el("td", "", String(imgObj.ext || "—")));
        tr.appendChild(el("td", "", (imgObj.width || 0) + "×" + (imgObj.height || 0)));
        tr.appendChild(el("td", "", imgObj.entropy && isNumber(imgObj.entropy.entropy) ? fmtNum(imgObj.entropy.entropy, 2) : "—"));
        tr.appendChild(el("td", "", imgObj.ela && isNumber(imgObj.ela.mean_residual) ? fmtNum(imgObj.ela.mean_residual, 3) : "—"));
        var tdPrev = el("td");
        if (imgObj.ela && imgObj.ela.ela_image_base64) {
          var thumb = el("img", "embed-thumb");
          thumb.src = imgObj.ela.ela_image_base64;
          thumb.alt = "ELA preview for embedded image xref " + imgObj.xref;
          tdPrev.appendChild(thumb);
        } else {
          tdPrev.textContent = "—";
        }
        tr.appendChild(tdPrev);
        tbody.appendChild(tr);
      });
      tbl.appendChild(tbody);
      wrap.appendChild(tbl);
      nodes.push(wrap);
    }

    if (deep.note) nodes.push(notice(deep.note, "warn"));

    return card(
      "Deep PDF structural forensics",
      "Incremental %%EOF revisions, font/text-layer flags, and extracted embedded image measurements.",
      nodes
    );
  }

  /* ============================================================
     Result rendering
     ============================================================ */

  // TRACE: Render Results — ENTER event logged to the browser console.
  function renderResults(payload, previewUrl) {
    trace("renderResults", arguments);
    var result = getResult(payload);
    clearNode(dom.results);

    dom.results.appendChild(summaryCard(payload));
    dom.results.appendChild(calibratedFusionCard(payload));
    dom.results.appendChild(identityCard(payload));

    if (result.status === "analysis_complete") {
      var blocks = [
        elaCard(payload, previewUrl),
        forensicSignalsCard(payload),
        metadataCard(payload),
        jpegCard(payload),
        measurementsCard(payload),
        pdfCard(payload),
        pdfDeepCard(payload)
      ];
      blocks.forEach(function (block) { if (block) dom.results.appendChild(block); });
    } else {
      dom.results.appendChild(card(
        "Pipeline status",
        "This input did not enter a measurement pipeline.",
        [
          notice(result.message || ("Status: " + (result.status || "unknown")) + ". No measurements were produced.", "warn")
        ]
      ));
    }

    dom.results.appendChild(notesExportCard(payload));
    dom.results.appendChild(limitationsCard(payload));
  }

  // TRACE: Display Payload — ENTER event logged to the browser console.
  function displayPayload(payload, previewUrl, entryId, notes) {
    trace("displayPayload", arguments);
    var previous = state.displayed;
    var previousUrl = previous ? previous.previewUrl : null;

    state.displayed = {
      payload: payload,
      previewUrl: previewUrl || null,
      entryId: entryId || null,
      notes: notes || ""
    };
    state.notes = notes || "";
    state.viewMode = "side";
    state.gain = 100;

    renderResults(payload, previewUrl || null);

    dom.emptyState.hidden = true;
    dom.errorState.hidden = true;
    dom.results.hidden = false;

    if (previousUrl && previousUrl !== previewUrl && !historyContainsUrl(previousUrl)) {
      URL.revokeObjectURL(previousUrl);
    }
    updateHistoryActive();
  }

  /* ============================================================
     Session history
     ============================================================ */

  // TRACE: History Contains Url — ENTER event logged to the browser console.
  function historyContainsUrl(url) {
    trace("historyContainsUrl", arguments);
    if (!url) return false;
    for (var i = 0; i < state.history.length; i += 1) {
      if (state.history[i].previewUrl === url) return true;
    }
    return false;
  }

  // TRACE: Release Url — ENTER event logged to the browser console.
  function releaseUrl(url) {
    trace("releaseUrl", arguments);
    if (!url) return;
    if (state.displayed && state.displayed.previewUrl === url) return;
    if (historyContainsUrl(url)) return;
    URL.revokeObjectURL(url);
  }

  // TRACE: Find History Entry — ENTER event logged to the browser console.
  function findHistoryEntry(id) {
    trace("findHistoryEntry", arguments);
    if (!id) return null;
    for (var i = 0; i < state.history.length; i += 1) {
      if (state.history[i].id === id) return state.history[i];
    }
    return null;
  }

  // TRACE: Add History — ENTER event logged to the browser console.
  function addHistory(payload, file) {
    trace("addHistory", arguments);
    var result = getResult(payload);
    var record = getRecord(payload);
    var id = record.examination_id || ("exam-" + (state.historyCounter += 1));
    var entry = {
      id: id,
      payload: payload,
      notes: state.notes || "",
      previewUrl: file ? URL.createObjectURL(file) : null,
      filename: payload.filename || record.original_filename || "Untitled file",
      format: result.format || record.detected_format || "Unknown",
      sha256: record.sha256 || "",
      timestamp: record.timestamp_utc || new Date().toISOString()
    };

    state.history.unshift(entry);
    while (state.history.length > HISTORY_LIMIT) {
      var removed = state.history.pop();
      if (removed && removed.previewUrl && (!state.displayed || state.displayed.previewUrl !== removed.previewUrl)) {
        URL.revokeObjectURL(removed.previewUrl);
      }
    }
    renderHistory();
    return entry;
  }

  // TRACE: Render History — ENTER event logged to the browser console.
  function renderHistory() {
    trace("renderHistory", arguments);
    clearNode(dom.historyList);
    var empty = state.history.length === 0;
    dom.historyEmpty.hidden = !empty;
    dom.clearHistoryBtn.disabled = empty;

    state.history.forEach(function (entry) {
      var item = el("li");
      var button = el("button", "history-item");
      button.type = "button";
      button.setAttribute("data-entry-id", entry.id);
      button.title = entry.filename;

      button.appendChild(el("span", "history-item__name", entry.filename));
      button.appendChild(el("span", "history-item__format", entry.format));
      button.appendChild(el("span", "history-item__meta",
        entry.format + " · SHA-256 " + shortHash(entry.sha256) + " · " + formatTimestamp(entry.timestamp)
      ));

      button.onclick = function () { restoreHistory(entry); };
      item.appendChild(button);
      dom.historyList.appendChild(item);
    });

    updateHistoryActive();
  }

  // TRACE: Update History Active — ENTER event logged to the browser console.
  function updateHistoryActive() {
    trace("updateHistoryActive", arguments);
    if (!dom.historyList) return;
    var items = dom.historyList.querySelectorAll(".history-item");
    Array.prototype.forEach.call(items, function (button) {
      var id = button.getAttribute("data-entry-id");
      if (state.displayed && state.displayed.entryId === id) {
        button.setAttribute("aria-current", "true");
      } else {
        button.removeAttribute("aria-current");
      }
    });
  }

  // TRACE: Restore History — ENTER event logged to the browser console.
  function restoreHistory(entry) {
    trace("restoreHistory", arguments);
    if (state.busy || !entry) return;
    displayPayload(entry.payload, entry.previewUrl, entry.id, entry.notes);
    dom.controlHint.classList.remove("is-error");
    dom.controlHint.textContent = "Restored examination from " + formatTimestamp(entry.timestamp) + ".";
    if (window.matchMedia && window.matchMedia("(max-width: 1040px)").matches) {
      dom.resultsPanel.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
    }
  }

  // TRACE: Clear History — ENTER event logged to the browser console.
  function clearHistory() {
    trace("clearHistory", arguments);
    if (state.busy) return;
    state.history.forEach(function (entry) {
      if (entry.previewUrl && (!state.displayed || state.displayed.previewUrl !== entry.previewUrl)) {
        URL.revokeObjectURL(entry.previewUrl);
      }
    });
    state.history = [];
    renderHistory();
    updateHistoryActive();
    toast("Session history cleared.", "success");
  }

  /* ============================================================
     File selection
     ============================================================ */

  // TRACE: Is Previewable Image — ENTER event logged to the browser console.
  function isPreviewableImage(file) {
    trace("isPreviewableImage", arguments);
    var type = String(file.type || "").toLowerCase();
    var name = String(file.name || "");
    return /^image\//.test(type) || /\.(jpe?g|png|bmp|tiff?|webp)$/i.test(name);
  }

  // TRACE: Set File — ENTER event logged to the browser console.
  function setFile(file) {
    trace("setFile", arguments);
    var previousUrl = state.selectedUrl;

    state.selectedFile = file || null;
    state.selectedUrl = null;

    /* Always reset the picker so the same file can be selected again. */
    dom.fileInput.value = "";
    dom.controlHint.classList.remove("is-error");
    clearNode(dom.filePreview);

    if (!file) {
      dom.fileCard.hidden = true;
      dom.analyzeBtn.disabled = true;
      dom.controlHint.textContent = "Choose a file to begin.";
      releaseUrl(previousUrl);
      return;
    }

    state.selectedUrl = URL.createObjectURL(file);
    releaseUrl(previousUrl);

    dom.fileCard.hidden = false;
    dom.fileName.textContent = file.name;
    dom.fileMeta.textContent = (readSize(file.size) || "Unknown size") + " · " + (file.type || extensionOf(file.name));

    if (isPreviewableImage(file)) {
      var image = el("img");
      image.src = state.selectedUrl;
      image.alt = "Preview of " + file.name;
      dom.filePreview.appendChild(image);
    } else {
      dom.filePreview.textContent = extensionOf(file.name);
    }

    dom.analyzeBtn.disabled = state.busy;
    dom.controlHint.textContent = "File selected. Set the ELA quality if needed, then run the examination.";
  }

  // TRACE: Clear Examination — ENTER event logged to the browser console.
  function clearExamination() {
    trace("clearExamination", arguments);
    if (state.busy) return;
    var displayedUrl = state.displayed ? state.displayed.previewUrl : null;

    state.displayed = null;
    state.notes = "";
    state.viewMode = "side";
    state.gain = 100;

    clearNode(dom.results);
    dom.results.hidden = true;
    dom.errorState.hidden = true;
    dom.emptyState.hidden = false;

    setFile(null);

    if (displayedUrl && !historyContainsUrl(displayedUrl)) {
      URL.revokeObjectURL(displayedUrl);
    }

    updateHistoryActive();
    dom.controlHint.classList.remove("is-error");
    dom.controlHint.textContent = "Examination cleared. Session history was kept.";
    toast("Examination cleared.", "success");
  }

  /* ============================================================
     Request handling
     ============================================================ */

  // TRACE: Set Busy — ENTER event logged to the browser console.
  function setBusy(busy) {
    trace("setBusy", arguments);
    state.busy = busy;
    dom.analyzeBtn.disabled = busy || !state.selectedFile;
    dom.analyzeBtn.querySelector("span").textContent = busy ? "Examining…" : "Run examination";
    dom.clearBtn.disabled = busy;
    dom.progress.hidden = !busy;
    dom.resultsPanel.setAttribute("aria-busy", busy ? "true" : "false");

    if (busy) {
      dom.controlHint.classList.remove("is-error");
      dom.controlHint.textContent = "Examining the file with the local engine…";
    }
  }

  // TRACE: Show Error — ENTER event logged to the browser console.
  function showError(message) {
    trace("showError", arguments);
    dom.emptyState.hidden = true;
    dom.results.hidden = true;
    dom.errorState.hidden = false;
    dom.errorText.textContent = message;
  }

  // TRACE: Read Ela Quality — ENTER event logged to the browser console.
  function readElaQuality() {
    trace("readElaQuality", arguments);
    var raw = dom.elaQuality.value.trim();
    var value = Number(raw);
    if (!raw || !isFinite(value) || Math.floor(value) !== value || value < 1 || value > 100) {
      dom.controlHint.textContent = "ELA quality must be a whole number from 1 to 100.";
      dom.controlHint.classList.add("is-error");
      dom.elaQuality.focus();
      return null;
    }
    dom.elaQuality.value = String(value);
    return value;
  }

  // TRACE: Analyze — ENTER event logged to the browser console.
  function analyze() {
    trace("analyze", arguments);
    if (!state.selectedFile || state.busy) return;

    var quality = readElaQuality();
    if (quality === null) return;

    var analyzedFile = state.selectedFile;
    setBusy(true);

    var form = new FormData();
    form.append("file", analyzedFile, analyzedFile.name);
    form.append("ela_quality", String(quality));

    fetch(API_BASE + "/analyze", {
      method: "POST",
      body: form,
      headers: { Accept: "application/json" }
    }).then(function (response) {
      return response.json().catch(function () { return null; }).then(function (data) {
        if (!response.ok) {
          var detail = data && data.detail;
          if (Array.isArray(detail)) {
            detail = detail.map(function (item) { return item && item.msg ? item.msg : JSON.stringify(item); }).join("; ");
          }
          throw new Error(detail || "The engine returned an error (HTTP " + response.status + ").");
        }
        return data;
      });
    }).then(function (payload) {
      state.notes = "";
      var entry = addHistory(payload, analyzedFile);
      displayPayload(payload, entry.previewUrl, entry.id, "");
      dom.controlHint.classList.remove("is-error");
      dom.controlHint.textContent = "Examination complete. Review the record and add examiner notes.";
      toast("Examination complete.", "success");
      loadSavedExaminations();
      if (window.matchMedia && window.matchMedia("(max-width: 1040px)").matches) {
        dom.resultsPanel.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
      }
    }).catch(function (error) {
      var message = error && error.name === "TypeError"
        ? "The engine could not be reached. Confirm it is running, then try again."
        : (error && error.message ? error.message : "The examination did not complete.");
      showError(message);
      dom.controlHint.textContent = "The examination did not finish. Review the error message.";
      dom.controlHint.classList.add("is-error");
    }).then(function () {
      setBusy(false);
    });
  }

  // TRACE: Check Service — ENTER event logged to the browser console.
  function checkService() {
    trace("checkService", arguments);
    fetch(API_BASE + "/health", { cache: "no-store" }).then(function (response) {
      if (!response.ok) throw new Error("health check failed");
      return response.json();
    }).then(function (data) {
      var version = data && (data.version || data.software_version);
      state.softwareVersion = version || null;
    }).catch(function () {
      state.softwareVersion = null;
    });
  }

  /* ============================================================
     Initialisation
     ============================================================ */

  // TRACE: Init — ENTER event logged to the browser console.
  function init() {
    trace("init", arguments);
    dom.dropzone = document.getElementById("dropzone");
    dom.fileInput = document.getElementById("fileInput");
    dom.fileCard = document.getElementById("fileCard");
    dom.filePreview = document.getElementById("filePreview");
    dom.fileName = document.getElementById("fileName");
    dom.fileMeta = document.getElementById("fileMeta");
    dom.removeFile = document.getElementById("removeFile");
    dom.elaQuality = document.getElementById("elaQuality");
    dom.analyzeBtn = document.getElementById("analyzeBtn");
    dom.clearBtn = document.getElementById("clearBtn");
    dom.progress = document.getElementById("progress");
    dom.controlHint = document.getElementById("controlHint");
    dom.emptyState = document.getElementById("emptyState");
    dom.errorState = document.getElementById("errorState");
    dom.errorText = document.getElementById("errorText");
    dom.retryBtn = document.getElementById("retryBtn");
    dom.resultsPanel = document.getElementById("resultsPanel");
    dom.results = document.getElementById("results");
    dom.historyList = document.getElementById("historyList");
    dom.historyEmpty = document.getElementById("historyEmpty");
    dom.clearHistoryBtn = document.getElementById("clearHistoryBtn");
    dom.savedList = document.getElementById("savedList");
    dom.savedEmpty = document.getElementById("savedEmpty");
    dom.refreshSavedBtn = document.getElementById("refreshSavedBtn");
    dom.modeSingleBtn = document.getElementById("modeSingleBtn");
    dom.modeCompareBtn = document.getElementById("modeCompareBtn");
    dom.modeBatchBtn = document.getElementById("modeBatchBtn");
    dom.modeBar = document.querySelector(".mode-bar");
    dom.modePill = dom.modeBar ? dom.modeBar.querySelector(".mode-bar__pill") : null;
    dom.singleWorkspace = document.getElementById("singleWorkspace");
    dom.compareWorkspace = document.getElementById("compareWorkspace");
    dom.batchWorkspace = document.getElementById("batchWorkspace");
    dom.batchInput = document.getElementById("batchInput");
    dom.batchMeta = document.getElementById("batchMeta");
    dom.batchStartBtn = document.getElementById("batchStartBtn");
    dom.batchClearBtn = document.getElementById("batchClearBtn");
    dom.batchProgress = document.getElementById("batchProgress");
    dom.batchHint = document.getElementById("batchHint");
    dom.batchEmpty = document.getElementById("batchEmpty");
    dom.batchResults = document.getElementById("batchResults");
    dom.compareInputA = document.getElementById("compareInputA");
    dom.compareInputB = document.getElementById("compareInputB");
    dom.compareMetaA = document.getElementById("compareMetaA");
    dom.compareMetaB = document.getElementById("compareMetaB");
    dom.compareBtn = document.getElementById("compareBtn");
    dom.compareClearBtn = document.getElementById("compareClearBtn");
    dom.compareHint = document.getElementById("compareHint");
    dom.compareEmpty = document.getElementById("compareEmpty");
    dom.compareResults = document.getElementById("compareResults");
    dom.toast = document.getElementById("toast");

    dom.dropzone.onclick = function () { dom.fileInput.click(); };
    dom.dropzone.onkeydown = function (event) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        dom.fileInput.click();
      }
    };

    ["dragenter", "dragover"].forEach(function (name) {
      dom.dropzone.addEventListener(name, function (event) {
        event.preventDefault();
        dom.dropzone.classList.add("is-dragover");
      });
    });
    ["dragleave", "drop"].forEach(function (name) {
      dom.dropzone.addEventListener(name, function (event) {
        event.preventDefault();
        dom.dropzone.classList.remove("is-dragover");
      });
    });
    dom.dropzone.ondrop = function (event) {
      if (state.busy) return;
      if (event.dataTransfer && event.dataTransfer.files.length) {
        setFile(event.dataTransfer.files[0]);
      }
    };

    dom.fileInput.onchange = function () {
      if (dom.fileInput.files && dom.fileInput.files.length) {
        setFile(dom.fileInput.files[0]);
      }
    };

    dom.removeFile.onclick = function () {
      if (state.busy) return;
      setFile(null);
      toast("File selection removed.", "success");
    };

    dom.analyzeBtn.onclick = analyze;
    dom.retryBtn.onclick = analyze;
    dom.clearBtn.onclick = clearExamination;
    dom.clearHistoryBtn.onclick = clearHistory;
    if (dom.refreshSavedBtn) dom.refreshSavedBtn.onclick = loadSavedExaminations;
    initModeTabs();
    initComparator();
    initBatchUploader();
    initButtonRipples();

    renderHistory();
    loadSavedExaminations();
    checkService();
  }

  /* ============================================================
     Saved SQLite records & Two-Image Comparator
     ============================================================ */

  // TRACE: Load Saved Examinations — ENTER event logged to the browser console.
  function loadSavedExaminations() {
    trace("loadSavedExaminations", arguments);
    if (!dom.savedList || !dom.savedEmpty) return;
    fetch(API_BASE + "/examinations?limit=25", { cache: "no-store" })
      .then(function (resp) { return resp.ok ? resp.json() : { items: [] }; })
      .then(function (data) {
        var items = Array.isArray(data.items) ? data.items : [];
        clearNode(dom.savedList);
        dom.savedEmpty.hidden = items.length > 0;
        items.forEach(function (item) {
          var li = el("li", "saved-row");
          var btn = el("button", "history-item");
          btn.type = "button";
          btn.appendChild(el("span", "history-item__name", item.filename || "unknown"));
          btn.appendChild(el("span", "history-item__format", item.format || "—"));
          var shortHash = item.sha256 ? item.sha256.slice(0, 12) + "…" : "";
          var ts = item.timestamp_utc ? item.timestamp_utc.replace("T", " ").slice(0, 19) + " UTC" : "";
          btn.appendChild(el("span", "history-item__meta", shortHash + (ts ? " · " + ts : "") + (item.has_notes ? " · noted" : "")));
          btn.onclick = function () {
            fetch(API_BASE + "/examinations/" + encodeURIComponent(item.examination_id), { cache: "no-store" })
              .then(function (r) { if (!r.ok) throw new Error("Could not load saved record."); return r.json(); })
              .then(function (saved) {
                displayPayload(saved.payload, null, null, saved.examiner_notes || "");
                toast("Loaded saved examination.", "success");
              })
              .catch(function (err) { toast(err.message || "Load failed.", "error"); });
          };

          var del = el("button", "saved-del", "×");
          del.type = "button";
          del.title = "Delete saved examination";
          del.setAttribute("aria-label", "Delete saved examination " + (item.filename || ""));
          del.onclick = function () {
            fetch(API_BASE + "/examinations/" + encodeURIComponent(item.examination_id), { method: "DELETE" })
              .then(function () { loadSavedExaminations(); toast("Deleted record.", "success"); });
          };

          li.appendChild(btn);
          li.appendChild(del);
          dom.savedList.appendChild(li);
        });
      })
      .catch(function () { /* non-fatal */ });
  }

  // TRACE: Position Mode Pill — glide the active pill to the selected tab.
  function positionModePill(stretch) {
    trace("positionModePill", arguments);
    if (!dom.modeBar || !dom.modePill) return;
    var selected = dom.modeBar.querySelector('.mode-tab[aria-selected="true"]');
    if (!selected) return;
    var barRect = dom.modeBar.getBoundingClientRect();
    var tabRect = selected.getBoundingClientRect();
    var nextTranslate = (tabRect.left - barRect.left - dom.modeBar.clientLeft) + "px " +
      (tabRect.top - barRect.top - dom.modeBar.clientTop) + "px";
    var moved = dom.modePill.style.translate !== nextTranslate;
    dom.modePill.style.width = tabRect.width + "px";
    dom.modePill.style.height = tabRect.height + "px";
    dom.modePill.style.translate = nextTranslate;
    if (stretch && moved && !prefersReducedMotion()) {
      dom.modePill.classList.remove("is-gliding");
      // Force a reflow so the liquid stretch restarts on rapid switches.
      void dom.modePill.offsetWidth;
      dom.modePill.classList.add("is-gliding");
      window.clearTimeout(pillStretchTimer);
      pillStretchTimer = window.setTimeout(function () {
        dom.modePill.classList.remove("is-gliding");
      }, 520);
    }
  }

  // TRACE: Init Mode Tabs — ENTER event logged to the browser console.
  function initModeTabs() {
    trace("initModeTabs", arguments);
    if (!dom.modeSingleBtn || !dom.modeCompareBtn) return;

    var workspaces = [dom.singleWorkspace, dom.compareWorkspace, dom.batchWorkspace].filter(Boolean);
    var activeWorkspace = workspaces.filter(function (workspace) { return !workspace.hidden; })[0] || dom.singleWorkspace;
    var switchToken = 0;
    var pillFrame = 0;

    // TRACE: Schedule Pill — reposition the pill once per resize frame.
    function schedulePill() {
      if (pillFrame) return;
      pillFrame = window.requestAnimationFrame(function () {
        pillFrame = 0;
        positionModePill();
      });
    }

    // TRACE: Set Mode — ENTER event logged to the browser console.
    function setMode(mode) {
      trace("setMode", arguments);
      var isSingle = mode === "single";
      var isCompare = mode === "compare";
      var isBatch = mode === "batch";
      var target = isSingle ? dom.singleWorkspace : (isCompare ? dom.compareWorkspace : dom.batchWorkspace);
      dom.modeSingleBtn.setAttribute("aria-selected", isSingle ? "true" : "false");
      dom.modeCompareBtn.setAttribute("aria-selected", isCompare ? "true" : "false");
      if (dom.modeBatchBtn) dom.modeBatchBtn.setAttribute("aria-selected", isBatch ? "true" : "false");
      positionModePill(true);
      if (!target || target === activeWorkspace) return;

      var previous = workspaces.filter(function (workspace) {
        return workspace !== target && !workspace.hidden;
      })[0] || null;
      activeWorkspace = target;
      var token = ++switchToken;

      // TRACE: Reveal Workspace — swap in the new workspace after the fade-out.
      function reveal() {
        if (token !== switchToken) return;
        workspaces.forEach(function (workspace) {
          if (workspace !== target) {
            workspace.hidden = true;
            workspace.classList.remove("is-leaving");
          }
        });
        target.hidden = false;
        target.classList.remove("is-leaving");
        if (!prefersReducedMotion()) {
          target.classList.remove("is-workspace-entering");
          // Force a reflow so the container fade restarts on every switch.
          void target.offsetWidth;
          target.classList.add("is-workspace-entering");
          popWorkspaceContents(target);
        }
      }

      if (previous && !prefersReducedMotion()) {
        previous.classList.add("is-leaving");
        window.setTimeout(reveal, 140);
      } else {
        reveal();
      }
    }

    dom.modeSingleBtn.onclick = function () { setMode("single"); };
    dom.modeCompareBtn.onclick = function () { setMode("compare"); };
    if (dom.modeBatchBtn) dom.modeBatchBtn.onclick = function () { setMode("batch"); };

    // Place the pill under the initially selected tab, then enable its motion.
    positionModePill();
    window.requestAnimationFrame(function () {
      window.requestAnimationFrame(function () {
        if (dom.modeBar) dom.modeBar.classList.add("is-pill-ready");
      });
    });
    window.addEventListener("resize", schedulePill);
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(schedulePill);
    }
  }

  function initBatchUploader() {
    if (!dom.batchInput || !dom.batchStartBtn) return;
    var batchFiles = [];
    var batchBusy = false;

    function syncBatch() {
      dom.batchStartBtn.disabled = batchBusy || batchFiles.length === 0;
      dom.batchMeta.textContent = batchFiles.length
        ? (batchFiles.length + " file" + (batchFiles.length === 1 ? "" : "s") + " selected.")
        : "No files selected.";
    }

    dom.batchInput.onchange = function () {
      batchFiles = dom.batchInput.files ? Array.prototype.slice.call(dom.batchInput.files) : [];
      syncBatch();
    };

    dom.batchClearBtn.onclick = function () {
      if (batchBusy) return;
      batchFiles = [];
      dom.batchInput.value = "";
      if (dom.batchProgress) dom.batchProgress.hidden = true;
      if (dom.batchResults) {
        clearNode(dom.batchResults);
        dom.batchResults.hidden = true;
      }
      if (dom.batchEmpty) dom.batchEmpty.hidden = false;
      dom.batchHint.textContent = "Select multiple files to examine sequentially via /analyze.";
      syncBatch();
    };

    dom.batchStartBtn.onclick = function () {
      if (batchBusy || !batchFiles.length) return;
      batchBusy = true;
      syncBatch();
      if (dom.batchEmpty) dom.batchEmpty.hidden = true;
      if (dom.batchResults) {
        clearNode(dom.batchResults);
        dom.batchResults.hidden = false;
      }
      if (dom.batchProgress) {
        dom.batchProgress.hidden = false;
        var bar = dom.batchProgress.querySelector("span");
        if (bar) bar.style.width = "0%";
      }

      var wrap = el("div", "batch-table-wrap");
      var table = el("table", "batch-table");
      var thead = el("thead");
      var headRow = el("tr");
      ["File", "Format", "Size", "SHA-256", "Assessment", "Status", "Action"].forEach(function (h) {
        headRow.appendChild(el("th", "", h));
      });
      thead.appendChild(headRow);
      var tbody = el("tbody");
      table.appendChild(thead);
      table.appendChild(tbody);
      wrap.appendChild(table);
      dom.batchResults.appendChild(wrap);

      var quality = dom.elaQuality ? (parseInt(dom.elaQuality.value, 10) || 90) : 90;
      var index = 0;

      function nextFile() {
        if (index >= batchFiles.length) {
          batchBusy = false;
          syncBatch();
          dom.batchHint.textContent = "Batch complete: " + batchFiles.length + " file" + (batchFiles.length === 1 ? "" : "s") + " examined.";
          loadSavedExaminations();
          return;
        }
        var file = batchFiles[index];
        dom.batchHint.textContent = "Examining " + (index + 1) + " of " + batchFiles.length + ": " + file.name + "…";
        var formData = new FormData();
        formData.append("file", file, file.name);
        formData.append("ela_quality", String(quality));

        fetch(API_BASE + "/analyze", { method: "POST", body: formData })
          .then(function (resp) {
            if (!resp.ok) throw new Error("HTTP " + resp.status);
            return resp.json();
          })
          .then(function (payload) {
            var tr = el("tr");
            tr.appendChild(el("td", "", payload.filename || file.name));
            tr.appendChild(el("td", "", payload.format || "—"));
            tr.appendChild(el("td", "", sizeText(payload.file_size_bytes || file.size) || "—"));
            var shaCell = el("td", "", payload.sha256 ? payload.sha256.slice(0, 12) + "…" : "—");
            if (payload.sha256) shaCell.title = payload.sha256;
            tr.appendChild(shaCell);
            tr.appendChild(el("td", "", friendlyAssessment(payload.assessment)));
            tr.appendChild(el("td", "batch-status--ok", "Done"));
            var actionTd = el("td");
            var viewBtn = el("button", "text-button", "View");
            viewBtn.type = "button";
            viewBtn.onclick = function () {
              var previewUrl = file.type && file.type.indexOf("image/") === 0 ? URL.createObjectURL(file) : null;
              displayPayload(payload, previewUrl, null, "");
              dom.modeSingleBtn.click();
            };
            actionTd.appendChild(viewBtn);
            tr.appendChild(actionTd);
            tbody.appendChild(tr);
          })
          .catch(function (err) {
            var tr = el("tr");
            tr.appendChild(el("td", "", file.name));
            tr.appendChild(el("td", "", "—"));
            tr.appendChild(el("td", "", sizeText(file.size) || "—"));
            tr.appendChild(el("td", "", "—"));
            tr.appendChild(el("td", "", "No verdict"));
            tr.appendChild(el("td", "batch-status--err", err.message || "Error"));
            tr.appendChild(el("td", "", "—"));
            tbody.appendChild(tr);
          })
          .finally(function () {
            index += 1;
            if (dom.batchProgress) {
              var bar = dom.batchProgress.querySelector("span");
              if (bar) bar.style.width = Math.round((index / batchFiles.length) * 100) + "%";
            }
            nextFile();
          });
      }

      nextFile();
    };
  }

  // TRACE: Init Comparator — ENTER event logged to the browser console.
  function initComparator() {
    trace("initComparator", arguments);
    if (!dom.compareInputA || !dom.compareInputB || !dom.compareBtn) return;
    var fileA = null;
    var fileB = null;
    var busy = false;

    // TRACE: Sync — ENTER event logged to the browser console.
    function sync() {
      trace("sync", arguments);
      dom.compareBtn.disabled = busy || !fileA || !fileB;
      dom.compareMetaA.textContent = fileA ? (fileA.name + " · " + sizeText(fileA.size)) : "No file A selected.";
      dom.compareMetaB.textContent = fileB ? (fileB.name + " · " + sizeText(fileB.size)) : "No file B selected.";
    }

    dom.compareInputA.onchange = function () {
      fileA = dom.compareInputA.files && dom.compareInputA.files[0] ? dom.compareInputA.files[0] : null;
      sync();
    };
    dom.compareInputB.onchange = function () {
      fileB = dom.compareInputB.files && dom.compareInputB.files[0] ? dom.compareInputB.files[0] : null;
      sync();
    };
    dom.compareClearBtn.onclick = function () {
      fileA = null;
      fileB = null;
      dom.compareInputA.value = "";
      dom.compareInputB.value = "";
      clearNode(dom.compareResults);
      dom.compareResults.hidden = true;
      dom.compareEmpty.hidden = false;
      dom.compareHint.textContent = "Select two image files to compare pixel differences, hashes, and histograms.";
      sync();
    };

    dom.compareBtn.onclick = function () {
      if (!fileA || !fileB || busy) return;
      busy = true;
      dom.compareBtn.disabled = true;
      dom.compareHint.textContent = "Comparing images locally…";

      var form = new FormData();
      form.append("file_a", fileA, fileA.name);
      form.append("file_b", fileB, fileB.name);

      fetch(API_BASE + "/compare", { method: "POST", body: form })
        .then(function (resp) {
          return resp.json().catch(function () { return null; }).then(function (data) {
            if (!resp.ok) throw new Error((data && data.detail) || "Comparison failed (HTTP " + resp.status + ").");
            return data;
          });
        })
        .then(function (data) {
          renderComparison(data);
          dom.compareEmpty.hidden = true;
          dom.compareResults.hidden = false;
          dom.compareHint.textContent = "Comparison complete.";
          toast("Comparison complete.", "success");
        })
        .catch(function (err) {
          toast(err.message || "Comparison failed.", "error");
          dom.compareHint.textContent = err.message || "Comparison failed.";
        })
        .then(function () {
          busy = false;
          sync();
        });
    };
  }

  // TRACE: Render Comparison — ENTER event logged to the browser console.
  function renderComparison(data) {
    trace("renderComparison", arguments);
    clearNode(dom.compareResults);
    var m = data.metrics || {};
    var viz = data.visualizations || {};

    dom.compareResults.appendChild(card(
      "Comparison summary & metrics",
      "Mathematical pixel and histogram comparison; similarity does not establish authenticity.",
      [
        facts([
          ["File A", data.file_a && data.file_a.filename, { wide: true }],
          ["SHA-256 A", data.file_a && data.file_a.sha256, { wide: true }],
          ["File B", data.file_b && data.file_b.filename, { wide: true }],
          ["SHA-256 B", data.file_b && data.file_b.sha256, { wide: true }],
          ["Identical bytes", boolText(data.identical_bytes)],
          ["Dimensions matched", boolText(data.dimensions_matched)],
          ["Mean abs diff", m.mean_abs_diff],
          ["Max abs diff", m.max_abs_diff],
          ["Nonzero diff ratio", fmtPercent(m.nonzero_diff_ratio, 2)],
          ["RMSE", m.rmse],
          ["PSNR (dB)", m.psnr_db === null ? "Identical (∞)" : m.psnr_db],
          ["RGB histogram corr.", m.rgb_histogram_correlation]
        ]),
        data.resized_for_comparison
          ? notice("Image B was resized on a derived copy to match Image A dimensions for pixel comparison.", "warn")
          : null
      ]
    ));

    if (viz.image_a_base64 && viz.image_b_base64) {
      var seg = el("div", "segmented");
      var stage = el("div");

      // TRACE: Show Side — ENTER event logged to the browser console.
      function showSide() {
        trace("showSide", arguments);
        clearNode(stage);
        var grid = el("div", "ela-viewer");
        grid.setAttribute("data-view", "side");
        var fa = el("figure", "ela-pane");
        var ia = el("img"); ia.src = viz.image_a_base64; ia.alt = "Image A";
        fa.appendChild(ia); fa.appendChild(el("figcaption", "", "Image A"));
        var fb = el("figure", "ela-pane");
        var ib = el("img"); ib.src = viz.image_b_base64; ib.alt = "Image B";
        fb.appendChild(ib); fb.appendChild(el("figcaption", "", "Image B"));
        grid.appendChild(fa); grid.appendChild(fb);
        stage.appendChild(grid);
      }

      // TRACE: Show Overlay — ENTER event logged to the browser console.
      function showOverlay() {
        trace("showOverlay", arguments);
        clearNode(stage);
        var blend = el("div", "compare-blend");
        var ia = el("img"); ia.src = viz.image_a_base64; ia.alt = "Image A base";
        var ib = el("img", "compare-blend__top"); ib.src = viz.image_b_base64; ib.alt = "Image B overlay";
        ib.style.opacity = "0.5";
        blend.appendChild(ia); blend.appendChild(ib);
        var gain = el("div", "gain");
        var lbl = el("label", "", "Image B overlay opacity"); lbl.setAttribute("for", "cmpOpacity");
        var out = el("output", "", "50%");
        var rng = el("input"); rng.type = "range"; rng.id = "cmpOpacity"; rng.min = "0"; rng.max = "100"; rng.value = "50";
        rng.oninput = function () { out.textContent = rng.value + "%"; ib.style.opacity = String(Number(rng.value) / 100); };
        gain.appendChild(lbl); gain.appendChild(out); gain.appendChild(rng);
        stage.appendChild(blend);
        stage.appendChild(gain);
      }

      // TRACE: Show Diff — ENTER event logged to the browser console.
      function showDiff(src, label) {
        trace("showDiff", arguments);
        clearNode(stage);
        if (!src) {
          stage.appendChild(notice("This derived difference map was not returned by the engine for this run.", "warn"));
          return;
        }
        var fig = el("figure", "viz-stage");
        var img = el("img"); img.src = src; img.alt = label;
        fig.appendChild(img); fig.appendChild(el("figcaption", "", label));
        stage.appendChild(fig);
      }

      var modes = [
        ["Side-by-Side", showSide],
        ["Overlay Blend", showOverlay],
        ["Difference Map", function () { showDiff(viz.diff_map_base64, "Absolute pixel difference heatmap"); }],
        ["Amplified Map", function () { showDiff(viz.amplified_diff_base64, "Contrast-amplified pixel difference heatmap"); }]
      ];
      var btns = [];
      modes.forEach(function (pair, idx) {
        var b = el("button", "", pair[0]);
        b.type = "button";
        b.setAttribute("aria-pressed", idx === 0 ? "true" : "false");
        b.onclick = function () {
          btns.forEach(function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
          pair[1]();
          replayEnter(stage);
        };
        btns.push(b);
        seg.appendChild(b);
      });
      showSide();
      dom.compareResults.appendChild(card("Visual comparison & difference maps", "Switch between side-by-side, opacity overlay, and pixel difference heatmaps.", [seg, stage]));
    }

    if (Array.isArray(data.metadata_differences) && data.metadata_differences.length) {
      dom.compareResults.appendChild(card(
        "Metadata differences",
        "Fields where File A and File B differ.",
        [subfactsBlock("EXIF / metadata deltas", data.metadata_differences.map(function (d) {
          return [d.field, "A: " + (formatValue(d.file_a) || "—") + " | B: " + (formatValue(d.file_b) || "—")];
        }))]
      ));
    }

    if (Array.isArray(data.limitations) && data.limitations.length) {
      dom.compareResults.appendChild(card("Comparison limitations", null, [bulletList(data.limitations)]));
    }
  }

  document.readyState === "loading"
    ? document.addEventListener("DOMContentLoaded", init)
    : init();
}());
