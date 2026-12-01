---
name: MiniV Stack Home
description: Command Center for a local LLM stack, built as the front panel of the machine.
colors:
  bezel: "#15181b"
  bezel-raised: "#1c2024"
  bezel-key: "#24292e"
  well: "#0a0c0e"
  well-raised: "#0f1215"
  text: "#e9eef1"
  legend: "#a7b0b8"
  legend-dim: "#848d96"
  vfd: "#dff5ea"
  vfd-dim: "#9fd3bf"
  led-ok: "#4ade80"
  led-warn: "#fbbf24"
  led-bad: "#ff6272"
  segment: "#6ff59a"
typography:
  headline:
    fontFamily: "-apple-system, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "15px"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "0.14em"
  body:
    fontFamily: "-apple-system, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "12.5px"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "-apple-system, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "11px"
    fontWeight: 600
    letterSpacing: "0.14em"
  data:
    fontFamily: "ui-monospace, SF Mono, Menlo, Consolas, Liberation Mono, monospace"
    fontSize: "12.5px"
    fontWeight: 500
    lineHeight: 1.4
rounded:
  panel: "6px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "22px"
components:
  key:
    backgroundColor: "{colors.bezel-key}"
    textColor: "{colors.text}"
    typography: "{typography.body}"
    rounded: "{rounded.panel}"
    padding: "7px 12px"
  key-pressed:
    backgroundColor: "{colors.bezel-raised}"
    textColor: "{colors.text}"
    rounded: "{rounded.panel}"
  key-danger:
    backgroundColor: "{colors.bezel-key}"
    textColor: "#ffc2c8"
    rounded: "{rounded.panel}"
  well:
    backgroundColor: "{colors.well}"
    rounded: "{rounded.panel}"
---
# Design System: MiniV Stack Home

## Overview

**Creative North Star: "The front panel of the machine"**

MiniV Stack Home is not a SaaS dashboard; it is the front panel of a rack unit that happens to live in a browser. A matte graphite bezel holds recessed display wells, engraved legends, LED indicators and function keys. The operator glances at it the way they glance at a faceplate: LEDs first, then the counters, then the body of data underneath. Density is welcome, decoration is not.

The world is chosen from the use scene: a homelab operator at a desk, often in low ambient light, who needs to know in three seconds whether the stack is alive and what to do if it is not. Dark is the material, not the category default, and every lit element is a signal: an LED that glows is reporting a state, a seven-segment digit is reporting a measurement.

**Key Characteristics:**
- Alerts come before metrics; the question is "is it OK, and if not, what do I do?"
- LEDs (green / amber / red / unlit) are the only saturated colors on the panel.
- Seven-segment counters and VFD words for the four headline readouts; segmented LED bars for ratios.
- Navigation as function keys with a number and an attention LED; the keyboard digits 1-6 do the same. The key column is sticky: navigation never scrolls away.
- Monospace is reserved for data and measurements; prose and controls use the system sans.

## Colors

Graphite bezel over near-black wells, with mint-white readouts and LED status colors as the only chroma.

