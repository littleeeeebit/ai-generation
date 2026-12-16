/** The icon sprites every screen draws from: one hidden <svg> holds the symbols, `Icon` uses one. */
const SYMBOLS: Record<string, string> = {
  mark: '<path d="m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5"/>',
  gallery: '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="2"/><path d="m3 17 5-5 4 4 4-6 5 6"/>',
  free: '<path d="M12 2v20M2 12h20M5 5l14 14M5 19 19 5"/>',
  panorama: '<path d="M2 5q10 4 20 0v14q-10-4-20 0ZM2 15l5-4 4 3 5-5 6 6"/><circle cx="8" cy="9" r=".7"/>',
  comic: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M10 3v18M3 13h18"/>',
  chip: '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/>',
  menu: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  down: '<path d="m5 9 7 7 7-7"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.5"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2.5"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/>',
  restart: '<path d="M3 11a9 9 0 1 1 2 7M3 4v7h7"/>',
  sliders: '<path d="M3 6h4m4 0h10M3 12h10m4 0h4M3 18h6m4 0h8"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="11" cy="18" r="2"/>',
  person: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a7 7 0 0 1 7-6h2a7 7 0 0 1 7 6v2"/>',
  code: '<path d="m7 6-6 6 6 6m10-12 6 6-6 6M14 3l-4 18"/>',
  install: '<path d="m3 7 9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5"/>',
  pose: '<circle cx="12" cy="4.5" r="2.5"/><path d="M12 7v7M4 9l8 2 8-4M6 21l6-7 6 7"/><circle cx="4" cy="9" r="1.2"/><circle cx="20" cy="7" r="1.2"/>',
  compare: '<rect x="2" y="4" width="8" height="16" rx="1.5"/><rect x="14" y="4" width="8" height="16" rx="1.5"/><path d="M2 10h8m4 3h8"/>',
  search: '<circle cx="10.5" cy="10.5" r="7.5"/><path d="m16 16 5 5"/>',
  plus: '<path d="M12 4v16M4 12h16"/>',
  minus: '<path d="M4 12h16"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  dense: '<path d="M3 3h4v4H3zm7 0h4v4h-4zm7 0h4v4h-4zM3 10h4v4H3zm7 0h4v4h-4zm7 0h4v4h-4zM3 17h4v4H3zm7 0h4v4h-4zm7 0h4v4h-4z"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="2"/><path d="m3 17 5-5 4 4 4-6 5 6"/>',
  video: '<rect x="2" y="5" width="14" height="14" rx="2"/><path d="m16 10 6-4v12l-6-4z"/>',
  upload: '<path d="M4 16v4h16v-4M12 16V3m-5 5 5-5 5 5"/>',
  back: '<path d="M20 12H4m7-7-7 7 7 7"/>',
  sketch: '<path d="m3 21 5-1L21 7a2 2 0 0 0 0-3l-1-1a2 2 0 0 0-3 0L4 16zM15 5l4 4M3 21h18"/>',
  expand: '<path d="m3 18 11-11 3 3L6 21zM15 2v4m-2-2h4m3 9v6m-3-3h6M6 3v6M3 6h6"/>',
  shuffle: '<path d="M3 6h3c5 0 7 12 12 12h3m-3-3 3 3-3 3M3 18h3c2 0 4-3 5-5m2-3c2-3 3-4 5-4h3m-3-3 3 3-3 3"/>',
  face: '<path d="M3 8V4a1 1 0 0 1 1-1h4m8 0h4a1 1 0 0 1 1 1v4M3 16v4a1 1 0 0 0 1 1h4m8 0h4a1 1 0 0 0 1-1v-4M8 9v2m8-2v2m-7 4q3 3 6 0"/>',
  bolt: '<path d="M14 2 3 14h8l-1 8 11-12h-8z"/>',
  alert: '<circle cx="12" cy="12" r="9"/><path d="M12 7v6m0 4h.01"/>',
  negative: '<circle cx="12" cy="12" r="9"/><path d="M8 12h8"/>',
  play: '<path d="M7 4v16l13-8z" fill="currentColor" stroke="none"/>',
  tag: '<path d="M3 4a1 1 0 0 1 1-1h8l9 9-9 9-9-9Z"/><circle cx="8" cy="8" r="1.5"/>',
  trash: '<path d="M3 6h18M9 6V3h6v3M5 6l1 14a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1l1-14M10 10v7m4-7v7"/>',
  eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/>',
  edit: '<path d="m4 16-1 5 5-1L21 7l-4-4zM14 6l4 4"/>',
  data: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',
  clock: '<path d="M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3.5 2"/>',
  equal: '<path d="M5 9h14M5 15h14"/>',
  report: '<path d="M5 3h10l4 4v14H5zM14 3v5h5M8 12h8m-8 4h6"/>',
  restart2: '<path d="M3 11a9 9 0 1 1 2 7M3 4v7h7"/>',
  ref: '<rect x="6" y="3" width="15" height="15" rx="2"/><path d="M3 7v12a2 2 0 0 0 2 2h12M6 15l5-5 3 3 3-3 4 4"/><circle cx="11" cy="7" r="1"/>',
  layers: '<path d="m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5"/>',
  move: '<path d="M12 2v20M2 12h20M5 5l14 14M5 19 19 5"/>',
  wand: '<path d="m3 18 12-12 3 3L6 21zM11 10l3 3M6 2v6M3 5h6m10 8v7m-3.5-3.5h7M19 2v4m-2-2h4"/>',
  play2: '<circle cx="12" cy="12" r="9"/><path d="M10 8v8l6-4z"/>',
  plus2: '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
  dots: '<path d="M4 12h.01M12 12h.01M20 12h.01" stroke-width="2.6"/>',
  'image-settings': '<path d="M4 16V5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v7M4 16l5-6 4 4 3-3 4 4"/><circle cx="15.5" cy="7.5" r="1.5"/><path d="M3 20h11m4 0h3"/><circle cx="16" cy="20" r="2"/>',
  ram: '<rect x="2" y="5" width="20" height="13" rx="2"/><path d="M5 18v2m4-2v2m6-2v2m4-2v2M6 9v5m4-5v5m4-5v5m4-5v5"/>',
  language: '<path d="M4 3h16a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H9l-6 4v-4a2 2 0 0 1-1-2V5a2 2 0 0 1 2-2ZM7 8h10M7 12h6"/>',
  translate: '<path d="M2 5h12M8 2v3m3 0c-1 6-4 9-9 12m2-9c2 4 5 6 8 7m0 6 5-13 5 13m-8-5h6"/>',
  folders: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  box: '<path d="m3 7 9-4 9 4v10l-9 4-9-4zM3 7l9 4 9-4m-9 4v10"/>',
  download: '<path d="M12 3v13m-5-5 5 5 5-5M5 21h14"/>',
  terminal: '<path d="m5 7 5 5-5 5M13 17h6"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/>',
  flow: '<rect x="3" y="3" width="7" height="6" rx="1.5"/><rect x="14" y="15" width="7" height="6" rx="1.5"/><path d="M6.5 9v6a2 2 0 0 0 2 2h5.5"/>',
  file: '<path d="M6 3h8l4 4v14H6zM14 3v5h4"/>',
  controls: '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="10" cy="18" r="2"/>',
  upscale: '<path d="M14 4h6v6M20 4l-7 7M10 20H4v-6m0 6 7-7"/>',
  prompt: '<path d="M4 5h16v11H9l-5 4zM8 9h8m-8 3h5"/>',
  star: '<path d="m12 3 2.9 5.9 6.5.9-4.7 4.6 1.1 6.4L12 17.8 6.2 20.8l1.1-6.4L2.6 9.8l6.5-.9z"/>',
}

export function Sprite() {
  return (
    <svg className="sprite" aria-hidden="true" xmlns="http://www.w3.org/2000/svg">
      <defs>
        {Object.entries(SYMBOLS).map(([name, body]) => (
          <symbol key={name} id={`i-${name}`} viewBox="0 0 24 24" dangerouslySetInnerHTML={{ __html: body }} />
        ))}
      </defs>
    </svg>
  )
}

export function Icon({ name, className }: { name: keyof typeof SYMBOLS | string; className?: string }) {
  return (
    <svg className={className} aria-hidden="true">
      <use href={`#i-${name}`} />
    </svg>
  )
}
