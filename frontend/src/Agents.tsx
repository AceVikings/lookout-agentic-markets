export const agents = [
  { shape: 'watch' },
  { shape: 'research' },
  { shape: 'signals' },
  { shape: 'risk' },
  { shape: 'approvals' },
  { shape: 'activity' },
] as const

export type Agent = (typeof agents)[number]

export const avatarColors = ['mint', 'lavender', 'rose', 'periwinkle', 'lime', 'peach'] as const
export type AvatarStyle = { shape: Agent['shape']; color?: (typeof avatarColors)[number] }
export type AgentAppearance = Required<AvatarStyle>

export function Avatar({ agent, className = '' }: { agent: AvatarStyle; className?: string }) {
  return <span className={`avatar avatar--${agent.shape} ${className}`.trim()} data-color={agent.color} aria-hidden="true"><span /><span /></span>
}
