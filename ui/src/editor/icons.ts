// Toolbar icons, as the original drew them (F-TB-03). SVG markup, so a toolbar is still one cloned template.
//
// Lucide 1.3.0 (ISC, https://lucide.dev): play, pause, folder-open, share, file-audio, minimize-2, snail, sparkles, timer-reset, waves, skip-back, skip-forward, volume-1, volume-2, undo-2, circle, refresh-cw,
// redo-2, chevron-down, save, chart-line, circle-question-mark; in recording.ts square; in help.ts external-link, bug, lightbulb, trash-2; in selection-toolbar.ts scissors. The hare is the original's: Framework7's hare (MIT) with outline motion lines. Notices are in
// addon/snappy_audio_editor/THIRD_PARTY_NOTICES.md.

const VOLUME = "M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298z";

const LUCIDE = {
  play: '<path d="M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z"/>',
  pause: '<rect x="14" y="3" width="5" height="18" rx="1"/><rect x="5" y="3" width="5" height="18" rx="1"/>',
  "folder-open":
    '<path d="m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 ' +
    '2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2"/>',
  share: '<path d="M12 2v13"/><path d="m16 6-4-4-4 4"/><path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8"/>',
  "minimize-2": '<path d="m14 10 7-7"/><path d="M20 10h-6V4"/><path d="m3 21 7-7"/><path d="M4 14h6v6"/>',
  "file-audio":
    '<path d="M4 6.835V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.706.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2h-.343"/>' +
    '<path d="M14 2v5a1 1 0 0 0 1 1h5"/>' +
    '<path d="M2 19a2 2 0 0 1 4 0v1a2 2 0 0 1-4 0v-4a6 6 0 0 1 12 0v4a2 2 0 0 1-4 0v-1a2 2 0 0 1 4 0"/>',
  snail:
    '<path d="M2 13a6 6 0 1 0 12 0 4 4 0 1 0-8 0 2 2 0 0 0 4 0"/><circle cx="10" cy="13" r="8"/>' +
    '<path d="M2 21h12c4.4 0 8-3.6 8-8V7a2 2 0 1 0-4 0v6"/><path d="M18 3 19.1 5.2"/><path d="M22 3 20.9 5.2"/>',
  "volume-1": `<path d="${VOLUME}"/><path d="M16 9a5 5 0 0 1 0 6"/>`,
  "volume-2": `<path d="${VOLUME}"/><path d="M16 9a5 5 0 0 1 0 6"/><path d="M19.364 18.364a9 9 0 0 0 0-12.728"/>`,
  "undo-2": '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11"/>',
  "redo-2": '<path d="m15 14 5-5-5-5"/><path d="M20 9H9.5A5.5 5.5 0 0 0 4 14.5A5.5 5.5 0 0 0 9.5 20H13"/>',
  waves:
    '<path d="M2 6c.6.5 1.2 1 2.5 1C7 7 7 5 9.5 5c2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1"/><path d="M2 12c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1"/>' +
    '<path d="M2 18c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1"/>',
  "skip-back": '<path d="M17.971 4.285A2 2 0 0 1 21 6v12a2 2 0 0 1-3.029 1.715l-9.997-5.998a2 2 0 0 1-.003-3.432z"/><path d="M3 20V4"/>',
  "skip-forward": '<path d="M21 4v16"/><path d="M6.029 4.285A2 2 0 0 0 3 6v12a2 2 0 0 0 3.029 1.715l9.997-5.998a2 2 0 0 0 .003-3.432z"/>',
  "timer-reset": '<path d="M10 2h4"/><path d="M12 14v-4"/><path d="M4 13a8 8 0 0 1 8-7 8 8 0 1 1-5.3 14L4 17.6"/><path d="M9 17H4v5"/>',
  sparkles:
    '<path d="M11.017 2.814a1 1 0 0 1 1.966 0l1.051 5.558a2 2 0 0 0 1.594 1.594l5.558 1.051a1 1 0 0 1 0 1.966l-5.558 1.051a2 2 0 0 0-1.594 1.594l-1.051 5.558' +
    'a1 1 0 0 1-1.966 0l-1.051-5.558a2 2 0 0 0-1.594-1.594l-5.558-1.051a1 1 0 0 1 0-1.966l5.558-1.051a2 2 0 0 0 1.594-1.594z"/>' +
    '<path d="M20 2v4"/><path d="M22 4h-4"/><circle cx="4" cy="20" r="2"/>',
  circle: '<circle cx="12" cy="12" r="10" fill="currentColor"/>',
  "refresh-cw":
    '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
  "chevron-down": '<path d="m6 9 6 6 6-6"/>',
  "chart-line": '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="m19 9-5 5-4-4-3 3"/>',
  "circle-help": '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
  save:
    '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/>' +
    '<path d="M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7"/><path d="M7 3v4a1 1 0 0 0 1 1h7"/>',
} as const;

