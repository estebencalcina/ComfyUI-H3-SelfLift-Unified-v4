import { app } from '../../scripts/app.js';
import { api } from '../../scripts/api.js';
const CLASS='H3UnifiedV4RefModsLoader';
const kinds=['mod','strength','copies','components','visual_strength','audio_strength'];
const widget=(node,name)=>node.widgets?.find(w=>w.name===name);
function el(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function setup(node){
  if(node._h3v4RefRestore || !node.addDOMWidget)return;
  const slots=Array.from({length:8},(_,i)=>i+1);
  const w=(key,i)=>widget(node,`${key}_${i}`);
  const fields=slots.flatMap(i=>kinds.map(key=>w(key,i)));
  if(fields.some(x=>!x)||!widget(node,'show_info')||!widget(node,'max_total_tokens'))return;
  const box=el('div',undefined,'h3v4-ref');
  if(!document.getElementById('h3v4-ref-style')){
    const style=el('style');style.id='h3v4-ref-style';style.textContent=`.h3v4-ref{height:100%;box-sizing:border-box;overflow:auto;background:#171321;color:#eae0f6;border:1px solid #59446d;border-radius:8px;padding:10px;font:12px system-ui;display:flex;flex-direction:column;gap:7px}.h3v4-ref *{box-sizing:border-box}.h3v4-ref .bar{display:flex;align-items:center;gap:6px;flex-wrap:wrap}.h3v4-ref .card{border:1px solid #574467;background:#251b32;border-radius:6px;padding:8px;display:grid;gap:6px}.h3v4-ref .controls{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}.h3v4-ref label{display:flex;align-items:center;justify-content:space-between;gap:5px;min-width:0}.h3v4-ref input,.h3v4-ref select,.h3v4-ref button{font:inherit;color:inherit;background:#38294a;border:1px solid #6b5680;border-radius:4px;padding:5px;min-width:0}.h3v4-ref button{cursor:pointer}.h3v4-ref button:disabled{opacity:.45;cursor:default}.h3v4-ref select.file{width:100%}.h3v4-ref input[type=number]{width:75px}.h3v4-ref .meta{color:#cab3e3;font-size:11px}.h3v4-ref .err{color:#ffb5a7}.h3v4-ref h3{font-size:16px;margin:0}.h3v4-ref .list{display:flex;flex-direction:column;gap:6px}`;document.head.append(style);
  }
  for(const ev of ['pointerdown','keydown','wheel'])box.addEventListener(ev,e=>e.stopPropagation());
  let catalog=new Map(), visible=new Set([1]), loading=false, catalogLoaded=false, removed=false, serial=0;
  const header=el('div',undefined,'bar'), status=el('div','Reading server catalog…','meta'), list=el('div',undefined,'list');
  const button=(parent,label,fn)=>{const b=el('button',label);b.type='button';b.onclick=fn;parent.append(b);return b;};
  header.append(el('h3','RefMod Studio · v4'));
  const refreshButton=button(header,'↻ Refresh RefMods',()=>refresh());
  const addButton=button(header,'+ Add RefMod',()=>{const i=slots.find(i=>!visible.has(i));if(i){visible.add(i);saveSlots();render();}});
  box.append(header,status,list,el('div','Metadata labels are read from saved RefMods. Refresh scans the running server; it does not install or upload models.','meta'));
  const value=(key,i)=>w(key,i).value;
  const set=(key,i,v)=>{const a=w(key,i);a.value=v;a.callback?.(v);node.setDirtyCanvas?.(true,true);};
  function saveSlots(){node.properties??={};node.properties.h3v4_visible_slots=[...visible].sort((a,b)=>a-b);}
  function labeled(parent,label,input){const l=el('label');l.append(el('span',label),input);parent.append(l);}
  function select(opts,selected){const s=el('select');for(const [v,label] of opts){const o=el('option',label);o.value=v;s.append(o);}s.value=selected;return s;}
  function numeric(parent,i,key,label,min,max,step,disabled=false){const x=el('input');x.type='number';x.min=min;x.max=max;x.step=step;x.value=value(key,i);x.disabled=disabled;x.onchange=()=>{const n=Number(x.value);if(x.value!==''&&Number.isFinite(n)&&n>=min&&n<=max&&(step!==1||Number.isInteger(n)))set(key,i,n);else x.value=value(key,i);};labeled(parent,label,x);}
  function render(){
    if(removed)return;list.replaceChildren();addButton.disabled=visible.size===8;
    for(const i of [...visible].sort((a,b)=>a-b)){
      const current=String(value('mod',i)??'(none)');const meta=catalog.get(current);const card=el('div',undefined,'card');const top=el('div',undefined,'bar');
      top.append(el('strong',`RefMod ${i}`),el('span',current==='(none)'?'EMPTY':meta?`${meta.kind}${meta.bundle?' · '+meta.members+' refs':''}`:loading?'Checking…':'Type unavailable','meta'));
      button(top,'Remove',()=>{set('mod',i,'(none)');set('components',i,'All');set('strength',i,1);set('copies',i,1);set('visual_strength',i,1);set('audio_strength',i,1);visible.delete(i);if(!visible.size)visible.add(1);saveSlots();render();});card.append(top);
      const opts=[['(none)','(none)'],...[...catalog.values()].map(m=>[m.name,`${m.name} · ${m.kind}`])];
      const native=w('mod',i).options?.values; if(!catalogLoaded&&Array.isArray(native))for(const name of native)if(name!=='(none)'&&!opts.some(o=>o[0]===name))opts.push([name,name]);
      if(!opts.some(o=>o[0]===current))opts.push([current,`${current} · not in catalog`]);
      const file=select(opts,current);file.className='file';file.onchange=()=>{set('mod',i,file.value);render();};card.append(file);
      const controls=el('div',undefined,'controls');const part=select(['All','Visual','Audio'].map(x=>[x,x]),value('components',i));part.onchange=()=>{set('components',i,part.value);render();};labeled(controls,'Components',part);
      numeric(controls,i,'strength','Strength',0,1,.01);numeric(controls,i,'visual_strength','Visual strength',0,1,.01,!!meta&&!meta.visual||part.value==='Audio');numeric(controls,i,'audio_strength','Audio strength',0,1,.01,!!meta&&!meta.audio||part.value==='Visual');numeric(controls,i,'copies','Copies',1,10,1);
      if(meta&&((part.value==='Audio'&&!meta.audio)||(part.value==='Visual'&&!meta.visual)))card.append(el('div','Selected modality is absent in this file; this slot will contribute no references.','err'));
      card.append(controls);list.append(card);
    }
  }
  async function refresh(){
    const ticket=++serial;loading=true;refreshButton.disabled=true;status.className='meta';status.textContent='Refreshing server catalog…';
    try{const r=await api.fetchApi('/h3_selflift_unified_v4/refmods',{cache:'no-store'});if(!r.ok)throw Error(`HTTP ${r.status}`);const data=await r.json();if(!Array.isArray(data.files))throw Error('Invalid catalog');if(removed||ticket!==serial)return;
      catalog=new Map(data.files.map(m=>[m.name,m]));catalogLoaded=true;for(const i of slots){const a=w('mod',i);const names=['(none)',...catalog.keys()];const current=a.value;if(current&&!names.includes(current))names.push(current);a.options??={};a.options.values=names;}
      status.textContent=`${catalog.size} valid RefMods · ${data.files.filter(m=>m.visual).length} visual · ${data.files.filter(m=>m.audio).length} audio`;
    }catch(e){if(removed||ticket!==serial)return;status.className='err';status.textContent=`Refresh failed: ${e.message}. Existing selections preserved.`;}
    finally{if(!removed&&ticket===serial){loading=false;refreshButton.disabled=false;render();}}
  }
  // Preserve the original positional widget order and serialization, hiding only presentation.
  const dom=node.addDOMWidget('h3v4_refmod_studio','div',box,{serialize:false,getMinHeight:()=>340});dom.serialize=false;
  for(const a of fields){a.hidden=true;a.type='hidden';a.computeSize=()=>[0,-4];if(a.inputEl)a.inputEl.style.display='none';}
  node._h3v4RefRestore=()=>{const saved=node.properties?.h3v4_visible_slots;visible=new Set((Array.isArray(saved)?saved:[1]).filter(i=>slots.includes(i)));for(const i of slots)if(value('mod',i)&&value('mod',i)!=='(none)')visible.add(i);if(!visible.size)visible.add(1);saveSlots();render();};
  node._h3v4RefDispose=()=>{removed=true;serial++;};
  node._h3v4RefRestore();if(node.setSize&&node.size)node.setSize([Math.max(540,node.size[0]),Math.max(490,node.size[1])]);refresh();
}
app.registerExtension({name:'H3SelfLiftUnifiedV4.RefModStudio',async beforeRegisterNodeDef(nodeType,nodeData){if(nodeData.name!==CLASS)return;
  const created=nodeType.prototype.onNodeCreated;nodeType.prototype.onNodeCreated=function(...args){const r=created?.apply(this,args);setup(this);return r;};
  const configured=nodeType.prototype.onConfigure;nodeType.prototype.onConfigure=function(...args){const r=configured?.apply(this,args);this._h3v4RefRestore?.();return r;};
  const removed=nodeType.prototype.onRemoved;nodeType.prototype.onRemoved=function(...args){this._h3v4RefDispose?.();return removed?.apply(this,args);};
}});
