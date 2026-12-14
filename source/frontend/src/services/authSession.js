// Client race protection only. The backend remains the permission authority.
const aborted=()=>Object.assign(new Error('This session has ended.'),{name:'AbortError'})
export function createSession(...storages){
  let generation=0,flight=null,access=null
  const cleanup=()=>{for(const storage of storages)for(const key of ['sgp-access','sgp-refresh','sgp-user']){try{storage?.removeItem(key)}catch{/* Storage may be disabled; credentials are never read. */}}}
  cleanup()
  const current=epoch=>epoch===generation
  const clear=()=>{generation++;flight=null;access=null;cleanup()}
  return {epoch:()=>generation,current,tokens:()=>({access}),clear,
    establish(a){if(typeof a!=='string'||!a)throw new Error('Invalid authentication response.');clear();access=a},
    async refresh(epoch,request){
      if(!current(epoch))throw aborted()
      if(!flight){
        const promise=Promise.resolve().then(()=>request()).then(value=>{
          if(!current(epoch))throw aborted()
          if(typeof value!=='string'||!value)throw new Error('Invalid refresh response.')
          access=value;return value
        })
        flight={epoch,promise};promise.finally(()=>{if(flight?.promise===promise)flight=null}).catch(()=>{})
      }
      if(flight.epoch!==epoch)throw aborted()
      return flight.promise
    }}
}
const validUser=data=>Number.isSafeInteger(data?.id)&&data.id>0&&typeof data.username==='string'&&data.username.length>0
export function createAuthStore({client,session}){
  let state={user:null,isLoading:true,sessionExpired:false},pending=null,signingIn=null
  const listeners=new Set(),set=values=>{state={...state,...values};listeners.forEach(fn=>fn())}
  const store={getSnapshot:()=>state,subscribe:fn=>{listeners.add(fn);return()=>listeners.delete(fn)},
    clear(reason){session.clear();pending=null;signingIn=null;set({user:null,isLoading:false,sessionExpired:reason==='expired'})},
    async bootstrap(){
      if(pending?.epoch===session.epoch())return pending.promise
      const epoch=session.epoch();set({user:null,isLoading:true})
      const promise=(async()=>{
        
        try{if(!session.tokens().access)await session.refresh(epoch,async()=>{const {data}=await client.post('/auth/token/refresh/',{},{skipAuth:true,sessionEpoch:epoch});return data.access});if(!session.current(epoch))return;const {data}=await client.get('/auth/profile/');if(!session.current(epoch))return;if(!validUser(data))throw new Error('Invalid profile.');set({user:data,isLoading:false})}
        catch{if(session.current(epoch))store.clear()}
      })()
      pending={epoch,promise};await promise;if(pending?.promise===promise)pending=null
    },
    async login(credentials){
      if(signingIn&&session.current(signingIn.epoch))throw new Error('Sign-in is already in progress.')
      store.clear();const epoch=session.epoch(),flight={epoch};signingIn=flight
      try{const {data}=await client.post('/auth/login/',credentials,{skipAuth:true,sessionEpoch:epoch});if(!session.current(epoch))throw aborted();if(!validUser(data?.user))throw new Error('Invalid authentication response.');session.establish(data.access);set({user:data.user,isLoading:false});return data}
      finally{if(signingIn===flight)signingIn=null}
    },
    async logout(){store.clear();const epoch=session.epoch();return client.post('/auth/logout/',{},{skipAuth:true,sessionEpoch:epoch})},
    async register(values){const payload={};for(const key of ['username','email','password','first_name','last_name'])if(values[key]!==undefined)payload[key]=values[key];return client.post('/auth/register/',{...payload,role:'student'},{skipAuth:true})},
    async refreshProfile(){const epoch=session.epoch(),{data}=await client.get('/auth/profile/');if(!session.current(epoch))throw aborted();if(!validUser(data))throw new Error('Invalid profile.');set({user:data});return data}
  };return store
}
export function safeReturnPath(location){
  const path=location?.pathname
  if(typeof path!=='string'||!/^\/(dashboard|institutions(?:\/\d+(?:\/(?:members|terms|offerings)(?:\/\d+)?)?)?|profile|predictions|reports(?:\/\d+)?|research)$/.test(path))return '/institutions'
  return path+(typeof location.search==='string'&&location.search.startsWith('?')?location.search:'')+(typeof location.hash==='string'&&location.hash.startsWith('#')?location.hash:'')
}
export function validateAuth(kind,values){
  const errors={},username=values.username?.trim()??''
  if(!username)errors.username='Enter your username.'
  else if(username.length>150||!/^[-\p{L}\p{N}_@.+]+$/u.test(username))errors.username='Use up to 150 letters, numbers, or @ . + - _ characters.'
  if(!values.password)errors.password='Enter your password.'
  if(kind==='register'){
    if(values.password?.length<8)errors.password='Use at least 8 characters.'
    if(!values.email?.trim()||!/^\S+@\S+\.\S+$/.test(values.email.trim()))errors.email='Enter a valid email address.'
    if(values.confirm_password!==values.password)errors.confirm_password='Passwords must match.'
  };return errors
}
export function authErrors(error){
  const data=error.response?.data,result={}
  if(data&&typeof data==='object'&&!Array.isArray(data))for(const [key,value] of Object.entries(data)){
    const message=Array.isArray(value)?value.filter(x=>typeof x==='string').join(' '):typeof value==='string'?value:null
    if(message)result[['username','email','password','first_name','last_name'].includes(key)?key:'form']=message
  }
  return Object.keys(result).length?result:{form:'Unable to connect. Please try again.'}
}
