// Options page: the address Simple Site Rip runs at (kept in the browser's extension storage).
const DEFAULT_ADDRESS = "http://127.0.0.1:8088";
const box = document.getElementById("address");
const status = document.getElementById("status");

/** Show the saved address (or the default). */
chrome.storage.sync.get({ address: DEFAULT_ADDRESS }, (s) => { box.value = s.address; });

/** Save the address if it is a web address; otherwise say what is wrong. */
document.getElementById("save").addEventListener("click", () => {
  const value = box.value.trim().replace(/\/+$/, "") || DEFAULT_ADDRESS;
  if (!/^https?:\/\/[^\s]+$/i.test(value)) {
    status.textContent = "Enter an address starting with http:// or https://";
    return;
  }
  chrome.storage.sync.set({ address: value }, () => {
    box.value = value;
    status.textContent = "Saved.";
  });
});
