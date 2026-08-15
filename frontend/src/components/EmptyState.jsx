import Card from './Card'

export default function EmptyState({ icon: Icon, title, description }) {
  return (
    <Card className="p-12 text-center max-w-lg mx-auto slide-in">
      {Icon && <Icon size={32} className="text-cyan-400 mx-auto mb-3" />}
      <p className="text-slate-200 font-semibold">{title}</p>
      {description && <p className="text-slate-500 text-sm mt-1">{description}</p>}
    </Card>
  )
}
