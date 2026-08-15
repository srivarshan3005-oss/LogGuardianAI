import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../../context/ToastContext'
import ReviewsTab from '../ReviewsTab'
import * as workspaceService from '../../../services/workspaceService'

vi.mock('../../../services/workspaceService')

function renderTab(props = {}) {
  return render(
    <ToastProvider>
      <ReviewsTab workspaceId="WS-1" hasRepository={true} {...props} />
    </ToastProvider>,
  )
}

const REVIEW_LIST = [
  { id: 'REV-1', workspace_id: 'WS-1', repository_id: 'REPO-1', title: 'Fix validation', description: '', base_ref: 'main', head_ref: 'feature-x', status: 'open', created_by: 'USR-1', reviewer_id: null, comment_count: 1, created_at: 't', updated_at: 't' },
]

const REVIEW_DETAIL = {
  ...REVIEW_LIST[0],
  comments: [
    { id: 'RVC-1', review_id: 'REV-1', author_id: 'USR-1', author_username: 'alice', body: 'please add a test', file_path: 'app/service.py', symbol_id: null, line_number: 4, resolved: false, created_at: 't', updated_at: 't' },
  ],
}

const DIFF = {
  status: 'ahead', ahead_by: 1, behind_by: 0, total_commits: 1,
  files: [{ path: 'app/service.py', previous_path: null, status: 'modified', additions: 2, deletions: 1, changes: 3, patch: '@@ -1,2 +1,3 @@' }],
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('ReviewsTab', () => {
  it('shows a message when no repository is linked', () => {
    renderTab({ hasRepository: false })
    expect(screen.getByText('No repository linked')).toBeInTheDocument()
  })

  it('shows an empty state when there are no reviews', async () => {
    workspaceService.listReviews.mockResolvedValue([])
    renderTab()
    expect(await screen.findByText('No reviews yet')).toBeInTheDocument()
  })

  it('lists reviews with status and ref range', async () => {
    workspaceService.listReviews.mockResolvedValue(REVIEW_LIST)
    renderTab()
    expect(await screen.findByText('Fix validation')).toBeInTheDocument()
    expect(screen.getByText('main → feature-x')).toBeInTheDocument()
    expect(screen.getByText('open')).toBeInTheDocument()
  })

  it('creates a review', async () => {
    workspaceService.listReviews.mockResolvedValue([])
    workspaceService.createReview.mockResolvedValue(REVIEW_LIST[0])
    renderTab()
    await screen.findByText('No reviews yet')

    fireEvent.change(screen.getByLabelText('Review title'), { target: { value: 'Fix validation' } })
    fireEvent.change(screen.getByLabelText('Head ref'), { target: { value: 'feature-x' } })
    fireEvent.click(screen.getByRole('button', { name: /New review/i }))

    await waitFor(() => expect(workspaceService.createReview).toHaveBeenCalledWith('WS-1', expect.objectContaining({
      title: 'Fix validation', base_ref: 'main', head_ref: 'feature-x',
    })))
  })

  it('opens a review and renders the diff from the existing Repository Diff Engine', async () => {
    workspaceService.listReviews.mockResolvedValue(REVIEW_LIST)
    workspaceService.getReview.mockResolvedValue(REVIEW_DETAIL)
    workspaceService.getReviewDiff.mockResolvedValue(DIFF)
    renderTab()

    fireEvent.click(await screen.findByText('Fix validation'))
    await waitFor(() => expect(workspaceService.getReviewDiff).toHaveBeenCalledWith('WS-1', 'REV-1'))
    expect(await screen.findByText('app/service.py')).toBeInTheDocument()
    expect(screen.getByText(/1 commit ahead, 1 file changed/)).toBeInTheDocument()
  })

  it('adds and resolves a review comment', async () => {
    workspaceService.listReviews.mockResolvedValue(REVIEW_LIST)
    workspaceService.getReview.mockResolvedValue(REVIEW_DETAIL)
    workspaceService.getReviewDiff.mockResolvedValue(DIFF)
    workspaceService.addReviewComment.mockResolvedValue({})
    workspaceService.resolveReviewComment.mockResolvedValue({})
    renderTab()

    fireEvent.click(await screen.findByText('Fix validation'))
    await screen.findByText('please add a test')

    fireEvent.click(screen.getByLabelText('Resolve comment'))
    await waitFor(() => expect(workspaceService.resolveReviewComment).toHaveBeenCalledWith('WS-1', 'REV-1', 'RVC-1'))

    fireEvent.change(screen.getByLabelText('Comment body'), { target: { value: 'lgtm' } })
    fireEvent.click(screen.getByRole('button', { name: '' }))
    await waitFor(() => expect(workspaceService.addReviewComment).toHaveBeenCalledWith(
      'WS-1', 'REV-1', expect.objectContaining({ body: 'lgtm' }),
    ))
  })

  it('changes review status', async () => {
    workspaceService.listReviews.mockResolvedValue(REVIEW_LIST)
    workspaceService.getReview.mockResolvedValue(REVIEW_DETAIL)
    workspaceService.getReviewDiff.mockResolvedValue(DIFF)
    workspaceService.updateReview.mockResolvedValue({ ...REVIEW_DETAIL, status: 'approved' })
    renderTab()

    fireEvent.click(await screen.findByText('Fix validation'))
    await screen.findByText('please add a test')

    fireEvent.change(screen.getByLabelText('Review status'), { target: { value: 'approved' } })
    await waitFor(() => expect(workspaceService.updateReview).toHaveBeenCalledWith('WS-1', 'REV-1', { status: 'approved' }))
  })
})
