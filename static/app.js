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
    softwareVersion: null,
    exporting: false
  };

  var dom = {};

  /* ============================================================
     Small helpers
     ============================================================ */

  function el(tag, className, content) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (content !== undefined && content !== null) node.textContent = String(content);
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function isNumber(value) {
    return typeof value === "number" && isFinite(value);
  }

  function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function hasValue(value) {
    if (value === undefined || value === null || value === "") return false;
    if (Array.isArray(value)) return value.length > 0;
    if (isObject(value)) return Object.keys(value).length > 0;
    return true;
  }

  function fmtNum(value, digits) {
    if (!isNumber(value)) return null;
    var d = digits === undefined ? 2 : digits;
    return Number(value.toFixed(d)).toString();
  }

  function fmtPercent(ratio, digits) {
    if (!isNumber(ratio)) return null;
    var d = digits === undefined ? 1 : digits;
    return Number((ratio * 100).toFixed(d)).toString() + "%";
  }

  function readSize(bytes) {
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

  function sizeText(bytes) {
    if (!isNumber(bytes)) return null;
    return readSize(bytes) + " (" + bytes.toLocaleString() + " bytes)";
  }

  function boolText(value) {
    if (value === true) return "Yes";
    if (value === false) return "No";
    return null;
  }

  function humanizeKey(key) {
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

  function evidenceLabel(key) {
    var labels = {
      ela: "ELA residuals",
      entropy: "Entropy & edge density",
      spatial: "Spatial variance",
      document_consistency: "Page consistency",
      localization: "Localization"
    };
    return labels[key] || humanizeKey(key);
  }

  function formatValue(value) {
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

  function formatGps(coords) {
    if (!isObject(coords)) return null;
    if (isNumber(coords.latitude) && isNumber(coords.longitude)) {
      return coords.latitude.toFixed(6) + "°, " + coords.longitude.toFixed(6) + "°";
    }
    return formatValue(coords);
  }

  function formatExposure(value) {
    if (!isNumber(value)) return null;
    if (value > 0 && value < 1) {
      return fmtNum(value, 4) + " s (≈ 1/" + Math.round(1 / value) + " s)";
    }
    return fmtNum(value, 4) + " s";
  }

  function formatFNumber(value) {
    return isNumber(value) ? "f/" + fmtNum(value, 1) : null;
  }

  function formatFocalLength(value) {
    return isNumber(value) ? fmtNum(value, 1) + " mm" : null;
  }

  function formatFlash(value) {
    if (!isNumber(value)) return null;
    if (value === 0) return "No flash fired (EXIF 0)";
    if (value === 1) return "Flash fired (EXIF 1)";
    return "EXIF flash value " + value;
  }

  function formatTimestamp(iso) {
    if (!iso) return "Unknown time";
    var date = new Date(iso);
    if (isNaN(date.getTime())) return String(iso);
    return date.toISOString().slice(0, 16).replace("T", " ") + " UTC";
  }

  function shortHash(hash, length) {
    if (!hash) return "no SHA-256";
    var limit = length === undefined ? 12 : length;
    return hash.slice(0, limit) + (hash.length > limit ? "…" : "");
  }

  function baseName(filename) {
    var value = String(filename || "examination").replace(/^.*[\\/]/, "");
    var dot = value.lastIndexOf(".");
    if (dot > 0) value = value.slice(0, dot);
    return value.replace(/[\\/:*?"<>|]+/g, "-") || "examination";
  }

  function extensionOf(filename) {
    var parts = String(filename || "").split(".");
    if (parts.length < 2) return "FILE";
    return parts.pop().toUpperCase().slice(0, 8);
  }

  function reducedMotion() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function getResult(payload) {
    return payload && isObject(payload.result) ? payload.result : {};
  }

  function getAnalysis(payload) {
    var result = getResult(payload);
    return isObject(result.analysis) ? result.analysis : {};
  }

  function getRecord(payload) {
    var result = getResult(payload);
    return isObject(result.examination_record) ? result.examination_record : {};
  }

  function getImageInfo(payload) {
    var result = getResult(payload);
    var analysis = getAnalysis(payload);
    if (isObject(result.image_info)) return result.image_info;
    if (isObject(analysis.image_info)) return analysis.image_info;
    return null;
  }

  function kindLabel(fileType) {
    if (fileType === "image") return "Image";
    if (fileType === "document") return "Document";
    if (fileType === "video") return "Video";
    return "Unknown";
  }

  /* ============================================================
     Clipboard, downloads, feedback
     ============================================================ */

  var toastTimer = null;

  function toast(message, kind) {
    if (!dom.toast) return;
    dom.toast.textContent = message;
    dom.toast.className = "toast" + (kind ? " toast--" + kind : "");
    dom.toast.hidden = false;
    if (toastTimer) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      dom.toast.hidden = true;
    }, kind === "error" ? 5000 : 2800);
  }

  function fallbackCopy(text, message) {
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

  function copyText(text, message) {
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

  function triggerDownload(url, filename, revoke) {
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

  function downloadBlob(blob, filename) {
    var url = URL.createObjectURL(blob);
    triggerDownload(url, filename, true);
  }

  function filenameFromDisposition(header, fallback) {
    if (!header) return fallback;
    var match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(header);
    if (!match) return fallback;
    try { return decodeURIComponent(match[1].trim()); } catch (error) { return match[1].trim(); }
  }

  /* ============================================================
     Building blocks
     ============================================================ */

  function fact(label, value, options) {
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

  function facts(items) {
    var grid = el("div", "facts");
    items.forEach(function (pair) {
      if (!pair) return;
      grid.appendChild(fact(pair[0], pair[1], pair[2]));
    });
    return grid;
  }

  function kvGrid(rows) {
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

  function subfactsBlock(title, pairs) {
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

  function meter(name, valueText, fillRatio, leftLabel, rightLabel, note) {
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

  function card(title, subtitle, bodyNodes) {
    var wrap = el("section", "card");
    var head = el("div", "card__head");
    head.appendChild(el("h3", "", title));
    if (subtitle) head.appendChild(el("p", "", subtitle));
    wrap.appendChild(head);
    var body = el("div", "card__body");
    (Array.isArray(bodyNodes) ? bodyNodes : [bodyNodes]).forEach(function (node) {
      if (node) body.appendChild(node);
    });
    wrap.appendChild(body);
    return wrap;
  }

  function notice(message, kind) {
    return el("div", "notice" + (kind ? " notice--" + kind : ""), message);
  }

  function sectionLabel(text) {
    return el("p", "section-label", text);
  }

  function bulletList(items) {
    var list = el("ul", "bullet-list");
    items.forEach(function (item) { list.appendChild(el("li", "", item)); });
    return list;
  }

  function chip(text, muted) {
    return el("span", "chip" + (muted ? " chip--muted" : ""), text);
  }

  function dedupe(items) {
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

  function summaryCard(payload) {
    var result = getResult(payload);
    var analysis = getAnalysis(payload);
    var evidence = isObject(analysis.evidence) ? analysis.evidence : {};
    var status = result.status || "unsupported";

    var box = el("div", "summary");
    var complete = status === "analysis_complete";
    if (status === "pipeline_pending") box.className = "summary summary--pending";
    if (status === "unsupported") box.className = "summary summary--unsupported";

    var top = el("div", "summary__top");
    var badgeText = complete ? (evidence.assessment || "NOT_DETERMINED")
      : status === "pipeline_pending" ? "PIPELINE PENDING" : "UNSUPPORTED";
    top.appendChild(el("span", "summary__badge", badgeText));
    top.appendChild(el("span", "summary__scope", complete
      ? (evidence.assessment_scope || "Measurements and experimental indicators only")
      : (result.message || "No measurements were produced for this input")));
    box.appendChild(top);

    if (complete) {
      box.appendChild(el("h3", "", "No authenticity determination is produced"));
      box.appendChild(el("p", "", "The engine reports descriptive measurements and experimental indicators for human-assisted examination. It does not establish whether this file is authentic or manipulated."));

      var descriptive = isObject(evidence.descriptive_measurements) ? evidence.descriptive_measurements : {};
      var experimental = isObject(evidence.experimental_indicators) ? evidence.experimental_indicators : {};

      var split = el("div", "summary__split");
      split.appendChild(summaryGroup(
        "Descriptive measurements",
        Object.keys(descriptive),
        "None reported for this input.",
        true
      ));
      split.appendChild(summaryGroup(
        "Experimental indicators · not validated",
        Object.keys(experimental),
        "None reported for this input.",
        false
      ));
      box.appendChild(split);

      var triggers = isNumber(evidence.validated_trigger_count) ? evidence.validated_trigger_count : 0;
      box.appendChild(el(
        "p",
        "summary__meta",
        "Scope: NOT_DETERMINED · Validated triggers: " + triggers +
        " · The assessment layer does not produce a verdict."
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

  function summaryGroup(title, keys, emptyText, isDescriptive) {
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
        chips.appendChild(chip(evidenceLabel(key) + " · experimental"));
      }
    });
    group.appendChild(chips);
    return group;
  }

  /* ============================================================
     File identity & reproducibility
     ============================================================ */

  function identityCard(payload) {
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

  function hashBlock(sha256) {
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

  function processorStatusBlock(status) {
    var wrap = el("div");
    wrap.appendChild(sectionLabel("Processor status"));
    if (!isObject(status) || !Object.keys(status).length) {
      wrap.appendChild(el("p", "hint", "No processor status was reported."));
      return wrap;
    }

    var pills = el("div", "pills");
    var errors = [];
    Object.keys(status).forEach(function (name) {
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
    wrap.appendChild(pills);

    if (errors.length) {
      var list = el("ul", "processor-errors");
      errors.forEach(function (message) { list.appendChild(el("li", "", message)); });
      wrap.appendChild(list);
    }
    return wrap;
  }

  /* ============================================================
     ELA visualization & residuals
     ============================================================ */

  function elaCard(payload, previewUrl) {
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
      elaImage.style.filter = "brightness(" + (state.gain / 100) + ")";
      elaPane.appendChild(elaImage);
      elaPane.appendChild(el("figcaption", "", "ELA map · derived recompression visualization"));

      viewer.appendChild(originalPane);
      viewer.appendChild(elaPane);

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
        };
        modeButtons.push([button, mode[0]]);
        toggle.appendChild(button);
      });

      nodes.push(toggle);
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

  function gainControl(elaImage) {
    var wrap = el("div", "gain");

    var label = el("label", "", "Visualization gain");
    label.setAttribute("for", "elaGain");

    var output = el("output", "", state.gain + "%");
    output.setAttribute("for", "elaGain");
    output.id = "elaGainValue";

    var range = el("input");
    range.type = "range";
    range.id = "elaGain";
    range.min = "100";
    range.max = "400";
    range.step = "10";
    range.value = String(state.gain);
    range.setAttribute("aria-describedby", "elaGainHint");
    range.oninput = function () {
      var value = parseInt(range.value, 10);
      if (!isFinite(value)) value = 100;
      state.gain = value;
      output.textContent = value + "%";
      if (elaImage) elaImage.style.filter = "brightness(" + (value / 100) + ")";
    };

    var hint = el("p", "hint", "Derived display gain only — original file unmodified.");
    hint.id = "elaGainHint";

    wrap.appendChild(label);
    wrap.appendChild(output);
    wrap.appendChild(range);
    wrap.appendChild(hint);
    return wrap;
  }

  function downloadElaRow(payload, ela) {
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

  function residualMeters(ela) {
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

  function metadataCard(payload) {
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

  function missingFieldsBlock(label, missing, isPdf) {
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

  function jpegCard(payload) {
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

    nodes.push(sectionLabel("Chroma subsampling components"));
    if (components.length) {
      var componentList = el("ul", "bullet-list");
      components.forEach(function (component) {
        var id = component.component_id === undefined ? "?" : component.component_id;
        var horizontal = component.horizontal_sampling === undefined ? "?" : component.horizontal_sampling;
        var vertical = component.vertical_sampling === undefined ? "?" : component.vertical_sampling;
        componentList.appendChild(el("li", "", "Component " + id + ": " + horizontal + "×" + vertical + " sampling"));
      });
      nodes.push(componentList);
    } else {
      nodes.push(el("p", "hint", "No component sampling data was reported."));
    }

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

    if (luminance) {
      var details = el("details", "qmatrix");
      details.appendChild(el("summary", "", "Show 8×8 luminance quantization table"));
      var body = el("div", "qmatrix__body");
      body.appendChild(quantizationMatrix(luminance));
      body.appendChild(el("p", "hint", "Values are the 64 luminance quantization steps read from the JPEG stream, in raster order."));
      details.appendChild(body);
      nodes.push(details);
    } else {
      nodes.push(el("p", "hint", "No 8×8 luminance quantization table was reported."));
    }

    if (jpeg.note) nodes.push(el("p", "hint", jpeg.note));

    return card(
      "JPEG characterization",
      "Estimated quantization structure and chroma sampling. This does not identify forged regions.",
      nodes
    );
  }

  function quantizationMatrix(table) {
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

  function measurementsCard(payload) {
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
     PDF structural & page consistency
     ============================================================ */

  function pdfCard(payload) {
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

    nodes.push(sectionLabel("Review candidates · experimental"));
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
      nodes.push(el("p", "hint", "No pages exceeded the experimental review threshold."));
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
      "Per-page structural facts and experimental statistical comparison across pages.",
      nodes
    );
  }

  /* ============================================================
     Examiner notes & export
     ============================================================ */

  function notesExportCard(payload) {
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

  function setExportStatus(node, message, kind) {
    node.hidden = !message;
    node.textContent = message || "";
    node.className = "export-status" + (kind ? " is-" + kind : "");
  }

  function exportPdf(button, status) {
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

  function limitationsCard(payload) {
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
     Result rendering
     ============================================================ */

  function renderResults(payload, previewUrl) {
    var result = getResult(payload);
    clearNode(dom.results);

    dom.results.appendChild(summaryCard(payload));
    dom.results.appendChild(identityCard(payload));

    if (result.status === "analysis_complete") {
      var blocks = [
        elaCard(payload, previewUrl),
        metadataCard(payload),
        jpegCard(payload),
        measurementsCard(payload),
        pdfCard(payload)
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

  function displayPayload(payload, previewUrl, entryId, notes) {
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

  function historyContainsUrl(url) {
    if (!url) return false;
    for (var i = 0; i < state.history.length; i += 1) {
      if (state.history[i].previewUrl === url) return true;
    }
    return false;
  }

  function releaseUrl(url) {
    if (!url) return;
    if (state.displayed && state.displayed.previewUrl === url) return;
    if (historyContainsUrl(url)) return;
    URL.revokeObjectURL(url);
  }

  function findHistoryEntry(id) {
    if (!id) return null;
    for (var i = 0; i < state.history.length; i += 1) {
      if (state.history[i].id === id) return state.history[i];
    }
    return null;
  }

  function addHistory(payload, file) {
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

  function renderHistory() {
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

  function updateHistoryActive() {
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

  function restoreHistory(entry) {
    if (state.busy || !entry) return;
    displayPayload(entry.payload, entry.previewUrl, entry.id, entry.notes);
    dom.controlHint.classList.remove("is-error");
    dom.controlHint.textContent = "Restored examination from " + formatTimestamp(entry.timestamp) + ".";
    if (window.matchMedia && window.matchMedia("(max-width: 1040px)").matches) {
      dom.resultsPanel.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
    }
  }

  function clearHistory() {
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

  function isPreviewableImage(file) {
    return /^image\//.test(file.type || "") || /\.(jpe?g|png|bmp|tiff?|webp)$/i.test(file.name || "");
  }

  function setFile(file) {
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

  function clearExamination() {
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

  function setBusy(busy) {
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

  function showError(message) {
    dom.emptyState.hidden = true;
    dom.results.hidden = true;
    dom.errorState.hidden = false;
    dom.errorText.textContent = message;
  }

  function readElaQuality() {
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

  function analyze() {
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

  function checkService() {
    fetch(API_BASE + "/health", { cache: "no-store" }).then(function (response) {
      if (!response.ok) throw new Error("health check failed");
      return response.json();
    }).then(function (data) {
      var version = data && (data.version || data.software_version);
      state.softwareVersion = version || null;
      dom.serviceDot.className = "service__dot service__dot--online";
      dom.serviceText.textContent = "Engine ready" + (version ? " · v" + version : "");
      if (version) {
        dom.softwareVersion.hidden = false;
        dom.softwareVersion.textContent = "Engine v" + version;
        dom.footerVersion.textContent = "Engine software v" + version + " · Measurements, not verdicts.";
      }
    }).catch(function () {
      dom.serviceDot.className = "service__dot service__dot--offline";
      dom.serviceText.textContent = "Engine offline";
      dom.softwareVersion.hidden = true;
      dom.footerVersion.textContent = "Measurements, not verdicts.";
    });
  }

  /* ============================================================
     Initialisation
     ============================================================ */

  function init() {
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
    dom.toast = document.getElementById("toast");
    dom.serviceDot = document.getElementById("serviceDot");
    dom.serviceText = document.getElementById("serviceText");
    dom.softwareVersion = document.getElementById("softwareVersion");
    dom.footerVersion = document.getElementById("footerVersion");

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

    renderHistory();
    checkService();
  }

  document.readyState === "loading"
    ? document.addEventListener("DOMContentLoaded", init)
    : init();
}());
