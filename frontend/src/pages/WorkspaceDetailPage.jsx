import { useState, useEffect, useCallback } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import { RoleBadge } from './WorkspacesPage'
import {
  OverviewTab, MembersTab, ActivityTab, NotificationsTab, AIAnalysisTab,
} from '../components/workspace/WorkspacePanel'
import DiscussionsTab from '../components/workspace/DiscussionsTab'
import ReviewsTab from '../components/workspace/ReviewsTab'
import { WORKSPACE_TABS } from '../utils/workspaceTabs'
import * as workspaceService from '../services/workspaceService'

export default function WorkspaceDetailPage() {
  const { workspaceId } = useParams()
  const navigate = useNavigate()
  const [workspace, setWorkspace] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [activeTab, setActiveTab] = useState('overview')

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setWorkspace(await workspaceService.getWorkspace(workspaceId))
    } catch (err) {
      setError(err.message || 'Failed to load workspace')
    } finally {
      setLoading(false)
    }
  }, [workspaceId])

  useEffect(() => { load() }, [load])

  if (loading) return <LoadingState label="Loading workspace..." />
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!workspace) return null

  return (
    <div className="space-y-5">
      <div>
        <button
          onClick={() => navigate('/workspaces')}
          className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200 mb-3"
        >
          <ArrowLeft size={13} /> All workspaces
        </button>
        <div className="flex items-center gap-3">
          <h1 className="text-xl font-bold text-white">{workspace.name}</h1>
          <RoleBadge role={workspace.my_role} />
        </div>
        {workspace.description && <p className="text-sm text-slate-400 mt-1">{workspace.description}</p>}
      </div>

      <div className="flex flex-wrap gap-1.5 border-b border-white/10 pb-3">
        {WORKSPACE_TABS.map((tab) => {
          const Icon = tab.icon
          return (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                activeTab === tab.id
                  ? 'bg-cyan-500/15 border border-cyan-500/30 text-cyan-300'
                  : 'border border-transparent text-slate-400 hover:bg-white/5'
              }`}
            >
              <Icon size={13} /> {tab.label}
            </button>
          )
        })}
      </div>

      {activeTab === 'overview' && <OverviewTab workspaceId={workspaceId} />}
      {activeTab === 'members' && <MembersTab workspaceId={workspaceId} myRole={workspace.my_role} />}
      {activeTab === 'discussions' && <DiscussionsTab workspaceId={workspaceId} />}
      {activeTab === 'reviews' && <ReviewsTab workspaceId={workspaceId} hasRepository={!!workspace.repository_id} />}
      {activeTab === 'activity' && <ActivityTab workspaceId={workspaceId} />}
      {activeTab === 'notifications' && <NotificationsTab workspaceId={workspaceId} />}
      {activeTab === 'ai' && <AIAnalysisTab workspaceId={workspaceId} hasRepository={!!workspace.repository_id} />}
    </div>
  )
}
