// Logowanie nie przeładowuje strony, więc zgłaszamy się co 30 s, dopóki karta jest otwarta.
const ping = () => chrome.runtime?.id && chrome.runtime.sendMessage("ebok");
setTimeout(ping, 3000);
setInterval(ping, 30000);
