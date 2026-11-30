(function () {
  "use strict";

  var API_BASE = "";
  var state = { file: null, previewUrl: null, busy: false, history: [], current: null };
  var dom = {};

  /* ---------- small helpers ---------- */

  function el(tag, className, content) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (content !== undefined && content !== null) node.textContent = content;
    return node;
  }

  function isNumber(n) { return typeof n === "number" && isFinite(n); }

  function round(n, digits) {
    if (!isNumber(n)) return null;
    var d = digits === undefined ? 2 : digits;
    return Number(n.toFixed(d));
  }

  function compact(n, digits) {
    if (!isNumber(n)) return null;
    var d = digits === undefined ? 2 : digits;
    return Number(n.toFixed(d)).toString();
  }

  function asPercent(ratio, digits) {
    if (!isNumber(ratio)) return null;
    return round(ratio * 100, digits === undefined ? 1 : digits) + "%";
  }

  function readSize(bytes) {
    if (!isNumber(bytes)) return null;
    var units = ["bytes", "KB", "MB", "GB"], i = 0, v = bytes;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i += 1; }
    return (i ? v.toFixed(v >= 100 ? 0 : 1) : v) + " " + units[i];
  }

  function clean(value, fallback) {
    return value === undefined || value === null || value === "" ? (fallback || "Not available") : String(value);
  }

  function escapeText(v) { return clean(v, "—"); }

  /* ---------- building blocks ---------- */

  function fact(label, value) {
    var wrap = el("div", "fact");
    wrap.appendChild(el("span", "fact__label", label));
    var isMissing = value === null || value === undefined;
    wrap.appendChild(el("strong", "fact__value" + (isMissing ? " is-missing" : ""), isMissing ? "Not available" : String(value)));
    return wrap;
  }

  function facts(items) {
    var grid = el("div", "facts");
    items.forEach(function (pair) { grid.appendChild(fact(pair[0], pair[1])); });
    return grid;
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
    requestAnimationFrame(function () { fill.style.width = pct + "%"; });
    bar.appendChild(fill);
    box.appendChild(bar);

    var scale = el("div", "meter__scale");
    scale.appendChild(el("span", "", leftLabel));
    scale.appendChild(el("span", "", rightLabel));
    box.appendChild(scale);

    if (note) box.appendChild(el("p", "meter__note", note));
    return box;
  }

  function card(title, subtitle, bodyNodes, id) {
    var wrap = el("section", "card");
    if (id) wrap.id = id;
    var head = el("div", "card__head");
    head.appendChild(el("h3", "", title));
    if (subtitle) head.appendChild(el("p", "", subtitle));
    wrap.appendChild(head);
    var body = el("div", "card__body");
    (Array.isArray(bodyNodes) ? bodyNodes : [bodyNodes]).forEach(function (n) { if (n) body.appendChild(n); });
    wrap.appendChild(body);
    return wrap;
  }

  function kvGrid(obj, order) {
    var table = el("table", "kv");
    var tbody = el("tbody");
    var keys = order ? order.filter(function (k) { return k in obj; }) : Object.keys(obj);
    keys.forEach(function (key) {
      var tr = el("tr");
      tr.appendChild(el("th", "kv__k", key));
      tr.appendChild(el("td", "kv__v", renderScalar(obj[key])));
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    return table;
  }

  function renderScalar(v) {
    if (v === null || v === undefined) return "—";
    if (typeof v === "boolean") return v ? "yes" : "no";
    if (typeof v === "object") return JSON.stringify(v);
    return String(v);
  }

  /* ---------- 1. summary banner ---------- */

  function summary(payload, result) {
    var box = el("div", "summary");
    var evidence = (result.analysis && result.analysis.evidence) || {};
    var scope = evidence.assessment || "NOT_DETERMINED";

    if (result.status === "pipeline_pending") {
      box.className = "summary summary--pending";
      box.appendChild(el("p", "summary__title", "This kind of file isn't examined yet"));
      box.appendChild(el("p", "", result.message || "We recognised the file but cannot analyse it yet."));
      return box;
    }

    box.appendChild(el("p", "summary__title", "Descriptive clues only"));
    var p = el("p", "",
      "We surface deterministic measurements and experimental indicators. This is not a verdict: nothing here proves a file is authentic or forged. Scope is " + scope + ".");
    box.appendChild(p);
    var chip = el("span", "scope-chip", scope);
    box.appendChild(chip);
    return box;
  }

  /* ---------- 2. file identity & reproducibility ---------- */

  function copyButton(text, label) {
    var btn = el("button", "copy-button", label || "Copy");
    btn.type = "button";
    btn.onclick = function () {
      if (navigator.clipboard) {
        navigator.clipboard.writeText(text).then(function () { toast("Copied"); });
      } else {
        toast("Clipboard unavailable");
      }
    };
    return btn;
  }

  function identityCard(payload, result) {
    var analysis = result.analysis || {};
    var info = analysis.image_info || {};
    var record = result.examination_record || {};
    var isImage = result.file_type === "image";
    var kind = result.file_type === "document" ? "Document" : isImage ? "Image" : result.file_type === "video" ? "Video" : "File";

    var body = [];

    body.push(facts([
      ["Filename", payload.filename],
      ["Kind", kind],
      ["Detected format", result.format],
      ["File size", readSize(payload.size_bytes) + (isNumber(payload.size_bytes) ? " (" + payload.size_bytes + " bytes)" : "")]
    ]));

    if (isImage) {
      body.push(facts([
        ["Image dimensions", (isNumber(info.width) && isNumber(info.height)) ? info.width + " × " + info.height + " px" : null],
        ["Color mode", info.color_mode],
        ["Bit depth", info.bit_depth],
        ["Has alpha", info.has_alpha === true ? "yes" : info.has_alpha === false ? "no" : null],
        ["EXIF orientation", info.orientation],
        ["ICC profile", info.icc_profile_present ? (info.icc_profile_description || "present") : "none"]
      ]));
    }

    // SHA-256
    if (record.sha256) {
      var shaRow = el("div", "sha");
      shaRow.appendChild(el("span", "sha__label", "SHA-256"));
      shaRow.appendChild(el("code", "sha__value", record.sha256));
      shaRow.appendChild(copyButton(record.sha256, "Copy"));
      body.push(shaRow);
    }

    body.push(facts([
      ["Examination ID", record.examination_id],
      ["UTC timestamp", record.timestamp_utc],
      ["Software version", record.software_version],
      ["Original filename", record.original_filename]
    ]));

    // Processor status pills
    var proc = record.processor_status || {};
    var pillWrap = el("div", "pills");
    pillWrap.appendChild(el("span", "pills__label", "Processor status"));
    var names = ["metadata", "entropy", "spatial", "ela", "jpeg_compression", "pdf"];
    names.forEach(function (name) {
      var info2 = proc[name] || {};
      var st = info2.status || "skipped";
      var pill = el("span", "pill pill--" + st, name + ": " + st);
      if (info2.error) pill.title = info2.error;
      pillWrap.appendChild(pill);
    });
    body.push(pillWrap);

    return card("File Identity & Reproducibility", "Reproducible identity + full examination record.", body, "card-identity");
  }

  /* ---------- 3. ELA visualization (JPEG) ---------- */

  function elaCard(result, originalUrl) {
    var ela = (result.analysis && result.analysis.ela) || null;
    if (!ela || !ela.ela_image_base64) return null;

    var isJpeg = result.format === "JPEG";
    var body = [];

    var controls = el("div", "ela-controls");

    var toggleWrap = el("div", "segmented");
    toggleWrap.setAttribute("role", "group");
    toggleWrap.setAttribute("aria-label", "View mode");
    var modes = [["side", "Side-by-Side"], ["ela", "ELA Only"], ["original", "Original"]];
    var stage;

    var gainWrap = el("div", "gain");
    var gainLabel = el("label", "", "Visualization gain");
    gainLabel.setAttribute("for", "elaGain");
    var gainInput = el("input");
    gainInput.type = "range"; gainInput.id = "elaGain"; gainInput.min = "1"; gainInput.max = "8"; gainInput.step = "0.1"; gainInput.value = "1";
    var gainOut = el("span", "gain__value", "1.0×");
    gainWrap.appendChild(gainLabel); gainWrap.appendChild(gainInput); gainWrap.appendChild(gainOut);
    gainWrap.appendChild(el("p", "tip", "Visualization gain is a CSS brightness filter applied to the derived ELA image only; it does not change measurements."));

    stage = el("div", "ela-stage ela-stage--side");
    var origPane = el("figure", "ela-pane");
    origPane.appendChild(el("figcaption", "", "Original"));
    var origImg = el("img");
    origImg.alt = "Original image";
    if (originalUrl) origImg.src = originalUrl;
    origPane.appendChild(origImg);

    var elaPane = el("figure", "ela-pane");
    elaPane.appendChild(el("figcaption", "", "ELA residual map"));
    var elaImg = el("img", "ela-img");
    elaImg.alt = "Error Level Analysis residual map; brighter regions differ more after recompression; not proof of editing";
    elaImg.src = ela.ela_image_base64;
    elaPane.appendChild(elaImg);

    stage.appendChild(origPane); stage.appendChild(elaPane);

    modes.forEach(function (m) {
      var b = el("button", "seg", m[1]);
      b.type = "button"; b.dataset.mode = m[0];
      if (m[0] === "side") b.classList.add("is-active");
      b.onclick = function () {
        stage.className = "ela-stage ela-stage--" + m[0];
        toggleWrap.querySelectorAll(".seg").forEach(function (x) { x.classList.remove("is-active"); });
        b.classList.add("is-active");
      };
      toggleWrap.appendChild(b);
    });

    controls.appendChild(toggleWrap);
    controls.appendChild(gainWrap);
    body.push(controls);
    body.push(stage);

    gainInput.oninput = function () {
      var v = Number(gainInput.value);
      gainOut.textContent = v.toFixed(1) + "×";
      elaImg.style.filter = "brightness(" + v + ")";
    };

    // Download ELA PNG
    var dl = el("button", "copy-button", "Download ELA PNG");
    dl.type = "button";
    dl.onclick = function () { downloadDataUri(ela.ela_image_base64, "lfdie-ela-" + (result.examination_record && result.examination_record.examination_id || "map") + ".png"); };
    body.push(dl);

    // residual meters
    body.push(meter("ELA anomaly score", compact(ela.anomaly_score, 2), null, "lower", "higher", "Mean per-pixel difference after recompression; descriptive only."));
    body.push(facts([
      ["Quality used", ela.quality],
      ["Mean residual", compact(ela.mean_residual, 4)],
      ["Max residual", compact(ela.max_residual, 4)],
      ["Nonzero ratio", asPercent(ela.nonzero_ratio, 1)],
      ["Visualization size", (ela.visualization_width || 0) + " × " + (ela.visualization_height || 0) + " px"]
    ]));

    body.push(el("p", "tip",
      "Error Level Analysis recompresses the image and measures pixel-level differences. Brighter regions differ more after recompression. This is a clue, not proof of manipulation; compression history and editing styles produce ELA patterns too."));

    return card(
      "ELA Visualization" + (isJpeg ? " (JPEG)" : ""),
      "Original vs error-level-analysis residual map.",
      body, "card-ela");
  }

  function downloadDataUri(uri, filename) {
    var a = document.createElement("a");
    a.href = uri; a.download = filename;
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
  }

  /* ---------- 4. metadata examination ---------- */

  function metadataCard(result) {
    var analysis = result.analysis || {};
    var meta = analysis.metadata || null;
    var isPdf = result.file_type === "document";
    if (!meta) return null;

    var body = [];

    if (isPdf) {
      body.push(facts([
        ["Title", meta.title], ["Author", meta.author], ["Subject", meta.subject],
        ["Creator", meta.creator], ["Producer", meta.producer],
        ["Creation date", meta.creation_date], ["Modification date", meta.modification_date],
        ["PDF version", meta.pdf_version], ["Page count", meta.page_count],
        ["Encrypted", meta.is_encrypted], ["Embedded files", meta.embedded_file_count],
        ["Has signatures", meta.has_signatures]
      ]));
      if (meta.embedded_fonts && meta.embedded_fonts.length) {
        body.push(el("p", "meta-label", "Embedded fonts"));
        var chips = el("div", "chips");
        meta.embedded_fonts.forEach(function (f) { chips.appendChild(el("span", "chip", f)); });
        body.push(chips);
      }
    } else {
      var exifOrder = ["make", "model", "lens_model", "datetime_original", "datetime_digitized", "datetime", "software",
        "exposure_time", "f_number", "iso", "focal_length", "flash", "orientation", "gps_present", "gps_coordinates", "thumbnail_present"];
      var exif = {};
      exifOrder.forEach(function (k) { exif[k] = meta[k]; });
      body.push(el("p", "meta-label", "EXIF"));
      body.push(kvGrid(exif, exifOrder));

      var png = meta.png_text_chunks || {};
      body.push(el("p", "meta-label", "PNG text chunks"));
      if (Object.keys(png).length) body.push(kvGrid(png));
      else body.push(el("p", "tip", "None."));

      body.push(facts([
        ["JPEG comment", meta.jpeg_comment],
        ["XMP present", meta.xmp_present],
        ["IPTC present", meta.iptc_present],
        ["ICC profile", (analysis.image_info && analysis.image_info.icc_profile_present) ? "present" : "none"]
      ]));
    }

    // present / missing
    var missing = meta.missing_fields || [];
    var present = meta.present_fields || [];
    var lists = el("div", "two-col");
    var presentBox = el("div");
    presentBox.appendChild(el("p", "meta-label", "Present fields"));
    presentBox.appendChild(el("p", "tip", present.length ? present.join(", ") : "None detected."));
    var missingBox = el("div");
    missingBox.appendChild(el("p", "meta-label", "Missing fields"));
    missingBox.appendChild(el("p", "tip", missing.length ? missing.join(", ") : "None — all tracked fields present."));
    lists.appendChild(presentBox); lists.appendChild(missingBox);
    body.push(lists);

    body.push(el("p", "tip", "Absence of metadata does not prove manipulation; presence of editing-software tags does not prove alteration. Embedded timestamps do not guarantee timezone accuracy."));

    var caveats = meta.caveats || [];
    if (caveats.length) {
      var details = el("details", "raw");
      details.appendChild(el("summary", "", "Metadata caveats"));
      var ul = el("ul", "limits");
      caveats.forEach(function (c) { ul.appendChild(el("li", "", c)); });
      details.appendChild(ul);
      body.push(details);
    }

    return card("Metadata Examination", "Embedded EXIF / XMP / ICC / PNG chunks, or PDF document info. Missing ≠ manipulation.", body, "card-metadata");
  }

  /* ---------- 5. JPEG characterization ---------- */

  function jpegCard(result) {
    var jpeg = (result.analysis && result.analysis.jpeg_compression) || null;
    if (!jpeg) return null;
    var data = jpeg.jpeg || {};
    var qs = jpeg.quantization_statistics || {};
    var body = [];

    body.push(facts([
      ["Estimated quality", data.estimated_quality === null || data.estimated_quality === undefined ? "Unknown" : data.estimated_quality + " / 100"],
      ["Quantization table count", data.quantization_table_count],
      ["Components", data.component_count],
      ["Quantization min", qs.minimum],
      ["Quantization max", qs.maximum],
      ["Quantization mean", qs.mean]
    ]));

    if (data.components && data.components.length) {
      body.push(el("p", "meta-label", "Subsampling components"));
      var chips = el("div", "chips");
      data.components.forEach(function (c) {
        chips.appendChild(el("span", "chip", "id " + c.component_id + " · h" + c.horizontal_sampling + " v" + c.vertical_sampling));
      });
      body.push(chips);
    }

    // collapsible 8x8 luminance quantization matrix
    var lum = null;
    if (data.quantization_tables) {
      var keys = Object.keys(data.quantization_tables);
      var k0 = keys.indexOf("0") !== -1 ? "0" : keys[0];
      lum = data.quantization_tables[k0];
    }
    if (lum && lum.length === 64) {
      var details = el("details", "raw");
      details.appendChild(el("summary", "", "8×8 luminance quantization matrix"));
      var table = el("table", "matrix");
      for (var r = 0; r < 8; r++) {
        var tr = el("tr");
        for (var cc = 0; cc < 8; cc++) tr.appendChild(el("td", "", lum[r * 8 + cc]));
        table.appendChild(tr);
      }
      details.appendChild(table);
      body.push(details);
    }

    body.push(el("p", "tip", "Estimated quality is inferred from quantization tables; custom encoder tables can mislead. JPEG characterization is not proof of manipulation."));
    return card("JPEG Characterization", "Estimated quality, quantization tables, subsampling.", body, "card-jpeg");
  }

  /* ---------- 6. descriptive measurements ---------- */

  function measurementsCard(result) {
    var analysis = result.analysis || {};
    var entropy = analysis.entropy || {};
    var spatial = analysis.spatial || {};
    if (!analysis.entropy && !analysis.spatial) return null;

    var body = [
      meter("Entropy", compact(entropy.entropy, 2) + " / 8", isNumber(entropy.entropy) ? entropy.entropy / 8 : null, "plain", "busy",
        "Shannon entropy of the intensity distribution; describes variety, not authenticity."),
      meter("Edge density", asPercent(entropy.edge_density, 1) || "Not available", isNumber(entropy.edge_density) ? entropy.edge_density : null, "smooth", "lots of lines",
        "Proportion of pixels detected as edges."),
      meter("Spatial variance", compact(spatial.spatial_variance, 2), null, "smooth", "rough",
        "Variance of the Laplacian response; local texture. No fixed 'normal'.")
    ];
    body.push(el("p", "tip", "Deterministic, descriptive measurements. They are not standalone manipulation detectors."));
    return card("Descriptive Measurements", "Entropy · Edge Density · Spatial Variance.", body, "card-measurements");
  }

  /* ---------- 7. PDF structural & page consistency ---------- */

  function pdfCard(result) {
    var analysis = result.analysis || {};
    if (!analysis.total_pages) return null;
    var pages = analysis.pages || [];
    var consistency = analysis.document_consistency || {};
    var review = consistency.review_candidates || [];

    var body = [];
    body.push(facts([
      ["Total pages", analysis.total_pages],
      ["Pages analyzed", analysis.pages_analyzed],
      ["Truncated", analysis.truncated === true ? "yes (page cap)" : "no"],
      ["Review candidates (experimental)", review.length ? review.join(", ") : "none"]
    ]));

    if (review.length) {
      body.push(el("p", "tip", "Some pages differ statistically from the rest. Often legitimate (cover, scanned insert, layout). Worth a second look; not proof."));
    }

    if (pages.length) {
      var wrap = el("div", "table-wrap");
      var table = el("table");
      var thead = el("thead");
      var hr = el("tr");
      ["Page", "Dimensions", "Rotation", "Text chars", "Images", "Fonts", "Category", "Entropy", "Edges", "Spatial variance", "Review candidate"]
        .forEach(function (h) { hr.appendChild(el("th", "", h)); });
      thead.appendChild(hr); table.appendChild(thead);
      var tbody = el("tbody");
      pages.forEach(function (page) {
        var tr = el("tr");
        var isReview = review.indexOf(page.page) !== -1;
        if (isReview) tr.className = "is-review";
        tr.appendChild(el("td", "", page.page));
        tr.appendChild(el("td", "", (page.width || 0) + " × " + (page.height || 0)));
        tr.appendChild(el("td", "", page.rotation));
        tr.appendChild(el("td", "", page.text_char_count));
        tr.appendChild(el("td", "", page.embedded_image_count));
        tr.appendChild(el("td", "", page.font_count));
        tr.appendChild(el("td", "", page.page_category_hint));
        tr.appendChild(el("td", "", clean(compact(page.entropy && page.entropy.entropy, 2), "-")));
        tr.appendChild(el("td", "", clean(asPercent(page.entropy && page.entropy.edge_density, 1), "-")));
        tr.appendChild(el("td", "", clean(compact(page.spatial && page.spatial.spatial_variance, 2), "-")));
        tr.appendChild(el("td", "", isReview ? "Yes" : "—"));
        tbody.appendChild(tr);
      });
      table.appendChild(tbody); wrap.appendChild(table); body.push(wrap);
    }

    body.push(el("p", "tip", "Experimental page-deviation analysis. Statistical differences can reflect legitimate page layout; review candidates are not proof of manipulation."));
    return card("PDF Structural & Page Consistency", "Document metadata + full per-page table.", body, "card-pdf");
  }

  /* ---------- 8. examiner notes & export ---------- */

  function notesExportCard(result) {
    var body = [];

    var noteWrap = el("div", "notes");
    noteWrap.appendChild(el("p", "tip", "Human-authored examiner notes. These are separate from machine-generated measurements and are never produced by the analysis pipeline."));
    var ta = el("textarea", "notes__area");
    ta.id = "examinerNotes";
    ta.rows = 5;
    ta.placeholder = "Examiner notes: context, caveats, follow-up, conclusions a human is responsible for…";
    ta.setAttribute("aria-label", "Examiner notes (human-authored)");
    noteWrap.appendChild(ta);
    body.push(noteWrap);

    var row = el("div", "btn-row");

    var jsonBtn = el("button", "primary-button inline", "Export JSON Record");
    jsonBtn.type = "button";
    jsonBtn.onclick = function () { exportJson(result); };
    row.appendChild(jsonBtn);

    var pdfBtn = el("button", "primary-button inline", "Export PDF Report");
    pdfBtn.type = "button";
    pdfBtn.onclick = function () { exportPdf(result); };
    row.appendChild(pdfBtn);

    body.push(row);
    body.push(el("p", "tip", "JSON record = machine outputs + your notes. PDF report = clean readable forensic report; examiner notes clearly separated."));

    return card("Examiner Notes & Export", "Notes are human-authored and explicitly separate from machine outputs.", body, "card-export");
  }

  function currentNotes() {
    var ta = document.getElementById("examinerNotes");
    return ta ? ta.value : "";
  }

  function exportJson(result) {
    var record = {
      examination: result,
      examiner_notes: currentNotes(),
      examiner_notes_note: "Human-authored; not machine output.",
      exported_at_utc: new Date().toISOString()
    };
    var blob = new Blob([JSON.stringify(record, null, 2)], { type: "application/json" });
    var url = URL.createObjectURL(blob);
    var id = (result.examination_record && result.examination_record.examination_id) || "record";
    downloadDataUri(url, "lfdie-report-" + id + ".json");
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function exportPdf(result) {
    var payload = { examination: result, examiner_notes: currentNotes() };
    fetch(API_BASE + "/export/pdf", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    })
      .then(function (response) {
        if (!response.ok) throw new Error("PDF export failed (code " + response.status + ").");
        return response.blob();
      })
      .then(function (blob) {
        var url = URL.createObjectURL(blob);
        var id = (result.examination_record && result.examination_record.examination_id) || "report";
        downloadDataUri(url, "lfdie-report-" + id + ".pdf");
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        toast("PDF report downloaded");
      })
      .catch(function (error) { toast(error.message || "PDF export failed"); });
  }

  /* ---------- 9. limitations + raw JSON ---------- */

  function limitationsCard(result) {
    var analysis = result.analysis || {};
    var engine = analysis.evidence || {};
    var list = (result.limitations && result.limitations.length ? result.limitations : engine.limitations) || [];
    list = list.concat(engine.limitations && result.limitations ? engine.limitations : []);
    list = list.filter(function (v, i, a) { return a.indexOf(v) === i; });
    if (!list.length) return null;
    var ol = el("ol", "limits");
    list.forEach(function (item) { ol.appendChild(el("li", "", item)); });
    return card("Limitations", null, ol, "card-limitations");
  }

  function rawCard(payload) {
    var raw = JSON.stringify(payload, null, 2);
    var details = el("details", "raw");
    details.appendChild(el("summary", "", "Raw JSON inspector"));
    var body = el("div", "raw__body");
    var copy = el("button", "copy-button", "Copy the data");
    copy.type = "button";
    copy.onclick = function () {
      if (navigator.clipboard) navigator.clipboard.writeText(raw).then(function () { toast("Copied to clipboard"); });
    };
    body.appendChild(copy);
    body.appendChild(el("pre", "", raw));
    details.appendChild(body);
    return details;
  }

  /* ---------- main render ---------- */

  function renderResults(payload, originalUrl) {
    var result = payload.result || payload || {};
    var analysis = result.analysis || {};

    dom.results.innerHTML = "";
    dom.results.appendChild(summary(payload, result));

    if (result.status === "pipeline_pending") {
      dom.results.appendChild(rawCard(payload));
      return;
    }

    var empty = !Object.keys(analysis).length;
    if (empty) {
      dom.results.appendChild(card("What we could check", null, el("p", "tip", result.message || "We recognised this file, but checking it is not available yet.")));
      dom.results.appendChild(rawCard(payload));
      return;
    }

    dom.results.appendChild(identityCard(payload, result));

    var blocks = [
      elaCard(result, originalUrl),
      metadataCard(result),
      jpegCard(result),
      measurementsCard(result),
      pdfCard(result),
      notesExportCard(result),
      limitationsCard(result)
    ];
    blocks.forEach(function (node) { if (node) dom.results.appendChild(node); });

    dom.results.appendChild(rawCard(payload));
  }

  /* ---------- session history ---------- */

  function addHistory(payload, originalUrl) {
    var result = payload.result || payload || {};
    var record = result.examination_record || {};
    var entry = {
      id: record.examination_id || String(Date.now()),
      filename: payload.filename || record.original_filename || "file",
      format: result.format || "—",
      sha256: record.sha256 || "",
      timestamp_utc: record.timestamp_utc || "",
      payload: payload,
      originalUrl: originalUrl || null
    };
    state.history.unshift(entry);
    renderHistory();
  }

  function renderHistory() {
    dom.historyList.innerHTML = "";
    dom.historyEmpty.hidden = state.history.length > 0;
    state.history.forEach(function (entry) {
      var li = el("li", "history__item");
      var btn = el("button", "history__btn");
      btn.type = "button";
      btn.appendChild(el("strong", "", entry.filename));
      var meta = el("span", "history__meta", entry.format + " · " + (entry.sha256 ? entry.sha256.slice(0, 12) + "…" : "") + (entry.timestamp_utc ? " · " + entry.timestamp_utc : ""));
      btn.appendChild(meta);
      btn.onclick = function () { renderResults(entry.payload, entry.originalUrl); dom.results.hidden = false; dom.emptyState.hidden = true; dom.errorState.hidden = true; };
      li.appendChild(btn);
      dom.historyList.appendChild(li);
    });
  }

  /* ---------- file handling ---------- */

  function setFile(file) {
    if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
    state.file = file || null;
    state.previewUrl = null;

    dom.controlHint.classList.remove("is-error");

    if (!file) {
      dom.fileCard.hidden = true;
      dom.analyzeBtn.disabled = true;
      dom.controlHint.textContent = "Choose a file to begin.";
      // clear the input so the same file can be re-selected
      dom.fileInput.value = "";
      return;
    }

    dom.fileCard.hidden = false;
    dom.fileName.textContent = file.name;
    dom.fileMeta.textContent = (readSize(file.size) || "Unknown size") + " · " + (file.type || file.name.split(".").pop().toUpperCase());

    dom.filePreview.innerHTML = "";
    if (/^image\//.test(file.type) || /\.(jpe?g|png|bmp|tiff?|webp)$/i.test(file.name)) {
      state.previewUrl = URL.createObjectURL(file);
      var img = el("img");
      img.src = state.previewUrl;
      img.alt = "Preview of " + file.name;
      dom.filePreview.appendChild(img);
    } else {
      dom.filePreview.textContent = file.name.split(".").pop().toUpperCase();
    }

    dom.analyzeBtn.disabled = false;
    dom.controlHint.textContent = "Ready. Set ELA quality and click “Examine this file”.";
  }

  function clearExamination() {
    state.current = null;
    dom.results.innerHTML = "";
    dom.results.hidden = true;
    dom.errorState.hidden = true;
    dom.emptyState.hidden = false;
    setFile(null);
    dom.controlHint.textContent = "Choose a file to begin.";
    toast("Examination cleared");
  }

  function setBusy(busy) {
    state.busy = busy;
    dom.analyzeBtn.disabled = busy || !state.file;
    dom.analyzeBtn.querySelector("span").textContent = busy ? "Examining…" : "Examine this file";
    dom.progress.hidden = !busy;
    if (busy) {
      dom.controlHint.classList.remove("is-error");
      dom.controlHint.textContent = "Reading your file…";
    }
  }

  function showError(message) {
    dom.emptyState.hidden = true;
    dom.results.hidden = true;
    dom.errorState.hidden = false;
    dom.errorText.textContent = message;
  }

  function readElaQuality() {
    var v = Number(dom.elaQuality.value);
    if (!isFinite(v)) v = 90;
    v = Math.round(v);
    if (v < 50) v = 50;
    if (v > 99) v = 99;
    return v;
  }

  function analyze() {
    if (!state.file || state.busy) return;
    setBusy(true);

    var form = new FormData();
    form.append("file", state.file, state.file.name);
    form.append("ela_quality", String(readElaQuality()));

    var originalUrl = state.previewUrl;

    fetch(API_BASE + "/analyze", { method: "POST", body: form, headers: { Accept: "application/json" } })
      .then(function (response) {
        return response.json().catch(function () { return null; }).then(function (data) {
          if (!response.ok) {
            var detail = data && data.detail;
            if (Array.isArray(detail)) detail = detail.map(function (i) { return i.msg || JSON.stringify(i); }).join("; ");
            throw new Error(detail || "The workstation replied with an error (code " + response.status + ").");
          }
          return data;
        });
      })
      .then(function (payload) {
        state.current = payload;
        renderResults(payload, originalUrl);
        addHistory(payload, originalUrl);
        dom.emptyState.hidden = true;
        dom.errorState.hidden = true;
        dom.results.hidden = false;
        dom.controlHint.textContent = "Done. Review measurements; add examiner notes; export.";
        dom.results.scrollIntoView({ behavior: "smooth", block: "start" });
      })
      .catch(function (error) {
        showError(error.name === "TypeError"
          ? "We couldn't reach the workstation. Make sure it is running, then try again."
          : error.message);
        dom.controlHint.textContent = "The examination did not finish.";
        dom.controlHint.classList.add("is-error");
      })
      .finally(function () { setBusy(false); });
  }

  function toast(message) {
    dom.toast.textContent = message;
    dom.toast.hidden = false;
    setTimeout(function () { dom.toast.hidden = true; }, 1800);
  }

  function checkService() {
    fetch(API_BASE + "/api/v1/health", { cache: "no-store" })
      .catch(function () { return fetch(API_BASE + "/health", { cache: "no-store" }); })
      .then(function (response) {
        if (!response || !response.ok) throw new Error();
        dom.serviceDot.className = "service__dot service__dot--online";
        dom.serviceText.textContent = "Ready";
      })
      .catch(function () {
        dom.serviceDot.className = "service__dot service__dot--offline";
        dom.serviceText.textContent = "Workstation offline";
      });
  }

  function init() {
    dom.dropzone = document.getElementById("dropzone");
    dom.fileInput = document.getElementById("fileInput");
    dom.fileCard = document.getElementById("fileCard");
    dom.filePreview = document.getElementById("filePreview");
    dom.fileName = document.getElementById("fileName");
    dom.fileMeta = document.getElementById("fileMeta");
    dom.removeFile = document.getElementById("removeFile");
    dom.analyzeBtn = document.getElementById("analyzeBtn");
    dom.clearBtn = document.getElementById("clearBtn");
    dom.elaQuality = document.getElementById("elaQuality");
    dom.progress = document.getElementById("progress");
    dom.controlHint = document.getElementById("controlHint");
    dom.emptyState = document.getElementById("emptyState");
    dom.errorState = document.getElementById("errorState");
    dom.errorText = document.getElementById("errorText");
    dom.retryBtn = document.getElementById("retryBtn");
    dom.results = document.getElementById("results");
    dom.toast = document.getElementById("toast");
    dom.serviceDot = document.getElementById("serviceDot");
    dom.serviceText = document.getElementById("serviceText");
    dom.historyList = document.getElementById("historyList");
    dom.historyEmpty = document.getElementById("historyEmpty");

    dom.dropzone.onclick = function () { dom.fileInput.click(); };
    dom.dropzone.onkeydown = function (event) {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); dom.fileInput.click(); }
    };
    ["dragenter", "dragover"].forEach(function (name) {
      dom.dropzone.addEventListener(name, function (event) { event.preventDefault(); dom.dropzone.classList.add("is-dragover"); });
    });
    ["dragleave", "drop"].forEach(function (name) {
      dom.dropzone.addEventListener(name, function (event) { event.preventDefault(); dom.dropzone.classList.remove("is-dragover"); });
    });
    dom.dropzone.ondrop = function (event) { if (event.dataTransfer.files.length) setFile(event.dataTransfer.files[0]); };
    dom.fileInput.onchange = function () { if (dom.fileInput.files.length) setFile(dom.fileInput.files[0]); };
    // Fix: clear input so the same file can be re-selected after removal
    dom.removeFile.onclick = function () { setFile(null); };
    dom.analyzeBtn.onclick = analyze;
    dom.clearBtn.onclick = clearExamination;
    dom.retryBtn.onclick = analyze;

    renderHistory();
    checkService();
  }

  document.readyState === "loading"
    ? document.addEventListener("DOMContentLoaded", init)
    : init();
}());
