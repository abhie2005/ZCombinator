import type { ComponentType, SVGProps } from 'react'
import {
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
    id: 'sms',
    name: 'SMS',
    icon: SmsIcon,
    accent: 'var(--color-sms)',
    scanHint: 'Scan to open your texting app with the number filled in.',
    action: 'Open in Messages',
  },
]

export async function fetchChannels(signal: AbortSignal): Promise<Channel[]> {
  const response = await fetch('/api/public/channels', { signal })
  if (!response.ok) return []
  const channels: PublicChannel[] = await response.json()
  return withMetadata(channels.filter(({ id }) => id === 'telegram'))
}

function withMetadata(channels: PublicChannel[]): Channel[] {
  return CHANNELS.flatMap((metadata) => {
    const channel = channels.find(({ id }) => id === metadata.id)
    return channel ? [{ ...metadata, ...channel }] : []
  })
}

export interface JoinResult {
  channels: Channel[]
  message: string
}

export async function joinAgent(phone: string): Promise<JoinResult> {
  const response = await fetch('/api/public/join', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ phone }),
  })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const detail = body?.detail
    throw new Error(
      typeof detail === 'string' && detail ? detail : 'Could not get your agent number. Try again.',
    )
  }
  const result: { channels: PublicChannel[]; message: string } = await response.json()
  return { channels: withMetadata(result.channels), message: result.message }
}
