import hashlib
import math
import uuid
from oot_rando.formats import byml_codec
from oot_rando.formats.byml_codec import U32, U64
from oot_rando.patching.key_adapter import got_flag, overworld_key_actors, ring_actor
from oot_rando.patching.world_openings import _ainb_edit, _bool_input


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


def _padlock_ids(key):
    digest = hashlib.sha256(f'oot-rando/padlock/{key}'.encode()).digest()
    h64 = int.from_bytes(digest[:8], 'little') | (1 << 63)
    srt = int.from_bytes(digest[8:12], 'little')
    inst = f'Obj_DoorChainLock_A_01_{h64 & 0xffff:04x}'
    return h64, srt, inst


def unlock_flag(lock_inst):
    return f'IsUnlock.{lock_inst}'

def lock_door_ainb(raw, key_flags, ring_flag, door_index=1, input_name='DoSendAttention', lock_info=None):
    if isinstance(key_flags, str):
        key_flags = [key_flags]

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

        key_indices = []
        for kf in key_flags:
            idx = len(nodes)
            nodes.append({
                'Node Type': 'UserDefined', 'Node Index': idx, 'Name': 'HoldGameDataGetBoolSimple',
                'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{kf}/key')),
                'Flags': ['Is Query'], 'Queries': [], 'Attachments': [], 'Properties': {},
                'Parameters': {'Inputs': {
                    'Int': [{'Name': 'GameDataArrayIndex', 'Default Value': -1, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}],
                    'String': [{'Name': 'GameDataNameBool', 'Default Value': kf, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}]
                }, 'Outputs': {'Bool': [{'Name': 'Bool', 'Is Output': True}]}},
                'XLink Actions': [], 'Plugs': {}
            })
            key_indices.append(idx)

        ring_idx = len(nodes)
        nodes.append({
            'Node Type': 'UserDefined', 'Node Index': ring_idx, 'Name': 'HoldGameDataGetBoolSimple',
            'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{ring_flag}/ring')),
            'Flags': ['Is Query'], 'Queries': [], 'Attachments': [], 'Properties': {},
            'Parameters': {'Inputs': {
                'Int': [{'Name': 'GameDataArrayIndex', 'Default Value': -1, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}],
                'String': [{'Name': 'GameDataNameBool', 'Default Value': ring_flag, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}]
            }, 'Outputs': {'Bool': [{'Name': 'Bool', 'Is Output': True}]}},
            'XLink Actions': [], 'Plugs': {}
        })

        count_idx = len(nodes)
        nodes.append({
            'Node Type': 'UserDefined', 'Node Index': count_idx, 'Name': 'OperateBoolCount',
            'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{ring_flag}/{door_index}/count')),
            'Flags': ['Is Query'], 'Queries': list(key_indices), 'Attachments': [], 'Properties': {},
            'Parameters': {'Inputs': {'Bool': [{'Name': 'BoolMulti', 'Default Value': False,
                'Sources': [{'Node Index': k_idx, 'Output Index': 0, 'Flags': []} for k_idx in key_indices]}]},
                'Outputs': {'Int': [{'Name': 'Int', 'Is Output': True}]}},
            'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': key_indices[0], 'Name': 'BoolMulti'}]}
        })

        cmp_idx = len(nodes)
        nodes.append({
            'Node Type': 'UserDefined', 'Node Index': cmp_idx, 'Name': 'OperateCompareInt',
            'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{ring_flag}/{door_index}/cmp')),
            'Flags': ['Is Query'], 'Queries': [count_idx], 'Attachments': [], 'Properties': {},
            'Parameters': {'Inputs': {'Int': [
                {'Name': 'Int_A', 'Default Value': 0, 'Node Index': count_idx, 'Output Index': 0, 'Flags': []},
                {'Name': 'Int_B', 'Default Value': door_index - 1, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}
            ]}, 'Outputs': {'Bool': [
                {'Name': 'A_Bigger', 'Is Output': True}, {'Name': 'A_Smaller', 'Is Output': False}, {'Name': 'Equal', 'Is Output': False}
            ]}},
            'XLink Actions': [], 'Plugs': {'Int': [{'Node Index': count_idx, 'Name': 'Int_A'}]}
        })

        or_idx = len(nodes)
        nodes.append({
            'Node Type': 'UserDefined', 'Node Index': or_idx, 'Name': 'OperateOR',
            'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{ring_flag}/{door_index}/or')),
            'Flags': ['Is Query'], 'Queries': [cmp_idx, ring_idx], 'Attachments': [], 'Properties': {},
            'Parameters': {'Inputs': {'Bool': [
                {'Name': 'BoolMulti', 'Default Value': False, 'Sources': [
                    {'Node Index': cmp_idx, 'Output Index': 0, 'Flags': []}, {'Node Index': ring_idx, 'Output Index': 0, 'Flags': []}]},
                {'Name': 'UpdateOnce', 'Default Value': False, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}
            ]}, 'Outputs': {'Bool': [{'Name': 'False', 'Is Output': False}, {'Name': 'True', 'Is Output': True}]}},
            'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': cmp_idx, 'Name': 'BoolMulti'}]}
        })
        gate_node, gate_out = or_idx, 1
        door_inst = _door_instance_name(nodes)
        if door_inst:
            gyaml = door_inst.rsplit('_', 1)[0]
            slot = 0
            if lock_info is not None:
                slot = sum(1 for (g, _) in lock_info if g == gyaml)
            h64, srt, lock_inst = _padlock_ids(f'{gyaml}#{slot}')
            flag_name = unlock_flag(lock_inst)
            if lock_info is not None:
                lock_info[(gyaml, slot)] = (h64, srt, lock_inst, list(key_flags), ring_flag, door_index)

            saved_idx = len(nodes)
            nodes.append({
                'Node Type': 'UserDefined', 'Node Index': saved_idx, 'Name': 'HoldGameDataGetBoolSimple',
                'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{door_inst}/saved-unlock')),
                'Flags': ['Is Query'], 'Queries': [], 'Attachments': [], 'Properties': {},
                'Parameters': {'Inputs': {
                    'Int': [{'Name': 'GameDataArrayIndex', 'Default Value': -1, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}],
                    'String': [{'Name': 'GameDataNameBool', 'Default Value': flag_name, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}]
                }, 'Outputs': {'Bool': [{'Name': 'Bool', 'Is Output': True}]}},
                'XLink Actions': [], 'Plugs': {}
            })
            gate_node, gate_out = saved_idx, 0

        orig_node, orig_out = target_entry.get('Node Index', -1), target_entry.get('Output Index', 0)
        final_node, final_out = gate_node, gate_out
        if orig_node >= 0:
            and_idx = len(nodes)
            nodes.append({
                'Node Type': 'UserDefined', 'Node Index': and_idx, 'Name': 'OperateAND',
                'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{ring_flag}/{door_index}/and')),
                'Flags': ['Is Query'], 'Queries': [orig_node, gate_node], 'Attachments': [], 'Properties': {},
                'Parameters': {'Inputs': {'Bool': [
                    {'Name': 'BoolMulti', 'Default Value': False, 'Sources': [
                        {'Node Index': orig_node, 'Output Index': orig_out, 'Flags': []}, {'Node Index': gate_node, 'Output Index': gate_out, 'Flags': []}]},
                    {'Name': 'UpdateOnce', 'Default Value': False, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}
                ]}, 'Outputs': {'Bool': [{'Name': 'False', 'Is Output': False}, {'Name': 'True', 'Is Output': True}]}},
                'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': orig_node, 'Name': 'BoolMulti'}]}
            })
            final_node, final_out = and_idx, 1

        target_entry.update({'Node Index': final_node, 'Output Index': final_out, 'Flags': []})
        queries = target_node.setdefault('Queries', [])
        if orig_node >= 0 and orig_node in queries:
            queries[queries.index(orig_node)] = final_node
        elif final_node not in queries:
            queries.append(final_node)
        generic_plugs = target_node.setdefault('Plugs', {}).setdefault('Generic', [])
        for plug in generic_plugs:
            if plug.get('Name') == input_name:
                plug['Node Index'] = final_node
                break
        else:
            generic_plugs.append({'Node Index': final_node, 'Name': input_name})

    return _ainb_edit(raw, edit)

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

