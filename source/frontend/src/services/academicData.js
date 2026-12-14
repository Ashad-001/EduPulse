import { parsePage } from './institutionData.js'

export const academicStatuses = ['planned', 'open', 'closed', 'archived']
export const writableTerm = term => ['planned', 'open'].includes(term.status)
export const ownershipResource = kind => ({ terms: 'academic_terms', offerings: 'course_offerings' })[kind]
const id = value => Number.isSafeInteger(value) && value > 0
const text = (value, max) => typeof value === 'string' && value.trim().length > 0 && [...value].length <= max && !/[\u0000\uD800-\uDFFF]/u.test(value)
const code = value => text(value,32) && /^[A-Z0-9][A-Z0-9_-]*$/.test(value)
const normalize = value => typeof value === 'string' ? value.trim() : ''
const timestamp = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T/.test(value) && Number.isFinite(Date.parse(value))
const invalid = () => { throw new Error('Academic data is unavailable: invalid API response.') }
export const validDate = value => typeof value === 'string' && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value) && Number(value.slice(0,4)) >= 1 && Number.isFinite(Date.parse(value+'T00:00:00Z')) && new Date(value+'T00:00:00Z').toISOString().slice(0,10) === value

export function parseAcademicOwnership(data) {
  if (!Array.isArray(data?.resources) || data.resources.length !== 2) invalid()
  const result = {}
  for (const row of data.resources) {
    if (!row || !['academic_terms','course_offerings'].includes(row.resource) || result[row.resource] || !['unconfigured','local','external'].includes(row.ownership) || typeof row.local_creation_allowed !== 'boolean' || row.ownership !== 'local' && row.local_creation_allowed) invalid()
    result[row.resource] = { resource: row.resource, ownership: row.ownership, local_creation_allowed: row.local_creation_allowed }
  }
  return result
}

export function academicAccess(role, kind) {
  const admin = role === 'institution_admin'
  return { read: kind === 'terms' ? admin : kind === 'offerings' && ['institution_admin','teacher','student'].includes(role), create: admin && ['terms','offerings'].includes(kind) }
}
function common(record) {
  if (!record || !id(record.id) || !academicStatuses.includes(record.status) || !timestamp(record.created_at) || !timestamp(record.updated_at)) invalid()
}
export function parseTerm(record) {
  common(record)
  if (!code(record.code) || !text(record.name,200) || !validDate(record.start_date) || !validDate(record.end_date) || record.end_date < record.start_date) invalid()
  const {id,code:termCode,name,start_date,end_date,status,created_at,updated_at}=record
  return {id,code:termCode,name,start_date,end_date,status,created_at,updated_at}
}
export function parseOffering(record) {
  common(record)
  if (!id(record.academic_term) || !code(record.course_code) || !code(record.section) || !text(record.title,200)) invalid()
  const {id:offeringId,academic_term,course_code,title,section,status,created_at,updated_at}=record
  return {id:offeringId,academic_term,course_code,title,section,status,created_at,updated_at}
}
function codeField(input, key, label, errors) {
  const raw=normalize(input[key]), value=raw.toUpperCase()
  if (!text(raw,32) || !code(value)) errors[key]=`${label} must use 1–32 letters A–Z, digits, hyphens or underscores, starting with a letter or digit.`
  return value
}
function nameField(input,key,label,errors) {
  const value=normalize(input[key])
  if(!text(value,200)) errors[key]=`${label} is required and must contain at most 200 characters.`
  return value
}
export function termForm(input) {
  const errors={}, payload={code:codeField(input,'code','Term code',errors),name:nameField(input,'name','Term name',errors),start_date:input.start_date,end_date:input.end_date,status:input.status??'planned'}
  for(const key of ['start_date','end_date']) if(!validDate(payload[key])) errors[key]='Enter a valid date in YYYY-MM-DD format.'
  if(!errors.start_date&&!errors.end_date&&payload.end_date<payload.start_date) errors.end_date='End date must be on or after start date.'
  if(!academicStatuses.includes(payload.status)) errors.status='Choose a valid status.'
  return {errors,payload}
}
export function offeringForm(input, terms=[]) {
  const errors={}, raw=String(input.academic_term??''), selected=Number(raw)
  const payload={academic_term:selected,course_code:codeField(input,'course_code','Course code',errors),title:nameField(input,'title','Title',errors),section:codeField(input,'section','Section',errors),status:input.status??'planned'}
  if(!/^[1-9]\d*$/.test(raw)||!id(selected)||!terms.some(term=>term.id===selected&&writableTerm(term))) errors.academic_term='Choose a currently authorized planned or open academic term.'
  if(!academicStatuses.includes(payload.status)) errors.status='Choose a valid status.'
  return {errors,payload}
}
export function createAcademicService(client) {
  const root=(kind,institution)=>{if(!['terms','offerings'].includes(kind)||!id(institution))invalid();return `/institutions/${institution}/${kind}/`}
  const api={
    async ownership(institution, {signal} = {}) {
      if (!id(institution)) invalid()
      const {data} = await client.get(`/institutions/${institution}/ownership/`, {signal})
      return parseAcademicOwnership(data)
    },
    async list(kind,institution,page=1,{term=null,signal}={}) {
      if(!id(page)||term!==null&&!id(term)||kind==='terms'&&term!==null)invalid()
      const filters=term===null?{}:{academic_term:term}
      const {data}=await client.get(root(kind,institution),{params:{page,page_size:20,...filters},signal})
      return parsePage(data,root(kind,institution),row=>{
        const parsed=kind==='terms'?parseTerm(row):parseOffering(row)
        if(kind==='offerings'&&term!==null&&parsed.academic_term!==term)invalid()
        return parsed
      },{page,baseURL:client.defaults.baseURL,filters})
    },
    async allTerms(institution,{signal}={}) {
      const terms=[],seen=new Set();let page=1
      while(page!==null) {
        if(signal?.aborted) throw new Error('Academic term request cancelled.')
        const result=await api.list('terms',institution,page,{signal})
        for(const row of result.results){if(seen.has(row.id))invalid();seen.add(row.id);terms.push(row)}
        page=result.next
      }
      return terms
    },
    async create(kind,institution,payload) {
      const {data}=await client.post(root(kind,institution),payload)
      return kind==='terms'?parseTerm(data):parseOffering(data)
    }
  }
  return api
}
