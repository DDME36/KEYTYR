import unittest

import numpy as np

from held_sway import quiet_grips


def contact(name, on, off):
    return dict(noteId=name, phases=dict(approach=[on-.12, on-.04], hold=[on, off],
                                         release=[off, off+.04]))


class QuietGripsTest(unittest.TestCase):
    def test_protect_next_attack_and_overlapping_release(self):
        times = np.arange(150)/60
        notes = [contact('bass', .2, 2.2), contact('chord', .8, 1.4)]
        spans = list(quiet_grips(notes, times))
        self.assertEqual([[c['noteId'] for c in grip] for _, _, grip in spans],
                         [['bass'], ['bass', 'chord'], ['bass']])
        for a, b, grip in spans:
            for c in notes:
                on, off = c['phases']['hold']
                if c in grip:
                    self.assertGreaterEqual(times[a], on+.075)
                    self.assertLess(times[b-1], off-.075)
                else:
                    self.assertTrue(times[b-1] < on-.12 or times[a] > off+.04)

    def test_fast_repeats_stay_articulated(self):
        repeats = [contact(str(i), i*.1, i*.1+.09) for i in range(12)]
        self.assertEqual(list(quiet_grips(repeats, np.arange(120)/60)), [])


if __name__ == '__main__':
    unittest.main()
