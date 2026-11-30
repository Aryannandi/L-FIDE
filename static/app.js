(function () {
  "use strict";

  var API_BASE = "";
  var state = { file: null, previewUrl: null, busy: false };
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

  function card(title, subtitle, bodyNodes) {
    var wrap = el("section", "card");
    var head = el("div", "card__head");
    head.appendChild(el("h3", "", title));
    if (subtitle) head.appendChild(el("p", "", subtitle));
    wrap.appendChild(head);
    var body = el("div", "card__body");
    (Array.isArray(bodyNodes) ? bodyNodes : [bodyNodes]).forEach(function (n) { if (n) body.appendChild(n); });
    wrap.appendChild(body);
    return wrap;
  }

  /* ---------- result cards ---------- */

  function summary(payload, result) {
    var box = el("div", "summary");

    if (result.status === "pipeline_pending") {
      box.className = "summary summary--pending";
      box.appendChild(el("p", "summary__title", "This kind of file isn't checked yet"));
      box.appendChild(el("p", "", result.message || "We recognised the file but cannot analyse it yet."));
      return box;
    }

    box.appendChild(el("p", "summary__title", "What we noticed"));
    box.appendChild(el("p", "", "We found patterns worth a closer look. This tool does not say whether a file is genuine or edited, so treat what follows as clues, not a conclusion."));
    return box;
  }

  function fileCard(payload, result, analysis) {
    var image = (analysis.jpeg_compression && analysis.jpeg_compression.image) || {};
    var kind = result.file_type === "document" ? "Document"
      : result.file_type === "image" ? "Picture"
      : result.file_type === "video" ? "Video"
      : "File";

    return card("The file", null, facts([
      ["Name", payload.filename],
      ["Kind", kind],
      ["Format", result.format],
      ["Size", readSize(payload.size_bytes)],
      ["Width × height", image.width && image.height ? image.width + " × " + image.height + " px" : null],
      ["Status", result.status === "analysis_complete" ? "Checked" : clean(result.status)]
    ]));
  }

  function detailCard(analysis) {
    var entropy = analysis.entropy;
    if (!entropy) return null;

    var nodes = [];

    nodes.push(meter(
      "Detail and variety",
      compact(entropy.entropy, 2) + " / 8",
      integrity(entropy.entropy, 8),
      "plain",
      "busy",
      "How many different shades of light and dark appear. A busy photo scores high; a flat, plain image scores low."
    ));

    nodes.push(meter(
      "Sharp edges",
      asPercent(entropy.edge_density, 1) || "Not available",
      integrity(entropy.edge_density, 1),
      "smooth",
      "lots of lines",
      "How much of the picture is made up of lines and outlines, like fences, text, or crisp objects."
    ));

    return card(
      "How much detail is in the picture",
      "Two simple measures of what the picture contains.",
      nodes
    );
  }

  function editingCard(analysis) {
    var ela = analysis.ela;
    if (!ela) return null;

    var nodes = [
      meter(
        "Average difference after re-saving",
        compact(ela.mean_residual, 2) + " / 255",
        integrity(ela.mean_residual, 255),
        "almost none",
        "large",
        "We save the picture again and compare it to the original. Edited areas often change a little more than untouched ones."
      ),
      meter(
        "Biggest difference found",
        compact(ela.max_residual, 2) + " / 255",
        integrity(ela.max_residual, 255),
        "small",
        "big",
        "The largest single change anywhere in the picture."
      ),
      meter(
        "How much of the picture changed",
        asPercent(ela.nonzero_ratio, 1) || "Not available",
        integrity(ela.nonzero_ratio, 1),
        "little",
        "most of it",
        "The share of the picture where the re-saved copy differs at all. Even a healthy photo usually shows some change."
      )
    ];

    nodes.push(el("p", "tip", "A noticeable difference is a hint to look closer — it is not proof that anything was changed."));

    return card(
      "Signs it may have been re-saved or edited",
      "A check that compares the picture with a fresh copy of itself.",
      nodes
    );
  }

  function textureCard(analysis) {
    var spatial = analysis.spatial;
    if (!spatial) return null;

    var nodes = [ meter(
      "Local texture",
      compact(spatial.spatial_variance, 2),
      null,
      "smooth areas",
      "rough, detailed areas",
      "How much nearby pixels differ from each other. High on textured surfaces like grass or fabric, low on smooth ones like sky or walls."
    ) ];
    nodes.push(el("p", "tip", "There is no fixed 'normal' for this number — it depends entirely on what the picture shows."));

    return card("Texture and smoothness", null, nodes);
  }

  function jpegCard(analysis) {
    var jpeg = analysis.jpeg_compression;
    if (!jpeg) return null;

    var data = jpeg.jpeg || {};
    var nodes = [];

    nodes.push(meter(
      "Saved at quality",
      data.estimated_quality === null || data.estimated_quality === undefined ? "Unknown" : data.estimated_quality + " / 100",
      data.estimated_quality === null || data.estimated_quality === undefined ? 0 : data.estimated_quality / 100,
      "heavily compressed",
      "high quality",
      "An estimate of the quality setting used the last time this picture was saved. Lower quality means more compression, and more visible blockiness."
    ));

    nodes.push(el("p", "tip", "This is only an estimate, because some programs save pictures using their own custom settings."));

    return card("How this picture was saved", null, nodes);
  }

  function pdfCard(analysis) {
    if (!analysis.total_pages) return null;

    var nodes = [ facts([["Pages in the document", analysis.total_pages]]) ];
    var pages = analysis.pages || [];
    var consistency = analysis.document_consistency || {};
    var review = consistency.review_candidates || [];

    if (review.length) {
      nodes.push(el("p", "tip", "Some pages look different from the rest of the document. That is often completely normal — for example, a cover page or a scanned insert. It simply means these pages are worth a second look."));
      var chips = el("div", "chips");
      review.forEach(function (page) { chips.appendChild(el("span", "chip", "Page " + page)); });
      nodes.push(chips);
    } else if (pages.length) {
      nodes.push(el("p", "tip", "All pages look broadly similar in detail and texture."));
    }

    if (pages.length) {
      var wrap = el("div", "table-wrap");
      var table = el("table");
      var thead = el("thead");
      var hr = el("tr");
      ["Page", "Detail", "Edges", "Texture", "Look closely"].forEach(function (h) { hr.appendChild(el("th", "", h)); });
      thead.appendChild(hr);
      table.appendChild(thead);
      var tbody = el("tbody");
      pages.forEach(function (page) {
        var tr = el("tr");
        var isReview = review.indexOf(page.page) !== -1;
        if (isReview) tr.className = "is-review";
        tr.appendChild(el("td", "", page.page));
        tr.appendChild(el("td", "", clean(compact(page.entropy && page.entropy.entropy, 2), "-")));
        tr.appendChild(el("td", "", clean(asPercent(page.entropy && page.entropy.edge_density, 1), "-")));
        tr.appendChild(el("td", "", clean(compact(page.spatial && page.spatial.spatial_variance, 2), "-")));
        tr.appendChild(el("td", "", isReview ? "Yes" : "—"));
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      wrap.appendChild(table);
      nodes.push(wrap);
    }

    return card("Going through the pages", "How each page compares to the others in the same document.", nodes);
  }

  function limitsCard(result, analysis) {
    var engine = analysis.evidence || {};
    var list = (result.limitations && result.limitations.length ? result.limitations : engine.limitations) || [];
    if (!list.length) return null;
    var ol = el("ol", "limits");
    list.forEach(function (item) { ol.appendChild(el("li", "", item)); });
    return card("Good to know about these results", null, ol);
  }

  function rawCard(payload) {
    var raw = JSON.stringify(payload, null, 2);
    var details = el("details", "raw");
    var summaryNode = el("summary", "", "Show the raw numbers (for experts)");
    details.appendChild(summaryNode);

    var body = el("div", "raw__body");
    var copy = el("button", "copy-button", "Copy the data");
    copy.type = "button";
    copy.onclick = function () {
      if (navigator.clipboard) {
        navigator.clipboard.writeText(raw).then(function () { toast("Copied to clipboard"); });
      }
    };
    body.appendChild(copy);
    body.appendChild(el("pre", "", raw));
    details.appendChild(body);
    return details;
  }

  /* ---------- main render ---------- */

  function integrity(value, max) {
    if (!isNumber(value) || !isNumber(max) || max === 0) return null;
    return value / max;
  }

  function renderResults(payload) {
    var result = payload.result || {};
    var analysis = result.analysis || {};

    dom.results.innerHTML = "";
    dom.results.appendChild(summary(payload, result));

    if (result.status === "pipeline_pending") {
      dom.results.appendChild(rawCard(payload));
      return;
    }

    var empty = !Object.keys(analysis).length;
    if (empty) {
      dom.results.appendChild(card(
        "What we could check",
        null,
        el("p", "tip", result.message || "We recognised this file, but checking it is not available yet.")
      ));
      dom.results.appendChild(rawCard(payload));
      return;
    }

    dom.results.appendChild(fileCard(payload, result, analysis));

    var blocks = [
      detailCard(analysis),
      editingCard(analysis),
      textureCard(analysis),
      jpegCard(analysis),
      pdfCard(analysis),
      limitsCard(result, analysis)
    ];
    blocks.forEach(function (node) { if (node) dom.results.appendChild(node); });

    dom.results.appendChild(rawCard(payload));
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
    dom.controlHint.textContent = "Looks good. Click “Check this file” when ready.";
  }

  function setBusy(busy) {
    state.busy = busy;
    dom.analyzeBtn.disabled = busy || !state.file;
    dom.analyzeBtn.querySelector("span").textContent = busy ? "Looking closely…" : "Check this file";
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

  function analyze() {
    if (!state.file || state.busy) return;
    setBusy(true);

    var form = new FormData();
    form.append("file", state.file, state.file.name);

    fetch(API_BASE + "/analyze", { method: "POST", body: form, headers: { Accept: "application/json" } })
      .then(function (response) {
        return response.json().catch(function () { return null; }).then(function (data) {
          if (!response.ok) {
            var detail = data && data.detail;
            if (Array.isArray(detail)) detail = detail.map(function (i) { return i.msg || JSON.stringify(i); }).join("; ");
            throw new Error(detail || "The tool replied with an error (code " + response.status + ").");
          }
          return data;
        });
      })
      .then(function (payload) {
        renderResults(payload);
        dom.emptyState.hidden = true;
        dom.errorState.hidden = true;
        dom.results.hidden = false;
        dom.controlHint.textContent = "Done. Scroll down (or right) to see what we found.";
        dom.results.scrollIntoView({ behavior: "smooth", block: "start" });
      })
      .catch(function (error) {
        showError(error.name === "TypeError"
          ? "We couldn't reach the checking tool. Make sure it is running, then try again."
          : error.message);
        dom.controlHint.textContent = "The check did not finish.";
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
    fetch(API_BASE + "/health", { cache: "no-store" })
      .then(function (response) {
        if (!response.ok) throw new Error();
        dom.serviceDot.className = "service__dot service__dot--online";
        dom.serviceText.textContent = "Ready to check files";
      })
      .catch(function () {
        dom.serviceDot.className = "service__dot service__dot--offline";
        dom.serviceText.textContent = "Tool is offline";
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
    dom.removeFile.onclick = function () { setFile(null); };
    dom.analyzeBtn.onclick = analyze;
    dom.retryBtn.onclick = analyze;

    checkService();
  }

  document.readyState === "loading"
    ? document.addEventListener("DOMContentLoaded", init)
    : init();
}());
