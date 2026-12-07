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
    inst = f'Obj_HrlCity_Shop_DoorChainLock_A_01_{h64 & 0xffff:04x}'
    return h64, srt, inst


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
        door_inst = _door_instance_name(nodes)
        if door_inst:
            gyaml = door_inst.rsplit('_', 1)[0]
            slot = 0
            if lock_info is not None:
                slot = sum(1 for (g, _) in lock_info if g == gyaml)
            h64, srt, lock_inst = _padlock_ids(f'{gyaml}#{slot}')
            if lock_info is not None:
                lock_info[(gyaml, slot)] = (h64, srt)
            inv_idx = len(nodes)
            nodes.append({
                'Node Type': 'UserDefined', 'Node Index': inv_idx, 'Name': 'OperateInvertBool',
                'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{door_inst}/inv')),
                'Flags': ['Is Query'], 'Queries': [or_idx], 'Attachments': [], 'Properties': {},
                'Parameters': {'Inputs': {'Bool': [
                    {'Name': 'Bool', 'Default Value': False, 'Node Index': or_idx, 'Output Index': 1, 'Flags': []}]},
                    'Outputs': {'Bool': [{'Name': 'Bool', 'Is Output': True}]}},
                'XLink Actions': [], 'Plugs': {'Generic': [{'Node Index': or_idx, 'Name': 'Bool'}]}
            })
            lock_idx = len(nodes)
            nodes.append({
                'Node Type': 'UserDefined', 'Node Index': lock_idx, 'Name': 'ActorLogicSimpleActor',
                'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{door_inst}/padlock')),
                'Flags': ['Is Query'], 'Queries': [inv_idx, or_idx], 'Attachments': [],
                'Properties': {'String': [{'Name': 'InstanceName', 'Default Value': lock_inst, 'Flags': []}]},
                'Parameters': {'Inputs': {'Bool': [
                    {'Name': 'Logic_Create', 'Default Value': True, 'Node Index': inv_idx, 'Output Index': 0, 'Flags': []},
                    {'Name': 'Logic_Delete', 'Default Value': False, 'Node Index': or_idx, 'Output Index': 1, 'Flags': []},
                    {'Name': 'RespawnTrigger', 'Default Value': False, 'Node Index': -1, 'Output Index': 0, 'Flags': ['Uses Default', 'Is Output']}
                ]}, 'Outputs': {'Bool': [{'Name': 'Dead', 'Is Output': False}, {'Name': 'Logic_Alive', 'Is Output': False}]}},
                'XLink Actions': [], 'Plugs': {'Generic': [
                    {'Node Index': inv_idx, 'Name': 'Logic_Create'}, {'Node Index': or_idx, 'Name': 'Logic_Delete'}]}
            })

        orig_node, orig_out = target_entry.get('Node Index', -1), target_entry.get('Output Index', 0)
        final_node, final_out = or_idx, 1
        if orig_node >= 0:
            and_idx = len(nodes)
            nodes.append({
                'Node Type': 'UserDefined', 'Node Index': and_idx, 'Name': 'OperateAND',
                'GUID': str(uuid.uuid5(uuid.NAMESPACE_URL, f'oot-rando/locked-door/{ring_flag}/{door_index}/and')),
                'Flags': ['Is Query'], 'Queries': [orig_node, or_idx], 'Attachments': [], 'Properties': {},
                'Parameters': {'Inputs': {'Bool': [
                    {'Name': 'BoolMulti', 'Default Value': False, 'Sources': [
                        {'Node Index': orig_node, 'Output Index': orig_out, 'Flags': []}, {'Node Index': or_idx, 'Output Index': 1, 'Flags': []}]},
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


# (rot_mode, lx, ly, lz) per door gyaml.
# rot_mode: 'npc' -> -ry + pi | 'shop' -> ry + pi | 'default' -> -ry if flipped (|rx|>2 & |rz|>2) else ry
PADLOCK_OFFSETS: dict[str, tuple[str, float, float, float]] = {
    'Obj_Door_NPCHouseA': ('npc', -0.725, 0.0, 0.06),
    'Obj_Door_ShopTreasureBox': ('shop', 0.725, 0.0, -0.02),
    'Obj_Door_ShopBombChu': ('shop', -0.725, 0.0, -0.02),
    'Obj_Door_ShopHitTarget': ('default', 0.725, 0.0, -0.04),
    'Obj_Door_ShopHitTarget_Kakariko': ('default', 0.725, 0.0, -0.04),
    'Obj_Kakariko_Door_A_08': ('default', -0.725, 0.0, 0.04),
    'Obj_Kakariko_Door_A_06': ('default', -0.725, 0.0, 0.06),
}
DEFAULT_PADLOCK_OFFSET: tuple[str, float, float, float] = ('default', -0.725, 0.0, -0.02)


def _padlock_transform(rx: float, ry: float, rz: float, gyaml: str) -> tuple[list[float], float, float, float]:
    """Return ``(rotate, lx, ly, lz)`` for a padlock attached to ``gyaml``."""
    mode, lx, ly, lz = PADLOCK_OFFSETS.get(gyaml, DEFAULT_PADLOCK_OFFSET)
    if mode == 'npc':
        out_ry = -ry + math.pi
    elif mode == 'shop':
        out_ry = ry + math.pi
    elif abs(rx) > 2.0 and abs(rz) > 2.0:
        out_ry = -ry
    else:
        out_ry = ry
    return [0.0, out_ry, 0.0], lx, ly, lz


def patch_banc_padlocks(raw_byml, lock_info, path='', seen=None):
    """Add padlock actors to a BANC document for every entry in ``lock_info``.

    ``seen`` maps a door ``gyaml`` to the next slot to assign. Pass a single dict
    across several BANC documents to keep slot numbering global, matching the
    sequence ``lock_door_ainb`` records into ``lock_info``.
    """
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
        if gyaml == 'Obj_Kakariko_Door_A_09' and 'Adult' in path:
            gyaml = 'Obj_Kakariko_Door_A_08'
        elif gyaml == 'Obj_Kakariko_Door_A_08':
            continue
        slot = seen.get(gyaml, 0)
        if (gyaml, slot) not in lock_info:
            continue
        seen[gyaml] = slot + 1
        h64, srt = lock_info[(gyaml, slot)]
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
        actors.append({
            'Bakeable': True,
            'Gyaml': 'Obj_HrlCity_Shop_DoorChainLock_A_01',
            'Hash': U64(h64),
            'Phive': {'Placement': {'ID': U64(h64)}},
            'Rotate': rot,
            'SRTHash': U32(srt),
            'Translate': [float(tx) + dx, float(ty) + dy, float(tz) + dz],
        })
        existing_hashes.add(h64)
        added = True
    return byml_codec.dump(doc) if added else None


def patch_all_banc_padlocks(members, read_raw, lock_info):
    if not lock_info:
        return {}
    patched = {}
    seen = {}
    for path in members:
        if path.startswith('Banc/') and path.endswith('.bcett.byml.zs'):
            out = patch_banc_padlocks(read_raw(path), lock_info, path=path, seen=seen)
            if out is not None:
                patched[path] = out
    return patched
