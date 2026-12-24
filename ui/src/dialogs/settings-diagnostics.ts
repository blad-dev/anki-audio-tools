// Settings, Diagnostics & About (F-SET-05): what is installed, what is logged, and the buttons that find a problem.
// The look and the texts are the original's (settings_ui/src/settings/Diagnostics*.svelte).
import type { DiagnosticsEvent, DialogCommand, DialogEvent, SettingsAbout, SettingsConfig } from "../shared/contracts";
import { svgIcon } from "../editor/icons";
import { button, h, link } from "../editor/popover";
import { RESOURCES } from "../editor/resources";
import { check, coded } from "./form";
import { t } from "../shared/t";

type Job = DiagnosticsEvent["job"];

const STARTED: Record<Job, string> = {
  "health-check": t`Running health check...`,
  "repair-engine": t`Checking the audio engine`,
  "install-engine": "", // the file dialog comes first
  "support-report": t`Preparing support report...`,
  "show-log": t`Opening log file...`,
};

export class DiagnosticsTab {
  readonly node: HTMLElement;
  private engine: HTMLElement;
  private progress = said("health-progress");
  private health = said("health-message");
  private message = said("diagnostics-message");
  private report = h("pre", { class: "sae-report", "data-testid": "health-report" });
  private reportSection = h("section", { class: "sae-section" }, this.report);

  constructor(
    config: SettingsConfig,
    about: SettingsAbout,
    private send: (command: DialogCommand) => void,
  ) {
    this.engine = h("dd", { "data-testid": "runtime-status" }, about.engine_status);
    this.health.textContent = t`Not run yet`;
    this.progress.hidden = this.reportSection.hidden = true;
    const facts: Array<[string, string | HTMLElement]> = [
      [t`Add-on ID`, about.addon_id],
      [t`Collection available`, about.collection ? t`Yes` : t`No`],
      [t`Add-on folder`, about.folder],
      [t`Log file`, about.log_file],
      [t`Release commit`, about.commit || "n/a"],
      [t`Release message`, about.commit_message || "n/a"],
      [t`Runtime status`, this.engine],
      [t`Runtime platform`, about.platform],
      [t`Runtime folder`, about.engine_folder],
    ];
    this.node = h(
      "div",
      { class: "sae-stack sae-diagnostics" },
      h("h2", {}, t`Diagnostics`),
      h(
        "section",
        { class: "sae-section" },
        h(
          "div",
          { class: "sae-diagnostics-log", "data-testid": "debug-log-controls" },
          check(t`Enable debug logging`, "debug-logging", config.debug_logging, "", (on) => (config.debug_logging = on)),
          this.action(t`Show Log File`, "show-log-file", () => this.start("show-log")),
        ),
        check(t`Show ffmpeg commands while processing`, "show-ffmpeg-commands", config.show_ffmpeg_commands, "", (on) => (config.show_ffmpeg_commands = on)),
      ),
      h(
        "section",
        { class: "sae-section" },
        h("dl", { class: "sae-facts" }, ...facts.map(([name, fact]) => h("div", {}, h("dt", {}, name), typeof fact === "string" ? h("dd", {}, fact) : fact))),
      ),
      h(
        "section",
        { class: "sae-section" },
        h(
          "div",
          { class: "sae-actions" },
          this.action(t`Run Health Check`, "run-health-check", () => this.start("health-check"), " sae-primary"),
          this.action(t`Repair engine`, "repair-engine", () => this.start("repair-engine")),
          this.action(t`Install engine from file…`, "install-engine", () => this.start("install-engine")),
          this.action(t`Clear unused audios`, "check-media", () => this.send({ cmd: "check-media" })),
          this.action(t`Reveal Support Report`, "reveal-support-report", () => this.start("support-report")),
        ),
        h("div", { class: "sae-diagnostics-status" }, this.progress, this.health, this.message),
      ),
      this.reportSection,
    );
  }

  receive(event: DialogEvent): void {
    if (event.type === "engine-status") this.engine.textContent = event.text;
    if (event.type !== "diagnostics") return;
    if (event.percent !== undefined) {
      this.progress.hidden = false;
      this.progress.textContent = `${event.percent}% - ${event.text}`;
      return;
    }
    this.progress.hidden = true;
    this.line(event.job).replaceChildren(...(event.code ? coded(event.code, event.text) : [event.text]));
    if (event.report) {
      this.report.textContent = JSON.stringify(event.report, null, 2);
      this.reportSection.hidden = false;
    }
  }

  private start(job: Job): void {
    if (job === "health-check") this.message.textContent = "";
    this.progress.hidden = true;
    this.line(job).textContent = STARTED[job];
    this.send({ cmd: job });
  }

  private line(job: Job): HTMLElement {
    return job === "health-check" ? this.health : this.message;
  }

  private action(name: string, testId: string, act: () => void, look = ""): HTMLElement {
    const node = button({ class: `sae-button${look}`, "data-testid": testId }, name);
    node.addEventListener("click", act);
    return node;
  }
}

const said = (testId: string): HTMLElement => h("p", { class: "sae-help", role: "status", "data-testid": testId });

/** Where to go with a problem or an idea, and who made this; it stands beside the title (D13). */
export function resources(): HTMLElement {
  const [site, ...feedback] = RESOURCES;
  const about = feedback.map(([name, url, drawing]) => {
    const node = link(url, "", "sae-resource");
    node.innerHTML = svgIcon("link", drawing);
    node.append(h("span", {}, name));
    return node;
  });
  return h(
    "aside",
    { class: "sae-resources", "aria-label": t`Resources and feedback` },
    h("h2", {}, t`Resources and feedback`),
    h("div", {}, link(site![1], t`Website`, "sae-resource")),
    h("div", {}, ...about),
    // In these words, untranslated: the original's license asks for them (LICENSE, section 7(b)).
    h("p", { lang: "en" }, "Includes code from Anki Audio Quick Editor by Iurii Katkov."),
    h("p", {}, t`Special thanks to its alpha testers: Daii, Срут Шимосека, Schwabra, Dimitri, Kim Young, Tatiana, Oatmeal, Zettai Zetsxmei 7309.`),
  );
}
