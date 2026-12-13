"""Overworld locked-doors patching."""

import copy
import hashlib
import logging
import math
import uuid
from dataclasses import dataclass, field
from typing import NamedTuple

from oot_rando.formats import byml_codec
from oot_rando.formats.byml_codec import U32, U64
from oot_rando.patching.key_adapter import got_flag, overworld_key_actors, ring_actor
from oot_rando.patching.world_openings import _ainb_edit, _bool_input

log = logging.getLogger(__name__)

FLIPPED_ROTATION_THRESHOLD = 2.0
ATTENTION_ANGLE_DEGREES = 180.0
ATTENTION_BOX_X_EXTENT = 0.65
ATTENTION_BOX_Z_EXTENT = 0.35

ALL_OVERWORLD_FOLDERS = (
    'Market', 'KakarikoVillage', 'LonLonRanch', 'LakeHylia', 'KokiriForest',
)


def region_flag(folder: str) -> str:
    return f'IsRegion.{folder}'


class LockEntry(NamedTuple):
    h64: int
    srt: int
    lock_inst: str
    key_flags: list
    ring_flag: str
    required_keys: int
    folder: str


@dataclass
class LockRegistry:
    locks: dict = field(default_factory=dict)
    placed: list = field(default_factory=list)

    def slot_for(self, gyaml: str) -> int:
        return sum(1 for k in self.locks if k[0] == gyaml)

    def used_instance_names(self) -> set:
        return {entry.lock_inst for entry in self.locks.values()}

    def record_placed(self, lock_inst, pos, key_flags, ring_flag, folder=''):
        self.placed.append((lock_inst, list(pos), list(key_flags), ring_flag, folder))

    def __bool__(self):
        return bool(self.locks)

    def __contains__(self, key):
        return key in self.locks

    def __getitem__(self, key):
        return self.locks[key]

    def get(self, key, default=None):
        return self.locks.get(key, default)

    @classmethod
    def coerce(cls, value):
        if value is None or isinstance(value, cls):
            return value
        reg = cls()
        for k, v in value.items():
            if not isinstance(k, tuple):
                continue
            h64, srt = v[0], v[1]
            inst = v[2] if len(v) > 2 else f'Obj_DoorChainLock_A_01_{h64 & 0xFFFF:04x}'
            keys = list(v[3]) if len(v) > 3 else []
            ring = v[4] if len(v) > 4 else ''
            req = v[5] if len(v) > 5 else 1
            fld = v[6] if len(v) > 6 else ''
            reg.locks[k] = LockEntry(h64, srt, inst, keys, ring, req, fld)
        return reg


def overworld_lock_flags(folder):
    ring_flag = got_flag(ring_actor(folder))
    key_flags = [got_flag(actor) for actor in overworld_key_actors(folder)]
    return ring_flag, key_flags


def _door_instance_name(nodes):
    for node in nodes:
        if 'Door' in node.get('Name', ''):
            for s in node.get('Properties', {}).get('String', []):
                if s.get('Name') == 'InstanceName' and s.get('Default Value'):
                    return s['Default Value']
    return None


def unlock_flag(lock_inst):
    return f'IsUnlock.{lock_inst}'


def _padlock_ids(key: str):
    digest = hashlib.sha256(f'oot-rando/padlock/{key}'.encode()).digest()
    h64 = int.from_bytes(digest[:8], 'little') | (1 << 63)
    srt = int.from_bytes(digest[8:12], 'little')
    inst = f'Obj_DoorChainLock_A_01_{h64 & 0xFFFF:04x}'
    return h64, srt, inst


def allocate_padlock_ids(key: str, registry: LockRegistry):
    h64, srt, inst = _padlock_ids(key)
    if inst in registry.used_instance_names():
        raise ValueError(f'padlock instance-name collision for {key!r}: {inst!r}')
    return h64, srt, inst


