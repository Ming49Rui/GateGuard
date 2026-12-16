<script setup lang="ts">
// A lattice tower and catenary spans in the same coordinate system.
const pylons = [[-250, -22, 1.1], [162, 176, .64], [336, 252, .44], [439, 300, .31], [712, 36, 1], [1260, -120, 1.5]]
const spans = pylons.slice(1).map(([x, y, s], i) => {
  const [a, b, r] = pylons[i]
  return [-1,1].flatMap(dir => [[66,95],[88,156],[108,216]].map(([w,h]) => {
    const left = a + dir*w*r, right = x + dir*w*s
    return 'M'+left+' '+(b+h*r)+' Q'+((left+right)/2)+' '+((y+b+h*(s+r))/2+(x-a)*.45)+' '+right+' '+(y+h*s)
  }))
})
</script>
<template>
<svg viewBox="0 0 1000 500" aria-hidden="true" fill="none" class="grid-art">
  <defs>
    <linearGradient id="power" x2="0" y2="1">
      <stop stop-color="#bcfaff"/><stop offset=".64" stop-color="#58beff"/><stop offset="1" stop-color="#1472dc"/>
    </linearGradient>
    <g id="pylon" stroke="url(#power)" stroke-width="2.3" stroke-linejoin="round">
      <path d="M-10 5H10L19 183 40 320 88 444H61L0 334 -61 444H-88L-40 320 -19 183Z M-12 38 14 69 -17 115 18 157 -23 207 29 248 -36 292 51 348 -61 370 71 403 -86 439 M12 38 -14 69 17 115 -18 157 23 207 -29 248 36 292 -51 348 61 370 -71 403 86 439"/>
      <path d="M-9 5 -41 -5 -12 38H12L41 -5 9 5M-42 -12v10M42 -12v10M-40 320H40M-31 264H31M-26 225H26"/>
      <g v-for="([w,h],i) in [[66,95],[88,156],[108,216]]" :key="i" :transform="'translate(0 '+(h-22)+')'">
        <path :d="'M-'+w+' 0 L-14 -32 H14 L'+w+' 0Z M-'+w+' 0 V22 M'+w+' 0 V22'" stroke="#6aceff"/>
        <path v-for="side in [-1,1]" :key="side" :transform="'scale('+side+' 1)'" d="M16 -31 36 0 39 -15 53 0" stroke="#64aefc"/>
        <circle v-for="side in [-1,1]" :key="side" :cx="side*w" cy="22" r="3.3" fill="#e6feff"/>
      </g>
    </g>
  </defs>
  <g stroke="#6bbbff" opacity=".28" stroke-width=".8">
    <path v-for="i in 26" :key="i" :d="'M-10 '+(299+8*i)+' C320 '+(212+16*i)+' 434 '+(498+5*i)+' 1010 '+(226+8*i)"/>
  </g>
  <g v-for="([x,y,s],i) in pylons" :key="i">
    <use href="#pylon" :transform="'translate('+x+' '+y+') scale('+s+')'"/>
    <path v-for="(line,j) in spans[i]" :key="j" :d="line" stroke="#75caff" stroke-width="1.4" opacity=".72"/>
  </g>
  <path v-for="i in 17" :key="i" :d="'M-5 '+(452+i*3)+' C314 '+(335+i*3)+' 591 '+(546+i*5)+' 1010 '+(308+i*9)" stroke="#32cffd" :opacity=".8-i*.038"/>
</svg>
</template>
