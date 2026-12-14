import { useEffect, useRef } from 'react'

// Shared native-dialog focus behavior for institutional forms and confirmations.
export default function useInstitutionDialog(open, onCancel, fallback) {
  const ref=useRef(null),trigger=useRef(null)
  useEffect(()=>{
    const element=ref.current
    if(open){
      trigger.current=document.activeElement
      if(!element.open)element.showModal()
      element.querySelector('input:not(:disabled),select:not(:disabled),button:not(:disabled)')?.focus()
    }else if(element.open){
      element.close()
      const target=trigger.current?.isConnected?trigger.current:fallback.current
      target?.focus()
    }
  },[open,fallback])
  const trapFocus=event=>{
    if(event.key!=='Tab')return
    const controls=[...ref.current.querySelectorAll('input:not(:disabled),select:not(:disabled),button:not(:disabled)')].filter(element=>element.getClientRects().length)
    const first=controls[0],last=controls.at(-1)
    if(!first){event.preventDefault();ref.current.focus()}
    else if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus()}
    else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus()}
  }
  const cancel=event=>{event.preventDefault();onCancel()}
  return{ref,trapFocus,cancel}
}
