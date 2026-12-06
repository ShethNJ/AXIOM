# Amber CriticalPath control tower: design

The product makes one claim: it tells a procurement manager which late items matter, which question is worth
asking, which fix is worth paying for, and it proves each answer. The interface has to make the proof legible.
It must not decorate it.

## Principles

1. **The data is the only loud thing.** Neutral surfaces and one accent. Colour carries meaning: the binding
   chain, a verdict, a slip. It never decorates. No gradients and no decorative motion. Transitions are limited
   to colour and opacity, and they are disabled under `prefers-reduced-motion`.
2. **Every number has a source.** Figures render through `<Num value unit source>`. The source path, for example
   `risk.result.chance.accepted.validation.lcb`, is in `data-source` and on hover. A missing value renders as
   `n/a` with the reason; it is never a zero or a placeholder figure. No demo number is written in source.
3. **Show the reasoning next to the answer.** Each decision panel pairs the recommendation with a "Why this is
   right" block that states the economics or the maths with the API's own numbers. Terms of art carry a glossary
   tooltip (`<Term id="lcb">`).
4. **Failures and refusals are first-class.** "Not accepted", `needs_human`, failed checks and unreachable
   endpoints are shown prominently, in the danger colour with an icon and words. They are never hidden behind
   a success state.
5. **Live vs replay is always visible.** The top-bar badge reads `LIVE · backend <commit>` or
   `REPLAY · recorded <date> at <commit>`. Replay mode cannot approve.

## Tokens (`src/styles/index.css`)

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `bg` / `surface` / `surface-2` | `#fafaf9` / `#ffffff` / `#f5f5f4` | `#0c0a09` / `#161412` / `#1f1c1a` | page, cards, insets |
| `border` / `border-strong` | `#e7e5e4` / `#d6d3d1` | `#2e2a27` / `#44403c` | hairlines, inputs |
| `fg` / `fg-muted` / `fg-subtle` | `#1c1917` / `#57534e` / `#6b6560` | `#fafaf9` / `#a8a29e` / `#9a938d` | text (all AA on surface) |
| `accent` (text, lines) | `#b45309` | `#fbbf24` | links, focus ring, the binding chain, selection |
| `accent-fill` + `accent-fill-fg` | `#f59e0b` + `#1c1917` | same | primary emphasis fills (dark text on amber) |
| `accent-soft` | `#fef3c7` | `#3a2a0a` | highlighted rows |
| `danger` / `danger-soft` | `#b91c1c` / `#fee2e2` | `#f87171` / `#3b1414` | late, not accepted, failed check |
| `success` / `success-soft` | `#15803d` / `#dcfce7` | `#4ade80` / `#0f2e1a` | certified, accepted, passed check |
| `chart-accent` | `#d97706` | `#d97706` | chart marks (dataviz validator: lightness band, ≥3:1 on both surfaces) |
| `chart-neutral` / `chart-grid` | `#78716c` / `#e7e5e4` | `#a8a29e` / `#2e2a27` | non-highlighted marks, gridlines |

- **Neutral palette:** warm grey (stone). It sits well with amber and reads as paper in light mode.
- **Accent:** amber, the product's name. Amber means "this is on the critical path / this is what we recommend".
- **Semantic colours** are used sparingly, always with an icon and a word, never colour alone.

## Type and spacing

- **Font:** system UI stack (Inter if installed). Tabular figures everywhere (`font-feature-settings: "tnum"`).
- **Scale (14 px base):** 11 (`text-2xs`, labels and eyebrows, uppercase, tracked), 12 (`text-xs`, secondary),
  14 (`text-sm`, body), 16 (`text-base`), 20 (`text-xl`, page titles), 24 to 30 (hero numbers only).
- **Spacing:** a 4 px grid. Cards use 20 px padding; gaps between cards are 16 to 20 px; page gutters are
  16 px on mobile and 32 px on desktop. Radius is 8 px (cards) and 6 px (controls).

## Layout

- **App shell:**
  - A 240 px left navigation for the 7 pages. Below `lg` it becomes a modal drawer.
  - A sticky 56 px top bar with the project name, the project id and day, the LIVE/REPLAY badge and the
    theme toggle.
  - Content is capped at about 1400 px.
- **Pages:** a header (title and one-line purpose), then a KPI row, then the main panels. Two columns at `xl`,
  one column below.

## Components

- `components/ui/*`: shadcn-style wrappers over Radix (button, card, badge, tooltip, tabs, switch, slider,
  input, label, separator, skeleton).
- `components/Num.tsx`: one backend number with unit and source. It refuses `undefined`, `null` and `NaN`.
- `components/Term.tsx` + `lib/glossary.ts`: glossary tooltips for Δ*, total float, binding chain, certificate,
  LCB, Wilson interval, Bonferroni, EVPI, EVSI, regret and plan hash. They are written from INTERFACES.md,
  CONTRACT.md, ARCHITECTURE.md and KICKOFF_v5.
- `components/states.tsx`: `LoadingState`, `EmptyState` (what is missing and why), `ErrorState` (it tells a
  404 "endpoint not available" from "backend unreachable" and from "not in the replay recording"), and
  `QueryBoundary`.
- `components/charts/*`: the Gantt (custom SVG, keyboard focusable bars, quotes on hover and focus) and the
  cost-vs-reliability frontier (Recharts).
- `components/shell/*`: the app shell, the navigation, `ModeBadge` and `ThemeToggle`.

## Charts

Charts follow the dataviz method:
- thin marks, a 1 px recessive grid and a single axis;
- direct labels only on the points the story is about (the deterministic plan, the accepted plan, the target);
- a tooltip on hover and on focus;
- a table view for every chart;
- the binding chain is the accent and everything else is neutral;
- negative float (late) is marked in danger with a label.

## Accessibility

- AA contrast for text in both themes.
- A visible 2 px focus ring.
- A skip link.
- Every control has a label.
- Charts have a table alternative.
- Tooltips open on focus as well as on hover.
- Status is never conveyed by colour alone.

## Approvals (security boundary)

The UI is a human channel. To approve, the human:
1. types the one-time login token (printed by `python -m cpath.cli serve`), which is sent once to
   `POST /api/session`; the server sets an HttpOnly cookie;
2. sends an `X-CSRF` header, held in memory only;
3. types the first 8 characters of the plan hash.

Nothing secret is ever written to localStorage or sessionStorage. Only the theme preference and the replay flag
are stored. Replay mode refuses to approve.
