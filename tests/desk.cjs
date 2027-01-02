// Run with node tests/desk.cjs from the repository root. No network or packages required.
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const script=fs.readFileSync("index.html","utf8").split("<script>")[1].split("</script>")[0];
new vm.Script(script);
const data={},nodes={};
const element=id=>nodes[id]??={value:"",clientWidth:330,style:{},querySelectorAll:()=>[],querySelector:()=>element("child"),addEventListener(){}};
const context={console,URLSearchParams,document:{getElementById:element,querySelectorAll:()=>[]},location:{hash:""},history:{replaceState(a,b,h){context.location.hash=h}},ResizeObserver:class{observe(){}disconnect(){}},data};
const code=script.slice(0,script.indexOf("(async()=>{\n  await Promise.all(FILES"))+
  'for(const f of FILES)D[f]=data[f];\n'+script.slice(script.indexOf("  D.jobIndex={};"),script.indexOf("  const missing=FILES"))+
  '({D,chipPage,chipMetrics,chipPairs,chipCSV,chipRest,SJM,CA,route,vacancyPage,marketRows,peerCoverage,more,scoreboard,yearly,dMetrics,dCities,dCounties,dModel,chartSVG,chartCaption,desk,read,diff})';
for(const f of script.match(/const FILES="([^"]+)"/)[1].split(" "))data[f]=JSON.parse(fs.readFileSync(f+".json","utf8"));
const {D,chipPage,chipMetrics,chipPairs,chipCSV,chipRest,SJM,CA,route,vacancyPage,marketRows,peerCoverage,more,scoreboard,yearly,dMetrics,dCities,dCounties,dModel,chartSVG,chartCaption,desk,read,diff}=vm.runInNewContext(code,context);
let count=0;
for(const m of dMetrics)for(const names of [dCities,dCounties])for(const mode of ["level","change","index"]){
  const {rows,end,dates,lag}=dModel(m,names,5,mode);
  if(!end)continue;
  assert.equal(new Set(rows.map(r=>r.geo)).size,rows.length);
  for(const r of rows){
    assert.equal(r.last.l,end.l);
    if(mode==="index"){
      if(r.points.get(dates[0].l).v>0)assert(Math.abs(r.plot[0].v-100)<1e-8);
      else assert.equal(r.plot.length,0);
    }
    for(const p of r.plot)assert(Number.isFinite(p.v)&&rows.every(a=>a.points.has(p.l)));
  }
  for(const chart of ["trend","panels","rank"]){
    if(!rows.some(r=>chart==="rank"?r.plot.at(-1)?.l===end.l:r.plot.length))continue;
    const svg=chartSVG(m,rows,mode,chart,end,chartCaption(m,rows,dates,mode,chart,lag),rows.map(r=>r.src),m.note||"");
    assert.doesNotMatch(svg,/undefined|NaN|Infinity|var\(--/);
    assert.match(svg,/<svg .*<\/svg>$/s);
    if(process.env.SVG_DIR)fs.writeFileSync(process.env.SVG_DIR+"/"+m.id+"-"+names.length+"-"+mode+"-"+chart+".svg",svg);
    count++;
  }
}
for(const chart of ["trend","panels","rank"]){
  context.location.hash="#/desk?place=San+Jose&metric=unemp&view=index&chart="+chart+"&with=Oakland&with=San+Francisco";
  desk();
  assert(context.location.hash.includes("chart="+chart));
  assert(nodes.dcaption.textContent.includes("100"));
}
assert(count>100);
console.log(count+" chart combinations passed");
// Edge cases deliberately independent of changes in the daily source files.
const fixture={id:"fixture",unit:"%",title:"Rate",freq:3,get(n){
  if(n==="missing")return null;
  const values=n==="B"?[0,4,3]:[5,7,9,10];
  return {geo:n==="alias"?"A":n,s:values.map((v,i)=>({t:2020+i,l:String(2020+i),v}))};
}};
const names=["A","B","alias","missing"];
const index=dModel(fixture,names,0,"index");
assert.equal(index.end.l,"2022");
assert.equal(index.rows.length,2);
assert.equal(index.rows[0].aliases.join(","),"A,alias");
assert.equal(index.missing.join(","),"missing");
assert.equal(index.rows[1].plot.length,0);
assert.equal(index.rows[0].plot.at(-1).v,180);
const prior=dModel(fixture,names,0,"change","2021");
assert.equal(prior.end.l,"2021");
assert.equal(prior.dates.length,2);
assert.equal(prior.rows[0].plot.at(-1).v,2);
assert.equal(prior.rows[1].plot.at(-1).v,4);
const ranked=chartSVG(fixture,prior.rows,"change","rank",prior.end,"",[],"");
assert(ranked.indexOf(">B</text>")>=0&&ranked.indexOf(">B</text>")<ranked.indexOf(">A</text>"));
assert.equal(dModel(fixture,names,0,"level","1999").end.l,"2022");

assert.equal(dCounties.length,9);
assert.equal(new Set(dCounties).size,9);
for(const group of [dCities,dCounties]){
  const {shared}=peerCoverage(group);
  assert(shared.size>=(group===dCities?100:88));
  const local=dMetrics.filter(m=>shared.has(m.id)&&group.every(n=>read(m,n).geo===n));
  console.log(group.length+" places:",shared.size,"common measures,",local.length,"with exact geography");
  for(const id of ["pit","cocM5","qjobs1","pay9","deaths12","crashes","hclear","jobs","injuries"])assert(shared.has(id),id);
  for(const id of ["meall","fent","unhoused","calls"])assert(!shared.has(id));
  assert(!scoreboard(group,1).includes("NaN"));
  assert(!yearly(group,1).includes("NaN"));
  for(const n of group){
    more(n);
    assert(nodes.more.innerHTML.includes("Industry jobs and weekly pay"));
    if(group===dCities)assert(nodes.more.innerHTML.includes("Housing permits against state targets"));
    context.location.hash="#/desk?place="+encodeURIComponent(n)+"&shared=1&chart=rank";
    desk();
    assert.equal(nodes.total.textContent,shared.size+" shown");
    assert.equal(new URLSearchParams(context.location.hash.split("?")[1]).getAll("with").length,group.length-1);
  }
}
const byId=id=>dMetrics.find(m=>m.id===id);
assert.equal(read(byId("cspend"),"San Francisco County").geo,"San Francisco City and County");
assert.equal(read(byId("deaths12"),"San Francisco").geo,"San Francisco County");
assert.equal(read(byId("pit"),"Oakland").geo,"CA-502 Oakland, Berkeley/Alameda County CoC");
assert(!read(byId("pit"),"Oakland").s.some(p=>p.l==="2021"));
assert(peerCoverage(dCities).shared.has("fbiROB"));
assert(!read(byId("calls"),"Oakland"));

// Exercise phone-specific defaults and events without requiring a browser.
// DOM stubs test the handlers and SVG coordinates, not CSS or native UI layout.
context.matchMedia=()=>({matches:true});
const sheet=element("measureSheet"),menu=element("measureMenu"),grid=element("deskGrid");
sheet.append=node=>node.parentNode=sheet;
sheet.showModal=()=>sheet.open=true;
sheet.close=()=>sheet.open=false;
grid.prepend=node=>node.parentNode=grid;
element("dsearch").focus=()=>{};
const child=element("child");
child.contains=()=>false;
child.offsetWidth=165;
child.setAttribute=()=>{};
child.removeAttribute=()=>{};
const graph=element("dplot");
graph.getBoundingClientRect=()=>({left:0});
for(const width of [320,375,390,430]){
  graph.clientWidth=width-46;
  context.location.hash="#/desk?place=Santa+Clara+County&metric=unemp";
  desk();
  assert(context.location.hash.includes("chart=rank"));
  assert.equal((graph.innerHTML.match(/<rect /g)||[]).length,9);
  for(const rect of graph.innerHTML.matchAll(/<rect x="([\d.]+)" y="[\d.]+" width="([\d.]+)"/g))
    assert(+rect[1]+ +rect[2]<=graph.clientWidth);
  nodes.browse.onclick();
  assert(sheet.open&&menu.parentNode===sheet);
  nodes.closeSheet.onclick();
  assert(!sheet.open&&menu.parentNode===grid);
  nodes.dcities.onclick();
  assert(context.location.hash.includes("chart=trend"));
  graph.onpointerdown({clientX:width/2,pointerType:"touch"});
  graph.onpointerleave({pointerType:"touch"});
  assert(!child.hidden&&child.innerHTML.includes("Oakland"));
  graph.onkeydown({key:"Escape"});
  assert(child.hidden);
  context.location.hash="#/desk?place=Marin+County&chart=trend";
  desk();
  assert(context.location.hash.includes("chart=trend"));
  assert.doesNotMatch(graph.innerHTML,/NaN|undefined|Infinity/);
}
console.log("Mobile handler checks passed");

for(const type of ["office","industrial","multifamily","retail"]){
  vacancyPage(type);
  assert(nodes.page.innerHTML.includes("Manual update"));
  const rows=marketRows(type);
  assert.equal(rows.length,3);
  for(const r of rows){
    assert(r.url.startsWith(type==="retail"?"https://content.cushmanwakefield.com/":"https://mktgdocs.cbre.com/"));
    assert(nodes.page.innerHTML.includes(r.url));
    for(const rate of [r.rate,...Object.values(r.areas)]){
      assert(rate>=0&&rate<=100);
      assert(nodes.page.innerHTML.includes(">"+rate.toFixed(1)+"%</strong>"));
    }
    const m=byId("vac"+type),record=read(m,r.city);
    assert.equal(record.geo,r.name);
    assert.equal(record.s[0].v,r.rate);
    assert.equal(record.s[0].l,data.vacancy.period);
    if(type!=="retail")assert(!read(m,"Santa Clara County"));
  }
  context.location.hash="#/desk?metric=vac"+type;
  desk();
  assert(nodes.dpanel.className.includes("snapshot"));
  assert(nodes.dpanel.innerHTML.includes("#/vacancy/"+type));
  assert(context.location.hash.includes("chart=rank"));
}
console.log("Vacancy views passed");

const retail=byId("vacretail");
const counties=dModel(retail,dCounties,0,"level");
assert.equal(counties.rows.length,9);
assert.equal(counties.rows.filter(r=>r.geo===r.name).length,8);
assert.equal(read(retail,"Santa Clara County").geo,"Silicon Valley");
assert.equal(read(retail,"Oakland").s[0].v,7.3);
assert.equal(read(retail,"Alameda County").s[0].v,6.4);
assert.equal(read(retail,"San Francisco County").s[0].v,12.1);
assert.equal(marketRows("retail")[1].areas.Oakland,12.4);
assert(!read(retail,"Los Angeles County"));

context.window={};
const sample=chipPairs([{l:"2025-01",v:35},{l:"2025-02",v:9},{l:"2025-03",v:0}],[{l:"2025-01",v:50},{l:"2025-03",v:0}]);
assert.equal(sample.length,1);
assert.equal(sample[0].rest,15);
assert.equal(sample[0].share,70);
for(const m of chipMetrics){
  assert.equal(read(m,"San Jose").geo,SJM);
  assert.equal(read(m,"Santa Clara County").geo,SJM);
  assert.equal(read(m,"Oakland"),null);
  assert.equal(read(m,"San Francisco"),null);
  const {rows,dates}=dModel(m,[SJM,CA,chipRest],0,"level");
  assert.equal(rows.length,3);
  for(const p of dates){
    const [local,total,rest]=rows.map(r=>r.points.get(p.l).v);
    assert.equal(local+rest,total);
    assert(total>0&&rest>=0);
  }
  const csv=chipCSV(m,rows,dates);
  assert.equal(csv.split("\r\n").length,dates.length+1);
  for(const view of ["level","change","index","share"]){
    context.location.hash="#/semiconductors?industry="+m.id+"&view="+view+"&years=3&through="+dates.at(-2).l;
    route();
    assert(nodes.page.innerHTML.includes(m.title));
    assert(nodes.nav.innerHTML.includes('href="#/semiconductors" aria-current="page"'));
    assert(!nodes.chipSVG.disabled);
    assert.match(nodes.dplot.innerHTML,/<svg/);
    assert.doesNotMatch(nodes.dplot.innerHTML,/NaN|undefined|Infinity/);
    nodes.chipDate.onchange({target:{value:dates[0].l}});
    route();
    assert.equal(nodes.chipSVG.disabled,view==="change");
  }
}
const original=D.ces;
D.ces=null;
context.location.hash="#/semiconductors";
route();
assert(nodes.page.innerHTML.includes("No matching metro"));
D.ces=original;
route();
console.log("Semiconductor checks passed");
