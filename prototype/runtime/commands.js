import {identifier,requireData} from './shapes.js'

const path=draftId=>'/drafts/'+encodeURIComponent(identifier(draftId))
function command(change,expectedRev,requestId){
  requireData(Number.isSafeInteger(expectedRev)&&expectedRev>0,'复核稿修订号无效')
  return {...change,request_id:identifier(requestId),expected_rev:expectedRev}
}

export function saveItem(api,draftId,rev,requestId,change,signal){
  return api.patch(path(draftId)+'/items',command(change,rev,requestId),signal)
}

export function confirmItems(api,draftId,rev,requestId,scope,items,signal){
  return api.post(path(draftId)+'/confirmations',command({scope,items},rev,requestId),signal)
}

export function publishDraft(api,draftId,rev,requestId,signal){
  return api.post(path(draftId)+'/publish',command({},rev,requestId),signal)
}

export function confirmableBatch(rows){
  return rows.filter(r=>!r.ok && !r.changed && !r.everAdjusted && r.outcome==='skip' &&
    (r.blank || r.score===r.max))
}


export function checkReviewReceipt(receipt,op,target,payload,origin){
  requireData(receipt?.draft_id===target.draftId && Number.isSafeInteger(receipt.rev) &&
    receipt.rev>=target.rev,'复核回执与稿件不匹配')
  const matches=(a,b)=>a?.sub_id===b.sub_id&&a?.point_id===b.point_id
  if(op==='save'){
    const impact=receipt.impact
    requireData(matches(receipt.item,payload) && (impact===null ||
      (Array.isArray(impact?.score)&&impact.score.length===2&&impact.score.every(v=>typeof v==='string')&&
        Array.isArray(impact.class_earned)&&impact.class_earned.length===2&&
        impact.class_earned.every(v=>typeof v==='string'))),'修订回执与评分项不匹配')
  }else if(op==='publish'){
    requireData(receipt.work_id===origin.work.work_id && receipt.snap_id===origin.snapshot.snap_id &&
      receipt.run_id===origin.draft.run_id && receipt.rev===target.rev &&
      Number.isSafeInteger(receipt.release_no)&&receipt.release_no>0,'发布回执与确认的稿件不匹配')
  }else{
    requireData(receipt.rev===target.rev && Array.isArray(receipt.items) &&
      receipt.items.length===payload.items.length && receipt.items.every((item,i)=>matches(item,payload.items[i])) &&
      (payload.scope!=='all'||receipt.confirmed_rev===target.rev),'确认回执与选择的评分项不匹配')
  }
  return receipt
}
