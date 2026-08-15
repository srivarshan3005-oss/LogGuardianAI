import { Users } from 'lucide-react'
import Card from '../components/Card'

const TEAM = [
  { name: 'Priya Nair', role: 'Full Stack Lead', initials: 'PN' },
  { name: 'Arjun Mehta', role: 'AI Engineer', initials: 'AM' },
  { name: 'Sofia Torres', role: 'UI/UX Designer', initials: 'ST' },
  { name: 'Daniel Kim', role: 'DevOps Engineer', initials: 'DK' },
]

const MENTORS = [
  { name: 'Dr. Elena Vasquez', role: 'Faculty Mentor, Distributed Systems' },
  { name: 'Rahul Iyer', role: 'Industry Mentor, SRE @ Enterprise SaaS' },
]

export default function TeamPage() {
  return (
    <div className="max-w-3xl mx-auto space-y-6 slide-in">
      <div>
        <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-3">Team</p>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          {TEAM.map((m) => (
            <Card key={m.name} className="p-4 text-center">
              <div className="w-12 h-12 rounded-full bg-gradient-to-br from-cyan-400 to-indigo-600 flex items-center justify-center text-sm font-bold text-white mx-auto mb-2">
                {m.initials}
              </div>
              <p className="text-sm font-semibold text-slate-200">{m.name}</p>
              <p className="text-xs text-slate-500 mt-0.5">{m.role}</p>
            </Card>
          ))}
        </div>
      </div>
      <div>
        <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-3">Mentors</p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {MENTORS.map((m) => (
            <Card key={m.name} className="p-4 flex items-center gap-3">
              <div className="w-10 h-10 rounded-full bg-white/10 flex items-center justify-center">
                <Users size={16} className="text-slate-400" />
              </div>
              <div>
                <p className="text-sm font-semibold text-slate-200">{m.name}</p>
                <p className="text-xs text-slate-500">{m.role}</p>
              </div>
            </Card>
          ))}
        </div>
      </div>
    </div>
  )
}
