import type { ComponentType, SVGProps } from 'react'
import {
  EmailIcon,
  IMessageIcon,
  SmsIcon,
  TelegramIcon,
  WhatsAppIcon,
} from '@/components/ui/channel-icons'

/* ──────────────────────────────────────────────────────────────────────────
   PLACEHOLDER HANDLES — swap these for the real numbers/addresses before any
   public demo. Drop real QR images in `public/qr/` and set `qr` to the path
   (e.g. '/qr/whatsapp.png'); until then each card paints a stand-in code.

   Single source of truth: both the hero's connect screen and the responsive
   fallback section read from here.
   ────────────────────────────────────────────────────────────────────────── */
export interface Channel {
  id: string
  name: string
  icon: ComponentType<SVGProps<SVGSVGElement>>
  accent: string
  handle: string
  scanHint: string
  action: string
  href: string
  qr?: string
}

export const CHANNELS: Channel[] = [
  {
    id: 'whatsapp',
    name: 'WhatsApp',
    icon: WhatsAppIcon,
    accent: 'var(--color-whatsapp)',
    handle: '+1 555 014 2200',
    scanHint: 'Point your camera at the code — it opens a WhatsApp thread with Continuum.',
    action: 'Open in WhatsApp',
    href: 'https://wa.me/15550142200?text=Renew%20parking%20permit%20P-1002%20for%206%20months',
  },
  {
    id: 'imessage',
    name: 'iMessage',
    icon: IMessageIcon,
    accent: 'var(--color-imessage)',
    handle: '+1 555 014 2200',
    scanHint: 'Scan on an iPhone or Mac to start the thread in Messages.',
    action: 'Open in Messages',
    href: 'sms:+15550142200&body=Renew%20parking%20permit%20P-1002%20for%206%20months',
  },
  {
    id: 'telegram',
    name: 'Telegram',
    icon: TelegramIcon,
    accent: 'var(--color-telegram)',
    handle: '@continuum_agent',
    scanHint: 'Scan to open the Continuum bot, then press Start.',
    action: 'Open in Telegram',
    href: 'https://t.me/continuum_agent?start=hello',
  },
  {
    id: 'email',
    name: 'Email',
    icon: EmailIcon,
    accent: 'var(--color-email)',
    handle: 'agent@continuum.run',
    scanHint: 'Scan to draft a mail, or just write to the address — the subject is the chore.',
    action: 'Write an email',
    href: 'mailto:agent@continuum.run?subject=Renew%20parking%20permit%20P-1002',
  },
  {
    id: 'sms',
    name: 'SMS',
    icon: SmsIcon,
    accent: 'var(--color-sms)',
    handle: '+1 555 014 2200',
    scanHint: 'Scan to open your texting app with the number filled in.',
    action: 'Send a text',
    href: 'sms:+15550142200?body=Renew%20parking%20permit%20P-1002%20for%206%20months',
  },
]
