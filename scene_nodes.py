"""Independent ComfyUI scene coordinator; no monkey-patching of other extensions."""
import math
import json
import torch
import torch.nn.functional as F

FPS = 24
RUN_MODES = ['ALL SCENES', 'THROUGH SELECTED', 'SELECTED CLIP']
DEFAULT_SCENES = '[{"seconds": 5, "prompt": "A red paper sailboat drifts on a calm pond, soft morning light."},\n{"seconds": 5, "prompt": "Continue from the reference: the red paper sailboat glides past green reeds, same lighting and camera direction."}]'
DEFAULT_UPSCALER = 'minimax_h3_latent_upscaler_3d_conv_v1_fp16.safetensors'


def parse_scenes(text):
    """JSON array or one seconds | prompt entry per line."""
    text = text.strip()
    if text.startswith('['):
        items = json.loads(text)
    else:
        items = []
        for line in text.splitlines():
            if not line.strip():
                continue
            sec, sep, prompt = line.partition('|')
            if not sep:
                raise ValueError('Cada línea debe ser: segundos | prompt')
            items.append({'seconds': float(sec.strip()), 'prompt': prompt.strip()})
    if not isinstance(items, list) or not 1 <= len(items) <= 8:
        raise ValueError('Se requieren entre 1 y 8 escenas.')
    result = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('Cada escena debe ser un objeto con seconds y prompt.')
        seconds = float(item.get('seconds', 5))
        prompt = item['prompt']
        if not math.isfinite(seconds) or not 1 <= seconds <= 15:
            raise ValueError('Cada duración debe estar entre 1 y 15 segundos.')
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError('Cada escena necesita un prompt.')
        frames = max(5, round(seconds * FPS))
        frames += (5 - frames % 17) % 17
        result.append((frames, prompt.strip()))
    return result


def _wave(audio, rate, frames):
    """Align each audio stream to its video frame count; CPU float32 [1,C,S]."""
    w = audio['waveform'].detach().to(device='cpu', dtype=torch.float32)
    if w.ndim != 3 or w.shape[0] != 1 or w.shape[1] not in (1, 2):
        raise ValueError('Expected one mono/stereo AUDIO clip.')
    src = int(audio['sample_rate'])
    if src <= 0 or rate <= 0:
        raise ValueError('Invalid audio sample rate.')
    if src != rate and w.shape[-1]:
        try:
            from torchaudio.functional import resample
            w = resample(w, src, rate)
        except (ImportError, OSError):
            w = F.interpolate(w, size=max(1, round(w.shape[-1]*rate/src)), mode='linear', align_corners=False)
    length = round(frames * rate / FPS)
    w = w[..., :length]
    if w.shape[-1] < length:
        w = F.pad(w, (0, length - w.shape[-1]))
    return w


class H3SceneTail:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'images': ('IMAGE',), 'audio': ('AUDIO',), 'context_frames': ('INT', {'default': 22, 'min': 1, 'max': 124})}}
    RETURN_TYPES = ('IMAGE', 'IMAGE', 'AUDIO')
    RETURN_NAMES = ('last_frame', 'tail_video', 'tail_audio')
    FUNCTION = 'extract'
    CATEGORY = 'H3 SelfLift Unified/internal'

    def extract(self, images, audio, context_frames):
        if images.ndim != 4 or not len(images):
            raise ValueError('Expected non-empty IMAGE batch [frames,H,W,C].')
        n = min(len(images), context_frames)
        rate = int(audio['sample_rate'])
        w = _wave(audio, rate, len(images))
        start = round((len(images) - n) * rate / FPS)
        return (images[-1:].contiguous(), images[-n:].contiguous(), {'waveform': w[..., start:].contiguous(), 'sample_rate': rate})