def _hold_bool_node(idx: int, flag_name: str, guid_tag: str) -> dict:
    return {
        'Node Type': 'UserDefined', 'Node Index': idx, 'Name': 'HoldGameDataGetBoolSimple',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{guid_tag}')),
        'Flags': ['Is Query'], 'Queries': [], 'Attachments': [], 'Properties': {},
        'Parameters': {'Inputs': {
            'Int': [{'Name': 'GameDataArrayIndex', 'Default Value': -1, 'Node Index': -1,
                     'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}],
            'String': [{'Name': 'GameDataNameBool', 'Default Value': flag_name,
                        'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}],
        }, 'Outputs': {'Bool': [{'Name': 'Bool', 'Is Output': True}]}},
        'XLink Actions': [], 'Plugs': {},
    }


def _trigger_set_bool_node(idx: int, flag_name: str, value: bool,
                           drive_node: int, drive_out: int, guid_tag: str) -> dict:
    return {
        'Node Type': 'UserDefined', 'Node Index': idx,
        'Name': 'TriggerGameDataSetBoolTrue' if value else 'TriggerGameDataSetBoolFalse',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{guid_tag}')),
        'Flags': ['Is Query'], 'Queries': [drive_node], 'Attachments': [], 'Properties': {},
        'Parameters': {'Inputs': {
            'Int': [{'Name': 'GameDataArrayIndex', 'Default Value': -1, 'Node Index': -1,
                     'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}],
            'Bool': [{'Name': 'IsDrive', 'Default Value': False, 'Node Index': drive_node,
                      'Output Index': drive_out, 'Flags': []}],
            'String': [{'Name': 'GameDataNameBool', 'Default Value': flag_name,
                        'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}],
        }, 'Outputs': {}},
        'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': drive_node, 'Name': 'IsDrive'}]},
    }

def lock_door_ainb(raw, key_flags, ring_flag, required_keys=1, input_name='DoSendAttention',
                   registry=None, folder=''):
    if isinstance(key_flags, str):
        key_flags = [key_flags]
    if not key_flags:
        raise ValueError('lock_door_ainb requires at least one key flag')

    def edit(nodes):
        target_node = None
        target_entry = None
        for node in nodes:
            try:
                entry = _bool_input(node, input_name)
                target_node = node
                target_entry = entry
                break
            except (ValueError, KeyError):
                continue
        if target_node is None or target_entry is None:
            raise ValueError(f'No boolean input {input_name} found in AINB module')

        orig_node = target_entry.get('Node Index', -1)
        orig_out = target_entry.get('Output Index', 0)

        key_gate_node, key_gate_out = _append_key_ring_gate(nodes, key_flags, ring_flag, required_keys)
        gate_node, gate_out = key_gate_node, key_gate_out
        door_inst = _door_instance_name(nodes)
        if door_inst is not None and registry is not None:
            gyaml = door_inst.rsplit('_', 1)[0]
            slot = registry.slot_for(gyaml)
            h64, srt, lock_inst = allocate_padlock_ids(f'{gyaml}#{slot}', registry)
            registry.locks[(gyaml, slot)] = LockEntry(
                h64, srt, lock_inst, list(key_flags), ring_flag, required_keys, folder)
            bool_outs = target_node.get('Parameters', {}).get('Outputs', {}).get('Bool', [])
            if bool_outs:
                open_out = next((i for i, o in enumerate(bool_outs) if o.get('Name') == 'IsOpenDoor'), 0)
                set_idx = len(nodes)
                nodes.append(_trigger_set_bool_node(
                    set_idx, unlock_flag(lock_inst), True,
                    target_node['Node Index'], open_out, f'{door_inst}/mark-unlocked'))
                alive_out = next((i for i, o in enumerate(bool_outs) if o.get('Name') == 'Logic_Alive'), None)
                if folder and alive_out is not None:
                    for f_name in ALL_OVERWORLD_FOLDERS:
                        r_idx = len(nodes)
                        nodes.append(_trigger_set_bool_node(
                            r_idx, region_flag(f_name), f_name == folder,
                            target_node['Node Index'], alive_out, f'{door_inst}/region-{f_name}'))


        final_node, final_out = gate_node, gate_out
        if orig_node >= 0:
            and_idx = len(nodes)
            nodes.append({
                'Node Type': 'UserDefined', 'Node Index': and_idx, 'Name': 'OperateAND',
                'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{ring_flag}/{required_keys}/and')),
                'Flags': ['Is Query'], 'Queries': [orig_node, gate_node],
                'Attachments': [], 'Properties': {},
                'Parameters': {'Inputs': {'Bool': [
                    {'Name': 'BoolMulti', 'Default Value': False, 'Sources': [
                        {'Node Index': orig_node, 'Output Index': orig_out, 'Flags': []},
                        {'Node Index': gate_node, 'Output Index': gate_out, 'Flags': []}]},
                    {'Name': 'UpdateOnce', 'Default Value': False, 'Node Index': -1,
                     'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']},
                ]}, 'Outputs': {'Bool': [{'Name': 'False', 'Is Output': False},
                                          {'Name': 'True', 'Is Output': True}]}},
                'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': orig_node, 'Name': 'BoolMulti'}]},
            })
            final_node, final_out = and_idx, 1

        target_entry.update({'Node Index': final_node, 'Output Index': final_out, 'Flags': []})
        queries = target_node.setdefault('Queries', [])
        if orig_node >= 0 and orig_node in queries:
            queries[queries.index(orig_node)] = final_node
        if final_node not in queries:
            queries.append(final_node)
        generic_plugs = target_node.setdefault('Plugs', {}).setdefault('Generic', [])
        for plug in generic_plugs:
            if plug.get('Name') == input_name:
                plug['Node Index'] = final_node
                break
        else:
            generic_plugs.append({'Node Index': final_node, 'Name': input_name})

        try:
            en_entry = _bool_input(target_node, 'EnableOpen')
        except (ValueError, KeyError):
            en_entry = None
        if en_entry is not None:
            en_orig = en_entry.get('Node Index', -1)
            en_orig_out = en_entry.get('Output Index', 0)
            en_final, en_final_out = gate_node, gate_out
            if en_orig >= 0:
                en_and = len(nodes)
                nodes.append({
                    'Node Type': 'UserDefined', 'Node Index': en_and, 'Name': 'OperateAND',
                    'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{ring_flag}/{required_keys}/en-and')),
                    'Flags': ['Is Query'], 'Queries': [en_orig, gate_node],
                    'Attachments': [], 'Properties': {},
                    'Parameters': {'Inputs': {'Bool': [
                        {'Name': 'BoolMulti', 'Default Value': False, 'Sources': [
                            {'Node Index': en_orig, 'Output Index': en_orig_out, 'Flags': []},
                            {'Node Index': gate_node, 'Output Index': gate_out, 'Flags': []}]},
                        {'Name': 'UpdateOnce', 'Default Value': False, 'Node Index': -1,
                         'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']},
                    ]}, 'Outputs': {'Bool': [{'Name': 'False', 'Is Output': False},
                                              {'Name': 'True', 'Is Output': True}]}},
                    'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': en_orig, 'Name': 'BoolMulti'}]},
                })
                en_final, en_final_out = en_and, 1
            en_entry.update({'Node Index': en_final, 'Output Index': en_final_out, 'Flags': []})
            if en_orig >= 0 and en_orig in queries:
                queries[queries.index(en_orig)] = en_final
            if en_final not in queries:
                queries.append(en_final)
            for plug in generic_plugs:
                if plug.get('Name') == 'EnableOpen':
                    plug['Node Index'] = en_final
                    break
            else:
                generic_plugs.append({'Node Index': en_final, 'Name': 'EnableOpen'})

    return _ainb_edit(raw, edit)


