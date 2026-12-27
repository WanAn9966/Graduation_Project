<template>
<svg class="art" viewBox="0 0 420 282" fill="none" aria-hidden="true">
  <defs>
    <linearGradient id="face" x1="0" y1="0" x2=".8" y2="1">
      <stop stop-color="#76ADFF"/><stop offset="1" stop-color="#275BF6"/>
    </linearGradient>
    <linearGradient id="side" x1=".35" y1="0" x2=".9" y2="1">
      <stop stop-color="#2E6BF9"/><stop offset=".7" stop-color="#1246E2"/><stop offset="1" stop-color="#1434C6"/>
    </linearGradient>
    <linearGradient id="top" x1="0" y1="1" x2="1" y2=".35">
      <stop stop-color="#A8CCFF"/><stop offset=".97" stop-color="#659BFF"/>
    </linearGradient>
    <linearGradient id="paper" x1="0" y1=".4" x2="1" y2=".8">
      <stop stop-color="#FFF"/><stop offset="1" stop-color="#DBEBFF"/>
    </linearGradient>
    <linearGradient id="fade">
      <stop stop-color="white" stop-opacity="0"/><stop offset=".45" stop-color="white"/>
    </linearGradient>
    <mask id="soft"><rect width="420" height="282" fill="url(#fade)"/></mask>
    <pattern id="grid" width="55" height="30" patternUnits="userSpaceOnUse">
      <path d="M0 0L55 30M55 0L0 30" stroke="#88AEFE" stroke-width=".7"/><circle r="1.6" cx="27.5" cy="15" fill="#75A5FE"/>
    </pattern>
    <path id="base" d="M86 176 Q80 172 88 168L243 85 Q251 81 259 85 L387 154 Q396 159 387 164L234 246Q226 250 218 246Z"/>
  </defs>
  <g mask="url(#soft)">
    <rect width="420" height="282" fill="url(#grid)" opacity=".3"/>
    <path d="M20 165L246 44L440 149M-5 225L282 70L430 151" stroke="#fff" stroke-width="1.4"/>
    <path d="M120 162V76L295 -18 M366 168V20 M307 172V-10 M180 180V44" stroke="#739DFA" stroke-dasharray="3 4" opacity=".44"/>
  </g>
  <g stroke-linejoin="round">
    <use href="#base" fill="#6797FF" opacity=".16" transform="translate(0 21)"/>
    <use href="#base" fill="#A9C8FF" stroke="#80ACFF" transform="translate(0 12)"/>
    <use href="#base" fill="#EDF6FF" stroke="#FFF" transform="translate(0 8)"/>
    <path d="M84 171V176Q84 180 90 183L219 252Q226 255 234 252L388 169Q392 167 392 159L227 239Z" fill="#85AEFF" opacity=".9"/>
    <use href="#base" fill="url(#paper)" stroke="white" stroke-width="2"/>
    <use href="#base" fill="url(#grid)" opacity=".27"/>
    <g v-for="(v,i) in [32,52,75,90]" :key="i" :transform="'translate('+(167+50*i)+' '+(205-23*i)+')'">
      <path d="M-21 -11 L5 -25L76 11L51 26Z" fill="#568DFF" opacity=".16"/>
      <g :opacity=".51+.163*i" stroke-linejoin="round">
        <path :d="'M-21 -12V-'+(v+12)+'L0 -'+v+'V0Z'" fill="url(#face)"/>
        <path :d="'M0 0L21 -12V-'+(v+12)+'L0 -'+v+'Z'" fill="url(#side)"/>
        <path :transform="'translate(0 -'+v+')'" d="M0 0L21 -12L0 -24L-21 -12Z" fill="url(#top)" stroke="#E5F1FF" stroke-width="1.1"/>
        <path :d="'M0 0V-'+v" stroke="#fff" opacity=".6"/>
      </g>
    </g>
    <path d="M111 190Q170 165 205 158T270 124T332 95L379 44" stroke="#fff" stroke-width="6.5"/>
    <path d="M111 190Q170 165 205 158T270 124T332 95L379 44M362 47L379 44L377 62" stroke="#3464FA" stroke-width="3" stroke-linecap="round"/>
    <circle v-for="([x,y],i) in [[157,172],[205,158],[270,124],[332,95]]" :key="i" :cx="x" :cy="y" r="5.4" fill="#3566FA" stroke="#FFF" stroke-width="3"/>
    <path d="M139 48V64M131 56H147M358 195V209M351 202H365M89 116V126M84 121H94" stroke="#6B9AFF" stroke-width="2"/>
    <circle cx="179" cy="43" r="4" fill="white"/>
    <circle cx="95" cy="229" r="3.6" fill="#86AEFF"/>
  </g>
</svg>
</template>