class H3SceneJoin:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'previous_images': ('IMAGE',), 'previous_audio': ('AUDIO',), 'next_images': ('IMAGE',), 'next_audio': ('AUDIO',), 'overlap_frames': ('INT', {'default': 0, 'min': 0, 'max': 24})}}
    RETURN_TYPES = ('IMAGE', 'AUDIO')
    RETURN_NAMES = ('images', 'audio')
    FUNCTION = 'join'
    CATEGORY = 'H3 SelfLift Unified/internal'

    def join(self, previous_images, previous_audio, next_images, next_audio, overlap_frames):
        a = previous_images.detach().cpu()
        b = next_images.detach().cpu().to(dtype=a.dtype)
        if a.ndim != 4 or b.ndim != 4 or not len(a) or not len(b) or a.shape[1:] != b.shape[1:]:
            raise ValueError('Scenes must share a non-empty IMAGE shape and resolution.')
        n = min(overlap_frames, len(a)-1, len(b)-1)
        rate = int(previous_audio['sample_rate'])
        wa, wb = _wave(previous_audio, rate, len(a)), _wave(next_audio, rate, len(b))
        if wa.shape[1] != wb.shape[1]:
            wa = wa.expand(-1, 2, -1) if wa.shape[1] == 1 else wa
            wb = wb.expand(-1, 2, -1) if wb.shape[1] == 1 else wb
        if n:
            alpha = torch.linspace(0, 1, n+2, dtype=a.dtype)[1:-1].view(-1,1,1,1)
            images = torch.cat((a[:-n], a[-n:]*(1-alpha)+b[:n]*alpha, b[n:]), dim=0)
            k = min(round(n*rate/FPS), wa.shape[-1], wb.shape[-1])
            if k:
                fade = torch.linspace(0, 1, k+2)[1:-1]
                w = torch.cat((wa[..., :-k], wa[..., -k:]*(1-fade)+wb[..., :k]*fade, wb[..., k:]), dim=-1)
            else:
                w = torch.cat((wa, wb), dim=-1)
        else:
            images = torch.cat((a,b), dim=0)
            # Tiny fade to/from silence, preserving duration and avoiding clicks.
            k = min(round(rate*0.005), wa.shape[-1], wb.shape[-1])
            if k:
                wa, wb = wa.clone(), wb.clone()
                wa[..., -k:] *= torch.linspace(1,0,k)
                wb[..., :k] *= torch.linspace(0,1,k)
            w = torch.cat((wa, wb), dim=-1)
        audio = {'waveform': _wave({'waveform': w, 'sample_rate': rate}, rate, len(images)), 'sample_rate': rate}
        return (images, audio)


