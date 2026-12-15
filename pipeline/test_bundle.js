// Gate before publishing: every view renders, and no small cell (count 1-2) is published. Exit 1 blocks the publish.
// usage: node test_bundle.js <app.js> <bundle.json>
const path = require('path'), [appPath, bundlePath] = process.argv.slice(2);
const A = require(path.resolve(appPath)), B = require(path.resolve(bundlePath));
A.init(B); let bad=0;
for(const [id] of A.views()){ for(const r of ['_all',Object.keys(B.rx)[0],'_small']){ A.setView(id);A.setSel({retreat:r}); const h=A.html(id);
  if(/undefined|NaN|\[object/.test(h)){bad++;console.log('BAD',id,r,(h.match(/.{30}(undefined|NaN|\[object).{20}/)||[])[0]);}}}
// suppression: no published count 1-2 anywhere in the bundle
const MIN=B.meta.min_cell; let small=0;
for(const s of ['rx','pe']) for(const k in B[s]) for(const f in B[s][k].q){const c=B[s][k].q[f]; if(c){const t=c.reduce((a,b)=>a+b,0); if(t<MIN) small++;}}
for(const c of B.coaches.concat(B.facilitators)) if(c.n<B.meta.min_staff) small++;
for(const k in B.dem) for(const d of ['gender','age','branch']) for(const x in B.dem[k][d]) if(B.dem[k][d][x]<MIN && x!=='Suppressed') small++;
for(const k in B.safety.by_item){const v=B.safety.by_item[k]; if(v!=null&&v<MIN)small++;}
console.log('render problems',bad,'| small cells published',small);
for(const m of B.symptoms.measures){for(const k in m.tp){const x=m.tp[k]; if(x.n!=null&&x.n<MIN)small++;} for(const it of m.items) for(const k in it.tp){const x=it.tp[k]; if(x&&x.hit!=null&&x.hit<MIN&&x.hit!==0)small++;}}
process.exit(bad||small?1:0);
