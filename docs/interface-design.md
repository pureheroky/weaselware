# Interface design

Weaselware should make system measurements easy to read with minimal decoration.
Use the existing PySide6 components, bundled Inter and charcoal/red theme. This
guide applies to local Qt views; browser or Figma mockups are not a substitute for
checking the rendered application.

## Surfaces and hierarchy

A logical section gets at most one bordered panel. Within it, use a section
heading, muted supporting text and whitespace to separate related content. Sibling
sections may each have a panel. A chart, table or explanation inside a panel does
not need another enclosing card.

| Context | Component or treatment |
| --- | --- |
| Standalone section | `panel()` or an existing `ChartPanel` |
| Standalone metric summary | `StatStrip(titles)` |
| Metrics inside a section | `StatStrip(titles, framed=False)` |
| Details inside a section | `Disclosure(title)`; no surrounding border |
| Standalone collapsible section | `Disclosure(title, framed=True)` |
| Original event message | `ReadOnlyText`; selectable plain text, height follows content |
| Editable input or selector | Existing custom control with its functional boundary |

For example, the event section owns its single panel. Its event table, explanation
and expandable original message share that surface. The original message has no
extra panel, editor frame, fixed empty area or separate scrolling region. Long
messages scroll with the page. Keep Windows messages in plain-text mode so markup
in a log cannot change their presentation.

Use the current spacing scale: 18 px between sections, about 20 px of panel inset,
12 px between related elements and 8 px between a disclosure and its contents.
Align inner text with the section content instead of adding successive insets.
Keep the existing 13 px body, 15 px section headings and muted secondary text.
Reserve red for emphasis and active states. Add no decorative badges, status
labels or icons without a clear user purpose.

## Errors and unavailable data

Use `AlertMessage` for failures: a custom warning icon, a clear title and selectable
details on a tinted surface with one accent edge. Red means a reading failed or is
unavailable; amber means partial data or preparation. This functional state marker
does not add another framed card. Show neutral timestamps separately from errors,
and remove the notice when collection recovers. Keep notices at their content height.

If no usable sensor exists, hide its empty selector and graph. Keep real readings
when other sensors fail, identify unavailable values and explain stale data. Place
available recovery actions near the notice. Short pages stay aligned at the top,
without spreading headings and values across the empty window.

## Reviewing a change

Inspect the actual Qt view at 1120×760 and a larger window. Include expanded and
collapsed details, a short message, a long unbroken identifier and multiline text.
Inspect at increased scaling when changing sizing or typography. Confirm that:

- there is no bordered panel inside another bordered panel;
- long text wraps without clipping and the page remains the scrolling surface;
- details remain selectable and copyable, with visible keyboard focus;
- live updates preserve selection and disclosure state;
- missing readings, collection errors and demo data are still identified;
- headings, metrics and actions align without repeated inset steps.

Use existing interaction tests for behavior and screenshots for appearance. Add
new tests for meaningful behavior changes, rather than assertions that duplicate
cosmetic implementation choices.

Use the shared `label()` factory for text updated live. Its `LiveLabel` preserves
selection instead of resetting unchanged text. `ReadOnlyText` applies minimal
document edits, normalizes Windows line endings and preserves UTF-16 cursor/anchor
positions without retaining an undo history. Reuse existing widgets when only
values change; inventory/SMART refreshes must not rebuild unchanged field schemas.

Initial loading uses the dedicated startup page. Steps reflect first reader
attempts, including explicit partial/error results. Keep full diagnostics selectable
under a flat disclosure. Optional failures must not leave the loader spinning
forever; a slow initialization can expose an explicit Open available data action.
Keep the default loader to the brand, current step and an indeterminate animated
line. Put the checklist and copyable diagnostics under Initialization details.
Run the short completion/fade transition before opening the dashboard; never use
guessed percentages or delay collection to make progress appear smooth.
Reader progress travels separately from live metric snapshots. Show Waiting until
a reader starts, Reading while it works, and its real result as soon as the first
attempt finishes. The compact counter counts completed attempts, not elapsed time.
Keep the first full measurement as the gate for opening the dashboard; progress
messages alone must never open an empty view or regress after an older snapshot.

Large-folder scans are an explicit action, independent of monitor history and view
pause. Keep results and their flat summary in one surface. Preserve selected paths
as rankings update, show allocation separately from logical size, and identify
omitted entries and interrupted scans. Scan workers must not traverse files in the
GUI process or start as part of application initialization.
