const failure=(status,message)=>Object.assign(new Error(message),{status})

function explain(status,detail){
  if(typeof detail==='string'&&/[\u4e00-\u9fff]/.test(detail)&&!/[<>]/.test(detail))return detail
  if(status===403)return '操作未获授权，请刷新页面并检查账号权限'
  if(status===404)return '未找到可访问的内容，请重新加载'
  if(status===409)return '当前状态已变化，请重新加载'
  if(status===422)return '提交内容有误，请检查后重试'
  return '服务请求失败，请稍后重试'
}

export function createHttp(fetcher=globalThis.fetch){
  let token,version=0
  async function request(method,path,body,signal){
    const session=path==='/session'
    const headers={}
    if(method!=='GET'){
      if(!token)throw failure(401,'请重新登录')
      headers['X-CSRF-Token']=token
    }
    if(body!==undefined)headers['Content-Type']='application/json'
    // 会话请求开始与完成时都切换版本，丢弃切换前和切换期间的迟到响应。
    const current=session?++version:version
    let response,data,disconnected=false
    try{
      response=await fetcher('/api'+path,{
        method,headers,body,signal,credentials:'same-origin',mode:'same-origin',cache:'no-store'
      })
      if(response.status!==204)data=await response.json()
    }catch(error){
      if(error.name==='AbortError')throw error
      disconnected=!(response&&error instanceof SyntaxError)
    }
    if(signal?.aborted||current!==version)throw new DOMException('请求已取消','AbortError')
    if(disconnected)throw failure(response?.status,'网络连接中断，请检查网络后重试')

    const {status,ok}=response
    const hasToken=typeof data?.csrf_token==='string'&&data.csrf_token.trim().length>0
    const anonymous=session&&method==='GET'&&status===401&&hasToken
    if(!ok&&!anonymous){
      if(status===401){
        if(session&&method==='POST')throw failure(status,'账号或口令错误，请检查后重试')
        version++
        token=undefined
        throw failure(status,'登录已失效，请重新登录')
      }
      throw failure(status,explain(status,session?undefined:data?.detail))
    }
    if(!session){
      if(data==null)throw failure(status,'服务响应异常，请重新加载')
      return data
    }

    version++
    token=undefined
    if(method==='DELETE'&&status===204)return
    if(!hasToken)throw failure(status,'会话响应不完整，请重新加载')
    if(anonymous){
      token=data.csrf_token
      return null
    }
    const {user_id,class_id,role,student_code,can_adjust}=data
    if(!user_id||!class_id||typeof can_adjust!=='boolean'||
      !(role==='teacher'&&student_code===null||role==='student'&&student_code))
      throw failure(status,'会话身份信息不完整，请重新加载')
    token=data.csrf_token
    return {user_id,class_id,role,student_code,can_adjust}
  }
  return {
    session:signal=>request('GET','/session',undefined,signal),
    login:(userId,password,signal)=>request('POST','/session',JSON.stringify({user_id:userId,password}),signal),
    logout:signal=>request('DELETE','/session',undefined,signal),
    get:(path,signal)=>request('GET',path,undefined,signal),
    post:(path,body,signal)=>request('POST',path,JSON.stringify(body),signal),
    patch:(path,body,signal)=>request('PATCH',path,JSON.stringify(body),signal),
    async importPacket(workId,rawJsonText,requestId,signal){
      // 只检查是否为单个 JSON 值，重序列化会丢失重复字段和数字精度。
      const packet=rawJsonText.replace(/^\uFEFF/,'')
      try{JSON.parse(packet)}
      catch{throw failure(422,'作答包 JSON 格式错误，请检查文件后重试')}
      const body=`{"request_id":${JSON.stringify(requestId)},"packet":${packet}}`
      return request('POST',`/works/${encodeURIComponent(workId)}/imports`,body,signal)
    }
  }
}
