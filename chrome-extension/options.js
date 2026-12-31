const pole = document.getElementById("adres");
const stan = document.getElementById("stan");

chrome.storage.local.get("webhook").then(({ webhook }) => { pole.value = webhook || ""; });

document.getElementById("zapisz").addEventListener("click", async () => {
  let url;
  try { url = new URL(pole.value.trim()); } catch (e) { url = null; }
  if (!url || !url.protocol.startsWith("http") || !url.pathname.startsWith("/api/webhook/")) {
    stan.textContent = "To nie wygląda na adres webhooka.";
    return;
  }
  // Dostęp tylko do tego jednego hosta; prośba musi wynikać bezpośrednio z kliknięcia.
  const zgoda = await chrome.permissions.request({ origins: [`${url.protocol}//${url.hostname}/*`] });
  if (!zgoda) {
    stan.textContent = "Bez zgody na dostęp do tego adresu rozszerzenie nie zadziała.";
    return;
  }
  await chrome.storage.local.set({ webhook: url.href });
  await chrome.storage.session.remove("wyslane");
  stan.textContent = "Zapisane. Otwórz lub odśwież eBOK.";
});
