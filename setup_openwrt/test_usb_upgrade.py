import importlib.util
from pathlib import Path
import struct
import unittest

HERE = Path(__file__).resolve().parent / 'usb_upgrade'


def module(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


layout = module('layout')
render = module('render')
boot_trial = module('boot_trial')


class USBUpgrade(unittest.TestCase):
    def test_trial_preserves_original_entry_and_sets_named_default(self):
        original = 'set default="0"\nset root=\'(hd0,msdos1)\'\nmenuentry "old" {\n linux /boot/vmlinuz root=PARTUUID=07c9b7c6-02\n}\n'
        result = boot_trial.configuration(original, '9584269a-02')
        self.assertIn(original.split('menuentry')[1], result)
        self.assertIn('set default="usb-trial"', result)
        self.assertNotIn('load_env', result)
        self.assertIn('root=PARTUUID=9584269a-02 rootwait=60 panic=30', result)
        with self.assertRaises(ValueError):
            boot_trial.configuration(result, '9584269a-02')
        with self.assertRaises(ValueError):
            boot_trial.configuration(original, 'bad; reboot')

    def mbr(self):
        data = bytearray(512)
        data[510:] = b'\x55\xaa'
        for i, (start, count) in enumerate([(512, 65536), (66560, 614400)]):
            struct.pack_into('<B3sB3sII', data, 446+i*16, 0, b'\0'*3, 0x83,
                             b'\0'*3, start, count)
        return bytes(data)

    def test_extroot_preserves_boot_code_and_existing_partitions(self):
        source = self.mbr()
        result, start, count = layout.add_extroot(source, 348651520, 31457280000)
        self.assertEqual(result[:478], source[:478])
        self.assertEqual(result[494:], source[494:])
        self.assertEqual(start % 2048, 0)
        self.assertGreaterEqual(start*512, 348651520)
        self.assertLess((start+count)*512, 31457280000)
        self.assertEqual(count % 8, 0)

    def test_refuses_wrong_image_layout_and_small_target(self):
        for value in [bytes(512), self.mbr()[:500]]:
            with self.assertRaises(ValueError):
                layout.add_extroot(value, 348651520, 31457280000)
        third = bytearray(self.mbr())
        third[482] = 0x83
        with self.assertRaises(ValueError):
            layout.add_extroot(third, 348651520, 31457280000)
        with self.assertRaises(ValueError):
            layout.add_extroot(self.mbr(), 348651520, 1024**3)

    def test_uci_round_trip_preserves_quoted_values_and_lists(self):
        source = "config interface 'wan'\n option password 'spaces; $literal'\n list dns '1.1.1.1'\n list dns '8.8.8.8'\n"
        sections = render.parse_uci(source)
        self.assertEqual(render.parse_uci(render.dump_uci(sections)), sections)
        render.set_option(sections[0], 'password', 'new secret')
        self.assertEqual([x for x in sections[0][1] if x[1] == 'password'],
                         [['option', 'password', 'new secret']])

    def test_rejects_unrecognized_uci_lines(self):
        with self.assertRaises(ValueError):
            render.parse_uci('option password missing-section')


if __name__ == '__main__':
    unittest.main()
