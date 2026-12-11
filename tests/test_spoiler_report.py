import _src_path  # noqa: F401  (src on sys.path)
import json
from pathlib import Path
import tempfile
import unittest

from oot_rando.randomizer import spoiler_report


class SpoilerReportTests(unittest.TestCase):
    def make_seed(self, root):
        root.mkdir(parents=True)
        spoiler = {'schema_version': 1, 'seed_id': 'a' * 64, 'placements': [
            {'id': 'KokiriForest#1', 'location': 'KokiriForest — chest 1', 'item': 'Progressive Hookshot',
             'actor': 'Item_Hookshot', 'before': 'TBox_Rupee_Green', 'source': 'chest', 'sphere': 2,
             'ap_locations': ['KF Midos Top Left Chest'], 'category': 'full_chests'},
            {'id': 'boss#Barinade', 'location': 'Barinade', 'item': 'Boss Key (Forest Temple)',
             'actor': 'Item_Dungeon_BossKey', 'before': 'Item_Stone_Water', 'source': 'boss', 'sphere': None,
             'category': 'full_boss'}],
            'playthrough': [{'sphere': 0, 'items': ['KF Midos Top Left Chest : Progressive Hookshot']}]}
        checks = {'checks': [{'id': 'KokiriForest#1', 'zone': 'KokiriForest', 'region': 'Kokiri Forest',
                              'name': 'KF Midos Top Left Chest'}]}
        (root / 'spoiler.json').write_text(json.dumps(spoiler), encoding='utf-8')
        (root / 'checks.json').write_text(json.dumps(checks), encoding='utf-8')
        (root / 'manifest.json').write_text(json.dumps({'settings': {'seed': 'seedname'}}), encoding='utf-8')

    def test_report_translates_items_and_groups_by_zone(self):
        with tempfile.TemporaryDirectory() as directory:
            seed = Path(directory) / 'OoT_Randomizer_x'
            self.make_seed(seed)
            report = spoiler_report.load_report(seed)
            rows = {r['id']: r for r in report['rows']}
            self.assertEqual(rows['KokiriForest#1']['item'], 'Hookshot')
            self.assertEqual(rows['KokiriForest#1']['original'], 'Green Rupee')
            self.assertEqual(rows['KokiriForest#1']['region'], 'Kokiri Forest')
            self.assertEqual(rows['boss#Barinade']['item'], 'Boss Key — Forest Temple')
            self.assertEqual(report['playthrough'][0]['items'], [('KF Midos Top Left Chest', 'Hookshot')])
            text = spoiler_report.render_text(report)
            self.assertIn('Seed: seedname', text)
            self.assertIn('[Kokiri Forest]', text)
            self.assertIn('KF Midos Top Left Chest [Chest]: Hookshot  (sphere 2)', text)

    def test_installed_copy_finds_generated_spoiler(self):
        with tempfile.TemporaryDirectory() as directory:
            generated = Path(directory) / 'seeds' / 'OoT_Randomizer_x'
            self.make_seed(generated)
            installed = Path(directory) / 'mods' / 'OoT_Randomizer_x'
            installed.mkdir(parents=True)
            with self.assertRaises(FileNotFoundError):
                spoiler_report.load_report(installed)
            report = spoiler_report.load_report(installed, [Path(directory) / 'seeds'])
            self.assertEqual(len(report['rows']), 2)

    def test_preserved_rupee_is_not_an_invalid_playthrough_sphere(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            spoiler = {'seed_id': 'a' * 64, 'placements': [], 'playthrough': [],
                       'greg_exception': [['Banc/KokiriForest/Map.bcett.byml.zs'], '123']}
            (path / 'spoiler.json').write_text(json.dumps(spoiler), encoding='utf-8')
            report = spoiler_report.load_report(path)
            self.assertEqual(report['playthrough'], [])
            text = spoiler_report.render_text(report)
            self.assertIn('Map.bcett.byml.zs', text)
            self.assertIn('123', text)

    def test_report_header_shows_seed_name_and_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            seed = Path(directory) / 'OoT_Randomizer_x'
            self.make_seed(seed)
            report = spoiler_report.load_report(seed)
            lines = spoiler_report.render_text(report).splitlines()
            self.assertEqual(lines[0], 'OoT Randomizer — spoiler')
            self.assertEqual(lines[1], '=' * 40)
            self.assertEqual(lines[2], 'Seed: seedname')
            self.assertEqual(lines[3], 'Identity: ' + 'a' * 16)

    def test_render_text_groups_locations_under_zone_headers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            spoiler = {'seed_id': 'b' * 64, 'placements': [
                {'id': 'DeathMountain#1', 'location': 'DM Child', 'item': 'Bow',
                 'actor': 'Item_Bow', 'before': 'TBox_Rupee_Green', 'source': 'chest', 'sphere': 1,
                 'category': 'full_chests'},
                {'id': 'DeathMountain#2', 'location': 'DM Adult', 'item': 'Slingshot',
                 'actor': 'Item_Slingshot', 'before': 'TBox_Rupee_Red', 'source': 'chest', 'sphere': 2,
                 'category': 'full_chests'},
                {'id': 'KokiriForest#1', 'location': 'KF Midos Top Left Chest', 'item': 'Hookshot',
                 'actor': 'Item_Hookshot', 'before': 'TBox_Rupee_Green', 'source': 'chest', 'sphere': 3,
                 'category': 'full_chests'}],
                'playthrough': []}
            checks = {'checks': [
                {'id': 'DeathMountain#1', 'zone': 'DeathMountain', 'region': 'Death Mountain Trail',
                 'name': 'DM Child'},
                {'id': 'DeathMountain#2', 'zone': 'DeathMountain', 'region': 'Death Mountain Trail',
                 'name': 'DM Adult'},
                {'id': 'KokiriForest#1', 'zone': 'KokiriForest', 'region': 'Kokiri Forest',
                 'name': 'KF Midos Top Left Chest'}]}
            (path / 'spoiler.json').write_text(json.dumps(spoiler), encoding='utf-8')
            (path / 'checks.json').write_text(json.dumps(checks), encoding='utf-8')
            text = spoiler_report.render_text(spoiler_report.load_report(path))
            lines = text.splitlines()
            # One header per zone, in the order the rows were sorted by region.
            self.assertEqual([line for line in lines if line.startswith('[')],
                             ['[Death Mountain Trail]', '[Kokiri Forest]'])
            # Each location is listed under its zone with its item name. Progressive
            # items keep their full name and the replaced vanilla reward is appended.
            self.assertIn('  DM Adult [Chest]: Slingshot / Bullet Bag  (sphere 2)'
                          '  — originally: Red Rupee', lines)
            self.assertIn('  DM Child [Chest]: Bow / Quiver  (sphere 1)'
                          '  — originally: Green Rupee', lines)
            self.assertIn('  KF Midos Top Left Chest [Chest]: Hookshot  (sphere 3)'
                          '  — originally: Green Rupee', lines)

    def test_cosmetic_pot_replacement_keeps_its_source_type(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            spoiler = {'placements': [{'id': 'KokiriForest#1#Drop', 'category': 'pots',
                                       'item': 'Bombs (5)', 'after': 'Obj_RandoDrop_Bomb5'}]}
            (path / 'spoiler.json').write_text(json.dumps(spoiler), encoding='utf-8')
            row = spoiler_report.load_report(path)['rows'][0]
            self.assertEqual((row['kind'], row['item']), ('Pot', 'Bombs (5)'))

if __name__ == '__main__':
    unittest.main()
