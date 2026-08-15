import { initialsFromName } from '../utils/formatters'

const SIZE_CLASSES = {
  sm: 'w-8 h-8 text-xs',
  md: 'w-14 h-14 text-lg',
  lg: 'w-24 h-24 text-2xl',
}

export default function Avatar({ user, size = 'md', className = '' }) {
  const label = user?.display_name || user?.username || '?'
  const sizeClass = SIZE_CLASSES[size] || SIZE_CLASSES.md

  if (user?.avatar_data) {
    return (
      <img
        src={user.avatar_data}
        alt={`${label}'s avatar`}
        className={`${sizeClass} rounded-full object-cover shrink-0 ${className}`}
      />
    )
  }

  return (
    <div
      className={`${sizeClass} rounded-full bg-gradient-to-br from-indigo-400 to-purple-600 flex items-center justify-center font-bold text-white shrink-0 ${className}`}
      aria-hidden="true"
    >
      {initialsFromName(label)}
    </div>
  )
}
