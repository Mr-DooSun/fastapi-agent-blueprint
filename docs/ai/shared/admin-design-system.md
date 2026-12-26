# Admin Design System

How to build NiceGUI admin pages so they share one consistent, modern look and
stay easy to extend. Introduced with #193.

## Principles

- **Intuitive over classic.** Favor clear hierarchy, whitespace, and modern
  affordances over dense, rigid forms.
- **Token-driven.** All color / shape / elevation / typography come from
  `theme.py` tokens. Pages reference `AdminClasses` / `AdminMetrics` or Quasar
  semantic props (`color=primary`, `text-negative`) — **never** raw hex or
  Quasar palette classes (`bg-blue-800`, `text-grey-7`, …). This is enforced by
  `tests/unit/_core/infrastructure/admin/test_no_hardcoded_styles.py`.
- **One implementation per shape.** Every repeated UI shape has exactly one
  builder in the component library. If you reach for `ui.card()` / `ui.dialog()`
  / `ui.aggrid()` directly in a page, check the catalog first.
- **Small, sharp set.** Prefer extending an existing builder's kwargs over
  adding a near-duplicate. A new builder needs a second real call site.

## Layering

```
theme.py            tokens (AdminColors / AdminVars / AdminMetrics / AdminClasses)
   ▲ consumed by    + build_admin_css() (single theme, no bundled webfont)
components/         builders — the ONLY place tokens become elements
   ▲ consumed by
base_admin_page.py  layout.py        interface/admin + _apps/admin pages
```

The dependency is one-directional: `components/` consumes `theme.py`; pages and
`BaseAdminPage` consume `components/`. **Components must never import
`base_admin_page`** (cycle). Value formatting / masking / column selection stay
in the caller; builders only render what they are given.

## Theme, motion & focus

- **One theme (neutral mono).** There is no preset selection — the look is
  defined directly as token dicts in `theme.py`: `_BRAND_TOKENS` (the Quasar
  `--q-*` palette, emitted under `body`), `_ROOT_TOKENS` (shape + light chrome +
  light content, emitted in `:root` with `_LAYOUT_TOKENS`) and `_DARK_TOKENS`
  (the `.body--dark` overrides). `build_admin_css()` takes no arguments. To
  rebrand a fork, changing `AdminColors.PRIMARY` is usually enough. The look: a
  desaturated Tailwind **zinc** ramp (`--admin-bg` `#fafafa`, `--admin-border`
  `#e4e4e7`, `--admin-text-muted` `#71717a`), a **single** blue accent
  (`#2563eb`) for interactive/active state, three status hues reserved for
  outcomes (`#16a34a` / `#dc2626` / `#d97706`), a **light-mode chrome flip**
  (white sidebar/header + dark text in light mode, chrome re-asserted in
  `.body--dark`), `8px` cards with `6px` buttons, and a **flat login backdrop**.
  Standalone pages without the shell (login) render the shared
  `render_dark_mode_toggle()` from `layout.py` so light/dark works pre-auth.
- **Every colour comes from one ramp.** All `AdminColors` values are Tailwind
  steps, pinned by `test_palette_is_on_a_single_ramp`. This is not tidiness:
  before #365 the palette mixed a Toss ramp with a Tailwind slate ramp, and two
  ramps with different hue/saturation curves cannot be reconciled by nudging
  individual tokens. Put a new colour on the same ramp or it will read wrong.
- **`--q-*` must be emitted under `body` with `!important`.** NiceGUI writes its
  own brand palette as an **inline style on `<body>`** (`--q-primary: #5898d4`,
  teal secondary, purple accent, cyan info). An inline declaration outranks
  every stylesheet rule regardless of specificity, so a `--q-*` declaration in
  `:root` is **inert** — which is what shipped from #193 until #365, leaving
  every button, badge and `text-primary` on NiceGUI's defaults beside the
  `--admin-*` greys. `!important` in a stylesheet does outrank a normal inline
  declaration, so `_BRAND_TOKENS` keeps the inject-once model with no per-page
  `ui.colors()` call. Pinned by
  `test_brand_palette_is_emitted_on_body_with_important`. If a Quasar-coloured
  control ever renders the wrong colour, check this first.
- **Dark mode separates by border, not elevation or shadow.** `_DARK_TOKENS`
  drops chrome to the page colour (`#09090b`) so the card (`#18181b`) is the only
  raised surface, and the separator is `--admin-chrome-border` / `--admin-border`
  rather than a shadow. `--admin-shadow` is a `shadow-sm`-scale hint in both
  modes; don't lean on it for separation. `--q-dark` / `--q-dark-page` are set
  too, so Quasar's *own* dark surfaces (menus, dialogs, selects, tooltips) land
  on the same zinc ladder instead of `#1d1d1d` / `#121212`.
