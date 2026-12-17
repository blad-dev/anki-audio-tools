// dialogs.js: the pre-warmed dialog host page (D12). M0 has no views yet; it only signals readiness.
const host = window as Window & { __snappyDialogReady?: number };

function ready(): void {
  host.__snappyDialogReady = performance.now();
  document.body.dataset.saeDialog = "ready";
}

if (document.body) ready();
else document.addEventListener("DOMContentLoaded", ready);
