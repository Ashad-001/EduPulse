import { academicAccess, termForm, offeringForm, writableTerm, ownershipResource } from '../services/academicData.js'

const empty = () => ({scope:null,role:null,page:null,status:'idle',error:null,terms:null,termStatus:'idle',termError:null,filter:null,dialog:null,notice:null,policy:null,policyStatus:'idle',policyError:null})
const draft = kind => kind==='terms' ? {code:'',name:'',start_date:'',end_date:'',status:'planned'} : {academic_term:'',course_code:'',title:'',section:'',status:'planned'}
const errorsFrom = (error,keys) => Object.fromEntries(keys.flatMap(key=>{
  const raw=error.response?.data?.[key], message=Array.isArray(raw)?raw.filter(item=>typeof item==='string').join(' '):typeof raw==='string'?raw:''
  return message?[[key,message.slice(0,400)]]:[]
}))

// A small controller for the two existing academic collections, scoped in memory.
export function createAcademicStore(api,kind,onAccessLost=()=>{}) {
  let state=empty(),institutionId,epoch=0,listVersion=0,termVersion=0,requestedPage=1,listController,termController
  let policyVersion=0,policyController
  const listeners=new Set(), set=patch=>{state={...state,...patch};listeners.forEach(fn=>fn())}
  const dialog=patch=>set({dialog:{...state.dialog,...patch}})
  const scopeError=error=>[401,403,404].includes(error.response?.status)
  const loseAccess=()=>{store.reset();onAccessLost()}
  const validate=values=>kind==='terms'?termForm(values):offeringForm(values,state.terms??[])
  const local = () => state.policyStatus==='ready' && state.policy?.ownership==='local' && state.policy.local_creation_allowed && academicAccess(state.role,kind).create
  const store={
    subscribe:fn=>{listeners.add(fn);return()=>listeners.delete(fn)},
    getSnapshot:()=>state,
    reset(){epoch++;listVersion++;termVersion++;policyVersion++;policyController?.abort();listController?.abort();termController?.abort();institutionId=null;requestedPage=1;state=empty();listeners.forEach(fn=>fn())},
    async start(scope,id,role){
      if(state.scope===scope&&state.role===role)return
      store.reset();if(!academicAccess(role,kind).read)return
      institutionId=id;set({scope,role})
      await Promise.all([store.loadPage(1),kind==='offerings'?store.loadTerms():null,academicAccess(role,kind).create?store.loadOwnership():null])
    },
    async loadOwnership(){
      if (!state.scope || !academicAccess(state.role,kind).create) return false
      policyController?.abort();policyController=new AbortController()
      const currentEpoch=epoch,version=++policyVersion,signal=policyController.signal
      set({policy:null,policyStatus:'loading',policyError:null})
      try {
        const policies=await api.ownership(institutionId,{signal})
        if(currentEpoch!==epoch||version!==policyVersion||signal.aborted)return false
        const policy=policies[ownershipResource(kind)]
        set({policy,policyStatus:'ready',...(!policy.local_creation_allowed && state.dialog && !state.dialog.pending && !state.dialog.reconcile ? {dialog:null,notice:null}: {})})
        return true
      } catch(error) {
        if(currentEpoch!==epoch||version!==policyVersion||signal.aborted)return false
        if(scopeError(error)){loseAccess();return false}
        set({policy:null,policyStatus:'error',policyError:'Academic ownership could not be verified. Local creation is disabled until ownership can be checked.',...(state.dialog&&!state.dialog.pending&&!state.dialog.reconcile?{dialog:null}: {})})
        return false
      }
    },
    async loadPage(number=requestedPage){
      if(!state.scope)return false
      requestedPage=number;listController?.abort();listController=new AbortController()
      const currentEpoch=epoch,version=++listVersion,signal=listController.signal
      set({page:null,status:'loading',error:null})
      try{
        const page=await api.list(kind,institutionId,number,{term:state.filter,signal})
        if(currentEpoch!==epoch||version!==listVersion||signal.aborted)return false
        set({page,status:'ready'});return true
      }catch(error){
        if(currentEpoch!==epoch||version!==listVersion||signal.aborted)return false
        if(scopeError(error)){loseAccess();return false}
        set({status:'error',error:'Academic records could not be loaded. Retry the current page.'});return false
      }
    },
    async loadTerms(){
      if(!state.scope||kind!=='offerings')return false
      termController?.abort();termController=new AbortController()
      const currentEpoch=epoch,version=++termVersion,signal=termController.signal
      set({terms:null,termStatus:'loading',termError:null})
      try{
        const terms=await api.allTerms(institutionId,{signal})
        if(currentEpoch!==epoch||version!==termVersion||signal.aborted)return false
        set({terms,termStatus:'ready'})
        if(state.filter!==null&&!terms.some(term=>term.id===state.filter)){set({filter:null});await store.loadPage(1)}
        return true
      }catch(error){
        if(currentEpoch!==epoch||version!==termVersion||signal.aborted)return false
        if(scopeError(error)){loseAccess();return false}
        set({termStatus:'error',termError:'Authorized academic terms are unavailable. Retry to load term labels and options.'});return false
      }
    },
    async changeTerm(term){
      if(kind!=='offerings'||state.termStatus!=='ready'||state.dialog||term!==null&&!state.terms.some(row=>row.id===term))return
      set({filter:term,notice:null});await store.loadPage(1)
    },
    openCreate(){
      if(!state.scope||state.dialog||!local())return
      if(kind==='offerings'&&(state.termStatus!=='ready'||!state.terms.some(writableTerm)))return
      const values=draft(kind)
      if(kind==='offerings'&&state.terms.some(term=>term.id===state.filter&&writableTerm(term)))values.academic_term=String(state.filter)
      set({dialog:{values,errors:{},error:null,pending:null,reconcile:false},notice:null})
    },
    edit(key,value){
      if(!state.dialog||state.dialog.pending||state.dialog.reconcile||!Object.hasOwn(state.dialog.values,key))return
      const errors={...state.dialog.errors};delete errors[key]
      dialog({values:{...state.dialog.values,[key]:value},errors,error:null})
    },
    touch(key){if(state.dialog&&!state.dialog.pending){const errors={...state.dialog.errors};const message=validate(state.dialog.values).errors[key];if(message)errors[key]=message;else delete errors[key];dialog({errors})}},
    closeDialog(){if(state.dialog?.pending||state.dialog?.reconcile)return false;set({dialog:null});return true},
    async submit(){
      if(!state.dialog||state.dialog.pending||state.dialog.reconcile||!local())return
      const {errors,payload}=validate(state.dialog.values)
      if(Object.keys(errors).length){dialog({errors,error:'Check the highlighted fields.'});return}
      const currentEpoch=epoch
      dialog({pending:'write',errors:{},error:null})
      try{
        await api.create(kind,institutionId,payload)
        if(currentEpoch!==epoch)return
        set({dialog:null,notice:kind==='terms'?'Academic term created. The current list has been requested.':'Course offering created. The current list has been requested.'})
        await store.loadPage()
      }catch(error){
        if(currentEpoch!==epoch)return
        if(scopeError(error)){loseAccess();return}
        const conflict=error.response?.data
        if(error.response?.status===409&&conflict?.resource===ownershipResource(kind)&&['external','unconfigured'].includes(conflict.ownership)&&conflict.code==='academic_ownership_'+conflict.ownership){
          set({dialog:null,notice:null,policy:{resource:conflict.resource,ownership:conflict.ownership,local_creation_allowed:false},policyStatus:'ready'})
          await store.loadOwnership();return
        }
        if(error.response?.status===400){
          const errors=errorsFrom(error,[...Object.keys(draft(kind)),'non_field_errors','__all__'])
          dialog({pending:null,errors,error:errors.non_field_errors||errors.__all__||'Creation failed. Check the entered values and any duplicate records.'})
        }else dialog({pending:null,reconcile:true,error:error.response?.status===409?'This request conflicts with an existing record. Refresh the list before continuing.':'The server result is unverified. The record may already exist. Refresh the list before another submission.'})
      }
    },
    async reconcile(){
      if(!state.dialog?.reconcile||state.dialog.pending)return
      const currentEpoch=epoch;dialog({pending:'reconcile'})
      const results=await Promise.all([store.loadPage(),kind==='offerings'?store.loadTerms():true,store.loadOwnership()])
      if(currentEpoch!==epoch||!state.dialog)return
      if(results.every(Boolean))set({dialog:null,notice:'List refreshed. Check existing records before trying again.'})
      else dialog({pending:null,error:'The result is still unverified. Retry the refresh before another submission.'})
    }
  }
  return store
}