### Primary
- **LED Green** (#4ade80): lit indicator for healthy states (API up, router up, stack OK, active unit). Used only on LEDs and guard marks, never on text.
- **Segment Mint** (#6ff59a): lit segments of the seven-segment counters and the decode trace line.

### Secondary
- **Amber** (#fbbf24): warning LED (degraded stack, missing token, foreign host failures, guard blocking a restart) and the prefill trace line.
- **Signal Red** (#ff6272): failure LED (API down, router down, a stack unit in failed). The only red on the panel.

### Neutral
- **Bezel** (#15181b): the panel surface; **Bezel, raised** (#1c2024) and **Bezel key** (#24292e): keys, toasts and modal boxes.
- **Well** (#0a0c0e) and **Well, raised** (#0f1215): recessed display wells and notes; depth by tonal layering, not by borders.
- **Text** (#e9eef1), **Legend** (#a7b0b8), **Legend, dim** (#848d96): data, legends, and secondary captions. All three clear 4.5:1 on their surfaces.
- **VFD Mint-white** (#dff5ea) and **VFD, dim** (#9fd3bf): readout words and values, as if backlit.

### Named Rules
**The Lit Means Something Rule.** A glow belongs only to a lit LED, a lit segment or a VFD readout, capped at 8px. Nothing else glows.
**The Three Lights Rule.** Status is expressed with exactly three LED colors plus unlit. No fourth status hue, no gradients between them.

## Typography

**Body Font:** the system sans stack (-apple-system, Segoe UI, Roboto, Helvetica Neue, Arial).
**Data Font:** the system mono stack (ui-monospace, SF Mono, Menlo, Consolas, Liberation Mono).

**Character:** System fonts on purpose: this is an instrument, and the type should disappear into the reading. The sans carries legends, controls and prose; the mono carries measurements, unit names and raw output.

### Hierarchy
- **Headline** (700, 15px, 1.2, +0.14em, uppercase): one per view, the engraved name of the screen.
- **Body** (400, 12.5px, 1.5): leads, notes, alert copy; leads capped at 72ch.
- **Label** (600, 11px, +0.14em, uppercase): engraved legends on wells, readouts, meters, keys and the key column.
- **Data** (500, 12.5px): values, tables, journal, presets.
- **Readout word** (800, 30px, +0.10em): the VFD word (UP / DOWN) in the Router readout.
- **Key hint** (600, 11px mono): the small letter inside a key that names its shortcut (R, 1-6).

### Named Rules
**The Mono Is Measurement Rule.** Monospace appears only where a value, a unit or raw output is shown. Sentences are never set in mono.

## Layout

A front panel in three bands: a status strip on top (brand, four LEDs, last/next update, the keys Refresh and language), the body (a sticky 244px function-key column on the left, the display area on the right), and a footnote bar with the keyboard map. The display area is a single-column grid of wells with 16px gaps and 22px lateral padding; readouts sit in a 4-column row that folds to 2 columns under 1120px, and under 920px the key column becomes a horizontal key strip above the display. Wells never nest inside wells.

**Key Characteristics:** one view visible at a time, encoded in the URL hash (`#/router`, `#/services`); actions live inside the view that needs them (router restart with its guards, service actions with the token), never in a separate control view; the panel view reads top-down as LEDs, alerts, counters, meters, trace, table.

## Elevation & Depth

Depth is tonal first: wells are darker than the bezel (recessed), keys are lighter (raised). Shadows are used only to carve those two relationships and to lift transient layers.

### Shadow Vocabulary
- **Recess** (`inset 0 1px 0 rgba(0,0,0,.9), inset 0 0 0 1px rgba(255,255,255,.04), 0 1px 0 rgba(255,255,255,.05)`): display wells.
- **Key, raised** (`inset 0 1px 0 rgba(255,255,255,.08), inset 0 0 0 1px rgba(0,0,0,.6), 0 2px 0 #0b0d0f, 0 3px 7px rgba(0,0,0,.45)`): keys at rest.
- **Key, pressed** (`inset 0 0 0 1px rgba(255,255,255,.07), inset 0 2px 0 rgba(255,255,255,.05), 0 0 0 #0b0d0f`): the active function key and `:active`.
- **Lift** (`0 8px 24px rgba(0,0,0,.6)` with an inset 1px ring): toast and modal box.

### Named Rules
**The Carve, Don't Decorate Rule.** Every shadow either recesses a well or raises a key. A shadow that does neither is removed.

## Shapes

One radius for the whole panel: a machined 6px (`--r`). Grooves are 1px lighter-on-top and darker-below lines (`rgba(255,255,255,.07)` over `rgba(0,0,0,.65)`); wells carry no border, keys carry no border, notes carry a single 1px line. LEDs are 8px circles; the guard marks are 18px circles with a glyph; seven-segment digits are 18x34 boxes at 24px pitch.

## Components

### Keys (buttons)
- **Shape:** machined 6px radius, 7px 12px padding, 13px semibold label, optional 11px mono hint on the left.
- **Default:** raised bezel key (#24292e to #1c2024). **Hover:** one step lighter. **Active / current:** pressed, translated 2px down.
- **Danger** (restart router): the label tints to #ffc2c8 and the key's LED glows red; still a confirm dialog before anything runs.
- **Disabled:** 45% opacity, no travel (control OFF).
- **Service actions** (Servicios & lanes): compact keys in a wrapping row inside the table cell (Iniciar / Parar / Reiniciar, plus Limpiar failed for a failed unit). Disabled while control OFF; the router row offers only the guarded restart and the API row none. Secondary text under a cell value (unit description, probe details) is an 11.5px sans line that wraps, never a truncated string.
- **Recipe command** (Runbooks & recetas): the real router command in a VFD-colored pre block that wraps anywhere, with cwd and the keys Copy / How to run; runbooks and recipes render in the modal as 13px Markdown (headings, lists, tables, code wells) from escaped text.

### Function keys (navigation)
- Sticky vertical column (top: 0, scrolls internally if the viewport is short) grouped as Observar / Consultar with an engraved rule per group; each key is a 38px row with an engraved keycap digit, the label and the attention LED flush right. The LED lights red when the view holds a failure, amber when it holds a warning, unlit otherwise. Digits 1-6 on the keyboard select the same views; the label is wide enough that no key is ellipsized at desktop. Under 920px the column becomes a sticky horizontal strip above the display (digits and labels only).

### Wells (containers)
- **Corner Style:** 6px. **Background:** well (#0a0c0e), recessed. **Header:** 11px uppercase legend with an optional 11px caption on the right, separated by a 1px line. No border, no nesting.

### Readouts
- Router: a VFD word (UP / DOWN, 30px) with a LED. Models, Decode, Prefill: seven-segment counters (SVG polygons, lit mint, unlit at 10% mint) that render digits and the words IDLE / UP / DOWN; a 12px caption explains what is shown (presets loaded, busy slots, idle).

### LED bar meters
- 28 segments; lit from the left in green, amber past 60% and red past 85% for load, red for failed services. The numeric value sits on the legend line; the caption names the denominator.

### LEDs
- 8px circle; unlit segments stay faintly visible (7% white) so an unlit LED still reads as an LED. The API LED pulses while a poll is in flight.

### Alerts
- First well of the panel. Each row: LED (red / amber), sentence in the sans, and a key that jumps to the view where it can be fixed. Empty state: green LED and "Sin alertas - stack OK".

### Inputs
- Selects and the token field share the key shape (6px, bezel key, 13px). Focus is a 2px mint ring offset 2px, identical for keys, selects, inputs and summaries.

### Modal and toast
- Modal only for confirmation of a destructive action and for reading a runbook; fixed-position, lifted, 6px. Toast for outcomes, fixed above the footnote bar.

## Do's and Don'ts

### Do:
- **Do** put alerts above every metric and give each alert a key to the view that fixes it.
- **Do** show idle as idle (IDLE on the counter, an explanatory empty trace); never invent movement.
- **Do** keep one view visible at a time and encode it in the hash.
- **Do** use the mono stack only for values, units and raw output.

### Don't:
- **Don't** add a fourth status color, a gradient between states, or a glow on anything that is not lit.
- **Don't** nest a well inside a well or add a colored border to a card.
- **Don't** enable a control when the API reports control OFF, and never skip the confirm dialog or the server-side guards.
- **Don't** load any resource from a CDN; the panel is served from the local Health API only.

## Impeccable gate review (accepted findings)
The CLI gate (`impeccable` detector, report mode) returns 0 errors. The warnings it still raises are deliberate instrument
conventions, reviewed here so nobody "fixes" them by accident:
- **tiny-text (11px legends, 7 findings):** the Label role is an engraved legend, not body text; body copy is 12.5px/1.5 and
  the layout audit enforces >= 10.4px everywhere and >= 4.5:1 contrast. Raising legends would break the key column width.
- **all-caps-body (1):** the status strip and well legends are uppercase by design (rack-panel engraving); the longest
  uppercase run is a 40-char caption, never a passage.
- **overused-font (system sans):** system fonts on purpose (see Type / Character); the instrument should not carry a
  brand face, and no CDN is allowed.
- **advisories design-system-color / radius / font-size (10):** every value comes from the tokens above; the advisories
  fire because the detector reads the compiled CSS, not `DESIGN.md`.
