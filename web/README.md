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

## Build and run

From `web/`:

```bash
npm install
npm run build
```

The build goes to `continuum/site/`. Commit that output with source changes so
deployments can serve it through FastAPI at `/`. The owner UI is at `/app`.

The page fetches `/api/public/channels` at runtime. Set the public contact
details using the corresponding environment variables:

| Channel | Environment variable |
|---|---|
| iMessage | `CONTINUUM_IMESSAGE_HANDLE` |
| SMS | `CONTINUUM_SMS_HANDLE` |
| WhatsApp | `CONTINUUM_WHATSAPP_HANDLE` |
| Telegram | `CONTINUUM_TELEGRAM_HANDLE` |
| Email | `CONTINUUM_EMAIL_ADDRESS` |

The page generates each QR code from the returned link. It only shows channels
that have been configured and displays “Coming online…” when the list is empty.

## How the connect screen is put together

The hero draws a fixed 1440×1036 canvas from a markup string, so the two halves
of the screen are built differently:

- **Left** (instructions) is plain markup inside the component. `run()` staggers
  the heading, the three steps and the button in on scroll.
- **Right** (the code) is React — `hero-qr-panel.tsx`, portaled into the
  `#qrslot` div the markup leaves empty. It owns the selected channel; `run()` only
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