- **Style tokens.** `--admin-chrome-border` (chrome separator — re-declared in
  `_DARK_TOKENS` since the chrome flips), `--admin-radius-button` (button
  radius), `--admin-login-bg` (flat login backdrop, set per mode). Charts read
  `AdminColors.PRIMARY` / `CHART_AXIS` / `CHART_GRID` directly (their canvas is
  outside the CSS-var cascade, so they do **not** flip with dark mode — the
  neutrals are mid-tone on purpose).
- **No webfont.** `--admin-font` is a system stack with Hangul fallbacks for
  platforms whose UI font has no Hangul coverage (`Segoe UI` does not, so Windows
  falls through to Malgun Gothic). #193's self-hosted Wanted Sans and the
  `/admin-static` mount that served it are gone. The emitted CSS contains no
  `@font-face` and no `url(` at all, pinned by
  `test_font_is_a_system_stack_with_no_webfont` — so the panel makes no
  third-party request on load. A fork adding a webfont must restore the static
  mount in `_apps/admin/bootstrap.py` and relax that test.
- **`--admin-drawer-text` must differ from `--admin-text-muted`.** `layout.py`
  mutes inactive nav icons with `.admin-text-muted`, and `.admin-nav-section`
  colours section headers from the same token; equal values make both a silent
  no-op. Pinned by `test_drawer_text_and_muted_are_distinct_in_both_modes`.
- **AG Grid surfaces come from `--admin-*`, all of them or none.** `.admin-grid`
  maps `--ag-background-color`, `--ag-header-background-color`,
  `--ag-border-color`, `--ag-row-border`, `--ag-row-hover-color` and
  `--ag-odd-row-background-color` onto the theme tokens. Setting only *some* is
  the trap: pinning the odd row to kill striping while the grid body keeps the
  quartz surface makes striping reappear **inverted**. Zebra striping is off by
  design (`--admin-row-alt` == `--admin-surface`) — rows separate by border.
  `--ag-row-border` is the v33 Theming API name; the legacy
  `--ag-row-border-{color,style,width}` trio no longer applies.
- **State transitions, not motion.** `_HELPER_CSS` eases colour and border
  changes on cards, buttons, nav items, grid rows and inputs — and nothing
  moves. There is no hover-lift and no press-squish (both were removed in #365
  as dated on a data-dense admin surface); `test_no_lift_on_hover` fails on any
  `transform` declaration in the payload. Everything is disabled under
  `prefers-reduced-motion`. Don't re-implement hover/press feedback per page.
- **Single focused flow (page-author convention).** A page shows what the user
  must do *now* — current step, progress, and the stop/cancel action — before
  anything secondary. Guided flows (e.g. `/admin/setup`) read top-to-bottom as
  one task, not a dense form grid.
- **Single primary CTA (page-author convention).** At most one `color=primary`
  button per view; supporting actions stay flat/secondary, destructive ones use
  `c.confirm_dialog`. The primary button is the one thing the focused flow is
  driving toward.

> **AG Grid rendering fix (gotcha).** AG Grid v33 hides cells via
> `:where(.ag-delay-render) … { visibility:hidden }` until first render, then
> drops the class. In the NiceGUI embed the class can get stuck (grid initialises
> before its container is laid out), leaving rows permanently invisible — data is
> in the DOM but the grid looks empty. `_HELPER_CSS` forces
> `.admin-grid .ag-cell/.ag-row/.ag-header-cell` to `visibility: visible`
> (the zero-specificity `:where()` rule cannot win). Keep this when touching grid CSS.

> **Mermaid diagrams.** `ui.mermaid(...).classes(AdminClasses.DIAGRAM)` recolours the
> SVG from the theme tokens, so it follows the light/dark toggle. Do not change its
> font: Mermaid sizes each box to its own font, and another one cuts the labels off.
> Only code-defined text may go into the source.

## Component catalog

Import surface: `from src._core.infrastructure.admin import components as c`.