def _append_key_ring_gate(nodes, key_flags, ring_flag, required_keys):
    key_indices = []
    for kf in key_flags:
        idx = len(nodes)
        nodes.append(_hold_bool_node(idx, kf, f'{kf}/key'))
        key_indices.append(idx)
    ring_idx = len(nodes)
    nodes.append(_hold_bool_node(ring_idx, ring_flag, f'{ring_flag}/ring'))
    count_idx = len(nodes)
    nodes.append({
        'Node Type': 'UserDefined', 'Node Index': count_idx, 'Name': 'OperateBoolCount',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{ring_flag}/{required_keys}/count')),
        'Flags': ['Is Query'], 'Queries': list(key_indices), 'Attachments': [], 'Properties': {},
        'Parameters': {'Inputs': {'Bool': [{'Name': 'BoolMulti', 'Default Value': False,
            'Sources': [{'Node Index': k_idx, 'Output Index': 0, 'Flags': []} for k_idx in key_indices]}]},
            'Outputs': {'Int': [{'Name': 'Int', 'Is Output': True}]}},
        'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': key_indices[0], 'Name': 'BoolMulti'}]},
    })
    cmp_idx = len(nodes)
    nodes.append({
        'Node Type': 'UserDefined', 'Node Index': cmp_idx, 'Name': 'OperateCompareInt',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{ring_flag}/{required_keys}/cmp')),
        'Flags': ['Is Query'], 'Queries': [count_idx], 'Attachments': [], 'Properties': {},
        'Parameters': {'Inputs': {'Int': [
            {'Name': 'Int_A', 'Default Value': 0, 'Node Index': count_idx, 'Output Index': 0, 'Flags': []},
            {'Name': 'Int_B', 'Default Value': required_keys - 1, 'Node Index': -1,
             'Output Index': 0, 'Flags': ['Uses Default']},
        ]}, 'Outputs': {'Bool': [
            {'Name': 'A_Bigger', 'Is Output': True}, {'Name': 'A_Smaller', 'Is Output': False},
            {'Name': 'Equal', 'Is Output': False},
        ]}},
        'XLink Actions': [], 'Plugs': {'Int': [{'Node Index': count_idx, 'Name': 'Int_A'}]},
    })
    or_idx = len(nodes)
    nodes.append({
        'Node Type': 'UserDefined', 'Node Index': or_idx, 'Name': 'OperateOR',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{ring_flag}/{required_keys}/or')),
        'Flags': ['Is Query'], 'Queries': [cmp_idx, ring_idx], 'Attachments': [], 'Properties': {},
        'Parameters': {'Inputs': {'Bool': [
            {'Name': 'BoolMulti', 'Default Value': False, 'Sources': [
                {'Node Index': cmp_idx, 'Output Index': 0, 'Flags': []},
                {'Node Index': ring_idx, 'Output Index': 0, 'Flags': []}]},
            {'Name': 'UpdateOnce', 'Default Value': False, 'Node Index': -1,
             'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']},
        ]}, 'Outputs': {'Bool': [{'Name': 'False', 'Is Output': False}, {'Name': 'True', 'Is Output': True}]}},
        'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': cmp_idx, 'Name': 'BoolMulti'}]},
    })
    return or_idx, 1

