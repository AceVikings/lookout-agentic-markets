# Lookout design system — "Linear" direction

Reference: Linear (linear.app). Principle: **calm, dense, precise.** The product is the hero; chrome stays out of the way. Premium comes from restraint, hairlines, and alignment — not decoration.

## 1. Principles
1. **Product first.** Use an interactive window with three panes for agents, the thread and evidence, and properties. Show live data and concise loading or unavailable states.
2. **Hairlines over boxes.** Separate with 1px low-contrast borders, not heavy cards, fills or shadows.
3. **One accent.** Mint (`--mint`) only: live dots, links, focus, primary highlights. Bot colours appear only on the bot eyes avatar.
4. **Quiet type.** Medium weight (500), tight tracking, generous line-height. Hierarchy by size and grey value, not bold.
5. **Evidence over claims.** Every claim shows its source: block number, ENS identity, tx hash. Mono for machine values.
6. **Motion is subtle.** 150–250 ms, ease-out, opacity/translate only. Respect `prefers-reduced-motion`.

## 2. Tokens (defined in `src/styles.css` `:root`)
| Token | Value | Use |
|---|---|---|
| `--canvas` | `#08090a` | page background |
| `--sidebar` | `#0d0e10` | rails, cards, window chrome |
| `--panel` | `#101113` | main panes |
| `--raised` | `#17181b` | hover / selected rows, inputs |
| `--border` | `#ffffff14` (≈ `#1e1f22`) | all hairlines |
| `--border-strong` | `#ffffff24` | hover / focus borders |
| `--text` | `#f7f8f8` | primary text |
| `--muted` | `#8a8f98` | secondary text |
| `--faint` | `#62666d` | tertiary, timestamps |
| `--mint` | `#70cbb0` | the single accent |
| bot colours | lavender `#c8b6ff`, rose `#f5a6c3`, periwinkle `#a1baff`, lime `#bbdf9d`, peach `#ffc18f` | bot avatars only |
Radii: `--r-sm 6px` (controls, rows), `--r-md 8px` (cards, inputs), `--r-lg 12px` (windows, panels), `999px` (pills only).

## 3. Typography
- Family: Inter (400/500/600). Mono for hashes, blocks, numbers: `ui-monospace, "JetBrains Mono", SFMono-Regular, monospace`.
- Display (hero h1): `clamp(40px, 5.6vw, 64px)`, weight 500, line-height 1.04, tracking `-0.035em`, subtle top-to-bottom white→grey gradient.
- Section h2: `clamp(28px, 3.6vw, 40px)`, weight 500, tracking `-0.03em`.
- Body: 14–15px / 1.6, `--muted`. UI text 13px. Eyebrow/label: 11–12px, uppercase, `.08em` tracking, `--faint`.
- Never use weight > 600. Never use letter-spacing tighter than `-0.04em`.

## 4. Layout
- Content width 1136px max; hero text left-aligned; page gutters `clamp(16px, 4vw, 48px)`.
- Sections separated by a hairline with a short bright tick at the left (`.lp-rule`), 96–144px vertical rhythm.
- Header: 56px, sticky, translucent `--canvas` + backdrop blur, bottom hairline. Brand left, nav centre, CTA right (white pill, 32px high).
- Product window: `--r-lg`, 1px border, three columns, bleeds off the bottom of the hero behind a gradient fade.

## 5. Components
- **Button pill.** Primary = white pill (`.light`); secondary = transparent with hairline (`.bordered`). 34–36px high, 13px/550. Pills are the only fully-rounded element.
- **Row/list item.** 32–40px, `--r-sm`, hover `--raised`, selected `--raised` + `--text`.
- **Card.** `--sidebar` fill, 1px `--border`, `--r-md`, no shadow. Hover: border `--border-strong`.
- **Fact list (`dl`).** Label left (`--muted`), value right (`--text`), hairline between rows.
- **Status dot.** 6px mint with soft glow = live. Faint grey = stale/unavailable.
- **Avatar eyes.** Brand mark; keep animation (blink/glance), reduced-motion safe.
- **Offline data.** Use a faint dot and a loading or unavailable message for missing live data.

## 6. Voice
Short, concrete, calm. Lead with what the agent *does* ("Watches HBAR / SAUCE"), end with proof ("block 8,120,442"). No hype words.

## 7. Implementation notes — Tailwind only
- **Style with Tailwind utilities in JSX.** Do not add new hand-written CSS classes. Tokens are in `@theme inline` (`src/styles.css`) → `bg-canvas bg-sidebar bg-panel bg-raised border-line border-line-strong text-fg text-muted text-faint text-mint rounded-sm/md/lg font-mono`.
- **Shared recipes live in `src/ui.ts`** (pills, icon buttons, links, cards, chat bubbles, composer, rail rows). Import them instead of repeating long class strings.
- Component CSS in `styles.css` sits in `@layer components` so Tailwind utilities take precedence.
- Avatar eyes, brand-eyes and their keyframes stay in CSS (not expressible as utilities). `Avatar` accepts `className` for sizing (`w-[22px]`).
- Keep accessibility: visible focus (`:focus-visible` raises background), 40px+ touch targets on mobile, `aria-pressed` on toggles (style with `aria-pressed:` variants).

## 8. Workspace chat (signed-in app)
- **Rail:** 13px/500 agent names in `--muted`, `--text` on hover/selected; 22px avatars; 34px rows; no bold.
- **Thread:** 720px centred column. Agent replies are plain text beside a 22px avatar (no bubble fill). User messages are a subtle bubble: `--raised` fill, 1px `--border`, `--r-lg`. Never use a white/high-contrast fill for user messages.
- **Composer:** `--sidebar` fill, 1px border → `--border-strong` on focus, `--r-lg`. Send = 32px white circle when enabled, `--raised`/`--faint` when disabled.
- **Side panel:** hairline-separated rows, 11px uppercase `--faint` labels, mono values.
- Scoped under `.app-main` so landing `.bubble` styles are unaffected.
