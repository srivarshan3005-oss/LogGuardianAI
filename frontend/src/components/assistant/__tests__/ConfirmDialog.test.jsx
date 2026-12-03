import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import ConfirmDialog from '../ConfirmDialog'

vi.mock('../../../hooks/useTheme', () => ({ useTheme: () => ({ theme: 'dark' }) }))

describe('ConfirmDialog', () => {
  it('renders nothing when closed', () => {
    const { container } = render(<ConfirmDialog open={false} title="t" message="m" onConfirm={vi.fn()} onCancel={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('is an accessible modal with the safe action focused first', () => {
    render(<ConfirmDialog open title="Delete this?" message="Gone forever" onConfirm={vi.fn()} onCancel={vi.fn()} />)
    const dialog = screen.getByRole('alertdialog', { name: 'Delete this?' })
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(dialog).toHaveAccessibleDescription('Gone forever')
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus()
  })

  it('confirms and cancels via buttons, Escape and backdrop', () => {
    const onConfirm = vi.fn()
    const onCancel = vi.fn()
    const { container } = render(<ConfirmDialog open title="t" message="m" confirmLabel="Remove" onConfirm={onConfirm} onCancel={onCancel} />)
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }))
    expect(onConfirm).toHaveBeenCalledTimes(1)
    fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Escape' })
    fireEvent.click(container.querySelector('[aria-hidden="true"]'))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onCancel).toHaveBeenCalledTimes(3)
    expect(onConfirm).toHaveBeenCalledTimes(1)
  })

  it('keeps Tab focus inside the dialog', () => {
    render(<ConfirmDialog open title="t" message="m" onConfirm={vi.fn()} onCancel={vi.fn()} />)
    const dialog = screen.getByRole('alertdialog')
    const cancel = screen.getByRole('button', { name: 'Cancel' })
    const del = screen.getByRole('button', { name: 'Delete' })
    fireEvent.keyDown(dialog, { key: 'Tab' })
    expect(del).toHaveFocus()
    fireEvent.keyDown(dialog, { key: 'Tab' })
    expect(cancel).toHaveFocus()
    fireEvent.keyDown(dialog, { key: 'Tab', shiftKey: true })
    expect(del).toHaveFocus()
  })

  it('returns focus to the opener when closed', () => {
    function Harness({ open }) {
      return (<><button>opener</button><ConfirmDialog open={open} title="t" message="m" onConfirm={vi.fn()} onCancel={vi.fn()} /></>)
    }
    const { rerender } = render(<Harness open={false} />)
    screen.getByText('opener').focus()
    rerender(<Harness open />)
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus()
    rerender(<Harness open={false} />)
    expect(screen.getByText('opener')).toHaveFocus()
  })
})
