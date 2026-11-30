---
name: website-design
description: 'Design and implement polished, accessible website interfaces in this workspace. Use for frontend redesigns, new screens, responsive layouts, visual systems, HTML/CSS/JavaScript UI work, and browser-based visual verification.'
argument-hint: '[describe the page, workflow, or visual change]'
---

# Website Design

Design and implement interfaces that feel intentional, useful, and consistent with the product rather than generic landing-page templates.

## When to Use

- Build or redesign a website page, dashboard, upload flow, results view, or responsive layout.
- Establish or extend a visual system: typography, color, spacing, components, states, or motion.
- Improve accessibility, mobile behavior, visual hierarchy, or interaction feedback.
- Verify a frontend change in a browser at desktop and mobile sizes.

## Project Context

This workspace is L-FDIE, a forensic document and image analysis workstation. Preserve these product truths:

- The interface supports file intake, deterministic measurements, and human review.
- Measurements are indicators, not proof of manipulation. Never write copy that overclaims certainty.
- The current frontend is plain HTML, CSS, and JavaScript in `static/`; prefer the existing stack and DOM patterns over introducing a framework.
- Existing visual language uses an editorial workstation feel: serif display headings, monospace metadata, warm paper surfaces, fine rules, a restrained orange accent, green success states, and compact evidence panels.

## Design Direction

1. Start by reading the target HTML, CSS, JavaScript, and nearby API or test behavior. Identify the existing component and state patterns before editing.
2. Define a small set of CSS custom properties for surfaces, text, muted text, borders, accent, success, danger, typography, and spacing. Reuse them instead of scattering literals.
3. Create hierarchy through type scale, whitespace, rules, alignment, and content grouping. Keep dense operational information scannable.
4. Use expressive typography with a clear role distinction: display serif for editorial headings, monospace for labels, statuses, measurements, and technical values, and a highly legible supporting face for body copy.
5. Use color semantically and sparingly. Orange should signal action or attention, green should signal an available or completed state, and red should be reserved for errors. Do not use color as the only state indicator.
6. Use real interface states: empty, hover, focus, selected, dragging, loading, success, error, unavailable, and long-content states. Keep controls usable while asynchronous work is in progress.
7. Prefer familiar controls and icons where they improve recognition. Every icon-only control needs an accessible name and a tooltip/title when the meaning is not obvious.
8. Keep surfaces mostly square or lightly rounded, with borders and subtle shadows used to establish grouping. Avoid nested cards, oversized marketing heroes, decorative blobs, purple gradients, and ornamental UI that competes with analysis content.
9. Make layouts responsive with stable dimensions for controls, grids, previews, tables, and result blocks. Support narrow screens without horizontal overflow; allow long filenames, URLs, and measurements to wrap safely.
10. Add motion only when it communicates state or improves orientation: page-load reveal, drag-over feedback, progress, and result appearance. Respect `prefers-reduced-motion`.

## Accessibility Requirements

- Use semantic landmarks, headings in order, labels, button elements, and meaningful status regions.
- Ensure keyboard access for file selection, menus, dialogs, tabs, and custom interactive areas.
- Provide visible `:focus-visible` styles with sufficient contrast.
- Pair status color with text, icon, or structure. Do not rely on color alone.
- Keep body text readable and verify contrast for muted labels and borders.
- Use concise, honest copy for forensic limitations and failures.
- Preserve the skip link and ensure focus moves sensibly after major state changes.

## Implementation Workflow

1. Inspect the existing surface and identify the smallest owning files.
2. State the intended visual hierarchy and the user workflow the screen must support.
3. Implement the smallest coherent change, keeping existing public IDs, API contracts, and event wiring unless the task requires a change.
4. Add or update loading, empty, error, success, and responsive states that the workflow naturally needs.
5. Check HTML/CSS/JavaScript diagnostics and run the narrowest relevant test or command.
6. Start the local server when needed and verify the page in a browser at approximately 1440px desktop and 390px mobile widths. Check that the first viewport is useful, text does not overlap, controls remain usable, and media or previews are nonblank.
7. Recheck keyboard focus, reduced motion, long filenames, failed requests, and narrow layouts before finishing.

## Validation Checklist

- The page loads without console errors.
- Primary workflow works with mouse, keyboard, and touch-sized targets.
- Empty, busy, success, and failure states are visually distinct and usable.
- No horizontal scrolling or clipped text at mobile width.
- No text overlaps, layout jumps, or controls that resize when content changes.
- Results remain descriptive and do not claim forensic certainty.
- Existing tests and API behavior remain intact.
