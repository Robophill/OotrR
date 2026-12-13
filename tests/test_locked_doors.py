"""Overworld locked doors, key specs, and AINB door-gating tests."""
import _src_path  # noqa: F401  (src on sys.path)
import unittest

import json
import math
import tempfile
from pathlib import Path
from unittest import mock

import ainb
from oot_rando.catalog.keys import KEY_REGION_NAMES as FOLDER_DUNGEON, OVERWORLD_KEY_REGIONS, SHORT_FOLDER
from oot_rando.game.remake_world import actor_item, item_actor
from oot_rando.logic import rando_options
from oot_rando.patching import key_adapter as k
from oot_rando.patching import locked_doors as ld
from oot_rando.formats import byml_codec
from oot_rando.patching.soul_adapter import MAX_ACTOR_NAME
from oot_rando.randomizer import settings_string
from oot_rando.randomizer.randomizer_core import Settings
from oot_rando.randomizer.spoiler_report import load_report, render_text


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
                'Outputs': {'Bool': [{'Name': 'IsOpenDoor', 'Is Output': True}]},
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
                'Outputs': {'Bool': [{'Name': 'IsOpenDoor', 'Is Output': True}]},
            },
        }]}
        raw = json.dumps(sample_doc).encode('utf-8')
        with mock.patch.object(ainb.AINB, 'from_binary', side_effect=lambda raw: _FakeAinb(json.loads(raw.decode('utf-8')))), \
             mock.patch.object(ainb.AINB, 'from_dict', side_effect=lambda doc: _FakeAinb(doc)):
            self.assertEqual(ld.apply_locked_doors(lambda _: b'', {'locked_doors': 'off'}), {})
            self.assertNotEqual(ld.apply_locked_doors(lambda _: raw, {'locked_doors': 'overworld'}), {})

    def test_padlock_offsets_are_calibrated(self):
        """Spot-check the calibrated exterior offsets for overworld doors."""
        expected = {
            'Obj_Kakariko_Door_A_08': ('yaw_flip', 0.725, 0.0, 0.22),
            'Obj_Kakariko_Door_A_09': ('yaw_flip', 0.725, 0.0, 0.22),
            'Obj_Kakariko_Door_A_06': ('yaw_flip', 0.725, 0.0, 0.22),
            'Obj_Kakariko_Door_A_07': ('yaw_flip', 0.725, 0.0, 0.22),
            'Obj_Kakariko_Door_A_02': ('yaw_flip', 0.725, 0.0, 0.22),
            'Obj_LonLon_Door_A_01': ('yaw_flip', 0.725, 0.0, 0.22),
            'Obj_LakeHrl_Door_B_01': ('yaw_flip', 0.725, 0.0, 0.22),
            'Obj_Kokiri_Door_A_03': ('front', -0.85, -0.30, -0.02),
        }
        for gyaml, entry in expected.items():
            with self.subTest(gyaml=gyaml):
                self.assertEqual(ld.PADLOCK_OFFSETS[gyaml], entry)

    def test_padlock_transform_modes(self):
        cases = [
            ('Obj_Door_NPCHouseA', (0.0, 0.5, 0.0), [0.0, -0.5 + math.pi, 0.0], -0.725, 0.0, 0.06),
            ('Obj_Door_ShopTreasureBox', (0.0, 0.5, 0.0), [0.0, 0.5 + math.pi, 0.0], 0.725, 0.0, -0.02),
            ('Obj_Door_ShopHitTarget', (3.0, 0.5, 3.0), [0.0, -0.5, 0.0], 0.725, 0.0, -0.04),
            ('Obj_Door_ShopHitTarget_Kakariko', (3.0, 0.5, 3.0), [0.0, -0.5, 0.0], 0.725, 0.0, -0.04),
            ('Obj_Door_ShopHitTarget_Kakariko', (0.0, 0.5, 0.0), [0.0, 0.5, 0.0], 0.725, 0.0, -0.04),
            ('Obj_Door_ShopBombChu', (0.0, 0.5, 0.0), [0.0, 0.5 + math.pi, 0.0], -0.725, 0.0, -0.02),
            # yaw_flip keeps the yaw and adds a 180° flip.
            ('Obj_Kakariko_Door_A_08', (0.0, 0.5, 0.0), [0.0, 0.5 + math.pi, 0.0], 0.725, 0.0, 0.22),
            ('Obj_Kakariko_Door_A_09', (0.0, 0.5, 0.0), [0.0, 0.5 + math.pi, 0.0], 0.725, 0.0, 0.22),
            ('Obj_Kakariko_Door_A_06', (0.0, 0.5, 0.0), [0.0, 0.5 + math.pi, 0.0], 0.725, 0.0, 0.22),
            ('Obj_Kakariko_Door_A_07', (0.0, 0.5, 0.0), [0.0, 0.5 + math.pi, 0.0], 0.725, 0.0, 0.22),
            ('Obj_Kakariko_Door_A_02', (0.0, 0.5, 0.0), [0.0, 0.5 + math.pi, 0.0], 0.725, 0.0, 0.22),
            # Non-flipped Kokiri door keeps the offset as-is.
            ('Obj_Kokiri_Door_A_03', (0.0, 0.5, 0.0), [0.0, 0.5, 0.0], -0.85, -0.30, -0.02),
            # Z-flipped Kokiri doors pin lx/lz and flip the yaw outward.
            ('Obj_Kokiri_Door_A_03', (math.pi, 0.5, math.pi), [0.0, -0.5 + math.pi, 0.0], -0.85, -0.30, 0.02),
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
                'Outputs': {'Bool': [{'Name': 'IsOpenDoor', 'Is Output': True}]},
            },
        }]}
        lock_info = ld.LockRegistry()
        with mock.patch.object(ainb.AINB, 'from_binary', side_effect=lambda raw: _FakeAinb(json.loads(raw.decode('utf-8')))), \
             mock.patch.object(ainb.AINB, 'from_dict', side_effect=lambda doc: _FakeAinb(doc)):
            patched = ld.lock_door_ainb(
                json.dumps(sample_doc).encode('utf-8'),
                ['IsGet.Item_SmallKey_Market_1'],
                'IsGet.Item_KeyRing_Market',
                1,
                'DoSendAttention',
                registry=lock_info,
            )
        nodes = json.loads(patched.decode('utf-8'))['Nodes']
        self.assertEqual(len(nodes), 7)
        self.assertEqual([n['Name'] for n in nodes[6:]], ['TriggerGameDataSetBoolTrue'])
        self.assertIn(('Obj_Door_ShopAnything', 0), lock_info)
        padlock_node = nodes[6]
        self.assertEqual(
            padlock_node['Parameters']['Inputs']['String'][0]['Default Value'],
            f'IsUnlock.Obj_DoorChainLock_A_01_{lock_info[("Obj_Door_ShopAnything", 0)][0] & 0xffff:04x}',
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
        self.assertEqual(actors[1]['Gyaml'], 'Obj_DoorChainLock_A_01')
        self.assertEqual(int(actors[1]['Hash']), h64)

        # An unknown gyaml with no lock_info entry is skipped.
        out = ld.patch_banc_padlocks(banc_doc([dict(base_actor, Gyaml='Obj_Unknown_Door')]), lock_info)
        self.assertIsNone(out)

        # Obj_Kakariko_Door_A_08 matches directly when present in lock_info.
        h64_k2, srt_k2, _ = ld._padlock_ids('Obj_Kakariko_Door_A_08#0')
        lock_info_with_skulltula = {('Obj_Door_ShopAnything', 0): (h64, srt), ('Obj_Kakariko_Door_A_08', 0): (h64_k2, srt_k2)}
        out = ld.patch_banc_padlocks(banc_doc([dict(base_actor, Gyaml='Obj_Kakariko_Door_A_08')]), lock_info_with_skulltula)
        self.assertIsNotNone(out)
        actors = byml_codec.load(out)['root']['Actors']
        self.assertEqual(len(actors), 2)
        self.assertEqual(int(actors[1]['Hash']), h64_k2)

        out = ld.patch_banc_padlocks(banc_doc([dict(base_actor, Hash=byml_codec.U64(h64))]), lock_info)
        self.assertIsNone(out)

        self.assertIsNone(ld.patch_banc_padlocks(banc_doc([dict(base_actor)]), {}))

    def test_patch_banc_padlocks_child_skulltula_uses_adult_slot(self):
        """The Child Skulltula House borrows the Adult module's padlock but keeps its own offset."""
        h64, srt, _ = ld._padlock_ids('Obj_Kakariko_Door_A_08#0')
        lock_info = {('Obj_Kakariko_Door_A_08', 0): (h64, srt)}

        def banc_doc(actors):
            return byml_codec.dump({'endian': '<', 'version': 7, 'root': {'Actors': actors}})

        door = {
            'Hash': 1,
            'Gyaml': 'Obj_Kakariko_Door_A_09',
            'Translate': [1.0, 2.0, 3.0],
            'Rotate': [0.0, 0.5, 0.0],
        }

        out = ld.patch_banc_padlocks(banc_doc([dict(door)]), lock_info)
        self.assertIsNotNone(out)
        actors = byml_codec.load(out)['root']['Actors']
        self.assertEqual(len(actors), 2)
        self.assertEqual(int(actors[1]['Hash']), h64)

        # yaw_flip gives out_ry = ry + pi, with lx 0.725 and lz 0.22.
        ry = 0.5
        out_ry = ry + math.pi
        dx = math.cos(out_ry) * 0.725 + math.sin(out_ry) * 0.22
        dz = -math.sin(out_ry) * 0.725 + math.cos(out_ry) * 0.22
        self.assertAlmostEqual(float(actors[1]['Translate'][0]), 1.0 + dx, places=6)
        self.assertAlmostEqual(float(actors[1]['Translate'][1]), 2.0, places=6)
        self.assertAlmostEqual(float(actors[1]['Translate'][2]), 3.0 + dz, places=6)

    def test_patch_all_banc_padlocks_skips_kokiri_forest_adult_dynamic(self):
        """Link's House door must not consume slot 0 of the locked Kokiri houses."""
        lock_info = {
            ('Obj_Kokiri_Door_A_03', i): ld._padlock_ids(f'Obj_Kokiri_Door_A_03#{i}')[:2]
            for i in range(4)
        }

        def banc_doc(actors):
            return byml_codec.dump({'endian': '<', 'version': 7, 'root': {'Actors': actors}})

        def door(h):
            return {
                'Hash': h,
                'Gyaml': 'Obj_Kokiri_Door_A_03',
                'Translate': [1.0, 2.0, 3.0],
                'Rotate': [0.0, 0.5, 0.0],
            }

        members = [
            'Banc/KokiriForest_Adult_Static.bcett.byml.zs',
            'Banc/KokiriForest/KokiriForest_Adult_Dynamic.bcett.byml.zs',
        ]
        docs = {
            'Banc/KokiriForest_Adult_Static.bcett.byml.zs': banc_doc([door(1), door(2)]),
            'Banc/KokiriForest/KokiriForest_Adult_Dynamic.bcett.byml.zs': banc_doc([door(3)]),
        }

        patched = ld.patch_all_banc_padlocks(members, lambda p: docs[p], lock_info)
        self.assertEqual(sorted(patched), ['Banc/KokiriForest_Adult_Static.bcett.byml.zs'])

        static = byml_codec.load(patched['Banc/KokiriForest_Adult_Static.bcett.byml.zs'])['root']['Actors']
        self.assertEqual(len(static), 4)
        # Slots 0..3 go to the Static file's doors, not shifted by Link's House.
        self.assertEqual(int(static[2]['Hash']), lock_info[('Obj_Kokiri_Door_A_03', 0)][0])
        self.assertEqual(int(static[3]['Hash']), lock_info[('Obj_Kokiri_Door_A_03', 1)][0])

    def test_patch_all_banc_padlocks_skips_kokiri_forest_adult_dynamic_pair(self):
        """The Kokiri Forest Adult Dynamic file is skipped entirely, Static still patched."""
        lock_info = {
            ('Obj_Door_ShopAnything', 0): ld._padlock_ids('Obj_Door_ShopAnything#0')[:2],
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

        members = [
            'Banc/KokiriForest_Adult_Static.bcett.byml.zs',
            'Banc/KokiriForest/KokiriForest_Adult_Dynamic.bcett.byml.zs',
        ]
        docs = {
            'Banc/KokiriForest_Adult_Static.bcett.byml.zs': banc_doc([door(1)]),
            'Banc/KokiriForest/KokiriForest_Adult_Dynamic.bcett.byml.zs': banc_doc([door(2)]),
        }

        patched = ld.patch_all_banc_padlocks(members, lambda p: docs[p], lock_info)
        self.assertEqual(sorted(patched), ['Banc/KokiriForest_Adult_Static.bcett.byml.zs'])

    def test_patch_all_banc_padlocks_shares_slots_across_files(self):
        """Static+Dynamic of the same scene/era share a slot counter."""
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

        # Static and Dynamic of the same scene/era group together.
        members = [
            'Banc/LonLonRanch_Adult_Static.bcett.byml.zs',
            'Banc/LonLonRanch_Adult_Dynamic.bcett.byml.zs',
            'Text/Market.bctext.byml.zs',  # non-BANC, ignored
        ]
        docs = {
            'Banc/LonLonRanch_Adult_Static.bcett.byml.zs': banc_doc([door(1)]),
            'Banc/LonLonRanch_Adult_Dynamic.bcett.byml.zs': banc_doc([door(2)]),
        }

        patched = ld.patch_all_banc_padlocks(members, lambda p: docs[p], lock_info)
        self.assertEqual(sorted(patched), [
            'Banc/LonLonRanch_Adult_Dynamic.bcett.byml.zs',
            'Banc/LonLonRanch_Adult_Static.bcett.byml.zs',
        ])

        static = byml_codec.load(patched['Banc/LonLonRanch_Adult_Static.bcett.byml.zs'])['root']['Actors']
        dynamic = byml_codec.load(patched['Banc/LonLonRanch_Adult_Dynamic.bcett.byml.zs'])['root']['Actors']
        self.assertEqual(len(static), 2)
        self.assertEqual(len(dynamic), 2)
        # Both share the same seen dict, so slots 0 and 1 are used sequentially.
        self.assertEqual(int(static[1]['Hash']), lock_info[('Obj_Door_ShopAnything', 0)][0])
        self.assertEqual(int(dynamic[1]['Hash']), lock_info[('Obj_Door_ShopAnything', 1)][0])

        # Empty lock_info returns nothing.
        self.assertEqual(ld.patch_all_banc_padlocks(members, lambda p: docs[p], {}), {})

    def test_patch_all_banc_padlocks_separate_eras_get_fresh_slots(self):
        """Child and Adult eras each start their own slot counter."""
        lock_info = {
            ('Obj_Door_ShopAnything', 0): ld._padlock_ids('Obj_Door_ShopAnything#0')[:2],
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

        members = [
            'Banc/Kakariko_Child_Static.bcett.byml.zs',
            'Banc/Kakariko_Adult_Static.bcett.byml.zs',
        ]
        docs = {
            'Banc/Kakariko_Child_Static.bcett.byml.zs': banc_doc([door(1)]),
            'Banc/Kakariko_Adult_Static.bcett.byml.zs': banc_doc([door(2)]),
        }

        patched = ld.patch_all_banc_padlocks(members, lambda p: docs[p], lock_info)
        self.assertEqual(sorted(patched), [
            'Banc/Kakariko_Adult_Static.bcett.byml.zs',
            'Banc/Kakariko_Child_Static.bcett.byml.zs',
        ])

        child = byml_codec.load(patched['Banc/Kakariko_Child_Static.bcett.byml.zs'])['root']['Actors']
        adult = byml_codec.load(patched['Banc/Kakariko_Adult_Static.bcett.byml.zs'])['root']['Actors']
        # Each era starts at slot 0 independently.
        self.assertEqual(len(child), 2)
        self.assertEqual(len(adult), 2)
        self.assertEqual(int(child[1]['Hash']), lock_info[('Obj_Door_ShopAnything', 0)][0])
        self.assertEqual(int(adult[1]['Hash']), lock_info[('Obj_Door_ShopAnything', 0)][0])

    def test_patch_all_banc_padlocks_lake_hylia_adult_slot(self):
        """Adult Lake Hylia uses the shared module's slot 1, Child keeps slot 0."""
        lock_info = {
            ('Obj_LakeHrl_Door_B_01', 0): ld._padlock_ids('Obj_LakeHrl_Door_B_01#0')[:2],
            ('Obj_LakeHrl_Door_B_01', 1): ld._padlock_ids('Obj_LakeHrl_Door_B_01#1')[:2],
        }

        def banc_doc(actors):
            return byml_codec.dump({'endian': '<', 'version': 7, 'root': {'Actors': actors}})

        def door(h):
            return {
                'Hash': h,
                'Gyaml': 'Obj_LakeHrl_Door_B_01',
                'Translate': [1.0, 2.0, 3.0],
                'Rotate': [0.0, 0.0, 0.0],
            }

        members = [
            'Banc/HyruleField_Child_Static.bcett.byml.zs',
            'Banc/HyruleField_Adult_Static.bcett.byml.zs',
        ]
        docs = {
            'Banc/HyruleField_Child_Static.bcett.byml.zs': banc_doc([door(1)]),
            'Banc/HyruleField_Adult_Static.bcett.byml.zs': banc_doc([door(2)]),
        }

        patched = ld.patch_all_banc_padlocks(members, lambda p: docs[p], lock_info)
        self.assertEqual(sorted(patched), [
            'Banc/HyruleField_Adult_Static.bcett.byml.zs',
            'Banc/HyruleField_Child_Static.bcett.byml.zs',
        ])

        child = byml_codec.load(patched['Banc/HyruleField_Child_Static.bcett.byml.zs'])['root']['Actors']
        adult = byml_codec.load(patched['Banc/HyruleField_Adult_Static.bcett.byml.zs'])['root']['Actors']
        self.assertEqual(len(child), 2)
        self.assertEqual(len(adult), 2)
        # Child era starts at slot 0; Adult era is seeded to the Adult prefab slot.
        self.assertEqual(int(child[1]['Hash']), lock_info[('Obj_LakeHrl_Door_B_01', 0)][0])
        self.assertEqual(int(adult[1]['Hash']), lock_info[('Obj_LakeHrl_Door_B_01', 1)][0])

    def test_patch_all_banc_padlocks_kakariko_adult_dynamic_gets_own_slots(self):
        """Adult Kakariko Potion Shop is patched using its own per-era slot counter."""
        lock_info = {
            ('Obj_Kakariko_Door_A_02', 0): ld._padlock_ids('Obj_Kakariko_Door_A_02#0')[:2],
        }

        def banc_doc(actors):
            return byml_codec.dump({'endian': '<', 'version': 7, 'root': {'Actors': actors}})

        def door(h, gyaml='Obj_Kakariko_Door_A_02'):
            return {
                'Hash': h,
                'Gyaml': gyaml,
                'Translate': [1.0, 2.0, 3.0],
                'Rotate': [0.0, 0.5, 0.0],
            }

        members = [
            'Banc/KakarikoVillage_Child_Static.bcett.byml.zs',
            'Banc/KakarikoVillage_Adult_Dynamic.bcett.byml.zs',
        ]
        docs = {
            # The Child file holds a door with no lock_info entry, so it is left alone.
            'Banc/KakarikoVillage_Child_Static.bcett.byml.zs': banc_doc([door(1, 'Obj_Kakariko_Door_A_09')]),
            'Banc/KakarikoVillage_Adult_Dynamic.bcett.byml.zs': banc_doc([door(2)]),
        }

        patched = ld.patch_all_banc_padlocks(members, lambda p: docs[p], lock_info)
        self.assertEqual(sorted(patched), ['Banc/KakarikoVillage_Adult_Dynamic.bcett.byml.zs'])

        adult = byml_codec.load(patched['Banc/KakarikoVillage_Adult_Dynamic.bcett.byml.zs'])['root']['Actors']
        self.assertEqual(len(adult), 2)
        # Slot 0 of the Adult era, not shifted by any Child-era door.
        self.assertEqual(int(adult[1]['Hash']), lock_info[('Obj_Kakariko_Door_A_02', 0)][0])

    def test_scene_era_key_parsing(self):
        """Verify _scene_era_key extracts correct (scene, era) tuples."""
        cases = [
            ('Banc/KokiriForest_Adult_Static.bcett.byml.zs', ('KokiriForest', 'Adult')),
            ('Banc/KokiriForest/KokiriForest_Adult_Dynamic.bcett.byml.zs', ('KokiriForest', 'Adult')),
            ('Banc/Kakariko_Child_Static.bcett.byml.zs', ('Kakariko', 'Child')),
            ('Banc/Kakariko_Adult_Alternative.bcett.byml.zs', ('Kakariko', 'Adult_Alternative')),
            ('Banc/Market.bcett.byml.zs', ('Market', '')),
            ('Banc/LakeHylia_Child_Prefab.bcett.byml.zs', ('LakeHylia_Child_Prefab', '')),
        ]
        for path, expected in cases:
            with self.subTest(path=path):
                self.assertEqual(ld._scene_era_key(path), expected)


class SettingsStringTests(unittest.TestCase):
    """``locked_doors`` is a complete-mode option: it travels inside the seed string."""

    @staticmethod
    def _settings(**options):
        return Settings(seed='Locked doors', randomize_chests=False,
                        full=rando_options.validate(options)).validate()

    def test_round_trip_preserves_locked_doors(self):
        for mode in ('off', 'overworld', 'dungeons', 'all'):
            with self.subTest(mode=mode):
                restored, _version = settings_string.decode(settings_string.encode(
                    self._settings(locked_doors=mode)))
                self.assertEqual(restored.full['locked_doors'], mode)

    def test_every_mode_gives_its_own_seed_string(self):
        texts = {settings_string.encode(self._settings(locked_doors=mode))
                 for mode in ('off', 'overworld', 'dungeons', 'all')}
        self.assertEqual(len(texts), 4)

    def test_default_mode_is_left_out_of_the_recorded_settings(self):
        # UNRECORDED: a seed made before the option keeps its identity.
        self.assertNotIn('locked_doors', self._settings(locked_doors='off').to_dict()['full'])

    def test_locked_doors_and_small_keys_travel_together(self):
        restored, _version = settings_string.decode(settings_string.encode(self._settings(
            shuffle_smallkeys='any_dungeon', key_rings='all', locked_doors='overworld')))
        self.assertEqual(restored.full['locked_doors'], 'overworld')
        self.assertEqual(restored.full['shuffle_smallkeys'], 'any_dungeon')


class SpoilerSummaryTests(unittest.TestCase):
    """The text spoiler shows the door and key options next to the seed."""

    def test_renders_locked_doors_and_small_keys(self):
        report = {'seed_id': 'a' * 16, 'seed': 'Locked doors', 'rows': [], 'playthrough': [],
                  'summary': {'Locked Doors': 'overworld', 'Small Keys': 'dungeon'}}
        text = render_text(report)
        self.assertIn('Locked Doors: Overworld', text)
        self.assertIn('Small Keys: Dungeon', text)

    def test_report_without_options_renders_cleanly(self):
        report = {'seed_id': 'a' * 16, 'seed': '', 'rows': [], 'playthrough': []}
        text = render_text(report)
        self.assertNotIn('None', text)
        self.assertIn('LOCATIONS BY ZONE', text)

    def test_overworld_keys_and_rings_appear_in_the_spoiler(self):
        """With locked_doors=overworld the regional small keys and key rings are listed."""
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / 'spoiler.json').write_text(json.dumps({
                'seed_id': 'b' * 16,
                'placements': [
                    {'id': 'OverworldField#0', 'item': 'Small Key (Hyrule Field)', 'category': 'overworld_keys'},
                    {'id': 'OverworldField#1', 'item': 'Key Ring (Hyrule Field)', 'category': 'overworld_keys'},
                ],
                'playthrough': [],
            }), encoding='utf-8')
            (folder / 'checks.json').write_text(json.dumps({'checks': [
                {'id': 'OverworldField#0', 'zone': 'HyruleField', 'name': 'Field Small Key 1'},
                {'id': 'OverworldField#1', 'zone': 'HyruleField', 'name': 'Field Key Ring'},
            ]}), encoding='utf-8')
            (folder / 'manifest.json').write_text(json.dumps(
                {'settings': {'seed': 'Locked doors', 'locked_doors': 'overworld'}}), encoding='utf-8')
            report = load_report(folder)
        text = render_text(report)
        self.assertEqual(report['summary']['Locked Doors'], 'Overworld')
        self.assertIn('Small Key — Hyrule Field', text)
        self.assertIn('Key Ring (Hyrule Field)', text)
        self.assertIn('Field Small Key 1', text)
        self.assertIn('Field Key Ring', text)

    def test_load_report_reads_the_options_of_the_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / 'spoiler.json').write_text(
                json.dumps({'seed_id': 'a' * 16, 'placements': [], 'playthrough': []}), encoding='utf-8')
            (folder / 'manifest.json').write_text(json.dumps(
                {'settings': {'seed': 'Locked doors', 'locked_doors': 'overworld',
                              'shuffle_smallkeys': 'dungeon'}}), encoding='utf-8')
            report = load_report(folder)
        self.assertEqual(report['summary'], {'Locked Doors': 'Overworld', 'Small Keys': 'Dungeon'})
