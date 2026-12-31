const OPISY = {
  zapisane: "Zapisane w Home Assistant",
  bez_zmian: "Home Assistant ma już tę sesję",
  niezalogowany: "Nie jesteś zalogowany w eBOK",
  inne_konto: "To konto nie ma dostępu do skonfigurowanego podmiotu",
  zajete: "Home Assistant właśnie pobiera dane, spróbuję ponownie",
  brak_wpisu: "W Home Assistant nie ma dodanego licznika",
  blad_ebok: "Home Assistant nie połączył się z eBOK",
  brak_ha: "Brak odpowiedzi z Home Assistant, sprawdź adres w opcjach",
  brak_adresu: "Ustaw adres Home Assistant w opcjach",
  brak_ciasteczka: "Brak ciasteczka eBOK, zaloguj się",
};

function pokaz(wynik) {
  const ok = wynik === "zapisane" || wynik === "bez_zmian";
  chrome.action.setBadgeText({ text: ok ? "OK" : "!" });
  chrome.action.setBadgeBackgroundColor({ color: ok ? "#2e7d32" : "#c62828" });
  chrome.action.setTitle({ title: OPISY[wynik] || "Błąd wysyłania" });
}

async function wyslij(wymus) {
  const { webhook } = await chrome.storage.local.get("webhook");
  if (!webhook) {
    if (wymus) chrome.runtime.openOptionsPage();
    return pokaz("brak_adresu");
  }
  const lista = await chrome.cookies.getAll({ url: "https://ebok.mpwik.wroc.pl/frontend-api/v1/session/info" });
  if (!lista.some((c) => c.name === "JSESSIONID")) return pokaz("brak_ciasteczka");
  const cookie = lista.map((c) => `${c.name}=${c.value}`).join("; ");
  // Porównujemy tylko ciasteczka sesji, reszta zmienia się przy każdym zapytaniu.
  const sesja = lista.filter((c) => c.name === "JSESSIONID" || c.name === "SERVERG1").map((c) => c.value).join("|");
  const { wyslane } = await chrome.storage.session.get("wyslane");
  if (!wymus && wyslane === sesja) return;
  try {
    const r = await fetch(webhook, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cookie }) });
    // HA odpowiada 200 bez treści na nieznany webhook.
    const wynik = (await r.json()).wynik;
    if (wynik === "zapisane" || wynik === "bez_zmian") await chrome.storage.session.set({ wyslane: sesja });
    pokaz(wynik);
  } catch (e) {
    pokaz("brak_ha");
  }
}

chrome.runtime.onMessage.addListener(() => { wyslij(false); });
chrome.action.onClicked.addListener(() => wyslij(true));
chrome.runtime.onInstalled.addListener(({ reason }) => { if (reason === "install") chrome.runtime.openOptionsPage(); });
