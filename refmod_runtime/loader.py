"""Read-only loader/apply subset of LongForge RefMod runtime (MIT). See notices."""
from __future__ import annotations
import os, ntpath, math, random
from typing import Dict, List
import folder_paths
from .core import H3RefMod, read_refmod_meta, curve_strengths
from .bundle import load_bundle, members as bundle_members
from comfy_execution.validation import validate_node_input
_PACK_DIR = os.path.dirname(os.path.abspath(__file__))
LEGACY_MODS_DIR = os.path.join(_PACK_DIR, 'mods')
_MOD_CACHE = {}
_MOD_CACHE_STAMPS = {}
_MOD_CACHE_BYTES = 256*1024*1024
_MOD_CACHE_MAX = 24
_MOD_LIST_CACHE_KEY = None
_MOD_LIST_CACHE_VAL = None
_MOD_SKIP_DIRS = {'graph_presets', '.git', '__pycache__'}
RETENTION = {'fully_preserved':1.0,'partially_preserved':0.7,'attribute_transfer':0.4,'weak_reference':0.15}
folder_paths.add_model_folder_path('refmods', os.path.join(folder_paths.models_dir,'refmods'))
def _mod_search_dirs() -> List[str]:
    dirs = list(folder_paths.get_folder_paths("refmods"))
    for d in (os.path.join(folder_paths.models_dir, "refmods"), os.path.join(folder_paths.models_dir, "mods"),
              os.path.join(os.path.dirname(_PACK_DIR), "models", "mods"), LEGACY_MODS_DIR,
              os.path.join(folder_paths.models_dir, "audio_refmods")):
        if d not in dirs and os.path.isdir(d):
            dirs.append(d)
    return dirs

def _list_mod_names() -> List[str]:
    """Available RefMod names across the search dirs (for the loader dropdown).

    Only entries with valid RefMod metadata (embedded in the safetensors header
    or a legacy sidecar .json) are listed, so other mod formats in
    models/mods/ (e.g. LTXMod files) don't show up.

    Called by INPUT_TYPES/VALIDATE_INPUTS on every prompt validation, so the
    result is cached until any mod file appears/disappears/changes (checked
    via cheap os.stat, not by re-reading every safetensors header).
    """
    global _MOD_LIST_CACHE_KEY, _MOD_LIST_CACHE_VAL
    dirs = _mod_search_dirs()
    sig, candidates = [], []
    for d in dirs:
        for root, subdirs, files in os.walk(d):
            subdirs[:] = sorted(s for s in subdirs if s not in _MOD_SKIP_DIRS)
            for fn in sorted(files):
                if not fn.endswith(".safetensors"):
                    continue
                path = os.path.join(root, fn)
                stem = path[:-len(".safetensors")]
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                sidecar = None
                try:
                    js = os.stat(stem + ".json")
                    sidecar = (js.st_size, js.st_mtime_ns)
                except OSError:
                    pass
                sig.append((path, st.st_size, st.st_mtime_ns, sidecar))
                name = os.path.relpath(stem, d).replace("\\", "/")
                candidates.append((name, stem))
    key = (tuple(dirs), tuple(sig))
    if key == _MOD_LIST_CACHE_KEY:
        return _MOD_LIST_CACHE_VAL
    names = set()
    seen = set()
    for name, stem in candidates:
        if name in seen:
            continue
        seen.add(name)  # match _find_mod_path's first-search-directory priority
        meta = read_refmod_meta(stem)
        if isinstance(meta, dict) and meta.get("kind") == "bundle":
            try:
                bundle_members(meta)
            except ValueError:
                continue
        if isinstance(meta, dict) and meta.get("kind") in ("image", "video", "audio", "bundle"):
            names.add(name)
    _MOD_LIST_CACHE_KEY, _MOD_LIST_CACHE_VAL = key, sorted(names)
    return _MOD_LIST_CACHE_VAL

def _normalize_mod_name(name) -> str:
    if name is None:
        return ""
    name = str(name).replace("\\", "/")
    if name.lower().endswith(".safetensors"):
        name = name[:-len(".safetensors")]
    return "" if name in ("", "None", "(none)") else name

