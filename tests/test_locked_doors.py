"""Overworld locked doors, key specs, and AINB door-gating tests."""
import _src_path  # noqa: F401  (src on sys.path)
import unittest

import json
import math
from unittest import mock

import ainb
from oot_rando.catalog.keys import KEY_REGION_NAMES as FOLDER_DUNGEON, OVERWORLD_KEY_REGIONS, SHORT_FOLDER
from oot_rando.game.remake_world import actor_item, item_actor
from oot_rando.logic import rando_options
from oot_rando.patching import key_adapter as k
from oot_rando.patching import locked_doors as ld
from oot_rando.formats import byml_codec
from oot_rando.patching.soul_adapter import MAX_ACTOR_NAME


class _FakeAinb:
    """Lightweight AINB wrapper for testing _ainb_edit transforms without NUP files."""

    blackboard = False
    version = 0x404

    def __init__(self, doc):
        self._doc = doc

    def as_dict(self):
        return self._doc

    def to_binary(self):
        return json.dumps(self._doc).encode('utf-8')

    def write(self, writer):
        writer.write(json.dumps(self._doc).encode('utf-8'))


class LockedDoorsTests(unittest.TestCase):
    def test_option_validation(self):
        self.assertEqual(rando_options.validate({}, supported_only=True)['locked_doors'], 'off')
        for mode in ('off', 'overworld', 'all'):
            with self.subTest(mode=mode):
                self.assertEqual(
                    rando_options.validate({'locked_doors': mode}, supported_only=True)['locked_doors'],
                    mode,
                )

    def test_overworld_key_items_and_actor_lengths(self):
        for folder, count in OVERWORLD_KEY_REGIONS.items():
            with self.subTest(folder=folder):
                self.assertIn(folder, FOLDER_DUNGEON)
                key_name = k.small_key_item(folder)
                ring_name = k.ring_item(folder)
                code = SHORT_FOLDER.get(folder, folder)
                self.assertEqual(item_actor(key_name, 'HyruleField'), f'Item_SmallKey_{code}_1')
                self.assertEqual(item_actor(ring_name, 'HyruleField'), f'Item_KeyRing_{code}')
                self.assertEqual(actor_item(f'Item_SmallKey_{code}_1', ''), key_name)
                self.assertEqual(actor_item(f'Item_KeyRing_{code}', ''), ring_name)
                actors = k.overworld_key_actors(folder)
                self.assertEqual(len(actors), count)
                for actor in actors + [k.ring_actor(folder)]:
                    self.assertLessEqual(len(actor), MAX_ACTOR_NAME, actor)

    def test_overworld_key_specs_and_start_logic_items(self):
        for folder, count in OVERWORLD_KEY_REGIONS.items():
            with self.subTest(folder=folder):
                ring_specs = k.overworld_key_specs(folder, is_ring_item=True)
                self.assertEqual(len(ring_specs), 1)
                self.assertEqual(ring_specs[0]['actor'], k.ring_actor(folder))
                self.assertIn(FOLDER_DUNGEON[folder], ring_specs[0]['texts']('en')['Name'])

                key_specs = k.overworld_key_specs(folder, is_ring_item=False)
                self.assertEqual(len(key_specs), count)

        removed = k.start_logic_items({'shuffle_smallkeys': 'remove', 'locked_doors': 'overworld'})
        for folder, count in OVERWORLD_KEY_REGIONS.items():
            self.assertEqual(removed[k.small_key_item(folder)], count)

    def test_overworld_lock_flags_and_lock_door_ainb(self):
        ring_flag, key_flags = ld.overworld_lock_flags('KakarikoVillage')
        self.assertEqual(ring_flag, 'IsGet.Item_KeyRing_Kakariko')
        self.assertEqual(key_flags, [f'IsGet.Item_SmallKey_Kakariko_{i}' for i in range(1, 9)])

        sample_doc = {'Nodes': [{
            'Node Index': 0,
            'Name': 'ActorLogicDoor',
            'Parameters': {
                'Inputs': {'Bool': [{
                    'Name': 'DoSendAttention',
                    'Default Value': False,
                    'Node Index': -1,
                    'Output Index': 0,
                    'Flags': ['Uses Default'],
                }]},
                'Outputs': {'Bool': []},
            },
        }]}
        with mock.patch.object(ainb.AINB, 'from_binary', side_effect=lambda raw: _FakeAinb(json.loads(raw.decode('utf-8')))), \
             mock.patch.object(ainb.AINB, 'from_dict', side_effect=lambda doc: _FakeAinb(doc)):
            patched = ld.lock_door_ainb(json.dumps(sample_doc).encode('utf-8'), key_flags[0], ring_flag)
        nodes = json.loads(patched.decode('utf-8'))['Nodes']
        self.assertEqual(len(nodes), 6)
        self.assertEqual([n['Name'] for n in nodes[1:]], [
            'HoldGameDataGetBoolSimple',
            'HoldGameDataGetBoolSimple',
            'OperateBoolCount',
            'OperateCompareInt',
            'OperateOR',
        ])
        door_input = nodes[0]['Parameters']['Inputs']['Bool'][0]
        self.assertEqual(door_input['Node Index'], 5)
        self.assertEqual(door_input['Output Index'], 1)

    def test_apply_locked_doors_respects_option(self):
        sample_doc = {'Nodes': [{
            'Node Index': 0,
            'Name': 'ActorLogicDoor',
            'Properties': {'String': [{'Name': 'InstanceName', 'Default Value': 'Obj_Door_ShopAnything_657f', 'Flags': []}]},
            'Parameters': {
                'Inputs': {'Bool': [{
                    'Name': 'DoSendAttention',
                    'Default Value': False,
                    'Node Index': -1,
                    'Output Index': 0,
                    'Flags': ['Uses Default'],
                }]},
                'Outputs': {'Bool': []},
            },
        }]}
        raw = json.dumps(sample_doc).encode('utf-8')
        with mock.patch.object(ainb.AINB, 'from_binary', side_effect=lambda raw: _FakeAinb(json.loads(raw.decode('utf-8')))), \
             mock.patch.object(ainb.AINB, 'from_dict', side_effect=lambda doc: _FakeAinb(doc)):
            self.assertEqual(ld.apply_locked_doors(lambda _: b'', {'locked_doors': 'off'}), {})
            self.assertNotEqual(ld.apply_locked_doors(lambda _: raw, {'locked_doors': 'overworld'}), {})

    def test_padlock_transform_modes(self):
        cases = [
            ('Obj_Door_NPCHouseA', (0.0, 0.5, 0.0), [0.0, -0.5 + math.pi, 0.0], -0.725, 0.0, 0.06),
            ('Obj_Door_ShopTreasureBox', (0.0, 0.5, 0.0), [0.0, 0.5 + math.pi, 0.0], 0.725, 0.0, -0.02),
            ('Obj_Door_ShopHitTarget', (3.0, 0.5, 3.0), [0.0, -0.5, 0.0], 0.725, 0.0, -0.04),
            ('Obj_Door_ShopHitTarget_Kakariko', (3.0, 0.5, 3.0), [0.0, -0.5, 0.0], 0.725, 0.0, -0.04),
            ('Obj_Door_ShopHitTarget_Kakariko', (0.0, 0.5, 0.0), [0.0, 0.5, 0.0], 0.725, 0.0, -0.04),
            ('Obj_Door_ShopBombChu', (0.0, 0.5, 0.0), [0.0, 0.5 + math.pi, 0.0], -0.725, 0.0, -0.02),
            ('Obj_Kakariko_Door_A_08', (0.0, 0.5, 0.0), [0.0, 0.5, 0.0], -0.725, 0.0, 0.04),
            ('Obj_Unknown_Door', (0.0, 0.5, 0.0), [0.0, 0.5, 0.0], -0.725, 0.0, -0.02),
        ]
        for gyaml, (rx, ry, rz), expected_rot, lx, ly, lz in cases:
            with self.subTest(gyaml=gyaml):
                rot, out_lx, out_ly, out_lz = ld._padlock_transform(rx, ry, rz, gyaml)
                self.assertEqual(rot, expected_rot)
                self.assertEqual((out_lx, out_ly, out_lz), (lx, ly, lz))

    def test_lock_door_ainb_with_lock_info(self):
        sample_doc = {'Nodes': [{
            'Node Index': 0,
            'Name': 'ActorLogicDoor',
            'Properties': {'String': [{'Name': 'InstanceName', 'Default Value': 'Obj_Door_ShopAnything_657f', 'Flags': []}]},
            'Parameters': {
                'Inputs': {'Bool': [{
                    'Name': 'DoSendAttention',
                    'Default Value': False,
                    'Node Index': -1,
                    'Output Index': 0,
                    'Flags': ['Uses Default'],
                }]},
                'Outputs': {'Bool': []},
            },
        }]}
        lock_info = {}
        with mock.patch.object(ainb.AINB, 'from_binary', side_effect=lambda raw: _FakeAinb(json.loads(raw.decode('utf-8')))), \
             mock.patch.object(ainb.AINB, 'from_dict', side_effect=lambda doc: _FakeAinb(doc)):
            patched = ld.lock_door_ainb(
                json.dumps(sample_doc).encode('utf-8'),
                ['IsGet.Item_SmallKey_Market_1'],
                'IsGet.Item_KeyRing_Market',
                1,
                'DoSendAttention',
                lock_info=lock_info,
            )
        nodes = json.loads(patched.decode('utf-8'))['Nodes']
        self.assertEqual(len(nodes), 8)
        self.assertEqual([n['Name'] for n in nodes[6:]], ['OperateInvertBool', 'ActorLogicSimpleActor'])
        self.assertIn(('Obj_Door_ShopAnything', 0), lock_info)
        padlock_node = nodes[-1]
        self.assertEqual(
            padlock_node['Properties']['String'][0]['Default Value'],
            f'Obj_HrlCity_Shop_DoorChainLock_A_01_{lock_info[("Obj_Door_ShopAnything", 0)][0] & 0xffff:04x}',
        )

    def test_patch_banc_padlocks(self):
        h64, srt, _ = ld._padlock_ids('Obj_Door_ShopAnything#0')
        lock_info = {('Obj_Door_ShopAnything', 0): (h64, srt)}

        def banc_doc(actors):
            return byml_codec.dump({'endian': '<', 'version': 7, 'root': {'Actors': actors}})

        base_actor = {
            'Hash': 1,
            'Gyaml': 'Obj_Door_ShopAnything',
            'Translate': [1.0, 2.0, 3.0],
            'Rotate': [0.0, 0.0, 0.0],
        }

        out = ld.patch_banc_padlocks(banc_doc([dict(base_actor)]), lock_info)
        self.assertIsNotNone(out)
        actors = byml_codec.load(out)['root']['Actors']
        self.assertEqual(len(actors), 2)
        self.assertEqual(actors[1]['Gyaml'], 'Obj_HrlCity_Shop_DoorChainLock_A_01')
        self.assertEqual(int(actors[1]['Hash']), h64)

        out = ld.patch_banc_padlocks(banc_doc([dict(base_actor, Gyaml='Obj_Kakariko_Door_A_09')]), lock_info)
        self.assertIsNone(out)

        out = ld.patch_banc_padlocks(banc_doc([dict(base_actor, Gyaml='Obj_Kakariko_Door_A_08')]), lock_info)
        self.assertIsNone(out)

        out = ld.patch_banc_padlocks(banc_doc([dict(base_actor, Hash=byml_codec.U64(h64))]), lock_info)
        self.assertIsNone(out)

        self.assertIsNone(ld.patch_banc_padlocks(banc_doc([dict(base_actor)]), {}))

    def test_patch_all_banc_padlocks_shares_slots_across_files(self):
        lock_info = {
            ('Obj_Door_ShopAnything', 0): ld._padlock_ids('Obj_Door_ShopAnything#0')[:2],
            ('Obj_Door_ShopAnything', 1): ld._padlock_ids('Obj_Door_ShopAnything#1')[:2],
        }

        def banc_doc(actors):
            return byml_codec.dump({'endian': '<', 'version': 7, 'root': {'Actors': actors}})

        def door(h):
            return {
                'Hash': h,
                'Gyaml': 'Obj_Door_ShopAnything',
                'Translate': [1.0, 2.0, 3.0],
                'Rotate': [0.0, 0.0, 0.0],
            }

        members = ['Banc/Market.bcett.byml.zs', 'Banc/Kakariko.bcett.byml.zs', 'Text/Market.bctext.byml.zs']
        docs = {
            'Banc/Market.bcett.byml.zs': banc_doc([door(1)]),
            'Banc/Kakariko.bcett.byml.zs': banc_doc([door(2)]),
        }

        patched = ld.patch_all_banc_padlocks(members, lambda p: docs[p], lock_info)
        self.assertEqual(sorted(patched), ['Banc/Kakariko.bcett.byml.zs', 'Banc/Market.bcett.byml.zs'])

        market = byml_codec.load(patched['Banc/Market.bcett.byml.zs'])['root']['Actors']
        kakariko = byml_codec.load(patched['Banc/Kakariko.bcett.byml.zs'])['root']['Actors']
        self.assertEqual(len(market), 2)
        self.assertEqual(len(kakariko), 2)
        self.assertEqual(int(market[1]['Hash']), lock_info[('Obj_Door_ShopAnything', 0)][0])
        self.assertEqual(int(kakariko[1]['Hash']), lock_info[('Obj_Door_ShopAnything', 1)][0])

        # A per-document counter would restart at slot 0 and reuse the Market hash.
        self.assertEqual(ld.patch_all_banc_padlocks(members, lambda p: docs[p], {}), {})
