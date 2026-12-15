import { useContext, useState } from 'react'
import { Role } from '../Gate'
import { request } from '../api/client'
import { useAction, useData } from '../api/useData'
import type { ExcelSettings } from '../api/types'
import { usePolicyOptions } from '../components/PolicyOptions'
import { Feedback, Submit } from '../components/Controls'
import { Columns } from './Templates'

export function PolicyExcel(){
  const [id,select]=useState('')
  const {options,error}=usePolicyOptions()
  if(!['admin','fixture'].includes(useContext(Role)))return <p>관리자 권한이 필요합니다.</p>
  return <section className="panel p-5 grid gap-4">
    <Feedback error={error}/>
    <label>정책 선택<select value={id} onChange={e=>select(e.target.value)}>
      <option value="">시스템 / 정책</option>
      {options.map(p=><option key={p.id} value={p.id}>{p.label}</option>)}
    </select></label>
    <p>새로 작성하는 메일에 적용됩니다. 저장된 초안에는 최신 템플릿을 따로 적용하세요.</p>
    {id && <ExcelEditor key={id} path={'/rc2/excel-policy/'+id}/>}
  </section>
}

export function ExcelEditor({path,saved}:{path:string;saved?:()=>void}){
  const action=useAction()
  const {data,error}=useData<ExcelSettings>(path,action.revision)
  const [columns,edit]=useState<string>()
  function save(reset=false){
    if(!data)return
    void action.run(async()=>{
      const result=await request<ExcelSettings>(path,'PUT',{
        version:data.version,template_id:data.template_id,columns:reset?null:JSON.parse(columns??JSON.stringify(data.columns)),
      })
      edit(undefined)
      saved?.()
      return 'Excel 열 저장 완료 · v'+result.version
    })
  }
  return <>
    <Feedback error={error||action.error} notice={action.notice}/>
    {data && <form onSubmit={e=>{e.preventDefault();save()}}>
      <fieldset disabled={action.busy} className="grid gap-3">
        <p>{data.override?'건별 지정':data.inherited?'기본 또는 상속 양식':'현재 양식'} · devicetime은 KST 형식을 선택하면 표시만 변환됩니다.</p>
        <Columns fields={data.fields} value={columns??JSON.stringify(data.columns)} setValue={edit}/>
        <div className="toolbar">
          {data.override && <button type="button" className="btn" onClick={()=>save(true)}>저장된 정책 양식으로 복원</button>}
          <Submit busy={action.busy} label={saved?'이 건의 Excel 열 저장':'정책 Excel 열 저장'}/>
        </div>
      </fieldset>
    </form>}
  </>
}
