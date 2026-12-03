import { memo } from 'react'
import { LEVEL_BG } from '../utils/constants'

function Badge({ level }) {
  return (
    <span
      className={`inline-flex items-center px-2.5 py-1 rounded-full text-[11px] font-semibold border ${
        LEVEL_BG[level] || LEVEL_BG.INFO
      }`}
    >
      {level}
    </span>
  )
}

export default memo(Badge)