OVERWORLD_DOOR_MODULES = {
    'Logic/Obj_Door_ShopAnything_657f.logic.module.ainb': ('Market', 1, 'DoSendAttention'),
    'Logic/Obj_Door_ShopMedicine_9089.logic.module.ainb': ('Market', 2, 'DoSendAttention'),
    'Logic/Obj_Door_ShopMask_b271.logic.module.ainb': ('Market', 3, 'DoSendAttention'),
    'Logic/Obj_Door_ShopBombChu_26fc.logic.module.ainb': ('Market', 4, 'DoSendAttention'),
    'Logic/Obj_Door_ShopHitTarget_f80f.logic.module.ainb': ('Market', 5, 'DoSendAttention'),
    'Logic/Obj_Door_ShopBombBoring_0c19.logic.module.ainb': ('Market', 6, 'DoSendAttention'),
    'Logic/Obj_Door_ShopTreasureBox_0b42.logic.module.ainb': ('Market', 7, 'DoSendAttention'),
    'Logic/Obj_Door_PodsRoom_6314.logic.module.ainb': ('Market', 1, 'DoSendAttention'),
    'Logic/Obj_Door_NPCHouseA_7ca9.logic.module.ainb': ('Market', 2, 'DoSendAttention'),
    'Logic/Obj_Door_NPCHouseB_0b1d.logic.module.ainb': ('Market', 3, 'DoSendAttention'),
    'Logic/Obj_Door_ShopHitTarget_Kakariko_0871.logic.module.ainb': ('KakarikoVillage', 1, 'DoSendAttention'),
    'Logic/Obj_Door_Shop_KakarikoMedicine_67a6.logic.module.ainb': ('KakarikoVillage', 2, 'DoSendAttention'),
    'Logic/Obj_Door_Shop_KakarikoNandemoya_4df6.logic.module.ainb': ('KakarikoVillage', 3, 'DoSendAttention'),
    'Logic/RestrictedDoor_Single_KakarikoAbsence_7de2.logic.module.ainb': ('KakarikoVillage', 4, 'DoSendAttention'),
    'Logic/NormalDoor_Single_KakarikoWindmill_3d23.logic.module.ainb': ('KakarikoVillage', 5, 'DoSendAttention'),
    'Logic/NormalDoor_Single_KakarikoSkullHouse_e59f.logic.module.ainb': ('KakarikoVillage', 6, 'DoSendAttention'),
    'Logic/Obj_Door_Shop_KakarikoPotion_60c6.logic.module.ainb': ('KakarikoVillage', 7, 'DoSendAttention'),
    'Logic/NormalDoor_Single_Kakariko_adf3.logic.module.ainb': ('KakarikoVillage', 8, 'DoSendAttention'),
    'Logic/RestrictedDoor_Single_Minigame_LonLonRanch_727f.logic.module.ainb': ('LonLonRanch', 1, 'DoSendAttention'),
    'Logic/HyruleField_LakeHylia_Child_Prefab_709b.logic.module.ainb': ('LakeHylia', 1, 'DoSendAttention'),
    'Logic/HyruleField_LakeHylia_Adult_Prefab_da97.logic.module.ainb': ('LakeHylia', 2, 'DoSendAttention'),
    'Logic/KokiriForest_Adult_Level_All_01_481b.logic.module.ainb': ('KokiriForest', 1, 'DoSendAttention'),
    'Logic/KokiriForest_Adult_Level_All_01_4953.logic.module.ainb': ('KokiriForest', 2, 'DoSendAttention'),
    'Logic/KokiriForest_Adult_Level_All_01_bb50.logic.module.ainb': ('KokiriForest', 3, 'DoSendAttention'),
    'Logic/KokiriForest_Adult_Level_All_01_f57f.logic.module.ainb': ('KokiriForest', 4, 'DoSendAttention'),
}