class H3SceneProject:
    @classmethod
    def INPUT_TYPES(cls):
        raw = {'rawLink': True}
        return {'required': {
            'model': ('MODEL', raw), 'clip': ('CLIP', raw), 'video_vae': ('VAE', raw), 'audio_vae': ('VAE', raw),
            'scenes': ('STRING', {'multiline': True, 'default': DEFAULT_SCENES}),
            'width': ('INT', {'default': 768, 'min': 256, 'max': 2048, 'step': 32}),
            'height': ('INT', {'default': 448, 'min': 256, 'max': 2048, 'step': 32}),
            'steps': ('INT', {'default': 6, 'min': 2, 'max': 50}),
            'transition_step': ('INT', {'default': 4, 'min': 1, 'max': 49}),
            'lowres_scale': ('FLOAT', {'default': 0.4, 'min': 0.25, 'max': 1., 'step': 0.05}),
            'cfg': ('FLOAT', {'default': 1., 'min': 0., 'max': 15., 'step': 0.1}),
            'seed': ('INT', {'default': 201, 'min': 0, 'max': 0xffffffffffffffff, 'control_after_generate': True}),
            'context_mode': (['last_frame', 'tail_video_audio', 'none'], {'default': 'last_frame'}),
            'context_frames': ('INT', {'default': 22, 'min': 5, 'max': 124, 'step': 1}),
            'overlap_frames': ('INT', {'default': 0, 'min': 0, 'max': 24}),
            'upscaler_model': ('STRING', {'default': DEFAULT_UPSCALER}),
        }, 'optional': {
            'mods': ('H3_REF_MODS', raw),
            'project_name': ('STRING', {'default': 'H3_SelfLift'}),
            'run_mode': (RUN_MODES, {'default': 'ALL SCENES'}),
            'selected_scene': ('INT', {'default': 1, 'min': 1, 'max': 8}),
            'reference_image_1': ('IMAGE', {'rawLink': True, 'tooltip': 'Optional visual reference for every scene.'}),
            'reference_image_2': ('IMAGE', {'rawLink': True, 'tooltip': 'Optional second visual reference for every scene.'}),
            'reference_image_3': ('IMAGE', {'rawLink': True, 'tooltip': 'Optional third visual reference for every scene.'}),
        }}
    RETURN_TYPES = ('IMAGE', 'AUDIO')
    RETURN_NAMES = ('film_images', 'film_audio')
    FUNCTION = 'build'
    CATEGORY = 'H3 SelfLift Unified'

    def build(self, model, clip, video_vae, audio_vae, scenes, width, height, steps, transition_step, lowres_scale, cfg, seed, context_mode, context_frames, overlap_frames, upscaler_model, mods=None, project_name='H3_SelfLift', run_mode='ALL SCENES', selected_scene=1, reference_image_1=None, reference_image_2=None, reference_image_3=None):
        from comfy_execution.graph_utils import GraphBuilder
        import nodes
        entries = parse_scenes(scenes)
        if run_mode not in RUN_MODES:
            raise ValueError('Unknown scene run mode.')
        if not 1 <= selected_scene <= len(entries):
            raise ValueError('Selected scene is outside the scene list.')
        if run_mode != 'ALL SCENES':
            entries = entries[:selected_scene]
        if width % 32 or height % 32:
            raise ValueError('Width and height must be multiples of 32.')
        if not 1 <= transition_step < steps:
            raise ValueError('transition_step must be smaller than steps.')
        # This baseline joins decoded images in RAM; bound the size of one film.
        effective = sum(f for f,_ in entries)  # conservative, before crossfades
        if effective*width*height > 450_000_000:
            raise ValueError('Film exceeds the prototype RAM budget. Reduce resolution, duration or number of scenes.')
        required = ['CodecOPSDRef2VAEncode','H3UnifiedV4Sampler','KSamplerSelect','BasicScheduler','ConditioningZeroOut','VAEDecode','VAEDecodeAudio']
        refmod_apply = 'H3UnifiedV4RefModApply' if mods is not None else None
        if refmod_apply:
            required.append(refmod_apply)
        missing = [name for name in required if name not in nodes.NODE_CLASS_MAPPINGS]
        if missing:
            raise RuntimeError('Missing ComfyUI nodes: ' + ', '.join(missing))
        g = GraphBuilder()
        sampler = g.node('KSamplerSelect', id='euler', sampler_name='euler')
        sigmas = g.node('BasicScheduler', id='schedule', model=model, scheduler='simple', steps=steps, denoise=1.0)
        # Keep raw graph links: disabled or unconnected optional inputs are omitted.
        external_refs = [ref for ref in (reference_image_1, reference_image_2, reference_image_3) if ref is not None]
        previous = None
        film = None
        for idx,(frames,prompt) in enumerate(entries):
            p = f'scene_{idx+1}'
            kw = dict(clip=clip, prompt=prompt, width=width, height=height, length=frames, vae=video_vae, audio_vae=audio_vae, codec_pruning='default', drop_rate=66, vlm_drop=True, picture_size='Adjusted (CodecOPSD)', video_size='Adjusted (CodecOPSD)', vlm_precision='bf16')
            # Retain the previous-frame reference as slot 0, then append external
            # references to contiguous slots without overwriting scene continuity.
            image_refs = []
            if previous is not None and context_mode != 'none':
                tail = g.node('H3UnifiedV4Tail', id=p+'_context', images=previous[0], audio=previous[1], context_frames=context_frames)
                if context_mode == 'last_frame':
                    image_refs.append(tail.out(0))
                else:
                    kw['ref_videos.ref_video_0'] = tail.out(1)
                    kw['ref_video_audios.ref_video_audio_0'] = tail.out(2)
            image_refs.extend(external_refs)
            for ref_idx, ref in enumerate(image_refs):
                kw[f'ref_images.ref_image_{ref_idx}'] = ref
            enc = g.node('CodecOPSDRef2VAEncode', id=p+'_encode', **kw)
            positive = enc.out(0)
            if mods is not None:
                apply = g.node(refmod_apply, id=p+'_mods', conditioning=positive, mods=mods, retention=1.0)
                positive = apply.out(0)
            neg = g.node('ConditioningZeroOut', id=p+'_negative', conditioning=positive)
            sample = g.node('H3UnifiedV4Sampler', id=p+'_selflift', model=model, positive=positive, negative=neg.out(0), vae=video_vae, latent_image=enc.out(1), sampler=sampler.out(0), sigmas=sigmas.out(0), seed=(seed+idx)%2**64, cfg=cfg, transition_step=transition_step, lowres_scale=lowres_scale, rho=0.6 if upscaler_model == 'none' else 0.0, w_min=1.0 if upscaler_model == 'none' else 0.5, w_max=1.0, upscaler_model=upscaler_model, highres_tiling=False, upscaler_unload=True)
            img = g.node('VAEDecode', id=p+'_video', samples=sample.out(0), vae=video_vae)
            audio = g.node('VAEDecodeAudio', id=p+'_audio', samples=sample.out(0), vae=audio_vae)
            previous = (img.out(0), audio.out(0))
            if film is None or run_mode == 'SELECTED CLIP':
                film = previous
            else:
                join = g.node('H3UnifiedV4Join', id=p+'_join', previous_images=film[0], previous_audio=film[1], next_images=previous[0], next_audio=previous[1], overlap_frames=overlap_frames)
                film = (join.out(0), join.out(1))
        return {'result': film, 'expand': g.finalize()}
