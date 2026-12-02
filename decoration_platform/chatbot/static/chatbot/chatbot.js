(function () {
  "use strict";
  var root = document.getElementById("chatbot");
  if (!root) return;

  var panel = root.querySelector(".cb-panel");
  var toggle = root.querySelector(".cb-toggle");
  var closeBtn = root.querySelector(".cb-close");
  var log = root.querySelector(".cb-log");
  var form = root.querySelector(".cb-form");
  var input = root.querySelector(".cb-input");
  var replyUrl = root.dataset.replyUrl;
  var historyUrl = root.dataset.historyUrl;
  var welcome = root.dataset.welcome;
  var loaded = false;
  var lastFocus = null;

  function csrf() {
    var m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.content : "";
  }

  function add(role, text, links) {
    var row = document.createElement("div");
    row.className = "cb-msg cb-" + role;
    var bubble = document.createElement("div");
    bubble.className = "cb-bubble";
    bubble.textContent = text; // textContent: never inject HTML from the server
    row.appendChild(bubble);
    if (links && links.length) {
      var wrap = document.createElement("div");
      wrap.className = "cb-links";
      links.forEach(function (l) {
        var a = document.createElement("a");
        a.href = l.url;
        a.textContent = l.label;
        wrap.appendChild(a);
      });
      row.appendChild(wrap);
    }
    log.appendChild(row);
    log.scrollTop = log.scrollHeight;
    return row;
  }

  function open() {
    panel.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
    toggle.setAttribute("aria-label", "Close chat assistant");
    root.classList.add("open");
    lastFocus = document.activeElement;
    input.focus();
    if (!loaded) {
      loaded = true;
      fetch(historyUrl, { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (d.messages && d.messages.length) {
            d.messages.forEach(function (m) { add(m.role, m.text); });
          } else {
            add("bot", welcome);
            [["Services", "What services do you offer?"], ["Prices", "How much does it cost?"],
             ["How to book", "How do I book?"]].forEach(function (q) {
              var b = document.createElement("button");
              b.type = "button"; b.className = "cb-chip"; b.textContent = q[0];
              b.addEventListener("click", function () { send(q[1]); });
              log.appendChild(b);
            });
          }
        })
        .catch(function () { add("bot", welcome); });
    }
  }

  function close() {
    panel.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-label", "Open chat assistant");
    root.classList.remove("open");
    if (lastFocus && lastFocus.focus) lastFocus.focus();
    else toggle.focus();
  }

  toggle.addEventListener("click", function () { panel.hidden ? open() : close(); });
  closeBtn.addEventListener("click", close);

  // Escape closes the dialog (WCAG 2.1.2 / dialog pattern)
  root.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && !panel.hidden) { e.stopPropagation(); close(); }
  });

  function send(text, image) {
    text = (text || "").trim();
    if (!text) return;
    log.querySelectorAll(".cb-chip").forEach(function (c) { c.remove(); });
    add("user", text);
    input.value = "";
    var typing = add("bot", "…");
    typing.classList.add("cb-typing");
    typing.setAttribute("aria-hidden", "true");
    fetch(replyUrl, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
      body: JSON.stringify({ message: text, image: image || null })
    })
      .then(function (r) { return r.json().catch(function () { return { reply: "Something went wrong." }; }); })
      .then(function (d) { typing.remove(); add("bot", d.reply || "…", d.links); })
      .catch(function () { typing.remove(); add("bot", "Sorry, I can't connect right now. Please try again."); });
  }

  var imageInput = root.querySelector(".cb-image");

  function readImage(file) {
    return new Promise(function (resolve) {
      if (!file) { resolve(null); return; }
      var r = new FileReader();
      r.onload = function () { resolve(r.result); };
      r.onerror = function () { resolve(null); };
      r.readAsDataURL(file);
    });
  }

  function sendWithImage(text) {
    var file = imageInput && imageInput.files && imageInput.files[0];
    readImage(file).then(function (dataUrl) { send(text, dataUrl); });
  }

  // send(text, image) — image optional data: URL
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    sendWithImage(input.value);
    if (imageInput) imageInput.value = "";
  });
})();