def apply_locked_doors(read_module, options, registry=None):
    if options.get('locked_doors', 'off') not in ('overworld', 'all'):
        return {}
    if registry is None:
        registry = LockRegistry()
    if False:
        return {}
    results = {}
    for path, (folder, required_keys, input_name) in OVERWORLD_DOOR_MODULES.items():
        ring_flag, key_flags = overworld_lock_flags(folder)
        if not key_flags or not ring_flag:
            log.warning('locked_doors: missing key/ring flags for %r; skipping %s', folder, path)
            continue
        results[path] = lock_door_ainb(read_module(path), key_flags, ring_flag,
                                       required_keys, input_name, registry=registry, folder=folder)
    return results

PADLOCK_OFFSETS: dict = {
    'Obj_Door_NPCHouseA': ('inv_yaw_flip', -0.725, 0.0, 0.06),
    'Obj_Door_ShopTreasureBox': ('yaw_flip', 0.725, 0.0, -0.02),
    'Obj_Door_ShopBombChu': ('yaw_flip', -0.725, 0.0, -0.02),
    'Obj_Door_ShopHitTarget': ('front', 0.725, 0.0, -0.04),
    'Obj_Door_ShopHitTarget_Kakariko': ('front', 0.725, 0.0, -0.04),
    'Obj_Kakariko_Door_A_08': ('yaw_flip', 0.725, 0.0, 0.22),
    'Obj_Kakariko_Door_A_09': ('yaw_flip', 0.725, 0.0, 0.22),
    'Obj_Kakariko_Door_A_06': ('yaw_flip', 0.725, 0.0, 0.22),
    'Obj_Kakariko_Door_A_07': ('yaw_flip', 0.725, 0.0, 0.22),
    'Obj_Kakariko_Door_A_02': ('yaw_flip', 0.725, 0.0, 0.22),
    'Obj_LonLon_Door_A_01': ('yaw_flip', 0.725, 0.0, 0.22),
    'Obj_LakeHrl_Door_B_01': ('yaw_flip', 0.725, 0.0, 0.22),
    'Obj_Kokiri_Door_A_03': ('front', -0.85, -0.30, -0.02),
}
DEFAULT_PADLOCK_OFFSET = ('front', -0.725, 0.0, -0.02)


def _padlock_transform(rx: float, ry: float, rz: float, gyaml: str):
    mode, lx, ly, lz = PADLOCK_OFFSETS.get(gyaml, DEFAULT_PADLOCK_OFFSET)
    flipped = abs(rx) > FLIPPED_ROTATION_THRESHOLD and abs(rz) > FLIPPED_ROTATION_THRESHOLD
    if mode == 'inv_yaw_flip':
        out_ry = -ry + math.pi
    elif mode == 'yaw_flip':
        out_ry = ry + math.pi
    elif flipped:
        out_ry = -ry
    else:
        out_ry = ry
    if gyaml == 'Obj_Kokiri_Door_A_03' and flipped:
        lx = -0.85
        lz = 0.02
        out_ry = -ry + math.pi
    return [0.0, out_ry, 0.0], lx, ly, lz


def patch_banc_padlocks(raw_byml, registry, path='', seen=None):
    registry = LockRegistry.coerce(registry)
    if registry is None or not registry.locks:
        return None
    doc = byml_codec.load(raw_byml)
    actors = doc.get('root', doc).get('Actors')
    if not isinstance(actors, list):
        return None
    existing_hashes = {int(a['Hash']) for a in actors if 'Hash' in a}
    added = False
    if seen is None:
        seen = {}
    for a in list(actors):
        if 'Hash' not in a or 'Gyaml' not in a or 'Translate' not in a:
            continue
        gyaml = a['Gyaml']
        lock_gyaml = 'Obj_Kakariko_Door_A_08' if gyaml == 'Obj_Kakariko_Door_A_09' else gyaml
        slot = seen.get(gyaml, 0)
        entry = registry.locks.get((lock_gyaml, slot))
        if entry is None:
            continue
        seen[gyaml] = slot + 1
        if entry.h64 in existing_hashes:
            continue
        raw_rot = a.get('Rotate')
        rx, ry, rz = (float(raw_rot[0]), float(raw_rot[1]), float(raw_rot[2])) if raw_rot else (0.0, 0.0, 0.0)
        rot, lx, ly, lz = _padlock_transform(rx, ry, rz, gyaml)
        out_ry = rot[1]
        dx = math.cos(out_ry) * lx + math.sin(out_ry) * lz
        dy = ly
        dz = -math.sin(out_ry) * lx + math.cos(out_ry) * lz
        tx, ty, tz = a['Translate']
        pos = [float(tx) + dx, float(ty) + dy, float(tz) + dz]
        actors.append({
            'Bakeable': True,
            'Gyaml': 'Obj_DoorChainLock_A_01',
            'Hash': U64(entry.h64),
            'InstanceName': entry.lock_inst,
            'Phive': {'Placement': {'ID': U64(entry.h64)}},
            'Presence': {'FlagName': unlock_flag(entry.lock_inst), 'IsCheckLazy': True, 'IsNegation': True},
            'Rotate': rot,
            'SRTHash': U32(entry.srt),
            'Translate': pos,
        })
        registry.record_placed(entry.lock_inst, pos, entry.key_flags, entry.ring_flag, entry.folder)
        existing_hashes.add(entry.h64)
        added = True
    return byml_codec.dump(doc) if added else None


