// Send to Simple Site Rip - adds right-click menu items that open SSR's Quick Download page with the link
// filled in. Nothing downloads until you press Download on that page (the same as the bookmark button).
// "Service worker" = the extension's background script; Chrome starts it only when it is needed.

const DEFAULT_ADDRESS = "http://127.0.0.1:8088";   // where SSR runs on this PC; change it in the options

/** Create the three right-click menu items (Chrome keeps them until the extension is updated). */
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: "ssr-link", title: "Send link to SSR Quick Download", contexts: ["link"] });
    chrome.contextMenus.create({ id: "ssr-text", title: "Send highlighted link to SSR Quick Download", contexts: ["selection"] });
    chrome.contextMenus.create({ id: "ssr-page", title: "Send this page to SSR Quick Download", contexts: ["page"] });
  });
});

/** Find the first web address in highlighted text; adds https:// when it was left off ("example.com/x"). */
function linkFromText(text) {
  text = (text || "").trim();
  const full = text.match(/https?:\/\/[^\s<>"']+/i);
  if (full) return full[0];
  const bare = text.match(/(?:[a-z0-9-]+\.)+[a-z]{2,}(?:\/[^\s<>"']*)?/i);   // a domain, optionally with a path
  return bare ? "https://" + bare[0] : "";
}

/** Open SSR's Quick Download page in a new tab next to the current one, with the link filled in. */
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const url = info.menuItemId === "ssr-link" ? info.linkUrl
            : info.menuItemId === "ssr-text" ? linkFromText(info.selectionText)
            : info.pageUrl;
  if (!url || !/^https?:\/\//i.test(url)) return;   // nothing that looks like a web address
  const { address } = await chrome.storage.sync.get({ address: DEFAULT_ADDRESS });
  chrome.tabs.create({
    url: address.replace(/\/+$/, "") + "/quick?url=" + encodeURIComponent(url),
    index: tab ? tab.index + 1 : undefined,
  });
});
