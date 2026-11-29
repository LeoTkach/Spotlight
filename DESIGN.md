# Design rules for the Spotlight page

Read this before changing the page. Spotlight is a working tool for a government maritime analyst: white,
black and one strong blue, large figures, solid blocks of colour, little text, nothing decorative.
New functions reuse what is here. A new colour, font, button style or layout is a question for the owner
of the design, not a decision to take along the way.

## Do not break these

1. The map opens empty. A case opens from "Test cases" or from a captured area. "Close case" empties it.
2. The legend is the only control of what the map shows. Filters and lists under the map change lists only.
   One approved exception: a pass column in "Statistics" opens that pass and scrolls up to the map. The legend
   switches and the selected tab stay as they are.
3. Every kind of mark on the map has its own switch in the legend.
4. A left click on a ship, or anywhere on its row, opens its case window. Only "Show on map" does something else.
5. Figures first, text second. Longer explanations stand behind a click.
6. Say only what the evidence supports: "unresolved", "possible" and "ambiguous" are normal answers.
   A bright return is a "radar candidate" until something identifies it. Never "dark ship" or "target".
7. Named vessels appear only as the visitors of a port inside the open area ("Port detected" and
   "Vessels that visited this port"). Without a port visit there is neither.
8. These were removed on purpose and stay out: an about-the-data section, live search information, a play
   button, the words "Next step", underlined rows, known objects among the radar candidates; in "Statistics" a
   written summary, an explanation of the results, a note that identity is unavailable, a note under "Review".

## Files

Edit only `site/template.html` (styles, markup and script in one file). `site/index.html` and
`public/index.html` are generated from it and must stay identical. After a change, run from the repository root:

```bash
python3 -c "import urllib.request as u; css = u.urlopen('https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css').read().decode(); html = open('site/template.html', encoding='utf-8').read().replace('/*LEAFLET_CSS*/', css); [open(f, 'w', encoding='utf-8', newline='').write(html) for f in ('site/index.html', 'public/index.html')]"
```

`python -m spotlight.cli export` also writes `public/`, but it deletes the folder first and rewrites
`runtime.json`. Without `SPOTLIGHT_API` set that removes the live search address from the published site.

## Looking at the page

`localhost` means your own computer. Nobody else can open yours, so everyone starts the page from their own copy of
the repository. It needs Python 3.7 or newer, nothing to install, and an internet connection for the map.

1. Get the repository (skip `git clone` if you have it) and the newest version of the branch to look at:

   ```bash
   git clone https://github.com/LeoTkach/Spotlight.git
   cd Spotlight
   git checkout investigation-ui
   git pull --ff-only
   ```

2. From that folder, start the page and leave the terminal open:

   ```bash
   python3 -m http.server 8766 --directory site
   ```

3. On the same computer open `http://localhost:8766`. `Ctrl+C` in the terminal stops it.

On Windows write `py` instead of `python3`, here and in the command above. If the port is taken, use another number
in both places. Reload the browser after rebuilding the page. Live search needs the service (see README.md); the
test cases work without it.

Without a copy of the repository: https://spotlight-gamma-two.vercel.app shows `main`. The Vercel comment in a pull
request links to a preview of its branch, which opens only for members signed in to the Vercel project.

## Colour

Use the variables in `:root`. The only values written directly are `#fff` and `#000`, for text on a filled block.

| Variable | Use |
| --- | --- |
| `--bg` | Page, panels, floating controls |
| `--surface` | Anything that holds a fact: rows, cards, quiet buttons |
| `--ink`, `--ink-hover` | Text; black blocks that carry weight: total, selected tab, main menu, "Record decision" |
| `--muted` | Secondary text |
| `--line`, `--control` | Hairlines and grey hover; the edge of a field |
| `--blue`, `--blue-strong`, `--on-blue` | The only interactive colour, always filled; its hover; text on it |
| `--blue-soft`, `--blue-tint`, `--blue-hover` | "Possible" card; advice box; hover of rows, passes and menu items |
| `--alert` | No AIS in reach, warnings, a size out of range |
| `--ghost`, `--ghost-soft` | Doubtful returns |
| `--known`, `--casing`, `--sea` | Infrastructure; the white edge of every mark; map background |

The bars of "Still open" in "Statistics" have their own approved colours: the hue of the reason's sign, full while a
first review is awaited, light once evidence is requested (a 40% mix of `--alert` with white for red). Only there.

On the map a hue has one meaning, and the pattern repeats it: solid blue ring, AIS supports it; dashed blue,
it could; dashed red, no AIS in reach; dotted grey, doubtful; black square, diamond and ring, known objects.
A card is coloured only when its count is above zero. No gradients, no blue outlines as decoration.

## Type and size

