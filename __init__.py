from .scene_nodes import H3SceneProject, H3SceneTail, H3SceneJoin
from .refmod_runtime.loader import H3UnifiedV4RefModsLoader, H3UnifiedV4RefModApply
from .sampler import H3UnifiedV4Sampler
NODE_CLASS_MAPPINGS = {
    'H3UnifiedV4Project': H3SceneProject,
    'H3UnifiedV4RefModsLoader': H3UnifiedV4RefModsLoader,
    'H3UnifiedV4RefModApply': H3UnifiedV4RefModApply,
    'H3UnifiedV4Sampler': H3UnifiedV4Sampler,
    'H3UnifiedV4Tail': H3SceneTail,
    'H3UnifiedV4Join': H3SceneJoin,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    'H3UnifiedV4Project': 'H3 Unified v4 · Project & Scenes',
    'H3UnifiedV4RefModsLoader': 'H3 Unified v4 · RefMod Studio (8 slots)',
    'H3UnifiedV4RefModApply': 'H3 Unified v4 · Apply RefMods',
    'H3UnifiedV4Sampler': 'H3 Unified v4 · SelfLift Sampler',
    'H3UnifiedV4Tail': 'H3 Unified v4 · Previous Context',
    'H3UnifiedV4Join': 'H3 Unified v4 · Join AV',
}
WEB_DIRECTORY = './web'
print('[H3 SelfLift Unified v4] 6 unique nodes registered; RefMods and SelfLift bundled')

# ComfyUI normally has an active server before custom-node discovery.
try:
    from server import PromptServer
except ImportError:
    PromptServer = None
if PromptServer is not None and getattr(PromptServer, "instance", None) is not None:
    from .refmod_catalog import register
    register()
