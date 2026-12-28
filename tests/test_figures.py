import unittest

from pricetopay.figures import _rounded


class Rounded(unittest.TestCase):
    def test_what_counts_as_the_same_figure(self):
        for full, short, same in ((1778196000, 1800000000, 1), (2861000000, 2900000000, 1), (1150428227, 1150400000, 1), (2861000000, 2800000000, 0),
                                  (1000000000, 1012000000, 0), (5, 5, 1), (1043000000, 1000000000, 1), (1521967000, 1500000000, 1), (1521967000, 1521900000, 0)):
            self.assertEqual(_rounded(full, short), bool(same), (full, short))


if __name__ == "__main__":
    unittest.main()
