/**
 * A missing or unreadable preview must not turn into the browser's broken-image
 * glyph in a table cell or on the detail page. A neutral placeholder keeps the
 * layout intact; the caller's own icon fallback still applies when no URL was
 * supplied at all.
 */
const PLACEHOLDER = 'data:image/svg+xml;charset=utf-8,'
  + encodeURIComponent(
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
    + "<rect width='64' height='64' fill='#111a2b'/>"
    + "<rect x='13' y='19' width='38' height='27' rx='4' fill='none' stroke='#64748b' stroke-width='3'/>"
    + "<circle cx='32' cy='32.5' r='7' fill='none' stroke='#64748b' stroke-width='3'/>"
    + '</svg>',
  )

export function onPreviewError(event: Event): void {
  const image = event.target as HTMLImageElement | null
  if (!image || image.src === PLACEHOLDER) return
  image.src = PLACEHOLDER
}
