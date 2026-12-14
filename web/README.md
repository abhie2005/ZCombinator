# Continuum — landing site

Two screens, one scroll:

1. **Hero** — headline + **Get started here**.
2. **Connect** — instructions on the left; on the right the QR code is the
   whole picture, on a plain white panel with the channel row beneath it.
   Pressing a channel blurs the code out and back in on the new one.

Then a dark footer that closes the page.

Both screens live inside the scroll story in
`src/components/ui/floo-landing-scroll.tsx`; the call to action jumps between
them.

## Run it

```bash
npm install
npm run dev      # http://localhost:5173
npm run build    # static output in dist/
npm run preview  # serve the build
```

Stack: Vite + React 19 + TypeScript + Tailwind CSS v4, laid out in the shadcn
structure (`components.json`, `@/components/ui`, `@/lib/utils`). No shadcn
primitives are pulled in yet — `npx shadcn@latest add <component>` works as-is.

## Swapping the placeholders

Everything fake is in one place: `src/lib/channels.ts`, read by both the hero's
connect screen and the responsive fallback.

| Field | What to change it to |
|---|---|
| `handle` | the real number / username / address |
| `href` | the real deep link (`wa.me/…`, `t.me/…`, `mailto:`, `sms:`) |
| `qr` | path to the real code, e.g. `'/qr/whatsapp.png'` |

Drop the real QR images in `public/qr/`. Until `qr` is set, each card paints a
stand-in from `qr-placeholder.tsx` — correct silhouette (finder patterns,
timing tracks, alignment block, centre mark), deterministic noise, and a
`PLACEHOLDER` tag on the card so nobody ships it by accident. Remove that tag
once the real codes are in.

## How the connect screen is put together

The hero draws a fixed 1440×1036 canvas from a markup string, so the two halves
of the screen are built differently:

- **Left** (instructions) is plain markup inside the component. `run()` staggers
  the heading, the three steps and the button in on scroll.
- **Right** (the code) is React — `hero-qr-panel.tsx`, portaled into the
  `#qrslot` div the markup leaves empty. It owns the channel state; `run()` only
  fades the slot as a whole, so the two never fight over the same styles.
  The panel is a centred flex stack on white, so the code sizes itself against
  the box rather than sitting in a card: change `.qrbox` in the hero CSS to
  resize it.
  Its classes (`.qrcard`, `.qrchip`, …) are defined in the hero's own CSS rather
  than Tailwind, because the component injects `.fld *{margin:0;padding:0}`
  after our stylesheet and would beat utility classes.

## The responsive fallback

`connect-section.tsx` is the same content as a normal, flowing section. It is
`lg:hidden` — the hero scales its fixed canvas down to roughly a quarter on a
phone, which leaves the code and the buttons too small to use, so below 1024px
the page shows this instead and the call to action scrolls there.

## What came from the original component

`floo-landing-scroll.tsx` started as the Floo landing component. Screen 1 is
untouched; screen 2 (previously the Agents/Integrations tabs, the chat demo,
and the integration cards over a rock photo) was replaced with the connect
screen. The rock images and the matching branches of `run()` are gone. `src/index.css` also relaxes its
`overscroll-behavior` to `auto` so the wheel carries on into the page below
instead of being trapped in the hero's own scroll box.

**Still Floo's:** the nav wordmark, and screen 1's headline ("The design canvas
for people and AI agents"). Those need rewriting for Continuum.

## Serving it from the Python app

The FastAPI app serves the owner UI at `/`, so this site isn't wired in. To
host the build alongside it, add to `create_app()` in `continuum/main.py`:

```python
SITE_DIR = Path(__file__).resolve().parent.parent / "web" / "dist"
if SITE_DIR.is_dir():
    application.mount("/site", StaticFiles(directory=SITE_DIR, html=True), name="site")
```
