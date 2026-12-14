import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import useAuth from '../../hooks/useAuth'
import { InstitutionBrand } from '../institutions/InstitutionUI'
import { authErrors, safeReturnPath, validateAuth } from '../../services/authSession'
import '../layout/edupulse-shell.css'
import continuityUrl from '../../assets/evidence-thread/continuity.svg?url'
import './auth.css'

export default function AuthPage({ kind }) {
  const registering = kind === 'register'
  const auth = useAuth(), location = useLocation(), navigate = useNavigate()
  const [values, setValues] = useState({ username:'',email:'',first_name:'',last_name:'',password:'',confirm_password:'' })
  const [errors, setErrors] = useState({}), [visible, setVisible] = useState(false)
  const [pending, setPending] = useState(false), [created, setCreated] = useState(false)
  const locked = useRef(false), mounted = useRef(true), form = useRef(null), heading = useRef(null), summary = useRef(null)
  const attempt = useRef(0)
  const destination = safeReturnPath(location.state?.from)
  useEffect(() => {
    mounted.current = true
    heading.current?.focus()
    const previous = document.title
    document.title = `EduPulse — ${registering ? 'Create a student account' : 'Sign in'}`
    const interrupt = event => {
      attempt.current++; locked.current=false; setPending(false)
    }
    window.addEventListener('sgp:session-changed',interrupt)
    window.addEventListener('sgp:session-expired',interrupt)
    return () => { mounted.current=false; document.title=previous; window.removeEventListener('sgp:session-changed',interrupt); window.removeEventListener('sgp:session-expired',interrupt) }
  }, [registering])
  useEffect(() => { if (!auth.isLoading && auth.isAuthenticated) navigate(destination, {replace:true}) }, [auth.isLoading,auth.isAuthenticated,destination,navigate])
  useEffect(() => { if (created) heading.current?.focus() }, [created])
  const focusErrors = next => {
    setErrors(next)
    requestAnimationFrame(() => {
      if (!mounted.current) return
      const first = form.current?.querySelector('[aria-invalid="true"]')
      if (first) first.focus(); else summary.current?.focus()
    })
  }
  const submit = async event => {
    event.preventDefault()
    if (locked.current) return
    const invalid = validateAuth(kind,values)
    if (Object.keys(invalid).length) { focusErrors(invalid); return }
    const version=++attempt.current
    locked.current=true;setPending(true);setErrors({})
    try {
      if (registering) {
        await auth.register({...values,username:values.username.trim(),email:values.email.trim()})
        if (mounted.current && version===attempt.current) { setCreated(true); setValues({...values,password:'',confirm_password:''}) }
      } else await auth.login({username:values.username.trim(),password:values.password})
    } catch(error) { if(mounted.current && version===attempt.current && error.name!=='AbortError') focusErrors(authErrors(error)) }
    finally { if(version===attempt.current){locked.current=false;if(mounted.current)setPending(false)} }
  }
  const field = (name,label,{type='text',autoComplete,maxLength,optional=false}={}) => <div className="ea-field">
    <label htmlFor={`auth-${name}`}>{label}{optional && <span> (optional)</span>}</label>
    <div className={type==='password'?'ea-password':undefined}>
      <input id={`auth-${name}`} name={name} type={type==='password'&&visible?'text':type} value={values[name]}
        autoComplete={autoComplete} maxLength={maxLength} required={!optional} readOnly={pending}
        aria-invalid={Boolean(errors[name])} aria-describedby={errors[name]?`auth-${name}-error`:name==='password'&&registering?'auth-password-help':undefined}
        onChange={event=>setValues({...values,[name]:event.target.value})} />
      {name==='password' && <button type="button" className="ea-reveal" aria-label={visible?'Hide password':'Show password'} aria-pressed={visible} onClick={()=>setVisible(!visible)}>{visible?'Hide':'Show'}</button>}
    </div>
    {name==='password'&&registering&&<p id="auth-password-help" className="ea-help">At least 8 characters. Keep your password private.</p>}
    {errors[name]&&<p id={`auth-${name}-error`} className="ea-error">{errors[name]}</p>}
  </div>
  return <div className="ed-shell ea-page">
    <a className="ed-skip" href="#auth-main">Skip to {registering?'registration':'sign in'}</a>
    <header className="ea-header"><InstitutionBrand/><Link to="/" className="ea-back">Back to the approach <span aria-hidden="true">↗</span></Link></header>
    <main id="auth-main" className="ea-main">
      <section className="ea-intro" aria-label="About EduPulse">
        <p className="ea-eyebrow">EVIDENCE BEFORE CONFIDENCE</p>
        <h2>A clearer picture. <br/>A thoughtful <br/><em>next step.</em></h2>
        <p>Academic evidence, with room for context.<br/>Human judgement stays at the centre.</p>
        <img className="ea-art" src={continuityUrl} alt="" aria-hidden="true"/>
        <p className="ea-caption">STUDENT SUCCESS INTELLIGENCE · RESEARCH PROTOTYPE</p>
      </section>
      <section className="ea-panel" aria-labelledby="auth-heading">
        {created ? <div className="ea-success"><p className="ea-eyebrow">ACCOUNT CREATED</p><h1 id="auth-heading" ref={heading} tabIndex={-1}>Your next step starts here.</h1>
          <p role="status">Your student account is ready. Sign in to continue.</p><div className="ea-note"><strong>An account is the first step.</strong><p>It does not create university membership. Your institution's authorized administrator must grant institutional access.</p></div>
          <Link className="ed-button ed-primary ea-submit" to="/login" state={{registered:true,from:location.state?.from}}>Continue to sign in <span aria-hidden="true">→</span></Link></div>
          : <><p className="ea-eyebrow">{registering?'BEGIN WITH EDUPULSE':'WELCOME BACK'}</p><h1 id="auth-heading" ref={heading} tabIndex={-1}>{registering?'Create your student account.':'Sign in to your workspace.'}</h1>
            <p className="ea-subtitle">{registering?'A personal account now. Institutional access when your university adds you.':'Continue with the account you already use. Your memberships determine your institutional access.'}</p>
            {auth.isLoading ? <p role="status">Checking your session…</p> : auth.isAuthenticated ? <p role="status">Signed in. Opening your workspace…</p> : <>
              {!registering&&(auth.sessionExpired||location.state?.expired)&&<p className="ea-note" role="status">Your session ended. Sign in again to continue.</p>}
              {!registering&&location.state?.registered&&<p className="ea-note" role="status">Account created. Sign in with your new credentials.</p>}
              <form ref={form} onSubmit={submit} noValidate aria-busy={pending}>
                {Object.keys(errors).length>0&&<div ref={summary} tabIndex={-1} role="alert" className="ea-error-summary">{errors.form||'Please check the highlighted fields.'}</div>}
                {registering&&<div className="ea-names">{field('first_name','First name',{autoComplete:'given-name',maxLength:150,optional:true})}{field('last_name','Last name',{autoComplete:'family-name',maxLength:150,optional:true})}</div>}
                {field('username','Username',{autoComplete:'username',maxLength:150})}
                {registering&&field('email','Email address',{type:'email',autoComplete:'email',maxLength:254})}
                {field('password','Password',{type:'password',autoComplete:registering?'new-password':'current-password'})}
                {registering&&field('confirm_password','Confirm password',{type:'password',autoComplete:'new-password'})}
                <button className="ed-button ed-primary ea-submit" type="submit" disabled={pending}>{pending?(registering?'Creating account…':'Signing in…'):(registering?'Create student account':'Sign in')}<span aria-hidden="true">{pending?'…':'→'}</span></button>
                <p className="ed-sr-only" role="status">{pending?(registering?'Registration in progress.':'Sign-in in progress.'):''}</p>
              </form>
              <p className="ea-alternative">{registering?'Already have an account?':'New to EduPulse?'} <Link to={registering?'/login':'/register'} state={{from:location.state?.from}}>{registering?'Sign in':'Create a student account'}</Link></p>
              <div className="ea-note"><strong>{registering?'University membership is separate.':'Institutional staff use the same sign-in.'}</strong><p>{registering?"An authorized institution administrator must add your existing account. You cannot choose a role or join an institution yourself.":'Your institution grants your role and workspace access. No role selection is needed here.'}</p></div>
            </>}
          </>}
      </section>
    </main>
    <footer className="ea-footer"><span>EduPulse · Evidence, in perspective.</span><span>Institutional use requires authorization and further validation.</span></footer>
  </div>
}
