// dialogs.js: the pre-warmed dialog host page (D12). M0 has no views yet; it only signals readiness.
// In test mode the perf harness reads __snappyDialogFrame: when the first frame after the page
// became visible was rendered (requestAnimationFrame, then the next task), as epoch milliseconds.
const host = window as Window & { __snappyDialogReady?: number; __snappyDialogFrame?: number | null };

function frame(): void {
  requestAnimationFrame(() => {
    setTimeout(() => {
      host.__snappyDialogFrame = performance.timeOrigin + performance.now();
    }, 0);
  });
}

function ready(): void {
  host.__snappyDialogReady = performance.now();
  document.body.dataset.saeDialog = "ready";
  if (document.visibilityState === "visible") frame();
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") frame();
});
if (document.body) ready();
else document.addEventListener("DOMContentLoaded", ready);
