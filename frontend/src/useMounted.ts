import { useEffect, useRef } from 'react'

/** False once this component instance has unmounted, so a late answer can tell that the
 *  editor which asked is gone (its sheet was switched away) and leave the screen alone. */
export function useMounted() {
  const mounted = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  return mounted
}
