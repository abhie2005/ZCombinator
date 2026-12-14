import type { ComponentType, SVGProps } from 'react'
import {
  EmailIcon,
  IMessageIcon,
  SmsIcon,
  TelegramIcon,
  WhatsAppIcon,
} from '@/components/ui/channel-icons'

interface ChannelMetadata {
  id: string
  name: string
  icon: ComponentType<SVGProps<SVGSVGElement>>
  accent: string
  scanHint: string
  action: string
}

export interface PublicChannel {
  id: string
  handle: string
  href: string
}

export type Channel = ChannelMetadata & PublicChannel

export const TRAVEL_PITCH =
  'Text one message. A team of agents checks your calendar, coordinates with your friends, and searches live travel sites — then remembers how you like it done.'

const CHANNELS: ChannelMetadata[] = [
  {
    id: 'whatsapp',
    name: 'WhatsApp',
    icon: WhatsAppIcon,
    accent: 'var(--color-whatsapp)',
    scanHint: 'Point your camera at the code — it opens a WhatsApp thread with ZCombinator.',
    action: 'Open in WhatsApp',
  },
  {
    id: 'imessage',
    name: 'iMessage',
    icon: IMessageIcon,
    accent: 'var(--color-imessage)',
    scanHint: 'Scan on an iPhone or Mac to start the thread in Messages.',
    action: 'Open in Messages',
  },
  {
    id: 'telegram',
    name: 'Telegram',
    icon: TelegramIcon,
    accent: 'var(--color-telegram)',
    scanHint: 'Scan to open the ZCombinator bot, then press Start.',
    action: 'Open in Telegram',
  },
  {
    id: 'email',
    name: 'Email',
    icon: EmailIcon,
    accent: 'var(--color-email)',
    scanHint: 'Scan to draft a mail, or just write to the address — the subject is your request.',
    action: 'Write an email',
  },
  {
    id: 'sms',
    name: 'SMS',
    icon: SmsIcon,
    accent: 'var(--color-sms)',
    scanHint: 'Scan to open your texting app with the number filled in.',
    action: 'Send a text',
  },
]

export async function fetchChannels(signal: AbortSignal): Promise<Channel[]> {
  const response = await fetch('/api/public/channels', { signal })
  if (!response.ok) return []
  const channels: PublicChannel[] = await response.json()
  return CHANNELS.flatMap((metadata) => {
    const channel = channels.find(({ id }) => id === metadata.id)
    return channel ? [{ ...metadata, ...channel }] : []
  })
}
