"""CPU integration tests using actual RefMod tensors; ComfyUI graph API is mocked."""
import importlib.util, sys, types, tempfile, json
from pathlib import Path
import torch
from safetensors.torch import save_file
root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as td:
    models = Path(td)/'models'; (models/'refmods'/'test').mkdir(parents=True)
    folder = types.ModuleType('folder_paths'); folder.models_dir=str(models); folder.folder_names_and_paths={}
    def add(name,path): folder.folder_names_and_paths.setdefault(name,[]).append(path) if path not in folder.folder_names_and_paths.get(name,[]) else None
    folder.add_model_folder_path=add; folder.get_folder_paths=lambda name: folder.folder_names_and_paths[name]; folder.get_filename_list=lambda name:[]
    sys.modules['folder_paths']=folder
    ex=types.ModuleType('comfy_execution'); ex.__path__=[]; sys.modules['comfy_execution']=ex
    val=types.ModuleType('comfy_execution.validation'); val.validate_node_input=lambda a,b: a==b or a in b.split(',');sys.modules[val.__name__]=val
    spec=importlib.util.spec_from_file_location('h3unified_test',root/'__init__.py',submodule_search_locations=[str(root)]); pkg=importlib.util.module_from_spec(spec);sys.modules[spec.name]=pkg;spec.loader.exec_module(pkg)
    m=pkg.NODE_CLASS_MAPPINGS; assert len(m)==6 and all(x.startswith('H3UnifiedV4') for x in m)
    for cls in m.values(): assert cls.INPUT_TYPES()
    meta={'_format_version':4,'name':'test','kind':'image','description':'test object','latent_t':1,'latent_h':4,'latent_w':4}
    tensor=torch.ones(1,24,1,4,4)
    save_file({'latent':tensor},str(models/'refmods/test/item.safetensors'),metadata={'refmod_meta':json.dumps(meta)})
    audio_meta={'_format_version':4,'name':'test audio','kind':'audio','latent_t':3}
    audio=torch.ones(1,32,2,3)
    save_file({'ref_0':tensor,'ref_1':audio},str(models/'refmods/test/bundle.safetensors'),metadata={'refmod_meta':json.dumps({'_format_version':5,'kind':'bundle','members':[meta,audio_meta]})})
    from h3unified_test.refmod_catalog import catalog
    found={x['name']:x for x in catalog()}
    assert found['test/item']['kind']=='IMAGE' and found['test/bundle']['kind']=='MULTIMODAL'
    save_file({'latent':audio},str(models/'refmods/test/new_audio.safetensors'),metadata={'refmod_meta':json.dumps(audio_meta)})
    found={x['name']:x for x in catalog()}; assert found['test/new_audio']['kind']=='AUDIO'
    (models/'refmods/test/new_audio.safetensors').unlink()
    assert 'test/new_audio' not in {x['name'] for x in catalog()}
    print('PASS: live catalog detects new and removed files, image/audio/multimodal labels')
    loader=m['H3UnifiedV4RefModsLoader'](); assert 'test/item' in loader.INPUT_TYPES()['required']['mod_1'][0]
    assert loader.load()[0]==[]
    mods,hint=loader.load(mod_1='test/item.safetensors',strength_1=.8,copies_1=2,max_total_tokens=8)
    assert len(mods)==2 and mods[0][1]==.8 and 'test object' in hint
    assert len(loader.load(mod_1='test/bundle',components_1='Audio')[0])==1
    try: loader.load(mod_1='test/item',copies_1=3,max_total_tokens=4)
    except ValueError: pass
    else: raise AssertionError('token budget not enforced')
    cond=[[torch.zeros(1),{'minimax_refs':[{'kind':'image'}]}]]
    result=m['H3UnifiedV4RefModApply']().apply(cond,mods)[0]; assert len(result[0][1]['minimax_refs'])==3 and len(cond[0][1]['minimax_refs'])==1
    assert m['H3UnifiedV4RefModApply']().apply(cond,[])[0] is cond
    print('PASS: actual safetensors read, v5 multimodal bundle, strength, copies, token limit, immutable conditioning')
    class Node:
        def __init__(self,id):self.id=id
        def out(self,i):return [self.id,i]
    class Builder:
        def __init__(self):self.graph={}
        def node(self,t,id,**kw):self.graph[id]={'class_type':t,'inputs':kw};return Node(id)
        def finalize(self):return self.graph
    graph=types.ModuleType('comfy_execution.graph_utils');graph.GraphBuilder=Builder;sys.modules[graph.__name__]=graph
    nodes=types.ModuleType('nodes');nodes.NODE_CLASS_MAPPINGS={**m,**{k:object for k in ['CodecOPSDRef2VAEncode','KSamplerSelect','BasicScheduler','ConditioningZeroOut','VAEDecode','VAEDecodeAudio']}};sys.modules['nodes']=nodes
    p=m['H3UnifiedV4Project'](); scene='2 | One\n2 | Two\n2 | Three'
    for mode, sel, expected in [('ALL SCENES',1,'scene_3_join'),('THROUGH SELECTED',2,'scene_2_join'),('SELECTED CLIP',2,'scene_2_video')]:
        x=p.build(['m',0],['c',0],['v',0],['a',0],scene,768,448,6,4,.4,1,201,'last_frame',22,0,'none',mods=['mods',0],run_mode=mode,selected_scene=sel)
        assert x['result'][0][0]==expected
        g=x['expand']; assert g['scene_1_selflift']['class_type']=='H3UnifiedV4Sampler' and g['scene_1_selflift']['inputs']['rho']==.6
        assert g['scene_1_mods']['class_type']=='H3UnifiedV4RefModApply' and g['scene_1_mods']['inputs']['mods']==['mods',0]
        assert g['scene_2_context']['class_type']=='H3UnifiedV4Tail' and g['scene_2_encode']['inputs']['ref_images.ref_image_0']==['scene_2_context',0]
        for item in g.values(): assert item['class_type'] in nodes.NODE_CLASS_MAPPINGS
    print('PASS: graph expansion, three render modes, unique IDs, context and 4+2 configuration')
    a=torch.zeros(24,8,8,3);b=torch.ones_like(a);au={'waveform':torch.ones(1,1,24000),'sample_rate':24000}
    v,s=m['H3UnifiedV4Join']().join(a,au,b,au,4);assert v.shape[0]==44 and s['waveform'].shape[-1]==44000
    assert m['H3UnifiedV4Tail']().extract(a,au,6)[1].shape[0]==6
    w=json.loads((root/'workflows/H3_SelfLift_Unified_v4.json').read_text()); byid={n['id']:n for n in w['nodes']}
    for lid,src,so,dst,di,t in w['links']:
        assert lid in byid[src]['outputs'][so]['links']; assert byid[dst]['inputs'][di]['link']==lid; assert byid[src]['outputs'][so]['type']==t==byid[dst]['inputs'][di]['type']
    assert all(n['type'] in m or not n['type'].startswith('H3UnifiedV4') for n in w['nodes'])
    print('PASS: AV join/tail and workflow link consistency')
