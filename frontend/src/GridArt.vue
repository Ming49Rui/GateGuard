<script setup lang="ts">
import { useId } from 'vue'

defineProps<{ kind:'meter'|'collector'|'analyzer'|'reporter'|'report'; selected:boolean }>()
const id=useId()
const paint=(key:string)=>'url(#'+id+key+')'
</script>

<template>
  <svg viewBox="0 0 128 112" fill="none" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">
    <defs>
      <linearGradient :id="id+'face'" x2=".35" y2="1">
        <stop stop-color="#55ceff"/><stop offset=".32" stop-color="#1c88ec"/><stop offset="1" stop-color="#1840a5"/>
      </linearGradient>
      <linearGradient :id="id+'top'" x2=".8" y2="1">
        <stop stop-color="#f0ffff"/><stop offset=".42" stop-color="#5edfff"/><stop offset="1" stop-color="#2095fd"/>
      </linearGradient>
      <linearGradient :id="id+'edge'" x2=".8" y2="1">
        <stop stop-color="#1d8cea"/><stop offset="1" stop-color="#112661"/>
      </linearGradient>
      <linearGradient :id="id+'glass'" x2=".7" y2="1">
        <stop stop-color="#2076ad"/><stop offset="1" stop-color="#083883"/>
      </linearGradient>
      <radialGradient :id="id+'pool'">
        <stop stop-color="#3fedff" stop-opacity=".8"/><stop offset="1" stop-color="#1389fb" stop-opacity="0"/>
      </radialGradient>
    </defs>
    <ellipse cx="64" cy="82" rx="64" ry="30" :fill="paint('pool')" :opacity="selected ? 1 : .5"/>
    <g v-if="selected" stroke="#50e4ff">
      <ellipse cx="64" cy="82" rx="62" ry="27" stroke-opacity=".38"/>
      <ellipse cx="64" cy="82" rx="58" ry="24" stroke-dasharray="18 4 2 4"/>
    </g>
    <path d="M15 77v7l49 20 49-20v-7" :fill="paint('edge')" stroke="#1c77d0"/>
    <path d="m15 77 49-20 49 20-49 21Z" :fill="paint('glass')" stroke="#50d6ff"/>
    <path d="m23 77 41-16 41 16-41 16Z" stroke="#5ecaff" opacity=".6"/>
    <path d="m49 95 15 6 15-6" stroke="#66f3ff" stroke-width="2"/>
    <g v-if="kind==='meter'">
      <path d="M42 18 54 12 91 24 80 30Z" :fill="paint('top')" stroke="#91edff"/>
      <path d="m80 30 11-6v51l-11 7Z" :fill="paint('edge')" stroke="#3bbaff"/>
      <g transform="matrix(1 .32 0 1 41 18)">
        <rect width="39" height="53" rx="3" :fill="paint('face')" stroke="#8adeff"/>
        <rect x="5" y="7" width="29" height="13" rx="2" fill="#0b2c50" stroke="#52e6ff"/>
        <path d="M8 14h6l2-4 5 8 3-5h7" stroke="#68fff1" stroke-width="1.7"/>
        <circle cx="11" cy="26" r="1.6" fill="#54ffee"/>
        <path d="M23 24h9m-9 4h9" stroke="#99e4ff"/>
        <path d="m21 30-9 10h6l-2 9 10-12h-6Z" fill="#e0ffff"/>
      </g>
    </g>
    <g v-else-if="kind==='collector'">
      <g v-for="j in [2,1,0]" :key="j" :transform="'translate(0 '+(j*17)+')'">
        <path d="M33 24 63 11 95 24 64 37Z" :fill="paint('top')" stroke="#95efff"/>
        <path d="M33 24 64 37V50L33 37Z" :fill="paint('face')" stroke="#56bfff"/>
        <path d="M95 24 64 37V50L95 37Z" :fill="paint('edge')" stroke="#369cf8"/>
        <path d="m38 32 18 7.6m14 1.4 9-4" stroke="#aeedff" stroke-width="1.8"/>
        <circle cx="89" cy="33" r="1.55" fill="#62fff6"/>
        <circle cx="84" cy="35" r="1.4" fill="#4cdbfa"/>
      </g>
    </g>
    <g v-else-if="kind==='analyzer'">
      <g v-for="(h,i) in [23,36,49]" :key="i" :transform="'translate('+(33+21*i)+' '+(71-i*3)+')'">
        <path :d="'M0 0v-'+h+'l10 5v'+h+'Z'" :fill="paint('face')" stroke="#64deff"/>
        <path :d="'M10 5v-'+h+'l8-4v'+h+'Z'" :fill="paint('edge')" stroke="#219fea"/>
        <path :transform="'translate(0 -'+h+')'" d="m0 0 8-4 10 5-8 4Z" fill="#a8faff"/>
      </g>
      <path d="M32 38 53 21 66 24 79 10m-10 1 11-2-1 10" stroke="#89f9ff" stroke-width="2.5"/>
    </g>
    <g v-else-if="kind==='reporter'">
      <path d="M61 54v14L49 74l19 8 12-6-11-5V56" :fill="paint('top')" stroke="#a4efff"/>
      <path d="m31 14 7-4 62 20v39l-6 4" :fill="paint('edge')" stroke="#45caff"/>
      <g transform="matrix(1 .32 0 1 30 14)">
        <rect width="64" height="40" rx="3" :fill="paint('face')" stroke="#8fddff"/>
        <rect x="4" y="4" width="56" height="31" rx="1" fill="#062c65" stroke="#36c7ff"/>
        <path d="M10 11h18M10 16h11M10 29l13-7 7 3 13-10 10 4" stroke="#7bf3ff" stroke-width="2"/>
      </g>
    </g>
    <g v-else>
      <path d="m45 20 10-6 32 9 9 15v36l-9 6" :fill="paint('edge')" stroke="#42bfff"/>
      <g transform="matrix(1 .28 0 1 43 18)">
        <path d="M0 0H33L45 12V51H0Z" :fill="paint('face')" stroke="#88eaff" stroke-width="1.3"/>
        <path d="M33 0v12h12" fill="#a5f2ff"/>
        <path d="M8 12h12M8 18h17m-17 7h27M8 42h27" stroke="#afeaff" stroke-width="2"/>
        <path d="M12 37v-5m7 5v-9m7 9v-6m7 6v-8" stroke="#53feff" stroke-width="3"/>
      </g>
    </g>
  </svg>
</template>
