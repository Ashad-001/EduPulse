export default function AppIcon({ name }) {
  return <span className={'ed-icon ed-icon--' + name} aria-hidden="true"><img alt="" src={name === 'pulse' ? '/assets/evidence-thread/pulse.svg' : '/assets/app-shell/' + name + '.svg'} /></span>
}
