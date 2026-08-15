import { memo } from 'react'
import { TrendingUp } from 'lucide-react'
import Card from './Card'
import AnimatedNumber from './AnimatedNumber'

const ACCENT_MAP = {
  cyan: 'text-cyan-400 bg-cyan-400/10',
  red: 'text-red-400 bg-red-400/10',
  amber: 'text-amber-400 bg-amber-400/10',
  emerald: 'text-emerald-400 bg-emerald-400/10',
  violet: 'text-violet-400 bg-violet-400/10',
}

function StatCard({ icon: Icon, label, value, suffix = '', accent = 'cyan', trend }) {
  return (
    <Card className="p-5">
      <div className="flex items-start justify-between">
        <div>
          <p className="text-xs font-medium text-slate-400 mb-2">{label}</p>
          <p className="text-2xl font-bold text-white tracking-tight">
            <AnimatedNumber value={value ?? 0} />
            {suffix}
          </p>
          {trend != null && trend !== 0 && (
            <p className={`text-xs mt-1 flex items-center gap-1 ${trend > 0 ? 'text-red-400' : 'text-emerald-400'}`}>
              <TrendingUp size={12} className={trend < 0 ? 'rotate-180' : ''} />
              {Math.abs(trend)}% vs yesterday
            </p>
          )}
        </div>
        <div className={`p-2.5 rounded-xl ${ACCENT_MAP[accent]}`}>
          <Icon size={20} />
        </div>
      </div>
    </Card>
  )
}

export default memo(StatCard)
