// Exercise the offline controls without a browser engine. This checks
// JavaScript, data binding and arithmetic. It makes no layout assertions.
const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
class Item {
  constructor(type='div') {
    this.type=type;
    this.style={};this.children=[];this.attributes={};this.textContent='';
    this.clientWidth=740;this.clientHeight=260;
    this.offsetHeight=28;this.scrollTop=0;
    this.classList={add(){},remove(){},toggle(){}};
  }
  get childElementCount(){return this.children.length}
  setAttribute(key,value) { this.attributes[key]=value }
  getAttribute(key) {return this.attributes[key]}
  cloneNode(){return this}
  append(child) { this.children.push(child) }
  replaceChildren() { this.children=[] }
  getBoundingClientRect(){return {left:0,top:0}}
}
function escape(value){
  return String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
}
function serialize(node){
  const attrs=Object.entries(node.attributes).map(([k,v])=>k+'="'+escape(v)+'"');
  return '<'+node.type+' '+attrs.join(' ')+'>'+escape(node.textContent)+
    node.children.map(serialize).join('')+'</'+node.type+'>';
}
function load(path){
  const html=fs.readFileSync(path,'utf8'),fields={};
  for(const match of html.split('<script')[0].matchAll(/\bid="([^"]+)"/g)){
    assert(!(match[1] in fields));fields[match[1]]=new Item();
  }
  fields.data=new Item();
  fields.data.textContent=html.match(/<script id="data" type="application\/json">([^<]+)<\/script>/)[1];
  const input=JSON.parse(fields.data.textContent);
  const script=html.match(/<script>([\s\S]+)<\/script>/)[1];
  const page={getElementById(id){assert(id in fields,id);return fields[id]},
    addEventListener(){},createElement(type){return new Item(type)},createElementNS(ns,type){return new Item(type)}};
  class ResizeObserver{
    constructor(fn){this.fn=fn}
    observe(){this.fn()}
  }
  if(fields.diagram){fields.diagram.clientWidth=460;fields.diagram.clientHeight=695}
  const box=vm.createContext({document:page,ResizeObserver,setInterval,clearInterval});
  vm.runInContext(script,box,{timeout:3000});
  if(input.format==='stx.explorer.1'){
    const call=expr=>vm.runInContext(expr,box,{timeout:2000});
    const sheet=call('sheet()');
    sheet.setAttribute('xmlns','http://www.w3.org/2000/svg');
    const vector=serialize(sheet);
    assert(!vector.match(/NaN|undefined|Infinity/));
    if(process.env.STX_TEST_SVG)fs.writeFileSync(process.env.STX_TEST_SVG,vector,{flag:'wx'});
    const validate=plot=>{
      const data=JSON.stringify(plot.children);
      assert(data.length>20 && !data.match(/NaN|undefined|Infinity/))
    };
    assert.equal(call('blockNodes.length'),input.blocks.length);
    const widths=[286,364,480,710];
    for(const arch of input.architectures){
      fields.architecture.onchange({target:{value:arch}});
      for(const [i,scene] of input.scenarios.entries()){
        fields.scenario.onchange({target:{value:i}});
        assert.equal(fields.lines.children.length,scene.positions.length);
        assert.equal(call('summary.finish'),scene.models[arch].summary.finish);
        for(const k of [0,Math.floor(scene.positions.length/2),scene.positions.length-1]){
          fields.seek.oninput({target:{value:k}});
          assert.equal(fields.ir.textContent,input.code[scene.positions[k].static].text);
        }
        for(const id of ['charge','wait','live','balance'])fields[id].onclick();
        fields.ssaTab.onclick();validate(fields.map);validate(fields.chart);
        fields.branchTab.onclick();validate(fields.map);
      }
    }
    for(const [i,w] of widths.entries()){
      fields.diagram.clientWidth=w;fields.chart.clientWidth=w;
      fields.diagram.clientHeight=550+i*100;
      fields.fit.onclick();fields.balance.onclick();validate(fields.map);validate(fields.chart);
      fields.collapse.onclick();validate(fields.map);fields.fit.onclick();
      fields.chart.onpointerdown({clientX:w*.66});
    }
    for(const edge of input.layout.edges){
      if(!edge.covered)continue;
      call('follow('+edge.a+','+edge.b+')');
      assert(call('activeStep('+edge.a+','+edge.b+',caseRow.path)')>=0);
    }
    fields.waitOnly.onclick();fields.waitOnly.onclick();
    if(input.caller){
      fields.parentLink.onclick();assert(call('parent'));
      assert.equal(fields.lines.children.length,input.caller.code.length);
      fields.parentLink.onclick();assert(!call('parent'));
    }
    fields.scenario.onchange({target:{value:0}});
    fields.seek.oninput({target:{value:input.initial}});
    if(input.title==='ASTWriter::AddSourceLocation'){
      for(const [site,expected] of [[20,142],[22,140],[29,128]]){
        fields.seek.oninput({target:{value:site}});fields.duration.value=1;fields.duration.oninput();
        assert(fields.quote.textContent.includes(String(expected)));
      }
    }
  }else if(input.independent_changes){
    assert.equal(fields.list.children.length,input.independent_changes.length);
    for(const [index,r] of input.independent_changes.entries()){
      const item=fields.list.children[index];
      item.onclick();
      assert.equal(item.attributes['aria-pressed'],'true');
      for(let t=1;t<=128;t++){
        fields.duration.value=t;fields.duration.oninput();
        const expected=input.root_before+r.visits*Math.max(-r.recoverable,t-r.old-r.hidden_extra);
        const amount=String(fields.change.textContent).split(' → ')[1].replaceAll(',','');
        assert.equal(Number(amount),expected);
        if(t===r.new)assert.equal(expected,r.root_after);
      }
    }
    for(const item of fields.presets.children)item.onclick();
  }else{
    const pair=(a,b)=>a+' → '+b;
    for(let gap=input.first;gap<=input.last;gap++){
      fields.gap.oninput({target:{value:gap}});
      const p=input.prices[gap-input.first];
      assert.equal(fields.finish.textContent,pair(p.before,p.after));
      assert.equal(fields.held.textContent,pair(p.carried_before[0],p.carried_after[0]));
    }
    fields.reset.onclick();
    assert.equal(fields.finish.textContent,pair(input.current.finish,input.current.finish));
    for(const mode of ['live','wait','balance']){
      fields[mode].onclick();
      for(const width of [272,568,980]){
        fields.plot.clientWidth=width;
        fields.plot.onclick({clientX:width-22});
        assert(fields.plot.children.length>5);
        assert(!JSON.stringify(fields.plot.children).match(/NaN|undefined|Infinity/));
      }
    }
  }
  console.log('checked controls and model values',path);
}
for(const path of process.argv.slice(2))load(path);
