(function () {
  var TABS = {
    home: "Bolo",
    stock: "Stock",
    sales: "Bikri",
    returns: "Wapas",
    udhaar: "Udhaar",
    purchases: "Kharid",
    expenses: "Kharcha"
  };

  var toastTimer = null;
  var loadToken = 0;

  var messages = [
    {
      id: "w0",
      kind: "answer",
      text: "Namaste! Mic dabaiye aur waise hi boliye jaise dukaan pe bolte ho. Main sab hisaab khud likh dunga."
    }
  ];

  var speakerSvg = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 5L6 9H3v6h3l5 4V5z"></path><path d="M15.5 8.5a5 5 0 0 1 0 7"></path></svg>';

  function renderMessages() {
    var list = document.getElementById("chat-list");
    list.textContent = "";
    messages.forEach(function (msg) {
      if (msg.kind !== "answer") return;
      var bubble = document.createElement("div");
      bubble.className = "bubble answer";
      var text = document.createElement("span");
      text.className = "bubble-text";
      text.textContent = msg.text;
      var button = document.createElement("button");
      button.type = "button";
      button.className = "speak";
      button.setAttribute("aria-label", "Phir se suno");
      button.innerHTML = speakerSvg;
      button.addEventListener("click", function () {
        speak(msg.text);
      });
      bubble.appendChild(text);
      bubble.appendChild(button);
      list.appendChild(bubble);
    });
    var chat = document.getElementById("chat");
    chat.scrollTop = chat.scrollHeight;
  }

  function inr(value) {
    var num = Number(value);
    if (!isFinite(num)) return "—";
    var rounded = Math.round(num * 100) / 100;
    var whole = Math.abs(rounded - Math.round(rounded)) < 1e-9;
    var abs = Math.abs(whole ? Math.round(rounded) : rounded);
    var text = abs.toLocaleString("en-IN", whole
      ? { maximumFractionDigits: 0 }
      : { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return (rounded < 0 ? "-" : "") + "₹" + text;
  }

  function showToast(message) {
    var el = document.getElementById("toast");
    el.textContent = message;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      el.classList.remove("show");
    }, 4000);
  }

  function speak(text) {
    try {
      if (!window.speechSynthesis || typeof window.SpeechSynthesisUtterance !== "function") return;
      window.speechSynthesis.cancel();
      var utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = "hi-IN";
      window.speechSynthesis.speak(utterance);
    } catch (error) {
      return;
    }
  }

  function setTile(id, text, color) {
    var el = document.getElementById(id);
    el.textContent = text;
    if (color) el.style.color = color;
  }

  function paintFail() {
    setTile("tile-bikri", "—", "#0B6B3A");
    setTile("tile-munafa", "—", "#7A5A00");
    setTile("tile-udhaar", "—", "#9A4A00");
    setTile("tile-kharcha", "—", "#A61B1B");
    setTile("tile-low", "—", "#0B6B3A");
  }

  function paintSummary(data) {
    var munafa = Number(data.munafa && data.munafa.munafa);
    var lowCount = data.low_stock && data.low_stock.length ? data.low_stock.length : 0;
    setTile("tile-bikri", inr(data.sales && data.sales.total), "#0B6B3A");
    setTile("tile-munafa", inr(munafa), munafa < 0 ? "#B42318" : "#7A5A00");
    setTile("tile-udhaar", inr(data.udhaar_total), "#9A4A00");
    setTile("tile-kharcha", inr(data.expenses), "#A61B1B");
    setTile("tile-low", String(lowCount), lowCount > 0 ? "#B42318" : "#0B6B3A");
  }

  function hisaabText(data) {
    var lowCount = data.low_stock && data.low_stock.length ? data.low_stock.length : 0;
    return "Aaj bikri " + inr(data.sales.total)
      + ", munafa " + inr(data.munafa.munafa)
      + ", kharcha " + inr(data.expenses)
      + ", udhaar lena " + inr(data.udhaar_total)
      + ", " + lowCount + " cheezein kam stock mein.";
  }

  function loadSummary() {
    var token = ++loadToken;
    fetch("/api/summary")
      .then(function (response) {
        if (!response.ok) throw new Error("bad");
        return response.json();
      })
      .then(function (data) {
        if (token !== loadToken) return;
        paintSummary(data);
      })
      .catch(function () {
        if (token !== loadToken) return;
        paintFail();
        showToast("Server se data nahi mila");
      });
  }

  function sayHisaab() {
    fetch("/api/summary")
      .then(function (response) {
        if (!response.ok) throw new Error("bad");
        return response.json();
      })
      .then(function (data) {
        paintSummary(data);
        var text = hisaabText(data);
        showToast(text);
        speak(text);
      })
      .catch(function () {
        paintFail();
        showToast("Server se data nahi mila");
      });
  }

  function showTab(tab) {
    var home = tab === "home";
    document.getElementById("home").hidden = !home;
    document.getElementById("later").hidden = home;
    if (!home) {
      document.getElementById("later-title").textContent = TABS[tab];
    }
    var buttons = document.querySelectorAll(".nav button");
    for (var i = 0; i < buttons.length; i++) {
      var active = buttons[i].getAttribute("data-tab") === tab;
      buttons[i].classList.toggle("active", active);
      if (active) buttons[i].setAttribute("aria-current", "page");
      else buttons[i].removeAttribute("aria-current");
    }
  }

  document.getElementById("hisaab").addEventListener("click", sayHisaab);
  document.getElementById("mic").addEventListener("click", function () {
    showToast("Mic jaldi aa raha hai");
  });

  var navButtons = document.querySelectorAll(".nav button");
  for (var i = 0; i < navButtons.length; i++) {
    navButtons[i].addEventListener("click", function (event) {
      showTab(event.currentTarget.getAttribute("data-tab"));
    });
  }

  window.addEventListener("focus", loadSummary);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") loadSummary();
  });

  renderMessages();
  loadSummary();
})();
