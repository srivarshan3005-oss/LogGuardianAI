import { memo } from 'react'

function Card({ children, className = '', ...rest }) {
  return (
    <div
      className={`rounded-[20px] border border-white/10 bg-white/[0.04] backdrop-blur-xl shadow-[0_8px_30px_rgba(0,0,0,0.3)] ${className}`}
      {...rest}
    >
      {children}
    </div>
  )
}

export default memo(Card)