def _find_mod_path(name: str) -> str:
    name = _normalize_mod_name(name)
    if (not name or ntpath.splitdrive(name)[0] or name.startswith("/")
            or ".." in name.split("/")
            or any(part in _MOD_SKIP_DIRS for part in name.split("/"))):
        raise ValueError(f"RefMod '{name}': expected a relative mod name under models/refmods/.")
    dirs = _mod_search_dirs()
    for d in dirs:
        p = os.path.join(d, name)
        root = os.path.realpath(d)
        target = os.path.realpath(p + ".safetensors")
        try:
            contained = os.path.commonpath((root, target)) == root
        except ValueError:  # a symlink can point to another Windows drive
            contained = False
        if not contained:
            continue
        if os.path.isfile(p + ".safetensors"):
            return os.path.abspath(p)
    raise FileNotFoundError(
        f"RefMod '{name}' not found. Searched:\n" +
        "\n".join(f"  - {d}/{name}.safetensors" for d in dirs))

def _file_stamp(path):
    stamps = []
    for ext in (".safetensors", ".json"):
        try:
            st = os.stat(path + ext)
            stamps.append((st.st_size, st.st_mtime_ns, st.st_ctime_ns))
        except FileNotFoundError:
            stamps.append(None)
    return (os.path.normcase(os.path.abspath(path)), *stamps)

def _cache_mod(path, mod):
    key = os.path.normcase(os.path.abspath(path))
    _MOD_CACHE[key] = mod
    _MOD_CACHE_STAMPS[key] = _file_stamp(path)
    while _MOD_CACHE and (len(_MOD_CACHE) > _MOD_CACHE_MAX or
            sum(m.latent.numel() * m.latent.element_size() for m in _MOD_CACHE.values()) > _MOD_CACHE_BYTES):
        evicted = next(iter(_MOD_CACHE))
        _MOD_CACHE.pop(evicted)
        _MOD_CACHE_STAMPS.pop(evicted, None)

def _load_mod(name: str) -> H3RefMod:
    path = _find_mod_path(name)
    key = os.path.normcase(path)
    if key in _MOD_CACHE and _MOD_CACHE_STAMPS.get(key) == _file_stamp(path):
        return _MOD_CACHE[key]
    _MOD_CACHE.pop(key, None)
    _MOD_CACHE_STAMPS.pop(key, None)
    mod = H3RefMod.load(path, device="cpu")
    _cache_mod(path, mod)
    return mod

def _mods_changed(kwargs):
    stamps = []
    for field, value in sorted(kwargs.items()):
        if not field.startswith("mod_"):
            continue
        if value is None:
            return float("nan")
        name = _normalize_mod_name(value)
        if name:
            try:
                stamps.append(_file_stamp(_find_mod_path(name)))
            except (FileNotFoundError, ValueError):
                stamps.append((name, "missing"))
    return tuple(stamps)

def _check_token_budget(mods, budget):
    if isinstance(budget, bool) or not isinstance(budget, (int, float)) or not math.isfinite(budget) or int(budget) != budget:
        raise ValueError("Token budget must be a finite integer.")
    total = sum(mod.token_count for mod, strength in mods if strength > 0)
    if budget < 0:
        raise ValueError("Token budget cannot be negative.")
    if budget and total > budget:
        raise ValueError(f"RefMods require {total} tokens after copies; budget is {budget}. Reduce copies or selected mods.")
    return total

def _number_error(field, value, kind, options):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return f"RefMod input '{field}': expected a finite {kind}."
    if kind == "INT" and int(value) != value:
        return f"RefMod input '{field}': expected an integer."
    if value < options["min"] or value > options["max"]:
        return f"RefMod input '{field}': expected {options['min']}..{options['max']}, got {value}."
    return None

def _check_loader_numbers(required, kwargs):
    for field, (kind, options) in required.items():
        if kind in ("INT", "FLOAT") and field in kwargs:
            error = _number_error(field, kwargs[field], kind, options)
            if error:
                raise ValueError(error)

def _validate_mod_inputs(required, input_types, kwargs):
    linked = input_types or {}
    for field, (expected, _options) in required.items():
        is_mod = isinstance(expected, list) and field.startswith("mod_")
        if field in linked:
            received = linked[field]
            if isinstance(received, list):
                received = "COMBO"
            allowed = "STRING,COMBO" if isinstance(expected, list) else expected
            if not validate_node_input(received, allowed):
                return f"RefMod input '{field}': expected {allowed}, got {received}."
            continue  # upstream values are resolved at execution, not queue time
        if expected in ("INT", "FLOAT") and field in kwargs and kwargs[field] is not None:
            error = _number_error(field, kwargs[field], expected, _options)
            if error:
                return error
        if isinstance(expected, list) and not is_mod and kwargs.get(field) is not None:
            if kwargs[field] not in expected:
                return f"RefMod input '{field}': invalid selection."
        if is_mod:
            name = _normalize_mod_name(kwargs.get(field))
            if name and name not in expected:
                return (f"RefMod input '{field}': '{name}' not found in models/refmods/ "
                        "or legacy mods/ folders. Run Create H3 RefMod first.")
    return True

