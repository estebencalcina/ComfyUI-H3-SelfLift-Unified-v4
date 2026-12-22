import { app } from "../../scripts/app.js";

const CLASS = "H3UnifiedV4Project";
const MAX = 8;
const make = (tag, cls, text) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
};
const get = (node, name) => node.widgets?.find(w => w.name === name);
function hide(w) {
    if (!w) return;
    w.type = "hidden";
    w.hidden = true;
    w.computeSize = () => [0, -4];
    if (w.inputEl) w.inputEl.style.display = "none";
}
function set(w, v) { if (w) { w.value = v; w.callback?.(v); } }
function parse(raw) {
    const text = String(raw ?? "").trim();
    const data = text.startsWith("[") ? JSON.parse(text) : text.split(/\r?\n/).filter(x => x.trim()).map(line => {
        const i = line.indexOf("|");
        if (i < 0) throw Error("Expected seconds | prompt");
        return { seconds: Number(line.slice(0, i).trim()), prompt: line.slice(i + 1).trim() };
    });
    if (!Array.isArray(data) || !data.length || data.length > MAX) throw Error("Expected 1–8 scenes");
    return data.map((s, i) => {
        if (!s || typeof s.prompt !== "string") throw Error(`Invalid scene ${i + 1}`);
        const seconds = Number(s.seconds ?? 5);
        if (!Number.isFinite(seconds) || seconds < 1 || seconds > 15) throw Error(`Invalid duration in scene ${i + 1}`);
        return { name: String(s.name || `Scene ${i + 1}`), seconds, prompt: s.prompt };
    });
}
const frames = s => { const n = Math.max(5, Math.round(s * 24)); return n + ((5 - n % 17 + 17) % 17); };
function installStyle() {
    if (document.getElementById("h3unified-v4-studio-style")) return;
    const css = make("style"); css.id = "h3unified-v4-studio-style";
    css.textContent = `
.h3unified-v4-studio{box-sizing:border-box;height:100%;overflow:auto;background:#10191c;border:1px solid #345654;border-radius:10px;color:#e5efed;font:13px system-ui,sans-serif;padding:12px;display:flex;flex-direction:column;gap:9px;}
.h3unified-v4-studio *{box-sizing:border-box}.h3unified-v4-studio .sl-row{display:flex;gap:6px;align-items:center;flex-wrap:wrap}.h3unified-v4-studio .sl-top{justify-content:space-between;border-bottom:1px solid #314745;padding-bottom:9px}.h3unified-v4-studio .sl-heading{font-size:18px;font-weight:750;letter-spacing:.2px}.h3unified-v4-studio .sl-sub{font-size:11px;color:#a0b9b5}.h3unified-v4-studio .sl-status{font-size:12px;color:#b0cdc7;line-height:1.4}.h3unified-v4-studio button,.h3unified-v4-studio input,.h3unified-v4-studio textarea{font:inherit;color:#e6f0ed;background:#19282b;border:1px solid #395350;border-radius:6px;padding:7px;min-width:0;}.h3unified-v4-studio button{cursor:pointer;font-weight:600;white-space:nowrap}.h3unified-v4-studio button:hover{border-color:#78b7a9;background:#233a39}.h3unified-v4-studio button:disabled{opacity:.35;cursor:default}.h3unified-v4-studio .sl-primary{background:#245e51;border-color:#468f7c}.h3unified-v4-studio .sl-grid{display:grid;grid-template-columns: minmax(130px, 1fr) minmax(200px, 2fr);gap:10px;min-height:205px;flex:1}.h3unified-v4-studio .sl-list{overflow:auto;display:flex;flex-direction:column;gap:5px;max-height:340px}.h3unified-v4-studio .sl-card{display:block;text-align:left;white-space:normal;width:100%;padding:9px;overflow-wrap:anywhere}.h3unified-v4-studio .sl-card.selected{background:#20483f;border-color:#65b19b;box-shadow:inset 3px 0 #65b19b}.h3unified-v4-studio .sl-card span{display:block;color:#aac3bd;font-size:11px;font-weight:400;margin-top:3px}.h3unified-v4-studio .sl-edit{display:flex;flex-direction:column;gap:6px;min-width:0}.h3unified-v4-studio .sl-name{width:100%;}.h3unified-v4-studio .sl-seconds{width:76px}.h3unified-v4-studio textarea{width:100%;min-height:180px;flex:1;resize:vertical;line-height:1.45}.h3unified-v4-studio .sl-error{color:#ffc2a1;white-space:pre-wrap}.h3unified-v4-studio .sl-footer{border-top:1px solid #314745;padding-top:7px;line-height:1.4;font-size:11px;color:#a8bcb8}
`;
    document.head.append(css);
}
function setup(node) {
    if (node._slRestore) return;
    const raw = get(node, "scenes"), selectedW = get(node, "selected_scene"), modeW = get(node, "run_mode");
    if (!raw || !selectedW || !modeW || typeof node.addDOMWidget !== "function") return; // keep native widgets on older frontends
    installStyle(); hide(raw); hide(selectedW);
    const box = make("div", "h3unified-v4-studio");
    for (const ev of ["pointerdown", "keydown", "wheel"]) box.addEventListener(ev, e => e.stopPropagation());
    const top = make("div", "sl-row sl-top"), brand = make("div");
    brand.append(make("div", "sl-heading", "Scene Studio · Unified"), make("div", "sl-sub", "PROJECT & SCENES  /  H3 REF2VA"));
    const count = make("div", "sl-status"); top.append(brand, count); box.append(top);
    const tools = make("div", "sl-row"); box.append(tools);
    const button = (parent, label, fn, cls) => { const b = make("button", cls, label); b.type = "button"; b.onclick = fn; parent.append(b); return b; };
    let story = [], selected = 0, problem = "";
    const add = button(tools, "+ Add scene", () => { if (story.length < MAX) { story.push({name:`Scene ${story.length + 1}`,seconds:5,prompt:""}); selected = story.length - 1; commit(); render(); } }, "sl-primary");
    const dup = button(tools, "Duplicate", () => { if (story.length < MAX && story[selected]) {story.splice(selected + 1, 0, {...story[selected], name:story[selected].name + " copy"}); selected++; commit(); render();} });
    const move = d => { const i = selected + d; if (i >= 0 && i < story.length) { [story[i], story[selected]] = [story[selected], story[i]]; selected = i; commit(); render(); } };
    const up = button(tools, "↑", () => move(-1)), down = button(tools, "↓", () => move(1));
    const del = button(tools, "Delete", () => {if (story.length > 1) {story.splice(selected,1); selected=Math.min(selected,story.length-1); commit(); render();}});
    const grid = make("div", "sl-grid"), list = make("div", "sl-list"), edit = make("div", "sl-edit");
    grid.append(list,edit); box.append(grid);
    const status = make("div", "sl-status"); box.append(status);
    const actions = make("div", "sl-row"); box.append(actions);
    const choose = mode => {set(modeW,mode); commit(); updateStatus();};
    button(actions,"All scenes",()=>choose("ALL SCENES"),"sl-primary");
    button(actions,"Through selected",()=>choose("THROUGH SELECTED"));
    button(actions,"Selected clip",()=>choose("SELECTED CLIP"));
    box.append(make("div", "sl-footer", "Choose a mode, then press ComfyUI Run. Earlier scenes supply reference context; disk resume/history is not implemented. The editor is saved with the workflow."));
    function updateStatus() {
        const overlap = Math.max(0, Number(get(node,"overlap_frames")?.value || 0));
        const used = modeW.value === "ALL SCENES" ? story : story.slice(0, selected+1);
        let total = used.reduce((n,s,i) => n + frames(s.seconds) - (i ? Math.min(overlap,frames(s.seconds)-1,frames(used[i-1].seconds)-1) : 0),0);
        if (modeW.value === "SELECTED CLIP" && story[selected]) total = frames(story[selected].seconds);
        count.textContent = `${story.length}/${MAX} scenes`;
        status.textContent = problem || `${modeW.value} · ${total}F / ${(total/24).toFixed(2)} s at 24 fps${story.some(s=>!s.prompt.trim()) ? " · Fill empty prompts before rendering" : ""}`;
        status.className = problem ? "sl-error" : "sl-status";
    }
    function commit() {
        if (problem) return;
        set(raw,JSON.stringify(story)); set(selectedW,selected+1);
        node.setDirtyCanvas?.(true,true); updateStatus();
    }
    function render() {
        list.replaceChildren(); edit.replaceChildren();
        for (const [i,s] of story.entries()) {
            const b=button(list,`${i+1}. ${s.name}`,()=>{selected=i;commit();render();},`sl-card${i===selected?" selected":""}`);
            b.append(make("span", "", `${s.seconds}s requested · ${frames(s.seconds)}F`));
        }
        add.disabled=!!problem||story.length>=MAX; dup.disabled=add.disabled||!story.length;
        up.disabled=selected===0||!!problem; down.disabled=selected>=story.length-1||!!problem;
        del.disabled=story.length<=1||!!problem;
        if (problem) {
            const recover = make("textarea"); recover.value=String(raw.value??""); edit.append(make("div","sl-error",problem),recover);
            button(edit,"Restore edited data",()=>{set(raw,recover.value);node._slRestore();}); updateStatus(); return;
        }
        const s=story[selected]; if (!s) {updateStatus();return;}
        const name=make("input","sl-name"); name.type="text"; name.value=s.name; name.placeholder="Scene name";
        name.oninput=()=>{s.name=name.value;commit();const b=list.children[selected];if(b)b.firstChild.textContent=`${selected+1}. ${s.name}`;};
        const row=make("div","sl-row"); const sec=make("input","sl-seconds"); sec.type="number";sec.min="1";sec.max="15";sec.step="0.1";sec.value=String(s.seconds);
        const duration=make("span","sl-sub",`${frames(s.seconds)} frames`);
        sec.onchange=()=>{const v=Number(sec.value);if(Number.isFinite(v)&&v>=1&&v<=15)s.seconds=v;commit();render();};
        row.append(make("span","","Duration (s)"),sec,duration);
        const prompt=make("textarea"); prompt.placeholder="Prompt for this scene…";prompt.value=s.prompt;prompt.oninput=()=>{s.prompt=prompt.value;commit();};
        edit.append(make("div","sl-sub",`EDIT SCENE ${selected+1}`),name,row,make("div","sl-sub","PROMPT"),prompt);
        updateStatus();
    }
    node._slRestore=()=>{try {story=parse(raw.value);selected=Math.max(0,Math.min(story.length-1,Number(selectedW.value||1)-1));problem="";}catch(e){story=[];selected=0;problem=String(e.message||e);}render();};
    const dom=node.addDOMWidget("selflift_scene_studio","div",box,{serialize:false,getMinHeight:()=>415});dom.serialize=false;
    node._slFit=()=>{if(node.setSize&&node.size)node.setSize([Math.max(node.size[0],800),Math.max(node.size[1],1000)]);};
    for(const name of ["run_mode","overlap_frames"]){const w=get(node,name);if(w){const old=w.callback;w.callback=function(...args){const r=old?.apply(this,args);updateStatus();return r;};}}
    node._slRestore();node._slFit();
}
app.registerExtension({name:"H3SelfLiftUnifiedV4.SceneStudio",async beforeRegisterNodeDef(nodeType,nodeData){
    if(nodeData.name!==CLASS)return;
    const created=nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated=function(...args){const r=created?.apply(this,args);setup(this);return r;};
    const configured=nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure=function(...args){const r=configured?.apply(this,args);this._slRestore?.();this._slFit?.();return r;};
}});