const HARE =
  '<path stroke-width="2.5" stroke-linecap="round" d="M1.5 25.75H16.5M4 32.45H17.5M8 39.15H17.5"/>' +
  '<path transform="translate(20 0)" fill="currentColor" stroke="none" d="M16.478 51.234c3.382 0 6.457-.76 9.008-3.057c.977.706 2.062 1.103 3.69 1.103c1.537 0 2.731-.506 4.866-.506c1.97 0 2.948.506 4.521.506c3.726 0 5.029-1.917 5.029-4.033c0-3.419-2.605-5.463-7.814-5.915a53 53 0 0 1 4.775-2.044c2.17 1.447 5.3 2.315 7.615 2.297C53.033 39.55 56 38.03 56 33.02c0-6.15-4.667-10.78-10.165-10.834l-3.944-5.336c-3.002-4.034-6.222-6.295-10.346-6.295c-3.201 0-7.56 1.773-7.56 4.287c0 2.098 2.387 3.6 4.702 5.065c2.714 1.7 6.385 3.816 9.786 5.788c-.47.416-.796.597-1.266.597c-.543 0-1.285-.271-2.243-.832c-7.326-4.124-11.685-7.47-17.328-7.47c-6.71 0-11.558 3.454-13.856 10.074C1.538 28.533 0 30 0 32.26c0 2.803 2.261 4.25 4.594 4.377c1.737 2.804 6.53 5.282 12.698 4.775l1.718 1.43c-.452.234-.886.307-1.41.307c-1.194-.018-2.334-.398-3.709-.398c-2.514 0-4.286 1.465-4.286 3.654c0 3.093 2.749 4.829 6.873 4.829m17.473-5.047c-2.261 0-3.69.362-4.703.362c-.814 0-1.736-.126-2.64-.868l-8.086-6.82c-5.788.254-10.039-1.265-12.48-4.81c-1.846.216-3.184-.489-3.184-2.008c0-1.375 1.194-2.334 3.202-2.225c1.844-6.114 5.914-8.954 11.54-8.954c5.914 0 11.992 4.758 16.405 7.254a6.94 6.94 0 0 0 3.419.958c1.99 0 3.545-1.248 4.956-3.78L30.351 17.88c-1.266-.814-3.093-2.17-3.093-2.659c0-1.067 2.497-1.863 4.323-1.863c2.858 0 5.3 1.682 7.434 4.377l5.554 6.639c5.118-.236 8.97 3.671 8.97 8.664c0 3.201-1.482 4.178-5.28 4.178c-2.37 0-4.993-.959-7.254-2.388c-3.31.832-6.783 2.406-9.586 4.486c-.38.036-.688.072-.977.109l-1.302-3.184c-2.732-6.566-7.109-8.809-11.54-8.809c-.724 0-1.556.018-2.298.181c-.904.2-1.23.67-1.23 1.266c0 .688.507 1.14 1.23 1.122c.778-.036 1.285-.127 2.17-.127c4.107 0 7.127 2.189 9.624 8.158l1.754 4.033c1.375-.289 2.677-.506 4.721-.506c3.69 0 7.344.977 7.344 3.473c0 .959-.832 1.61-2.352 1.61c-1.754 0-3.02-.453-4.612-.453m13.041-14.361c.796.018 1.447-.688 1.484-1.466a1.405 1.405 0 0 0-1.393-1.447c-.778-.018-1.447.652-1.465 1.411c-.037.796.596 1.484 1.374 1.502M12.21 46.423c0-.724.489-1.285 1.538-1.285c1.03 0 2.152.29 3.4.29c1.664 0 2.84-.145 3.925-.887l2.37 1.954c-1.664 1.501-4.124 2.279-7.054 2.279c-2.533 0-4.179-.904-4.179-2.351"/>';

export type IconName = keyof typeof LUCIDE | "hare";

const SIZE = 14;

export function icon(name: IconName): string {
  if (name === "hare") {
    return (
      `<svg data-icon="hare" xmlns="http://www.w3.org/2000/svg" width="${Math.round(SIZE * 1.35)}" height="${SIZE}" ` +
      `viewBox="0 0 76 56" fill="none" stroke="currentColor" aria-hidden="true">${HARE}</svg>`
    );
  }
  return svgIcon(name, LUCIDE[name]);
}

/** A Lucide drawing at the icons' size. */
export function svgIcon(name: string, shapes: string): string {
  return (
    `<svg data-icon="${name}" xmlns="http://www.w3.org/2000/svg" width="${SIZE}" height="${SIZE}" viewBox="0 0 24 24" ` +
    `fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${shapes}</svg>`
  );
}
