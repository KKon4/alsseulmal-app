import { useEffect, useState } from 'react'
import { useStore } from '../store'

export function Toast() {
  const toast = useStore((s) => s.toast)
  const [show, setShow] = useState(false)
  useEffect(() => {
    if (!toast.n) return
    setShow(true)
    const t = setTimeout(() => setShow(false), 1800)
    return () => clearTimeout(t)
  }, [toast.n])
  return (
    <div className={'toast' + (show ? ' show' : '')} id="toast" role="status" aria-live="polite">
      {toast.msg}
    </div>
  )
}