def _scene_era_key(path):
    stem = path.rsplit('/', 1)[-1].replace('.bcett.byml.zs', '')
    for suffix in ('_Static', '_Dynamic'):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    era = ''
    for variant in ('Adult_Alternative', 'Adult', 'Child'):
        if stem.endswith(f'_{variant}'):
            era = variant
            stem = stem[: -len(f'_{variant}')]
            break
    return (stem, era)


def patch_all_banc_padlocks(members, read_raw, registry):
    registry = LockRegistry.coerce(registry)
    if registry is None or not registry.locks:
        return {}
    patched = {}
    seen_by_group: dict = {}
    for path in members:
        if not (path.startswith('Banc/') and path.endswith('.bcett.byml.zs')):
            continue
        if path.endswith('/KokiriForest_Adult_Dynamic.bcett.byml.zs'):
            continue
        group_key = _scene_era_key(path)
        if group_key not in seen_by_group:
            seen = {}
            if group_key[1] == 'Adult' and ('Obj_LakeHrl_Door_B_01', 1) in registry.locks:
                seen['Obj_LakeHrl_Door_B_01'] = 1
            seen_by_group[group_key] = seen
        out = patch_banc_padlocks(read_raw(path), registry, path=path, seen=seen_by_group[group_key])
        if out is not None:
            patched[path] = out
    return patched


def build_padlock_pack(read_raw):
    from oot_rando.formats.inspect_resources import sarc
    pack_path = 'Pack/Actor/Obj_DoorChainLock_A_01.pack.zs'
    files = sarc(read_raw(pack_path))
    changed = False
    for member in sorted(files):
        if not (member.startswith('Attention/ClientParam/') and member.endswith('.bgyml')):
            continue
        doc = byml_codec.load(files[member])
        modified = False
        for check in doc.get('root', {}).get('CheckList', ()):
            if 'CheckTypeAngle' in check:
                check['CheckTypeAngle']['Angle'] = ATTENTION_ANGLE_DEGREES
                modified = True
            box = check.get('CheckTypeAreaBox')
            if isinstance(box, dict):
                if 'Offset' in box:
                    box['Offset']['X'] = 0.0
                    modified = True
                if 'ModelMax' in box:
                    box['ModelMax']['X'] = ATTENTION_BOX_X_EXTENT
                    box['ModelMax']['Z'] = ATTENTION_BOX_Z_EXTENT
                    modified = True
                if 'ModelMin' in box:
                    box['ModelMin']['X'] = -ATTENTION_BOX_X_EXTENT
                    box['ModelMin']['Z'] = -ATTENTION_BOX_Z_EXTENT
                    modified = True
                if 'AttentionMax' in box:
                    box['AttentionMax']['Z'] = ATTENTION_BOX_Z_EXTENT
                    modified = True
                if 'AttentionMin' in box:
                    box['AttentionMin']['Z'] = -ATTENTION_BOX_Z_EXTENT
                    modified = True
        if modified:
            files[member] = byml_codec.dump(doc)
            changed = True
    return {pack_path: byml_codec.build_sarc(files)} if changed else {}