def _info_lines(mod: H3RefMod) -> List[str]:
    opt = mod.optimize_steps
    if mod.mode == "encode":
        opt = f"n/a ({mod.optimize_steps} — encode mode stores the actual encode)"
    return [
        "=" * 52,
        f"  MiniMax H3 RefMod: {mod.name}",
        f"  {'concept_type':<18} {mod.concept_type}",
        f"  {'mode':<18} {mod.mode}",
        f"  {'kind':<18} {mod.kind}",
        f"  {'latent':<18} {tuple(mod.latent.shape)}",
        f"  {'tokens injected':<18} {mod.token_count}",
        f"  {'source':<18} {mod.source} ({mod.source_shape})",
        f"  {'pool':<18} {mod.pool}",
        f"  {'identity':<18} {opt}",
        f"  {'tags':<18} {', '.join(mod.tags) if mod.tags else '-'}",
        f"  {'description':<18} {mod.description or '-'}",
        "=" * 52,
    ]

def _ref_blocks(mods, retention, curve=None, seed=-1, scramble_mode="legacy_subset", scramble_keep=1, max_total_tokens=0) -> List[Dict]:
    """Ref blocks for a loader bundle, scaled by row strength x retention.

    ``retention`` is a master strength multiplier: a float 0-1 (1.0 =
    fully_preserved, 0.7 = partially_preserved, 0.4 = attribute_transfer,
    0.15 = weak_reference), or one of those preset names for legacy
    workflows saved with the old combo widget.

    ``curve`` (optional) is a per-frame strength spec — a ``(direction,
    shape, value)`` tuple, a legacy preset name, per-frame values, control
    points (see ``core.curve_strengths``) — applied on top of the row
    strength.  A flat/no curve keeps today's behavior.

    ``seed`` (default -1 = off) enables ref scrambling: with 2+ refs in the
    bundle, the order is shuffled and a random subset kept, so a different
    ref leads each run instead of the same one always "popping".  Same seed
    -> same scramble; connect/randomize the seed for per-run variation.
    """
    if isinstance(retention, str):
        factor = RETENTION.get(retention, 1.0)
    else:
        from ..refmod_controls import unit
        factor = unit(retention, 'Retention')
    if isinstance(curve, tuple) and len(curve) == 3 and isinstance(curve[0], str):
        from ..refmod_controls import unit
        unit(curve[2], 'Curve value')
    items = list(mods)
    if int(seed) >= 0 and len(items) > 1:
        rng = random.Random(int(seed))
        rng.shuffle(items)
        if scramble_mode == "legacy_subset":
            keep = rng.randint(max(1, len(items) // 2), len(items))
            items = items[:keep]
        elif scramble_mode == "subset":
            items = items[:max(1, int(scramble_keep))]
        elif scramble_mode != "shuffle":
            raise ValueError("Unknown scramble mode.")
        print(f"[H3UnifiedV4RefModApply] scramble seed={int(seed)}: "
              f"{len(mods)} refs -> kept {len(items)} (order shuffled)")
    _check_token_budget(items, max_total_tokens)
    blocks = []
    notes = []
    summaries = []  # (name, effective average multiplier)
    for mod, strength in items:
        eff = min(1.0, max(0.0, strength * factor))
        used_curve = curve
        if (mod.latent_t <= 1 and isinstance(curve, tuple) and len(curve) == 3
                and isinstance(curve[0], str) and str(curve[0]) != "constant"):
            # curve directions run across a mod's own ref frames, which is
            # meaningless on single-frame mods — previously this silently
            # no-op'ed and identity mods always injected at full strength.
            # Now: treat curve_value as a plain strength cap instead.
            cap = max(0.0, min(1.0, float(curve[2])))
            if cap < eff:
                notes.append(
                    f"'{mod.name}' has 1 latent frame: direction "
                    f"'{curve[0]}' has no effect; using curve_value "
                    f"{cap:.2f} as its strength cap instead")
                eff = min(eff, cap)
            used_curve = None
        block = mod.ref_block(eff, curve=used_curve)
        if block is not None:
            # marker the step-curve wrapper uses to tell this ref apart from
            # native ref2va refs (original input video, keyframes, ...) so it
            # only ever re-mixes what the Apply node injected
            block["longforge_refmod"] = True
            blocks.append(block)
        avg = eff
        if used_curve is not None:
            strengths = curve_strengths(used_curve, mod.latent_t)
            if strengths:
                avg = eff * (sum(strengths) / len(strengths))
        summaries.append((mod.name, avg))
    for line in notes:
        print(f"[H3UnifiedV4RefModApply] note: {line}")
    if summaries and any(s < 0.999 for _n, s in summaries):
        detail = ", ".join(f"{n}@{s:.2f}" for n, s in summaries)
        weak = min(s for _n, s in summaries) < 0.3
        print(f"[H3UnifiedV4RefModApply] effective ref strength (row x retention"
              f"{' x curve-mean' if curve is not None else ''}): {detail}"
              + ("  <- below 0.30, expect a weak insertion" if weak else ""))
    return blocks

def _prompt_hint(loads) -> str:
    """Merge loaded mods' concept_type + description into one prompt-ready string.

    e.g. "identity: ginger woman, tattooed neck, black lipstick; pose_motion:
    slow twirl into camera, hair whipping". Concat this onto your positive
    prompt (a string-concat node ahead of CLIP Text Encode) instead of
    retyping each mod's description by hand. Mods with no description are
    skipped — a bare concept_type with nothing to say isn't a useful clue.
    """
    parts = []
    for mod, _strength in loads:
        if mod.description:
            parts.append(f"{mod.concept_type}: {mod.description}")
    return "; ".join(parts)

def _component_inputs(slots):
    options = {}
    for i in range(1, slots + 1):
        options[f"components_{i}"] = (["All", "Visual", "Audio"], {"default": "All",
            "tooltip": "Select the modalities to load from this slot. Excluded tensors are not loaded. Also applies to standalone RefMods."})
        for kind in ("visual", "audio"):
            options[f"{kind}_strength_{i}"] = ("FLOAT", {"default": 1.0, "min": 0.0, "max": 1.0,
                "step": 0.01, "tooltip": "Multiplies the slot strength for this modality. 0 skips loading it."})
    return options

def _load_components(name, slot, kwargs):
    selection = kwargs.get(f"components_{slot}", "All")
    if selection not in ("All", "Visual", "Audio"):
        raise ValueError("Components must be All, Visual or Audio.")
    weights = {kind: float(kwargs.get(f"{kind}_strength_{slot}", 1.0)) for kind in ("visual", "audio")}
    path = _find_mod_path(name)
    meta = read_refmod_meta(path)
    if not isinstance(meta, dict):
        raise ValueError(f"'{name}' has no valid RefMod metadata.")
    if meta.get("kind") == "bundle":
        return load_bundle(path, selection, weights["visual"], weights["audio"])
    kind = "audio" if meta.get("kind") == "audio" else "visual"
    if weights[kind] <= 0 or (selection != "All" and selection.lower() != kind):
        return []
    return [(_load_mod(name), weights[kind])]

class H3UnifiedV4RefModsLoader:
    """Load 1-8 RefMods in one node, each with its own typed strength."""

    MAX_SLOTS = 8
    NONE = "(none)"

    @classmethod
    def INPUT_TYPES(cls):
        names = [cls.NONE] + _list_mod_names()
        required = {
            "show_info": ("BOOLEAN", {"default": False,
                "tooltip": "Print full details (tokens, layout, source, pool) of every loaded mod to the console."}),
        }
        for i in range(1, cls.MAX_SLOTS + 1):
            required[f"mod_{i}"] = (names, {"tooltip": f"RefMod {i} to load, or {cls.NONE}."})
            required[f"strength_{i}"] = ("FLOAT", {"default": 1.0, "min": 0.0, "max": 1.0,
                "step": 0.01, "display": "number",
                "tooltip": "How strongly this mod's reference is preserved. 1.0 = full ref (official "
                           "behavior). Lower values mix the ref with a blurred copy of itself. "
                           "This changes latent detail; identity strength and visual quality are "
                           "not guaranteed. 0 skips the mod entirely."})
            required[f"copies_{i}"] = ("INT", {"default": 1, "min": 1, "max": 10, "step": 1,
                "display": "number",
                "tooltip": "How many copies of this mod to inject (1 = normal, 2+ = the same ref "
                           "repeated — the manual row-duplication trick as a knob, up to 10x). More "
                           "copies can change reference influence, but each copy costs its full "
                           "token count in every DiT block, increasing compute and memory use. "
                           "Compare a small number of copies on your model; stronger identity is not guaranteed."})
        # Keep every slot's real widgets together and visible even without JS.
        components = _component_inputs(cls.MAX_SLOTS)
        ordered = {"show_info": required["show_info"]}
        for i in range(1, cls.MAX_SLOTS + 1):
            for key in (f"mod_{i}", f"strength_{i}", f"copies_{i}"):
                ordered[key] = required[key]
            for key in (f"components_{i}", f"visual_strength_{i}", f"audio_strength_{i}"):
                ordered[key] = components[key]
        ordered["max_total_tokens"] = ("INT", {"default": 32768, "min": 0, "max": 1048576,
            "tooltip": "0 disables the budget. Positive values limit selected components after copies."})
        return {"required": ordered, "optional": {}}

    RETURN_TYPES = ("H3_REF_MODS", "STRING")
    RETURN_NAMES = ("mods", "prompt_hint")
    FUNCTION = "load"
    CATEGORY = "H3 SelfLift Unified"

    @classmethod
    def VALIDATE_INPUTS(cls, input_types=None, **kwargs):
        schema = cls.INPUT_TYPES()
        return _validate_mod_inputs({**schema["required"], **schema.get("optional", {})}, input_types, kwargs)

    @classmethod
    def IS_CHANGED(cls, show_info=False, **kwargs):
        return _mods_changed(kwargs)

    def load(self, show_info=False, max_total_tokens=32768, **kwargs):
        schema = self.INPUT_TYPES()
        _check_loader_numbers({**schema["required"], **schema["optional"]}, kwargs)
        rows = []  # (mod, strength, copies)
        for i in range(1, self.MAX_SLOTS + 1):
            name = _normalize_mod_name(kwargs.get(f"mod_{i}"))
            strength = float(kwargs.get(f"strength_{i}", 1.0))
            if not name or strength <= 0.0:
                continue
            for mod, component_strength in _load_components(name, i, kwargs):
                rows.append((mod, strength * component_strength, int(kwargs.get(f"copies_{i}", 1))))
        loads = []
        for mod, strength, copies in rows:
            loads.extend([(mod, strength)] * copies)
        _check_token_budget(loads, max_total_tokens)
        if loads:
            print("[H3UnifiedV4RefModsLoader] " + ", ".join(
                f"{m.name}@{s:.2f}" + (f" x{c}" if c > 1 else "")
                for m, s, c in rows)
                + f" ({sum(m.token_count * c for m, _, c in rows)} tokens total)")
        else:
            print("[H3UnifiedV4RefModsLoader] no mods selected "
                  "(all slots (none) or strength 0)")
        if show_info:
            for mod, strength, copies in rows:
                print("\n".join(_info_lines(mod)))
                print(f"  {'strength':<18} {strength:.2f}"
                      + (f"  (x{copies} copies)" if copies > 1 else ""))
        hint = _prompt_hint([(m, s) for m, s, _ in rows])
        if hint:
            print(f"[H3UnifiedV4RefModsLoader] prompt_hint: {hint}")
        return (loads, hint)


class H3UnifiedV4RefModApply:
    """Append native H3 reference blocks to a standard CONDITIONING; no global patch."""
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'conditioning': ('CONDITIONING',), 'mods': ('H3_REF_MODS',),
                             'retention': ('FLOAT', {'default':1.0,'min':0.0,'max':1.0,'step':0.01})}}
    RETURN_TYPES = ('CONDITIONING',)
    FUNCTION = 'apply'
    CATEGORY = 'H3 SelfLift Unified/internal'
    def apply(self, conditioning, mods, retention=1.0):
        blocks = _ref_blocks(mods or [], retention)
        if not blocks:
            return (conditioning,)
        out = []
        for tensor, meta in conditioning:
            data = dict(meta)
            data['minimax_refs'] = list(data.get('minimax_refs') or []) + [dict(block) for block in blocks]
            out.append([tensor, data])
        print(f'[H3UnifiedV4RefModApply] {len(blocks)} blocks injected')
        return (out,)
