<script setup>
import {ref,computed,nextTick} from 'vue'
import {ArrowDown,BookOpen,ChevronDown,ChevronLeft,ChevronRight,Clock,GripVertical,RotateCcw} from 'lucide-vue-next'
import {summary,exercises,label,percent,decimalKey} from './model.js'
import StatsBars from './StatsBars.vue'
import {demoStats} from './runtime/demo.js'

const props=defineProps({student:String,name:String,rows:Array,version:Number})
const result=computed(()=>props.rows?summary(props.rows):null)
const firstQuestion=rows=>rows.find(r=>r.score!==r.max)??rows[0]
const scoreLabel=r=>r.blank?'未答':r.score+' / '+r.max
const focus=ref(props.rows && firstQuestion(props.rows).q)
const active=computed(()=>props.rows.find(r=>r.q===focus.value))
const experiment=computed(()=>active.value.q==='Q2')
const retry=computed(()=>active.value.blank||active.value.score<active.value.max)
const study=ref(),feedback=ref(),answer=ref(''),solved=ref(null)
const compare=ref(true),last=ref(9),guess=ref(null)
const average=computed(()=>+((6+last.value)/3).toFixed(2))
const position=n=>'translateX('+n/14*100+'%)'

function move(n,choice=null){last.value=n;guess.value=choice}
function reset(){move(9);compare.value=true}
function choose(q){
 focus.value=q;answer.value='';solved.value=null
 reset()
}
function reveal(section){
 section.focus({preventScroll:true})
 section.scrollIntoView({block:'start'})
}
function showQuestion(k){
 choose(firstQuestion(props.rows.filter(r=>r.k===k)).q)
 nextTick(()=>reveal(study.value))
}
function tryAnswer(){
 const value=decimalKey(answer.value)
 if(value===null){
  solved.value='请输入整数或小数，例如 3 或 3.5。'
  return
 }
 solved.value=value===decimalKey(active.value.standard)?'回答正确。':'再想想，参考答案是 '+active.value.standard+'。'
}
</script>

<template>
<section v-if="!rows" class="not-yet">
 <Clock/><h1>反馈尚未发布</h1>
 <p>{{name}}　{{student}}　/　描述统计</p>
 <p>教师正在复核这次作业，发布后即可查看个人反馈。</p>
