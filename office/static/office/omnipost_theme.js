(function() {
  const savedTheme = localStorage.getItem("omnipost_theme") || "dark";
  const savedScale = parseFloat(localStorage.getItem("omnipost_font_scale") || "1.0");
  document.documentElement.setAttribute("data-theme", savedTheme);
  document.documentElement.style.fontSize = Math.round(savedScale * 100) + "%";

  function applyTheme(t) {
    document.documentElement.setAttribute("data-theme", t);
    localStorage.setItem("omnipost_theme", t);
  }

  function changeFont(delta) {
    let cur = parseFloat(localStorage.getItem("omnipost_font_scale") || "1.0");
    cur = delta === 0 ? 1.0 : Math.max(0.85, Math.min(1.3, +(cur + delta).toFixed(2)));
    localStorage.setItem("omnipost_font_scale", cur);
    document.documentElement.style.fontSize = Math.round(cur * 100) + "%";
  }

  window.addEventListener("DOMContentLoaded", function() {
    const h1 = document.querySelector("header h1");
    if (h1 && !h1.querySelector("svg")) {
      const logo = document.createElement("span");
      logo.setAttribute("aria-hidden", "true");
      logo.innerHTML = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 9l9 6 9-6"/><circle cx="18.5" cy="16.5" r="2.5" fill="currentColor"/></svg>';
      h1.prepend(logo);
    }

    const nav = document.querySelector("header .nav-links") || document.querySelector("header");
    if (nav && !document.getElementById("omniThemeBar")) {
      const bar = document.createElement("div");
      bar.id = "omniThemeBar";
      bar.className = "theme-bar";
      bar.setAttribute("role", "region");
      bar.setAttribute("aria-label", "Ustawienia wyglądu i dostępności");
      bar.innerHTML = `
        <button type="button" class="font-btn" id="fontDec" aria-label="Zmniejsz czcionkę">A-</button>
        <button type="button" class="font-btn" id="fontRes" aria-label="Domyślny rozmiar czcionki">A</button>
        <button type="button" class="font-btn" id="fontInc" aria-label="Powiększ czcionkę">A+</button>
        <select id="themeSelect" aria-label="Wybierz motyw kolorystyczny">
          <option value="dark"> Nocny</option>
          <option value="light"> Dzienny</option>
          <option value="hawaii"> Hawajski</option>
          <option value="africa"> Afrykański</option>
          <option value="hc"> Wysoki Kontrast</option>
        </select>
      `;
      nav.appendChild(bar);

      const sel = document.getElementById("themeSelect");
      sel.value = savedTheme;
      sel.addEventListener("change", function() { applyTheme(this.value); });
      document.getElementById("fontDec").addEventListener("click", function() { changeFont(-0.1); });
      document.getElementById("fontRes").addEventListener("click", function() { changeFont(0); });
      document.getElementById("fontInc").addEventListener("click", function() { changeFont(0.1); });
    }
  });
})();

window.addEventListener("DOMContentLoaded", function() {
  const bar = document.getElementById("omniThemeBar");
  if (bar && !document.getElementById("omniHelpBtn")) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = "omniHelpBtn";
    btn.className = "font-btn";
    btn.style.background = "#0284c7";
    btn.style.color = "#fff";
    btn.textContent = " Co mam zrobić?";
    btn.onclick = openOmniHelp;
    bar.prepend(btn);
  }
  if (!document.getElementById("omniHelpModal")) {
    const modal = document.createElement("div");
    modal.id = "omniHelpModal";
    modal.innerHTML = `
      <div id="omniHelpBox" role="dialog" aria-modal="true" aria-labelledby="omniHelpTitle">
        <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border-col);padding-bottom:10px;margin-bottom:14px;">
          <h2 id="omniHelpTitle" style="margin:0;color:var(--accent);font-size:18px;"> Przewodnik: Co mam teraz zrobić?</h2>
          <button type="button" class="font-btn" onclick="document.getElementById('omniHelpModal').style.display='none'"> Zamknij</button>
        </div>
        <div id="omniHelpBody"></div>
        <div style="display:flex;gap:10px;margin-top:14px;flex-wrap:wrap;">
          <button type="button" class="font-btn" style="background:#d97706;color:#fff;padding:8px 14px;" onclick="readOmniHelpVoice()"> Odczytaj instrukcję głosem AI</button>
          <a href="/omnipost-portal/office/download/staff-client/" class="font-btn" style="background:#16a34a;color:#fff;padding:8px 14px;text-decoration:none;"> Pobierz program kliencki (.exe)</a>
        </div>
      </div>`;
    document.body.appendChild(modal);
  }
});

function getContextualHelp() {
  const p = window.location.pathname;
  if (p.includes("staff-desk")) {
    return [
      ["Krok 1  Zarejestruj pismo", "Wybierz adresata z listy (przegródka dobierze się sama), wpisz tytuł, opis dokumentu oraz termin odbioru i kliknij Zarejestruj i powiadom. System wyśle wiadomość ze znacznikiem [OMNIPOST #ID]."],
      ["Krok 2  Połóż dokument na półce i obserwuj światła", " Żółte światło oznacza, że informacja została wysłana i czeka na skan kamery. Gdy kamera wykryje dokument w przegródce, zapali się  Zielone światło."],
      ["Krok 3  Odbiór lub odpowiedź adresata", " Fioletowe światło oznacza odpowiedź zwrotną (E-mail, Telegram lub WhatsApp). Gdy adresat zabierze pismo, kamera (lub przycisk Odebrany) zapali  Niebieskie światło."]
    ];
  }
  if (p.includes("comm-settings")) {
    return [
      ["Krok 1  Skonfiguruj kanały wysyłki i odbioru", "Wpisz dane serwera SMTP (wysyłka) i IMAP (odbiór odpowiedzi), token bota Telegrama lub dane WhatsApp API i kliknij Wyślij test, aby sprawdzić połączenie."],
      ["Krok 2  Ustaw Głos AI", "Wybierz lektora (np. Zofia lub Marek), ustaw szybkość oraz głośność i kliknij Odsłuchaj próbkę głosu."],
      ["Krok 3  Przypisz kanały adresatom", "W tabeli poniżej wskaż, czy dany odbiorca ma dostawać powiadomienia przez E-mail, Telegram, WhatsApp czy wszystkimi kanałami naraz."]
    ];
  }
  return [
    ["Krok 1  Sprawdź podgląd kamery i strefy", "Upewnij się, że kamera obejmuje regał i każda przegródka ma przypisanego odbiorcę."],
    ["Krok 2  Obsługuj korespondencję ze Stanowiska Urzędnika", "Kliknij  Stanowisko Urzędnika w górnym menu, aby rejestrować pisma, kontrolować sygnalizację  /  /  i odbierać odpowiedzi."],
    ["Krok 3  Zainstaluj asystenta pracownikom biura", "Kliknij  Załaduj program kliencki (.exe), aby pobrać lekką aplikację działającą w zasobniku Windows."]
  ];
}

function openOmniHelp() {
  const steps = getContextualHelp();
  document.getElementById("omniHelpBody").innerHTML = steps.map(s => `<div class="help-step"><strong>${s[0]}</strong><div style="margin-top:4px;font-size:13.5px;">${s[1]}</div></div>`).join("");
  document.getElementById("omniHelpModal").style.display = "flex";
}

function readOmniHelpVoice() {
  if (!("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
  const text = getContextualHelp().map(s => s[0] + ". " + s[1]).join(" ");
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "pl-PL";
  window.speechSynthesis.speak(u);
}