| Builder | Kind | Use |
|---------|------|-----|
| `c.page_header(title, *, subtitle=, back_to=, actions=)` | leaf | Page heading; `back_to` adds a back button, `actions` a right-aligned slot |
| `c.card(*, clickable_to=, classes=)` | context mgr | A themed card; `clickable_to` makes the whole card navigate |
| `c.section(title=)` | context mgr | A titled content section |
| `c.stat_card(label, value, *, icon=)` | leaf | Metric tile (caption + value). Carries a minimum width (`--admin-stat-card-min-width`): a card sizes to its own content, so a row of them came out 88 / 64 / 62px wide and read as unrelated boxes rather than one row of metrics (#380) |
| `c.field_row(label, value, *, is_empty=, link_to=)` | leaf | One label/value detail row (value pre-formatted); `link_to` makes the value a link to another page |
| `c.text_field / textarea_field / number_field / select_field` | leaf | Form inputs — always `outlined` |
| `c.action_dialog(title, *, width=, subtitle=)` | context mgr | Dialog with arbitrary body; yields `(dialog, card)`; opens on exit |
| `c.confirm_dialog(title, message, *, on_confirm, on_success=, danger=)` | async | Confirm-an-action; see contract below |
| `c.data_grid(column_defs, row_data, *, compact=, auto_height=, row_click_to=, link_columns=, on_cell_click=, on_row_click=, selection=)` | leaf | AG Grid with the admin theme + shared defaults. Height: default = viewport-sized, `compact=True` = shorter, `auto_height=True` = derived from the row count (no empty space under the last row) — only for a **caller-bounded** row count. `auto_height` deliberately avoids AG Grid's `domLayout: "autoHeight"`, which breaks in the NiceGUI embed: the inner wrapper grows past the outer element and paints over the next section. **Width:** columns are never squeezed to fit (NiceGUI's `fitGridWidth` default is off): a column with a `width` keeps it, one without flexes down to `GRID_MIN_COL_WIDTH`, an all-fixed set flexes in proportion, and the grid scrolls horizontally — so pass a `width` only when the default is wrong. **Links:** `link_columns={field: value -> route}` gives the cells of a column their own page and the look of `ui.link`; a cell without a value is no link and follows `row_click_to` like the rest of the row. Quote the value in the route. **Keyboard:** with any click action, Enter on the focused cell does what a click does. **Selection:** rows carry no selection control; pass `selection="single"` only when the caller acts on the selection. **Values:** see [Showing values](#showing-values). **Scope:** this is the *list-page* grid and its columns spread to fill the container (measured: 488px each for `active` / `sqlite`). For a short status list, compose rows directly (#380) |
| `c.bar_chart(categories, values)` | leaf | ECharts vertical bar; sized by `AdminClasses.CHART` / `--admin-chart-height`, bar fill = `AdminColors.PRIMARY`, top corners rounded |
| `c.pagination(*, current, total_pages, on_prev, on_next)` | leaf | Previous / page / Next row, the one pagination for every admin list. Render it whenever the table is drawn: with a single page both buttons are disabled. A list that shows an empty message instead of the table shows no pagination |
| `c.empty_state(icon=)` | context mgr | **Full-panel** empty placeholder — centred, with a large icon and `48px` vertical padding. For "this list has no rows", not for an inline note: used for a one-line remark inside a populated section it spends ~250px on one sentence (#368). Inline notes are a plain `ui.label(...).classes("admin-text-muted")` |
| `c.toast_success / toast_warning / toast_error(message)` | leaf | Standardized `ui.notify` |
| `c.report_error(exc, *, context)` | async | Route a caught exception through the sanitizing `AdminErrorHandler` |

### Showing values

Formatting is display only (#448): the API and the database do not change, and
`formatting.py` under `src/_core/infrastructure/admin/` holds it.

| Value | Shown as | How | Column filter matches |
|-------|----------|-----|-----------------------|
| `datetime` | `YYYY-MM-DD HH:MM:SS`, header ends in `(UTC)`, `width=190` | `BaseAdminPage` does it; hand-written grids call `format_timestamp` | the date picker, or the text on screen |
| `bool` | `Yes` / `No` | `c.data_grid`, from the value type | `Yes` / `No` |
| `Decimal` | every digit, no trailing zeros | `c.data_grid`, from the value type; sent as text, sorted and filtered as a number | the number |
| count (tokens, requests, ms) | `1,234,567` | `ColumnConfig(count=True)`, or `COUNT_FORMATTER` in a hand-written grid; give large ones `GRID_COUNT_COL_WIDTH` | the number, typed without commas |

A count is declared, not guessed from `int`, so IDs and versions are never grouped.

**Limit of the `(UTC)` label.** A value with a time zone is converted to UTC; one
without is taken as UTC. Columns filled by the database's `now()` (`created_at`,
`updated_at`) are UTC only while the database session time zone is UTC — always
on SQLite, the default of the official PostgreSQL image. On a database set to
another zone those columns are mislabelled.

A list sends the browser only the fields of its visible columns, plus `id` for
the row click: a `hidden` column and a DTO field without a column stay on the
server. A formatter or click handler that reads another field needs a
`build_row_data` override that adds it. A column that is both `masked` and
`hidden` is shown nowhere (list or detail). A `masked` column on screen shows
`****`.

### Multi-column composition (and the gap that breaks it)

Full-width stacked sections are the default and are wrong once a section has less
to say than the page is wide. Measured on the dashboard at 1920px before #380: a
1588px plot holding one bar, a 10-row status table giving 488px each to `active`
and `sqlite`, and the stat tiles huddled in 294px to their left. The page was
1186px tall with a mostly-unused right half — and the fix needed **no new
content**, only two columns.

Use Quasar's own column classes on a `ui.row`, not a fixed-width aside: `col-12
col-md-8` / `col-12 col-md-4` also collapses to one column below `md`.

**The trap:** NiceGUI puts `gap: var(--nicegui-default-gap)` on every
`.nicegui-row`, and it is added *on top of* `q-col-gutter-md`. Two columns that
sum to 12/12 then overflow by that gap and the aside wraps underneath — measured
at y=709 instead of y=169, with the classes and widths all correct, which is why
it does not look like a spacing bug. Set `gap: 0` on the row and let the Quasar
gutter own the spacing. (The dashboard's populated view survived this by accident
for one round: a `q-gutter-md` on its main column contributed a cancelling
negative margin.)

A panel that can appear both inside an aside and at full width should bound its
own width (`max-width`) rather than trust its container — otherwise it stretches
and puts each value ~1000px from its label.

### Navigation (the `/api` prefix)

The app runs with `root_path="/api"`, and NiceGUI puts that prefix on every URL
that starts with `/` — an absolute admin path takes a direct visit at `/admin/…`
to `/api/admin/…`. `admin/navigation.py` therefore sends a URL relative to the
page being viewed, so the visitor keeps the prefix they came through.

- Go somewhere with `navigate_to("/admin/…")`; make an anchor with
  `link(text, "/admin/…")`. Pass the absolute admin path — the helper makes it
  relative. `ui.navigate.to`, `ui.link` (except a literal `https://` address),
  `ui.navigate.history` and `href=` props fail `test_navigation.py`.
- Builder arguments (`back_to`, `clickable_to`, `link_to`, `row_click_to`,
  `link_columns`, `HeaderLink.path`) take admin paths and go through the helper.
- A path outside `/admin`, or one with `..`, a backslash, a `#` or an outer
  space, is refused: the page stays and says so.
- Quote values that come from data (`quote(value, safe="")`).

### `confirm_dialog` contract (important)

`on_confirm()` does the work, owns its own try/except + audit + notifications,
and **returns `success: bool`**. The builder owns only the loading state and
ordering: it wraps `on_confirm` in `button_loading`, and **only on `True`**
closes the dialog and then awaits `on_success` (e.g. a list refresh). On
`False` the dialog stays open. Never close / navigate from inside `on_confirm`.

## Recipe: build a new admin page

1. **Standard CRUD** → just a `BaseAdminPage` config (no custom rendering). The
   base class already routes through the component builders, so you get the
   system for free. Use `/add-admin-page`. A domain with extra screens (a
   summary, a playground) lists them in `header_links=[HeaderLink(label, path,
   icon)]`; they render as flat buttons in the list header. The target route must
   require the same `page_key` as the list, or the link leads to a refusal.
2. **Custom page** (summary, dashboard widget, playground):
   - `require_auth*` is the **first statement** (enforced by
     `test_route_coverage.py`).
   - `@admin_error_boundary(context=...)` on the route.
   - `admin_layout(...)` for the shell, then compose `c.page_header`, `c.card` /
     `c.section`, `c.stat_card`, `c.data_grid`, … — never raw `ui.card` /
     `ui.aggrid` for these shapes.
3. **Write actions** → `c.confirm_dialog` (destructive) / `c.action_dialog`
   (forms). `on_confirm` owns audit + notify; the builder owns close/refresh.

## DO / DON'T

**DO**
- Use `c.text_field` (outlined enforced) and the other form builders.
- Use `c.confirm_dialog` for destructive actions.
- Surface caught exceptions via `c.report_error` (sanitized).
- Add a new shared shape as a builder in `components/`, not an inline page helper.

**DON'T**
- Hardcode `bg-*` / `text-*` / `border-*` palette classes or inline `height: Npx`
  on a grid (the AST guard fails).
- Call `ui.notify(str(exc))` / `c.toast_error(str(exc))` — leaks internals.
- Put `require_auth` anywhere but the first statement of the route.
- Call `ui.navigate.to` or `ui.link` for an admin page (see Navigation).
- Add a builder that wraps a single `ui.label` with no shared behavior.
- Reach for `c.data_grid` for a short, read-only status list — it brings
  full-width columns that do not belong there.
- Stack full-width sections when a section has less to say than the page is wide;
  check the composition at 1920px before assuming the layout is fine.

## Reference

- Tokens: `src/_core/infrastructure/admin/theme.py`
- Builders: `src/_core/infrastructure/admin/components/`
- Base page: `src/_core/infrastructure/admin/base_admin_page.py`
- Guards: `tests/unit/_core/infrastructure/admin/test_no_hardcoded_styles.py`,
  `test_route_coverage.py`
- Admin page DI pattern: `docs/ai/shared/project-dna.md` §11