Lato for all text, 400 and 700; 900 only for the name "Spotlight". 15px body, 13px smallest (12px on map labels,
11px in the map's source line). Numbers in columns carry `.num`. Controls are 44px tall (`--target`), 34px in
list rows. Corners: `--r-control` for controls, `--r-panel` for panels. Panels have no borders; `--float` is
the shadow of what floats over the map and of nothing else.

## What to reuse

| Need | Use |
| --- | --- |
| Main act, one in view | `.btn.primary` |
| Black act or menu | `.btn.dark` |
| Other act | `.btn`; in a list row `.btn.small`; over the map `.btn.white.float` |
| Icon-only button | `.round` or `.round.bare`, with `aria-label` |
| Act that reads as text | `.linkbtn` |
| Icon | 16px line icon, `<svg class="ico" viewBox="0 0 16 16" aria-hidden="true">` |
| Counts of a pass | `.tally` with `.tile`, all in one row |
| Measures in a case window | `figures([[value, unit, label], ...])` |
| Facts in a case window | `<dl class="facts">` |
| Advice in a case window | `<div class="next">`, text only, no heading |
| Entry of a ship in a list | `listPills()`: red for "sanctioned" and "shadow fleet", quiet for "detained"; the sources in the facts |
| Label on the map | `.maplabel`; red ones go through `tidyLabels()`, which hides what would cover a ring or another label |
| List | `.tblwrap` around `<table class="rows">`; the name in `.rowname`, its quiet addition in `.quiet` |
| State in a list | `.tag` with the mark from `ringSvg()` |
| Columns per pass | `.cols` with `.key`; all columns equally wide, at least 24px, scrolling when they do not fit |
| Bars to choose from | `.reasons`; the bar is 28px inside a 44px button, the chosen one has a black edge |
| Short label | `.pill`, `.pill.review` |
| List filters | `.filters` with `.count` |
| Case window | `openCase(title, main, side)` |
| Blocks on its right | `.act.inv` (Investigate), `.act.review` (decision, options as `.choice`) |
| Hover card on a mark | `attachHover(layer, note(title, text))`, as few lines as possible |
| Temporary warning | `warn(text)`; neutral message `warn(text, "info")`. It leaves after 8 seconds |
| Something that floats in and out | class `fx` and the `hidden` attribute |
| Text from data | `esc()` before it goes into HTML, `setText(id, text)` elsewhere |

A new kind of mark needs a key in `SHOWN`, its sign in `MARK`, an entry in `groupsOf` inside `renderLegend`
and its count in `n`. Draw it into `groups[key]`; the legend then switches it.

## States and motion

- Hover is always lighter than selected. Chosen in blue hovers `--blue-hover`; chosen in black hovers grey
  (`--line`). A blue button darkens to `--blue-strong`, a black one lightens to `--ink-hover`.
- A selected radio is black like its label. A field shows no blue ring when clicked: its edge turns `--ink`.
- `--quick` (160 ms) for colour under the pointer, `--calm` (280 ms) for what appears, both with `--ease`.
- Nothing moves unless the analyst did something. `prefers-reduced-motion` stops all motion; in scripts check `reduced`.

## Layout

Header: name left, "Close case" with the open case and its dates in the middle, "Test cases" right. Map: zoom top
left, "Port detected" and under it "Back to area" top right, "Capture area" bottom left; the panel of a captured
area at the area's top left corner. Legend right of the map. Below: passes, date, cards in one row, "AIS data and
matching method", tabs (pass evidence left; port visitors and "Statistics" right), list. Nothing under the map has a
maximum width. Below 900px everything stacks. Do not move these; add beside them.

A case window: status and list entries, three figures, advice, facts. "Investigate" opens its form on the right and,
for a ship with Danish AIS, the draught history in `#hist-slot` (candidate: after the facts; vessel: after the advice),
made of the same figures, facts and advice. An empty slot takes no space. What scrolls is the content, never the
window with its header.

The draught history says only what the reports show: loaded out of sight means deeper when it came back than when it
was last seen. A draught that was not reported and port visits that were not checked are said to be exactly that.

"Statistics" sums up every pass of the open search, whatever pass, legend switch or list filter is chosen. An
observation counts as open while its AIS result leaves a question, or while evidence is requested for it.

## Words

Sentence case. A button names its act and keeps that name: "Search", "Investigate", "Record decision". Times are in
UTC and say so. Write `≈ 156 m` for a radar length and `+17.6 dB` for brightness. A warning says what is wrong and
the limit: "Each side must be 2–60 km." A missing service or an empty result says what to do next.

## Access

WCAG 2.1 AA. Text contrast at least 4.5:1, marks 3:1. Everything works from the keyboard with a visible focus ring;
colour never carries a meaning alone. Fields have labels, changing counts `aria-live="polite"`, tables real headers.

## Before handing over

- [ ] Only `site/template.html` was edited by hand, and both `index.html` files were rebuilt from it.
- [ ] No new colour, font, shadow or button style; no existing element moved or restyled.
- [ ] Dublin, Gulf of Finland, Skagen, Great Belt, Langeland and Kronstadt open and close; the empty map still works; no console errors.
- [ ] Checked at 375, 768, 1440 and 2300 px: no sideways scrolling of the page.
- [ ] The new part works with the keyboard, with the service off, and with no data.
- [ ] Every new interface element is listed for the design review.