def _gd_bool_node(idx: int, flag_name: str, tag: str):
    return {
        'Node Type': 'UserDefined', 'Node Index': idx, 'Name': 'QueryGetGameDataBool',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/chainlock-ai/{tag}/gd')),
        'Flags': ['Is Query'], 'Queries': [], 'Attachments': [],
        'Properties': {'Bool': [
            {'Name': 'DispError', 'Default Value': False, 'Flags': []},
            {'Name': 'OutputOnlyOnEnter', 'Default Value': False, 'Flags': []},
        ]},
        'Parameters': {'Inputs': {
            'Int': [{'Name': 'GameDataIndex', 'Default Value': -1, 'Node Index': -1,
                     'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}],
            'String': [{'Name': 'GameDataName', 'Default Value': flag_name,
                        'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}],
            'Pointer': [{'Name': 'ParentStruct', 'Classname': 'const void',
                         'Default Value': None, 'Node Index': -1, 'Output Index': 0,
                         'Flags': ['Uses Default', 'Is Output']}]},
        'Outputs': {'Bool': [{'Name': 'Value', 'Is Output': True}]}},
        'XLink Actions': [], 'Plugs': {},
    }


def _and_node(idx, na, oa, nb, ob, tag):
    return {
        'Node Type': 'UserDefined', 'Node Index': idx, 'Name': 'QueryLogicalConjunction',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/chainlock-ai/{tag}/and')),
        'Flags': ['Is Query'], 'Queries': [na, nb], 'Attachments': [],
        'Properties': {'Bool': [{'Name': 'OutputOnlyOnEnter', 'Default Value': False, 'Flags': []}]},
        'Parameters': {'Inputs': {'Bool': [
            {'Name': 'ValueA', 'Default Value': False, 'Node Index': na, 'Output Index': oa, 'Flags': []},
            {'Name': 'ValueB', 'Default Value': False, 'Node Index': nb, 'Output Index': ob, 'Flags': []},
        ]}, 'Outputs': {'Bool': [{'Name': 'Result', 'Is Output': True}]}},
        'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': na, 'Name': 'ValueA'},
                                                   {'Node Index': nb, 'Name': 'ValueB'}]},
    }


def _or_node(idx, na, oa, nb, ob, tag):
    return {
        'Node Type': 'UserDefined', 'Node Index': idx, 'Name': 'QueryLogicalDisjunction',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/chainlock-ai/{tag}/or')),
        'Flags': ['Is Query'], 'Queries': [na, nb], 'Attachments': [],
        'Properties': {'Bool': [{'Name': 'OutputOnlyOnEnter', 'Default Value': False, 'Flags': []}]},
        'Parameters': {'Inputs': {'Bool': [
            {'Name': 'ValueA', 'Default Value': False, 'Node Index': na, 'Output Index': oa, 'Flags': []},
            {'Name': 'ValueB', 'Default Value': False, 'Node Index': nb, 'Output Index': ob, 'Flags': []},
        ]}, 'Outputs': {'Bool': [{'Name': 'Result', 'Is Output': True}]}},
        'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': na, 'Name': 'ValueA'},
                                                   {'Node Index': nb, 'Name': 'ValueB'}]},
    }


def _validate_base_ai_layout(nodes):
    if len(nodes) <= 53:
        raise ValueError(f'base DoorChainLock AI has only {len(nodes)} nodes; expected more')
    n16_inputs = nodes[16].get('Parameters', {}).get('Inputs', {})
    if 'String' not in n16_inputs or 'Pointer' not in n16_inputs:
        raise ValueError('node 16 is not a SetGameDataBool-style template')
    if not nodes[16].get('Properties', {}).get('Bool'):
        raise ValueError('node 16 has no Bool properties')
    n53_bool = nodes[53].get('Parameters', {}).get('Inputs', {}).get('Bool', [])
    if not n53_bool or 'Sources' not in n53_bool[0]:
        raise ValueError('node 53 has no Bool[0].Sources')
    if len(nodes[41].get('Parameters', {}).get('Inputs', {}).get('Bool', [])) < 2:
        raise ValueError('node 41 does not have two Bool inputs')
    for idx in (14, 20):
        if 'Child' not in nodes[idx].get('Plugs', {}):
            raise ValueError(f'node {idx} has no Child plugs')