def apply_locked_doors(read_module, options, lock_info=None):
    if options.get('locked_doors', 'off') not in ('overworld', 'all'):
        return {}
    results = {}
    for path, (folder, door_index, input_name) in OVERWORLD_DOOR_MODULES.items():
        ring_flag, key_flags = overworld_lock_flags(folder)
        if key_flags and ring_flag:
            results[path] = lock_door_ainb(read_module(path), key_flags, ring_flag, door_index, input_name, lock_info=lock_info)
    return results

PADLOCK_OFFSETS: dict[str, tuple[str, float, float, float]] = {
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
DEFAULT_PADLOCK_OFFSET: tuple[str, float, float, float] = ('front', -0.725, 0.0, -0.02)

def _padlock_transform(rx: float, ry: float, rz: float, gyaml: str) -> tuple[list[float], float, float, float]:
    mode, lx, ly, lz = PADLOCK_OFFSETS.get(gyaml, DEFAULT_PADLOCK_OFFSET)
    flipped = abs(rx) > 2.0 and abs(rz) > 2.0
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

def patch_banc_padlocks(raw_byml, lock_info, path='', seen=None):
    if not lock_info:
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
        entry = lock_info.get((lock_gyaml, slot))
        if entry is None:
            continue
        seen[gyaml] = slot + 1
        h64, srt = entry[0], entry[1]
        lock_inst = entry[2] if len(entry) > 2 else f'Obj_DoorChainLock_A_01_{h64 & 0xffff:04x}'
        if h64 in existing_hashes:
            continue
        raw_rot = a.get('Rotate')
        rx, ry, rz = (float(raw_rot[0]), float(raw_rot[1]), float(raw_rot[2])) if raw_rot else (0.0, 0.0, 0.0)
        rot, lx, ly, lz = _padlock_transform(rx, ry, rz, gyaml)
        ry = rot[1]
        dx = math.cos(ry) * lx + math.sin(ry) * lz
        dy = ly
        dz = -math.sin(ry) * lx + math.cos(ry) * lz
        tx, ty, tz = a['Translate']
        pos = [float(tx) + dx, float(ty) + dy, float(tz) + dz]
        region_tag = path.split('/')[1] if (path and len(path.split('/')) > 2) else ''
        actors.append({
            'Bakeable': True,
            'Gyaml': 'Obj_DoorChainLock_A_01',
            'Hash': U64(h64),
            'InstanceName': lock_inst,
            'Phive': {'Placement': {'ID': U64(h64)}},
            'Presence': {'FlagName': unlock_flag(lock_inst), 'IsCheckLazy': True, 'IsNegation': True},
            'Rotate': rot,
            'SRTHash': U32(srt),
            'Translate': pos,
        })
        if len(entry) >= 6:
            lock_info.setdefault('_regions', {}).setdefault(region_tag, []).append((lock_inst, entry[3], entry[4]))
        existing_hashes.add(h64)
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

def patch_all_banc_padlocks(members, read_raw, lock_info):
    if not lock_info:
        return {}
    patched = {}
    seen_by_group: dict[tuple[str, str], dict] = {}
    for path in members:
        if not (path.startswith('Banc/') and path.endswith('.bcett.byml.zs')):
            continue
        if path.endswith('/KokiriForest_Adult_Dynamic.bcett.byml.zs'):
            continue
        group_key = _scene_era_key(path)
        if group_key not in seen_by_group:
            seen = {}
            if group_key[1] == 'Adult' and ('Obj_LakeHrl_Door_B_01', 1) in lock_info:
                seen['Obj_LakeHrl_Door_B_01'] = 1
            seen_by_group[group_key] = seen
        out = patch_banc_padlocks(read_raw(path), lock_info, path=path, seen=seen_by_group[group_key])
        if out is not None:
            patched[path] = out
    return patched

def build_padlock_pack(read_raw):
    """Center the A-button attention zone on Obj_DoorChainLock_A_01 for overworld doors."""
    from oot_rando.formats.inspect_resources import sarc
    pack_path = 'Pack/Actor/Obj_DoorChainLock_A_01.pack.zs'
    files = sarc(read_raw(pack_path))
    changed = False
    for member in sorted(files):
        if not (member.startswith('Attention/ClientParam/') and member.endswith('.bgyml')):
            continue
        doc = byml_codec.load(files[member])
        for check in doc.get('root', {}).get('CheckList', ()):
            if 'CheckTypeAngle' in check:
                check['CheckTypeAngle']['Angle'] = 180.0
            box = check.get('CheckTypeAreaBox')
            if isinstance(box, dict):
                if 'Offset' in box:
                    box['Offset']['X'] = 0.0
                if 'ModelMax' in box:
                    box['ModelMax']['X'] = 0.65
                    box['ModelMax']['Z'] = 0.35
                if 'ModelMin' in box:
                    box['ModelMin']['X'] = -0.65
                    box['ModelMin']['Z'] = -0.35
                if 'AttentionMax' in box:
                    box['AttentionMax']['Z'] = 0.35
                if 'AttentionMin' in box:
                    box['AttentionMin']['Z'] = -0.35
        files[member] = byml_codec.dump(doc)
        changed = True
    return {pack_path: byml_codec.build_sarc(files)} if changed else {}

def _str_eq_node(idx, node_a, out_a, literal, tag):
    return {
        'Node Type': 'UserDefined', 'Node Index': idx, 'Name': 'QueryMathEqualString',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/chainlock-ai/{tag}/eq')),
        'Flags': ['Is Query'], 'Queries': [node_a], 'Attachments': [],
        'Properties': {'Bool': [{'Name': 'OutputOnlyOnEnter', 'Default Value': False, 'Flags': []}]},
        'Parameters': {'Inputs': {'String': [
            {'Name': 'StringA', 'Default Value': '', 'Node Index': node_a, 'Output Index': out_a, 'Flags': []},
            {'Name': 'StringB', 'Default Value': literal, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}
        ]}, 'Outputs': {'Bool': [{'Name': 'Bool', 'Is Output': True}]}},
        'XLink Actions': [], 'Plugs': {'String': [{'Node Index': node_a, 'Name': 'StringA'}]}
    }

def _gd_bool_node(idx, flag_name, tag):
    return {
        'Node Type': 'UserDefined', 'Node Index': idx, 'Name': 'QueryGetGameDataBool',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/chainlock-ai/{tag}/gd')),
        'Flags': ['Is Query'], 'Queries': [], 'Attachments': [],
        'Properties': {'Bool': [
            {'Name': 'DispError', 'Default Value': False, 'Flags': []},
            {'Name': 'OutputOnlyOnEnter', 'Default Value': False, 'Flags': []}
        ]},
        'Parameters': {'Inputs': {
            'Int': [{'Name': 'GameDataIndex', 'Default Value': -1, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}],
            'String': [{'Name': 'GameDataName', 'Default Value': flag_name, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}],
            'Pointer': [{'Name': 'ParentStruct', 'Classname': 'const void', 'Default Value': None, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}]
        }, 'Outputs': {'Bool': [{'Name': 'Value', 'Is Output': True}]}},
        'XLink Actions': [], 'Plugs': {}
    }

def _and_node(idx, na, oa, nb, ob, tag):
    return {
        'Node Type': 'UserDefined', 'Node Index': idx, 'Name': 'QueryLogicalConjunction',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/chainlock-ai/{tag}/and')),
        'Flags': ['Is Query'], 'Queries': [na, nb], 'Attachments': [],
        'Properties': {'Bool': [{'Name': 'OutputOnlyOnEnter', 'Default Value': False, 'Flags': []}]},
        'Parameters': {'Inputs': {'Bool': [
            {'Name': 'ValueA', 'Default Value': False, 'Node Index': na, 'Output Index': oa, 'Flags': []},
            {'Name': 'ValueB', 'Default Value': False, 'Node Index': nb, 'Output Index': ob, 'Flags': []}
        ]}, 'Outputs': {'Bool': [{'Name': 'Result', 'Is Output': True}]}},
        'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': na, 'Name': 'ValueA'}, {'Node Index': nb, 'Name': 'ValueB'}]}
    }

