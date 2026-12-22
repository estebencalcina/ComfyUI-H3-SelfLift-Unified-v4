"""Metadata-only RefMod catalog; no tensor loading, upload or arbitrary path access."""
from .refmod_runtime.loader import _list_mod_names, _find_mod_path, read_refmod_meta, bundle_members

def catalog():
    result = []
    for name in _list_mod_names():
        try:
            meta = read_refmod_meta(_find_mod_path(name))
            if not isinstance(meta, dict):
                continue
            kinds = [m["kind"] for m in bundle_members(meta)] if meta.get("kind") == "bundle" else [meta.get("kind")]
            visual = any(k in ("image", "video") for k in kinds)
            audio = "audio" in kinds
            if not (visual or audio):
                continue
            kind = "MULTIMODAL" if visual and audio else "AUDIO" if audio else "VIDEO" if "video" in kinds else "IMAGE"
            result.append({"name": name, "kind": kind, "visual": visual, "audio": audio,
                           "members": len(kinds), "bundle": meta.get("kind") == "bundle"})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result

def register():
    from server import PromptServer
    from aiohttp import web
    import asyncio
    @PromptServer.instance.routes.get("/h3_selflift_unified_v4/refmods")
    async def get_catalog(request):
        return web.json_response({"files": await asyncio.to_thread(catalog)}, headers={"Cache-Control": "no-store"})
