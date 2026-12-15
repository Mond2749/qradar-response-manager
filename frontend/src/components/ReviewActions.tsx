import { downloadFile, request } from '../api/client'
import { useAction } from '../api/useData'
import { Feedback, Submit } from './Controls'

type Target = {id:number;version:number;stage:string}
export function ReviewActions({selection,refresh,history=false}:{
  selection:Target[];refresh:()=>void;history?:boolean
}){
  const action=useAction()
  const targets=selection.map(({id,version})=>({id,version}))
  const stage=selection[0]?.stage
  const same=selection.every(r=>r.stage===stage)
  const change=['소명 완료','제외'].includes(stage)?'재처리':
    ['메일 작성','소명 진행','회신 완료'].includes(stage)?'제외':''
  if(!targets.length)return null
  return <>
    <Feedback error={action.error} notice={action.notice}/>
    <div className="toolbar">
      {history && <button className="btn" disabled={action.busy} onClick={()=>action.run(async()=>{
        await downloadFile('/reviews/export','history.xlsx',targets)
        return '선택 이력 다운로드 완료'
      })}>선택 이력 Excel ({targets.length})</button>}
      {same && stage==='메일 작성' && <button className="btn" disabled={action.busy || targets.length>10} onClick={()=>action.run(async()=>{
        await downloadFile('/reviews/batch-excel','review-details.zip',targets)
        return '대상자별 Excel 다운로드 완료'
      })}>대상자별 Excel ZIP · 최대 10건</button>}
      {same && change && <form className="toolbar" onSubmit={e=>{
        e.preventDefault()
        const reason=String(new FormData(e.currentTarget).get('reason')).trim()
        if(!reason || !confirm(stage+' '+targets.length+'건을 '+change+'할까요?'))return
        void action.run(async()=>{
          await request('/reviews/batch-transition','POST',{targets,action:change,reason})
          refresh()
          return ''
        })
      }}>
        <label>일괄 {change} 사유<input name="reason" required maxLength={1000}/></label>
        <Submit busy={action.busy || targets.length>100} label={'선택 '+targets.length+'건 '+change}/>
      </form>}
      {history && (!same || (!change && stage!=='검토 대기')) && <small>같은 단계의 처리 가능한 건만 일괄 변경할 수 있습니다.</small>}
    </div>
  </>
}