def _or_node(idx, na, oa, nb, ob, tag):
    return {
        'Node Type': 'UserDefined', 'Node Index': idx, 'Name': 'QueryLogicalDisjunction',
        'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/chainlock-ai/{tag}/or')),
        'Flags': ['Is Query'], 'Queries': [na, nb], 'Attachments': [],
        'Properties': {'Bool': [{'Name': 'OutputOnlyOnEnter', 'Default Value': False, 'Flags': []}]},
        'Parameters': {'Inputs': {'Bool': [
            {'Name': 'ValueA', 'Default Value': False, 'Node Index': na, 'Output Index': oa, 'Flags': []},
            {'Name': 'ValueB', 'Default Value': False, 'Node Index': nb, 'Output Index': ob, 'Flags': []}
        ]}, 'Outputs': {'Bool': [{'Name': 'Result', 'Is Output': True}]}},
        'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': na, 'Name': 'ValueA'}, {'Node Index': nb, 'Name': 'ValueB'}]}
    }

def build_padlock_ai_pack(read_raw, lock_info):
    """Wire AI/DoorChainLock.root.ainb so overworld padlocks show A at close range, pop open & fade out, and unlock the door."""
    if not lock_info:
        return {}, {}
    import copy
    from oot_rando.formats.inspect_resources import sarc

    regions = lock_info.get('_regions') or {}
    if not regions:
        for k, e in lock_info.items():
            if not isinstance(k, tuple) or len(e) < 6:
                continue
            regions.setdefault('Overworld', []).append((e[2], e[3], e[4]))
    if not regions:
        return {}, {}

    ai_pack_path = 'Pack/AI.Global.Product.111.pack.zs'
    ai_files = sarc(read_raw(ai_pack_path))
    base_ai = ai_files.get('AI/DoorChainLock.root.ainb')
    if base_ai is None:
        return {}, {}

    seen_flags = []
    all_entries = []
    for entries in regions.values():
        for lock_inst, key_flags, ring_flag in entries:
            all_entries.append(lock_inst)
            for f in [ring_flag] + list(key_flags):
                if f and f not in seen_flags:
                    seen_flags.append(f)
    if not seen_flags:
        return {}, {}

    def edit(nodes):
        nodes[20]['Plugs']['Child'] = [c for c in nodes[20]['Plugs'].get('Child', []) if c.get('Node Index') != 21]
        flag_nodes = []
        for fi, fn in enumerate(seen_flags):
            idx = len(nodes)
            nodes.append(_gd_bool_node(idx, fn, f'key-{fi}'))
            flag_nodes.append(idx)

        any_key = (flag_nodes[0], 0)
        for fi, f_idx in enumerate(flag_nodes[1:], 1):
            or_idx = len(nodes)
            nodes.append(_or_node(or_idx, any_key[0], any_key[1], f_idx, 0, f'anykey-{fi}'))
            any_key = (or_idx, 0)

        n53 = nodes[53]
        n53['Parameters']['Inputs']['Bool'][0]['Sources'] = [{'Node Index': any_key[0], 'Output Index': any_key[1], 'Flags': []}]
        n53['Queries'] = [any_key[0]]
        n53['Plugs']['Generic'] = [{'Node Index': any_key[0], 'Name': 'MultiBool'}]

        press_idx = len(nodes)
        nodes.append(_and_node(press_idx, any_key[0], any_key[1], 35, 0, 'press-unlock'))

        n41 = nodes[41]
        n41['Parameters']['Inputs']['Bool'][0] = {'Name': 'ValueA', 'Default Value': False, 'Node Index': press_idx, 'Output Index': 0, 'Flags': []}
        n41['Parameters']['Inputs']['Bool'][1] = {'Name': 'ValueB', 'Default Value': True, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}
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
                'Bool': [{'Name': 'NoStarter', 'Default Value': False, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}],
                'String': [{'Name': 'EventName', 'Default Value': 'Common_Dungeon_OpenDoorChainLockMove<RandoOverworld_UnlockChain>', 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']}]
            }, 'Outputs': {'Bool': [{'Name': 'IsSuccess', 'Is Output': False}]}},
            'XLink Actions': [], 'Plugs': {}
        })
        nodes[14]['Plugs']['Child'].append({'Node Index': ev_idx, 'Name': ''})

        for idx_i, lock_inst in enumerate(all_entries):
            set_idx = len(nodes)
            set_node = copy.deepcopy(nodes[16])
            set_node['Node Index'] = set_idx
            set_node['GUID'] = str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/chainlock-ai/set-{idx_i}-{lock_inst}'))
            set_node['Queries'] = []
            set_node['Plugs'] = {}
            set_node['Properties']['Bool'][0]['Default Value'] = False
            set_node['Parameters']['Inputs']['String'][0] = {
                'Name': 'GameDataName', 'Default Value': f'IsUnlock.{lock_inst}',
                'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default']
            }
            set_node['Parameters']['Inputs']['Pointer'][0] = {
                'Name': 'ParentStruct', 'Classname': 'const void', 'Default Value': None,
                'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']
            }
            nodes.append(set_node)
            nodes[14]['Plugs']['Child'].append({'Node Index': set_idx, 'Name': ''})

    ai_files['AI/DoorChainLock.root.ainb'] = _ainb_edit(base_ai, edit)
    return {ai_pack_path: byml_codec.build_sarc(ai_files)}, {}


def build_padlock_unlock_flow(raw):
    """Add RandoOverworld_UnlockChain entry point calling only Event17 (EventDoorUnlockChain)."""
    import copy
    import evfl
    from evfl.util import make_index, make_rindex
    from oot_rando.patching.story_fixes import _Chart

    chart = _Chart(raw)
    if any(ep.name == 'RandoOverworld_UnlockChain' for ep in chart.chart.entry_points):
        return raw
    src = chart.event('Event17', 'ActionEvent')
    cloned = copy.deepcopy(src)
    cloned.name = 'RandoOverworld_UnlockChainEvent'
    cloned.data.actor = make_rindex(src.data.actor.v)
    cloned.data.actor_action = make_rindex(src.data.actor_action.v)
    cloned.data.nxt = make_index(None)
    chart.chart.events.append(cloned)
    chart.expected['RandoOverworld_UnlockChainEvent'] = dict(cloned.data.params.data) if cloned.data.params else {}
    ep = evfl.EntryPoint('RandoOverworld_UnlockChain')
    ep.main_event = make_index(cloned)
    chart.chart.entry_points.append(ep)
    out, _ = chart.write()
    return out