</section>
<div v-else class="student-view" :class="{lesson:experiment}">
 <section class="learn-text" ref="study" tabindex="-1" aria-label="逐题反馈">
  <div class="between overall">
   <span>{{student}}　·　第 {{version}} 版　·　已答 {{result.answered}} / {{result.points}} 项</span>
   <span class="student-score"><strong>{{result.total}}</strong> / {{result.max}} 分</span>
  </div>
  <div class="choices">
   <button v-for="r in rows" :key="r.id" :aria-label="label(r.q)+' '+scoreLabel(r)" :aria-pressed="active.q===r.q" @click="choose(r.q)">
    <span class="long-label">{{label(r.q)}}</span><span class="short-label">{{r.q.slice(1).replace('a','（1）').replace('b','（2）')}}</span>
    <span class="question-score">{{scoreLabel(r)}}</span>
   </button>
  </div>
  <div class="course row" :key="active.q"><BookOpen/>{{name}}的{{label(active.q)}}<span> / </span>描述统计</div>
  <template v-if="experiment">
   <h1>中间的数，<br>为什么是 <em>{{active.standard}}</em>？</h1>
   <p><template v-if="active.process">你写下了“{{active.process}}”。</template>2、4、9 的平均数是 <b>5</b>。找中位数时，先排序，再看哪个数排在正中间。</p>
   <div class="challenge">
    <h3>把 9 换成 12，哪个值会变？</h3>
    <div class="row answer-buttons">
     <button v-for="(option,n) in ['平均数','中位数','都会变']" :key="option" class="plain" @click="move(12,n)" :aria-pressed="guess===n">{{option}}</button>
    </div>
    <Transition name="swap">
     <p v-if="guess!==null" role="status">{{guess===0?'答对了。':'再看一下中间的位置。'}}最后一个数变成 12 时，平均数是 6，排第二的还是 4。</p>
    </Transition>
   </div>
   <button class="jump" @click="reveal(feedback)">查看批注{{retry?'与补练':''}}<ArrowDown/></button>
  </template>
 </section>

 <section v-if="experiment" class="experiment" aria-label="平均数和中位数实验">
  <div class="between">
   <h2>移动最后一个数</h2>
   <div class="row">
    <button @click="compare=!compare" :aria-expanded="compare">{{compare?'收起对比':'看两种算法'}}<ChevronDown :class="{up:compare}"/></button>
    <button @click="reset"><RotateCcw/>还原</button>
   </div>
  </div>
  <div class="numberfield">
   <div class="track">
    <div class="marker" :style="{transform:position(average)}"><div class="pointer mean">平均数 <b>{{average}}</b></div></div>
    <div class="pointer median">中位数 <b>4</b></div>
    <div class="ticks" aria-hidden="true"><span v-for="n in 15" :key="n"><small>{{n-1}}</small></span></div>
    <span class="ball first">2</span>
    <span class="ball middle">4</span>
    <div class="marker" :style="{transform:position(last)}"><span class="ball last">{{last}}<GripVertical/></span></div>
    <input aria-label="第三个数" type="range" min="6" max="12" step="1" :value="last" @input="move($event.target.valueAsNumber)"
      :aria-valuetext="last+'，平均数 '+average+'，中位数 4'">
   </div>
  </div>
  <div class="row numberbuttons">
   <span>第三个数</span>
   <button aria-label="减一" :disabled="last===6" @click="move(last-1)"><ChevronLeft/></button>
   <b>{{last}}</b>
   <button aria-label="加一" :disabled="last===12" @click="move(last+1)"><ChevronRight/></button>
  </div>
  <Transition name="swap">
   <div class="equations" v-if="compare">
    <div><span>算术平均数</span><strong>(2 + 4 + {{last}}) ÷ 3 {{(6+last)%3?'≈':'='}} {{average}}</strong></div>
    <div><span>中位数</span><strong>2　<u>4</u>　{{last}}</strong></div>
   </div>
  </Transition>
 </section>

 <section class="student-feedback" ref="feedback" :key="active.q" tabindex="-1" aria-label="作答与批注">
  <component :is="experiment?'h2':'h1'">{{exercises[active.q]}}</component>
  <div class="row my-answer"><span>我的作答</span><b>{{active.blank?'未答':active.value}}</b><span v-if="active.process" class="ink">{{active.process}}</span></div>
  <p class="student-basis">{{active.publicBasis}}</p>
  <div class="annotation-line">
   <h3>教师批注</h3>
   <b v-if="!active.blank&&retry">{{active.cause?active.cause:'无法归因'}}</b>
   <p>{{active.advice}}</p>
  </div>
  <form v-if="retry" class="practice" @submit.prevent="tryAnswer">
   <label for="practice-answer">再试一次 <small>不影响作业得分</small></label>
   <div class="row">
    <input id="practice-answer" type="text" inputmode="decimal" v-model="answer" @input="solved=null" placeholder="输入数值" required>
    <button class="solid">核对答案</button>
   </div>
   <Transition name="swap">
    <p role="status" v-if="solved!==null">{{solved}}</p>
   </Transition>
  </form>
 </section>
 <aside class="knowledge-card">
  <div v-if="!experiment" class="rate">
   <span>作业总分</span>
   <strong>{{result.total}} / {{result.max}} 分</strong>
   <p>未答 {{result.points-result.answered}} 项　·　已答得分率 {{percent(result.rate)}}<template v-if="result.answeredMax">（{{result.total}} / {{result.answeredMax}}）</template></p>
  </div>
  <h2>知识点表现</h2>
  <StatsBars :data="demoStats(rows)" @open="showQuestion"/>
  <p class="note">得分率只统计已答部分，未答题可逐题补练。</p>
 </aside>
</div>
</template>

<style scoped src="./student.css"></style>