def build_padlock_ai_pack(read_raw, registry):
    if registry is None or not registry.locks:
        return {}
    from oot_rando.formats.inspect_resources import sarc

    placed = registry.placed
    if not placed:
        log.warning('locked_doors: %d lock(s) recorded but no padlock actors placed', len(registry.locks))
        return {}

    ai_pack_path = 'Pack/AI.Global.Product.111.pack.zs'
    ai_files = sarc(read_raw(ai_pack_path))
    base_ai = ai_files.get('AI/DoorChainLock.root.ainb')
    if base_ai is None:
        return {}

    def edit(nodes):
        _validate_base_ai_layout(nodes)


        by_folder = {}
        for lock_inst, _pos, key_flags, ring_flag, folder in placed:
            f_key = folder or 'Overworld'
            rec = by_folder.setdefault(f_key, {'locks': [], 'keys': [], 'ring': ring_flag})
            if lock_inst not in rec['locks']:
                rec['locks'].append(lock_inst)
            for kf in key_flags:
                if kf not in rec['keys']:
                    rec['keys'].append(kf)

        region_matches = []
        for f_key, rec in sorted(by_folder.items()):
            reg_idx = len(nodes)
            nodes.append(_gd_bool_node(reg_idx, region_flag(f_key), f'{f_key}/region'))

            ring_idx = len(nodes)
            nodes.append(_gd_bool_node(ring_idx, rec['ring'], f'{f_key}/ring'))
            key_or = (ring_idx, 0)
            for ki, kf in enumerate(rec['keys']):
                k_idx = len(nodes)
                nodes.append(_gd_bool_node(k_idx, kf, f'{f_key}/k{ki}'))
                or_idx = len(nodes)
                nodes.append(_or_node(or_idx, key_or[0], key_or[1], k_idx, 0, f'{f_key}/kor{ki}'))
                key_or = (or_idx, 0)

            and_idx = len(nodes)
            nodes.append(_and_node(and_idx, reg_idx, 0, key_or[0], key_or[1], f'{f_key}/match'))
            region_matches.append((f_key, and_idx, rec['locks']))

        any_match = (region_matches[0][1], 0)
        for mi, (_, m_idx, _) in enumerate(region_matches[1:], 1):
            or_idx = len(nodes)
            nodes.append(_or_node(or_idx, any_match[0], any_match[1], m_idx, 0, f'any-{mi}'))
            any_match = (or_idx, 0)

        n53 = nodes[53]
        n53['Parameters']['Inputs']['Bool'][0]['Sources'] = [
            {'Node Index': any_match[0], 'Output Index': any_match[1], 'Flags': []}]
        n53['Queries'] = [any_match[0]]
        n53['Plugs']['Generic'] = [{'Node Index': any_match[0], 'Name': 'MultiBool'}]

        press_idx = len(nodes)
        nodes.append(_and_node(press_idx, any_match[0], any_match[1], 35, 0, 'press-unlock'))

        n41 = nodes[41]
        n41['Parameters']['Inputs']['Bool'][0] = {
            'Name': 'ValueA', 'Default Value': False, 'Node Index': press_idx, 'Output Index': 0, 'Flags': []}
        n41['Parameters']['Inputs']['Bool'][1] = {
            'Name': 'ValueB', 'Default Value': True, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}
        n41['Queries'] = [press_idx]
        n41['Plugs']['Generic'] = [{'Node Index': press_idx, 'Name': 'ValueA'}]

        ev_idx = len(nodes)
        nodes.append({
            'Node Type': 'UserDefined', 'Node Index': ev_idx,
            'Name': 'OneShotEventMemberRequestEventByEventName',
            'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, 'oot-rando/chainlock-ai/request-unlock-flow')),
            'Flags': [], 'Queries': [], 'Attachments': [],
            'Properties': {'Bool': [{'Name': 'ExecuteEveryFrame', 'Default Value': False, 'Flags': []}]},
            'Parameters': {'Inputs': {
                'Bool': [{'Name': 'NoStarter', 'Default Value': False, 'Node Index': -1,
                          'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}],
                'String': [{'Name': 'EventName',
                            'Default Value': 'Common_Dungeon_OpenDoorChainLockMove<RandoOverworld_UnlockChain>',
                            'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}]},
            'Outputs': {'Bool': [{'Name': 'IsSuccess', 'Is Output': False}]}},
            'XLink Actions': [], 'Plugs': {},
        })
        nodes[14]['Plugs']['Child'].append({'Node Index': ev_idx, 'Name': ''})



    ai_files['AI/DoorChainLock.root.ainb'] = _ainb_edit(base_ai, edit)
    return {ai_pack_path: byml_codec.build_sarc(ai_files)}


def build_padlock_unlock_flow(raw):
    import evfl
    from evfl.util import make_index, make_rindex
    from oot_rando.patching.story_fixes import _Chart

    chart = _Chart(raw)
    entry_name = 'RandoOverworld_UnlockChain'
    event_name = 'RandoOverworld_UnlockChainEvent'

    if any(ep.name == entry_name for ep in chart.chart.entry_points):
        return raw

    existing = next((e for e in chart.chart.events if e.name == event_name), None)
    if existing is not None:
        ep = evfl.EntryPoint(entry_name)
        ep.main_event = make_index(existing)
        chart.chart.entry_points.append(ep)
        out, _ = chart.write()
        return out

    src = chart.event('Event17', 'ActionEvent')
    cloned = copy.deepcopy(src)
    cloned.name = event_name
    cloned.data.actor = make_rindex(src.data.actor.v)
    cloned.data.actor_action = make_rindex(src.data.actor_action.v)
    cloned.data.nxt = make_index(None)
    chart.chart.events.append(cloned)
    chart.expected[event_name] = dict(cloned.data.params.data) if cloned.data.params else {}
    ep = evfl.EntryPoint(entry_name)
    ep.main_event = make_index(cloned)
    chart.chart.entry_points.append(ep)
    out, _ = chart.write()
    return out